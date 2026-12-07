"""
/admin/alerts   everything that needs the owner's eyes, newest first:
                crisis messages, safety flags, refund requests, and
                payments that have been waiting for more than 2 hours.
"""

from __future__ import annotations

from datetime import timedelta
from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from app.admin.auth import require_admin
from app.admin.chats_page import _when
from app.admin.layout import page, rupees_text
from app.db.store import now

router = APIRouter(prefix="/admin/alerts", dependencies=[Depends(require_admin)])

KINDS = {
    "crisis": ("🆘", "किसी को मदद चाहिए", "b-red",
               "बातचीत रुकी हुई है। इन्हें हेल्पलाइन बताई गई है। बातचीत खोलकर खुद लिखें, फिर ठीक लगे तो चालू करें।"),
    "refund": ("↩️", "पैसे वापस माँगे", "b-amber",
               "बातचीत खोलकर बात करें। लौटाना हो तो अपने UPI ऐप से भेजें, फिर सदस्यता हटा दें।"),
    "guardrail": ("🛡️", "सुरक्षा जाँच", "b-amber", "गुरुजी ने कुछ संवेदनशील बात सँभाली — एक बार पढ़ लें।"),
    "payment": ("💰", "भुगतान", "b-green", "भुगतान पेज पर जाँचें।"),
}

EXTRA = """<style>
 .al { background: #fff; margin: 8px 10px; border-radius: 12px; padding: 12px 14px; }
 .al .t { display: flex; gap: 8px; align-items: center; font-weight: 700; font-size: 15.5px; }
 .al .t .when { margin-left: auto; font-weight: 400; }
 .al .who { margin-top: 4px; font-size: 14.5px; } .al .who a { color: #075e54; font-weight: 600; }
 .al .d { margin-top: 6px; font-size: 14.5px; color: #3b4a54; white-space: pre-wrap; background: #f5f6f6; border-radius: 8px;
   padding: 7px 9px; }
 .al .hint { margin-top: 6px; font-size: 13px; color: #667781; }
 .al .acts { display: flex; gap: 8px; margin-top: 10px; }
 .al .acts a, .al .acts button { flex: 1; text-align: center; padding: 10px; border-radius: 10px; font: inherit;
   font-size: 14.5px; font-weight: 600; border: 0; text-decoration: none; }
 .open { background: #e7f6f2; color: #075e54; } .done { background: #e9edef; color: #3b4a54; }
 .al.crisis { border-left: 5px solid #e53935; } .al.resolved { opacity: .55; }
 .toggle { display: block; text-align: center; margin: 14px; color: #075e54; font-weight: 600; text-decoration: none; }
</style>
<script>
async function resolveAlert(id, btn) {
  btn.disabled = true; btn.textContent = '…';
  const r = await fetch('/admin/alerts/' + id + '/resolve', {method: 'POST'});
  if (r.ok) { const card = btn.closest('.al'); card.style.transition = 'opacity .3s'; card.style.opacity = 0;
              setTimeout(() => card.remove(), 300); }
  else { btn.disabled = false; btn.textContent = 'फिर से दबाएँ'; }
}
</script>"""


def _svc(request: Request):
    svc = getattr(request.app.state, "chat", None)
    if svc is None:
        raise HTTPException(503, "Not ready")
    return svc


def _card(a: dict) -> str:
    icon, label, _cls, hint = KINDS.get(a["kind"], ("⚠️", a["kind"], "b-grey", ""))
    who = (f'<div class="who">👤 <a href="/admin/chats/{a["user_id"]}">{escape(a.get("name") or "नया व्यक्ति")}'
           f' #{a["user_id"]}</a></div>') if a.get("user_id") else ""
    detail = f'<div class="d">{escape(a["detail"])}</div>' if a.get("detail") else ""
    acts = ""
    if a["user_id"]:
        acts += f'<a class="open" href="/admin/chats/{a["user_id"]}">💬 बातचीत खोलें</a>'
    if not a.get("resolved"):
        acts += f'<button class="done" onclick="resolveAlert({a["id"]}, this)">✓ देख लिया</button>'
    cls = "al" + (" crisis" if a["kind"] == "crisis" else "") + (" resolved" if a.get("resolved") else "")
    return (f'<div class="{cls}"><div class="t">{icon} {label}<span class="when">{_when(a["created_at"])}</span></div>'
            f'{who}{detail}<div class="hint">{hint}</div><div class="acts">{acts}</div></div>')


def build_alerts(svc, show_all: bool) -> str:
    store = svc.store
    rows = store.alerts_with_names(open_only=not show_all, limit=200)
    rows = [a for a in rows if a["kind"] != "payment"]        # payments have their own tab
    rows.sort(key=lambda a: (a["kind"] != "crisis" or a.get("resolved"), -a["id"]))
    stale = [p for p in store.payments(statuses=("claimed",))
             if p.get("claimed_at") and now() - p["claimed_at"] > timedelta(hours=2)]
    parts = []
    if stale:
        parts.append(f'<a class="todo red" href="/admin/payments">💰 {len(stale)} भुगतान 2 घंटे से ज़्यादा से इंतज़ार में'
                     f' ({", ".join(rupees_text(p["amount_paise"]) for p in stale[:4])})<b>→</b></a>')
    if rows:
        parts.append("".join(_card(a) for a in rows))
    elif not stale:
        parts.append('<div class="ok">✅ कोई अलर्ट नहीं — सब ठीक है</div>')
    parts.append('<a class="toggle" href="/admin/alerts">सिर्फ़ खुले अलर्ट दिखाएँ</a>' if show_all
                 else '<a class="toggle" href="/admin/alerts?all=1">पुराने अलर्ट भी दिखाएँ</a>')
    open_count = sum(1 for a in rows if not a.get("resolved"))
    return page("अलर्ट", f"<b>⚠️ अलर्ट ({open_count})</b>", "".join(parts), "alerts", store, EXTRA)


@router.get("", response_class=HTMLResponse)
async def alerts_page(request: Request, all: int = 0) -> str:
    return await run_in_threadpool(build_alerts, _svc(request), bool(all))


@router.post("/{alert_id}/resolve")
async def resolve(alert_id: int, request: Request) -> dict:
    await run_in_threadpool(_svc(request).store.resolve_alert, alert_id)
    return {"ok": True}
