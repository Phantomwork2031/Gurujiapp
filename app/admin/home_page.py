"""
/admin   the owner's home screen: what needs attention + how things are going.
"""

from __future__ import annotations

from datetime import timedelta
from html import escape
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from app.admin.auth import require_admin
from app.admin.layout import page, rupees_text

from app.db.store import now

IST = ZoneInfo("Asia/Kolkata")

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])

PROVIDER_NAMES = {"gemini": "Google Gemini", "groq": "Groq", "openrouter": "OpenRouter", "paid": "Paid AI"}
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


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


def link_table(store, days: int = 14) -> str:
    try:
        rows = store.link_stats(days)
    except Exception:  # noqa: BLE001 — never break the home page over the counter
        return ""
    body, total = [], {"fb": 0, "ig": 0, "other": 0, "chats": 0, "paid": 0}
    for r in rows:
        fb, ig = r["clicks"].get("fb", 0), r["clicks"].get("ig", 0)
        other = sum(n for k, n in r["clicks"].items() if k not in ("fb", "ig"))
        chats, paid = sum(r["chats"].values()), sum(r["paid"].values())
        for k, v in (("fb", fb), ("ig", ig), ("other", other), ("chats", chats), ("paid", paid)):
            total[k] += v
        d = r["day"]
        body.append(f'<tr><td>{DAY_NAMES[d.weekday()]} {d.day}/{d.month}</td><td>{fb or "–"}</td><td>{ig or "–"}</td>'
                    f'<td>{other or "–"}</td><td>{chats or "–"}</td><td>{paid or "–"}</td></tr>')
    body.append(f'<tr style="font-weight:700"><td>Total</td><td>{total["fb"]}</td><td>{total["ig"]}</td>'
                f'<td>{total["other"]}</td><td>{total["chats"]}</td><td>{total["paid"]}</td></tr>')
    return (f'<div class="sec">LINK CLICKS ({days} DAYS)</div><table class="days"><tr><th>Day</th><th>Facebook</th>'
            '<th>Instagram</th><th>Other</th><th>New chats</th><th>Paid</th></tr>' + "".join(body) + "</table>"
            '<div style="margin:6px 12px 0;font-size:12.5px;color:#667781">Clicks = opens of your …/fb and …/ig links. '
            'New chats / Paid = all new people that day, from any link.</div>')



FUNNEL_LABELS = [
    ("opened", "Opened the chat"),
    ("typed", "Typed or tapped something"),
    ("rashifal", "Saw a free rashifal"),
    ("named", "Gave their name"),
    ("birth", "Gave their birth date"),
    ("reading", "Got their kundli reading"),
    ("asked", "Asked their own question"),
    ("pay_card", "Saw the payment card"),
    ("paid", "Paid"),
]


def funnel_table(store, days: int = 7) -> str:
    """Where people stop: each step counts the people who first came in the last `days` days."""
    try:
        f = store.funnel(days)
    except Exception:  # noqa: BLE001 — never break the home page over this
        return ""
    top = max(f.get("opened", 0), 1)
    body, prev = [], None
    for key, label in FUNNEL_LABELS:
        n = f.get(key, 0)
        pct = round(100 * n / top)
        lost = ""
        if prev is not None and key != "rashifal" and prev > n:
            lost = f' <span style="font-size:11.5px;color:#c0392b">−{prev - n}</span>'
        body.append(f'<tr><td>{label}</td><td><div class="bar-bg"><div class="bar-fg" style="width:{pct}%"></div></div>'
                    f'<span style="font-size:11.5px;color:#667781">{pct}%</span></td><td><b>{n}</b>{lost}</td></tr>')
        if key != "rashifal":          # the rashifal is a side path, not a step everyone takes
            prev = n
    return (f'<div class="sec">WHERE PEOPLE STOP ({days} DAYS)</div><table class="days"><tr><th>Step</th>'
            '<th style="width:40%">Of everyone who opened</th><th>People</th></tr>' + "".join(body) + "</table>"
            '<div style="margin:6px 12px 0;font-size:12.5px;color:#667781">People who first opened the chat in the last '
            f'{days} days, and how far they got. The red number is how many stopped at that step.</div>')

def build_home(svc) -> str:
    store = svc.store
    cfg = svc.settings()
    s = store.stats(days=30)
    days = s["days"]
    claimed = store.payments(statuses=("claimed",))
    alerts = store.alerts()
    crisis = [a for a in alerts if a["kind"] == "crisis"]
    other_alerts = [a for a in alerts if a["kind"] not in ("crisis", "payment", "meta_token")]
    queued = len(store.users_with_queued())
    stale = [p for p in claimed if p.get("claimed_at") and now() - p["claimed_at"] > timedelta(hours=2)]

    parts = []
    if not cfg["bot_enabled"]:
        parts.append('<a class="off" href="/admin/settings">🔴 Guruji is <b>OFF</b> — people are told he is at prayer.'
                     ' Tap here to switch him on</a>')

    # ---- needs attention
    todo = []
    if any(a["kind"] == "meta_token" for a in alerts):
        todo.append('<a class="todo red" href="/admin/alerts">🔑 Facebook connection expired — reels are not posting'
                    '<b>→</b></a>')
    if crisis:
        todo.append(f'<a class="todo red" href="/admin/alerts">🆘 Someone needs help — check now<b>{len(crisis)}</b></a>')
    if claimed:
        cls = "todo red" if stale else "todo hot"
        extra = f" ({len(stale)} waiting over 2 hours)" if stale else ""
        todo.append(f'<a class="{cls}" href="/admin/payments">💰 Payments to check{extra}<b>{len(claimed)}</b></a>')
    try:
        shop = store.orders_summary()
    except Exception:  # noqa: BLE001
        shop = {"sold": 0, "revenue_paise": 0, "waiting": 0}
    if shop["waiting"]:
        todo.append(f'<a class="todo hot" href="/admin/payments">📜 2027 report payments to check<b>{shop["waiting"]}</b></a>')
    if other_alerts:
        todo.append(f'<a class="todo hot" href="/admin/alerts">⚠️ Alerts to review<b>{len(other_alerts)}</b></a>')
    if s["paused_chats"]:
        todo.append(f'<a class="todo" href="/admin/chats">⏸ Paused chats<b>{s["paused_chats"]}</b></a>')
    if queued:
        todo.append(f'<a class="todo" href="/admin/chats">🕓 Replies pending (will send automatically)<b>{queued}</b></a>')
    today = now().astimezone(IST).date()
    try:
        week_reels = store.reels_since(today - timedelta(days=7))
    except Exception:  # noqa: BLE001
        week_reels = []
    today_reels = [r for r in week_reels if r["day"] == today]
    if today_reels:
        posted = sum(1 for r in today_reels if r["status"] == "posted")
        todo.append(f'<a class="todo" href="/admin/reels">🎬 Today\'s reels: {len(today_reels)} made · {posted} posted'
                    '<b>→</b></a>')
    elif week_reels and now().astimezone(IST).hour >= 6:     # reels are in use, but none today
        todo.append('<a class="todo hot" href="/admin/reels">🎬 No reels made yet today<b>→</b></a>')
    parts.append('<div class="sec">NEEDS ATTENTION</div>')
    parts.append("".join(todo) if todo else '<div class="allgood">✅ All good — nothing to do right now</div>')

    # ---- numbers
    def tiles(label: str, last: int) -> str:
        return (f'<div class="sec">{label}</div><div class="tiles">'
                f'<div class="tile"><div class="n">{_num(_sum(days, "new_users", last))}</div><div class="l">New people</div></div>'
                f'<div class="tile"><div class="n">{_num(_sum(days, "ai_replies", last))}</div><div class="l">Guruji replies</div></div>'
                f'<div class="tile"><div class="n">{rupees_text(_sum(days, "revenue_paise", last))}</div><div class="l">Earned</div></div>'
                '</div>')
    parts.append(tiles("TODAY", 1))
    parts.append(tiles("LAST 7 DAYS", 7))
    parts.append(tiles("LAST 30 DAYS", 30))
    parts.append('<div class="sec">2027 REPORTS</div><div class="tiles">'
                 f'<div class="tile"><div class="n">{_num(shop["sold"])}</div><div class="l">📜 Reports sold</div></div>'
                 f'<div class="tile"><div class="n">{rupees_text(shop["revenue_paise"])}</div><div class="l">From reports</div></div>'
                 '<div class="tile"><div class="n"><a href="/2027" target="_blank">Open →</a></div><div class="l">The shop page</div></div>'
                 '</div>')
    parts.append('<div class="sec">ALL TIME</div><div class="tiles">'
                 f'<div class="tile"><div class="n">{_num(s["users_total"])}</div><div class="l">All people</div></div>'
                 f'<div class="tile"><div class="n">{_num(s["members_active"])}</div><div class="l">⭐ Active members</div></div>'
                 f'<div class="tile"><div class="n">{rupees_text(s["revenue_total_paise"])}</div><div class="l">Total earned</div></div>'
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
    parts.append('<div class="sec">LAST 14 DAYS</div><table class="days"><tr><th>Day</th><th>New</th>'
                 '<th style="width:45%">Guruji replies</th><th>Earned</th></tr>' + "".join(rows) + "</table>")

    # ---- link counter (…/fb, …/ig)
    parts.append(link_table(store))
    parts.append(funnel_table(store))

    # ---- AI usage
    prov = s["providers"]
    if prov:
        rows = "".join(f'<tr><td>{escape(PROVIDER_NAMES.get(p["provider"], p["provider"]))}</td>'
                       f'<td>{_num(p["replies"])}</td><td>{_num(p["tokens"])}</td></tr>' for p in prov)
        parts.append('<div class="sec">AI USAGE (30 DAYS)</div>'
                     '<table class="days"><tr><th>Service</th><th>Replies</th><th>Tokens</th></tr>' + rows + "</table>")

    # ---- tools
    parts.append('<div class="sec">TOOLS</div><div class="links">'
                 '<a href="/admin/guruji">🧪 Test chat</a><a href="/admin/kundli">🪐 Kundli check</a>'
                 '<a href="/admin/status">🩺 System check</a><a href="/" target="_blank">🌐 Chat website</a></div>')

    header = '<b>🙏 Guruji Admin</b><a class="out" href="/admin/logout">Log out</a>'
    return page("Guruji Admin", header, "".join(parts), "home", store)


@router.get("", response_class=HTMLResponse)
async def home(request: Request) -> str:
    return await run_in_threadpool(build_home, _svc(request))


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def home_slash(request: Request) -> str:
    return await run_in_threadpool(build_home, _svc(request))
