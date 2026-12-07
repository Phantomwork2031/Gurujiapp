"""
/admin   the owner's home screen: what needs attention + how things are going.
"""

from __future__ import annotations

from datetime import timedelta
from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from app.admin.auth import require_admin
from app.admin.layout import page, rupees_text
from app.db.store import now

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])

PROVIDER_NAMES = {"gemini": "Google Gemini", "groq": "Groq", "openrouter": "OpenRouter", "paid": "पेड AI"}
DAY_NAMES = ["सोम", "मंगल", "बुध", "गुरु", "शुक्र", "शनि", "रवि"]


def _svc(request: Request):
    svc = getattr(request.app.state, "chat", None)
    if svc is None:
        raise HTTPException(503, "Not ready")
    return svc


def _num(n: int) -> str:
    if n >= 100000:
        return f"{n / 100000:.1f}L"
    if n >= 10000:
        return f"{n / 1000:.0f}k"
    return f"{n:,}"


def _sum(days: list[dict], key: str, last: int) -> int:
    return sum(d[key] for d in days[-last:])


def build_home(svc) -> str:
    store = svc.store
    cfg = svc.settings()
    s = store.stats(days=30)
    days = s["days"]
    claimed = store.payments(statuses=("claimed",))
    alerts = store.alerts()
    crisis = [a for a in alerts if a["kind"] == "crisis"]
    other_alerts = [a for a in alerts if a["kind"] not in ("crisis", "payment")]
    queued = len(store.users_with_queued())
    stale = [p for p in claimed if p.get("claimed_at") and now() - p["claimed_at"] > timedelta(hours=2)]

    parts = []
    if not cfg["bot_enabled"]:
        parts.append('<a class="off" href="/admin/settings">🔴 गुरुजी अभी <b>बंद</b> हैं — लोगों को "पूजा में हैं" दिख रहा है।'
                     ' चालू करने के लिए यहाँ दबाएँ</a>')

    # ---- needs attention
    todo = []
    if crisis:
        todo.append(f'<a class="todo red" href="/admin/alerts">🆘 किसी को मदद चाहिए — तुरंत देखें<b>{len(crisis)}</b></a>')
    if claimed:
        cls = "todo red" if stale else "todo hot"
        extra = f" ({len(stale)} दो घंटे से ज़्यादा से)" if stale else ""
        todo.append(f'<a class="{cls}" href="/admin/payments">💰 भुगतान जाँचने हैं{extra}<b>{len(claimed)}</b></a>')
    if other_alerts:
        todo.append(f'<a class="todo hot" href="/admin/alerts">⚠️ अलर्ट देखने हैं<b>{len(other_alerts)}</b></a>')
    if s["paused_chats"]:
        todo.append(f'<a class="todo" href="/admin/chats">⏸ रुकी हुई बातचीत<b>{s["paused_chats"]}</b></a>')
    if queued:
        todo.append(f'<a class="todo" href="/admin/chats">🕓 जवाब बाकी (अपने-आप जाएँगे)<b>{queued}</b></a>')
    parts.append('<div class="sec">ध्यान दें</div>')
    parts.append("".join(todo) if todo else '<div class="ok">✅ सब ठीक है — अभी कुछ करने को नहीं है</div>')

    # ---- numbers
    def tiles(label: str, last: int) -> str:
        return (f'<div class="sec">{label}</div><div class="tiles">'
                f'<div class="tile"><div class="n">{_num(_sum(days, "new_users", last))}</div><div class="l">नए लोग</div></div>'
                f'<div class="tile"><div class="n">{_num(_sum(days, "ai_replies", last))}</div><div class="l">गुरुजी के जवाब</div></div>'
                f'<div class="tile"><div class="n">{rupees_text(_sum(days, "revenue_paise", last))}</div><div class="l">कमाई</div></div>'
                '</div>')
    parts.append(tiles("आज", 1))
    parts.append(tiles("पिछले 7 दिन", 7))
    parts.append(tiles("पिछले 30 दिन", 30))
    parts.append('<div class="sec">कुल</div><div class="tiles">'
                 f'<div class="tile"><div class="n">{_num(s["users_total"])}</div><div class="l">सभी लोग</div></div>'
                 f'<div class="tile"><div class="n">{_num(s["members_active"])}</div><div class="l">⭐ सदस्य अभी</div></div>'
                 f'<div class="tile"><div class="n">{rupees_text(s["revenue_total_paise"])}</div><div class="l">कुल कमाई</div></div>'
                 '</div>')

    # ---- last 14 days
    recent = days[-14:]
    peak = max([d["ai_replies"] for d in recent] + [1])
    rows = []
    for d in reversed(recent):
        width = round(100 * d["ai_replies"] / peak)
        rows.append(f'<tr><td>{DAY_NAMES[d["day"].weekday()]} {d["day"].day}/{d["day"].month}</td>'
                    f'<td>{d["new_users"]}</td>'
                    f'<td><div class="bar-bg"><div class="bar-fg" style="width:{width}%"></div></div>'
                    f'<span style="font-size:11.5px;color:#667781">{d["ai_replies"]}</span></td>'
                    f'<td>{rupees_text(d["revenue_paise"]) if d["revenue_paise"] else "–"}</td></tr>')
    parts.append('<div class="sec">पिछले 14 दिन</div><table class="days"><tr><th>दिन</th><th>नए</th>'
                 '<th style="width:45%">गुरुजी के जवाब</th><th>कमाई</th></tr>' + "".join(rows) + "</table>")

    # ---- AI usage
    prov = s["providers"]
    if prov:
        rows = "".join(f'<tr><td>{escape(PROVIDER_NAMES.get(p["provider"], p["provider"]))}</td>'
                       f'<td>{_num(p["replies"])}</td><td>{_num(p["tokens"])}</td></tr>' for p in prov)
        parts.append('<div class="sec">AI का इस्तेमाल (30 दिन)</div>'
                     '<table class="days"><tr><th>सेवा</th><th>जवाब</th><th>टोकन</th></tr>' + rows + "</table>")

    # ---- tools
    parts.append('<div class="sec">औज़ार</div><div class="links">'
                 '<a href="/admin/guruji">🧪 गुरुजी से टेस्ट बात</a><a href="/admin/kundli">🪐 कुंडली जाँच</a>'
                 '<a href="/admin/status">🩺 सिस्टम जाँच</a><a href="/" target="_blank">🌐 चैट वेबसाइट</a></div>')

    header = '<b>🙏 गुरुजी नियंत्रण</b><a class="out" href="/admin/logout">लॉगआउट</a>'
    return page("गुरुजी नियंत्रण", header, "".join(parts), "home", store)


@router.get("", response_class=HTMLResponse)
async def home(request: Request) -> str:
    return await run_in_threadpool(build_home, _svc(request))


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def home_slash(request: Request) -> str:
    return await run_in_threadpool(build_home, _svc(request))
