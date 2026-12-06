"""
Private pages for the owner (password-protected):

    /admin/chats          everyone who has chatted, newest first, with badges
    /admin/chats/{id}     one conversation: read it, pause/resume Guruji,
                          reply yourself (shown to the person as Guruji),
                          give or remove 30 days of membership

Stage 5 turns this into the full control panel.
"""

from __future__ import annotations

from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.admin.auth import require_admin
from app.db.store import member_active

router = APIRouter(prefix="/admin/chats", dependencies=[Depends(require_admin)])

STYLE = """
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 body { margin: 0; font-family: system-ui, "Noto Sans Devanagari", sans-serif; background: #f0f2f5; color: #111b21; }
 header { background: #075e54; color: #fff; padding: 14px 16px; display: flex; align-items: center; gap: 12px; position: sticky; top: 0; z-index: 2; }
 header a { color: #fff; text-decoration: none; font-size: 22px; }
 header b { font-size: 18px; flex: 1; }
 .row { display: block; background: #fff; padding: 12px 14px; border-bottom: 1px solid #e9edef; color: inherit; text-decoration: none; }
 .row:active { background: #f5f6f6; }
 .top { display: flex; justify-content: space-between; gap: 8px; }
 .name { font-weight: 600; font-size: 16.5px; }
 .when { color: #667781; font-size: 12.5px; white-space: nowrap; }
 .last { color: #54656f; font-size: 14.5px; margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
 .badge { display: inline-block; font-size: 11.5px; padding: 2px 7px; border-radius: 10px; margin: 4px 4px 0 0; font-weight: 600; }
 .b-red { background: #ffe1e1; color: #b71c1c; } .b-amber { background: #fff1c2; color: #8a5a00; }
 .b-green { background: #d9fdd3; color: #0b6b3a; } .b-grey { background: #e9edef; color: #54656f; }
 .wrap { padding: 10px; display: flex; flex-direction: column; gap: 5px; padding-bottom: 170px; }
 .m { max-width: 85%; padding: 7px 10px; border-radius: 9px; font-size: 15.5px; line-height: 1.4; white-space: pre-wrap; box-shadow: 0 1px .5px rgba(0,0,0,.1); }
 .user { align-self: flex-end; background: #d9fdd3; } .guruji { align-self: flex-start; background: #fff; }
 .owner { align-self: flex-start; background: #e3f2fd; border-left: 3px solid #1e88e5; }
 .mm { font-size: 11px; color: #8696a0; margin-top: 3px; }
 .card { background: #fff; margin: 10px; padding: 12px 14px; border-radius: 10px; font-size: 14.5px; line-height: 1.6; }
 .alert { background: #ffe1e1; color: #8e0000; margin: 10px; padding: 10px 14px; border-radius: 10px; font-size: 14.5px; }
 .bar { position: fixed; bottom: 0; left: 0; right: 0; background: #fff; border-top: 1px solid #ddd; padding: 8px; display: grid; gap: 8px; }
 .bar textarea { width: 100%; font: inherit; font-size: 16px; padding: 10px; border: 1px solid #ccc; border-radius: 10px; resize: none; box-sizing: border-box; }
 .btns { display: flex; gap: 8px; flex-wrap: wrap; }
 .btn { flex: 1; min-width: 120px; padding: 11px; font-size: 15px; border: 0; border-radius: 10px; font-weight: 600; font-family: inherit; }
 .send { background: #00a884; color: #fff; } .pause { background: #ffe1e1; color: #b71c1c; }
 .resume { background: #d9fdd3; color: #0b6b3a; } .mem { background: #e3f2fd; color: #0d47a1; }
 .empty { text-align: center; color: #667781; padding: 40px 20px; }
</style>"""


def _svc(request: Request):
    svc = getattr(request.app.state, "chat", None)
    if svc is None:
        raise HTTPException(503, "Not ready")
    return svc


def _when(dt) -> str:
    return dt.astimezone().strftime("%d %b %H:%M") if dt else ""


def _badges(u: dict) -> str:
    b = []
    if u.get("open_alerts"):
        b.append('<span class="badge b-red">⚠️ अलर्ट</span>')
    if u.get("paused"):
        b.append('<span class="badge b-amber">⏸ रुका हुआ</span>')
    if member_active(u):
        b.append('<span class="badge b-green">⭐ सदस्य</span>')
    if u.get("is_minor"):
        b.append('<span class="badge b-grey">18 से कम</span>')
    if (u.get("state") or {}).get("queued_question"):
        b.append('<span class="badge b-grey">🕓 जवाब बाकी</span>')
    return "".join(b)


@router.get("", response_class=HTMLResponse)
def chat_list(request: Request) -> str:
    svc = _svc(request)
    users = svc.store.list_users(limit=200)
    to_check = len(svc.store.payments(("claimed",)))
    rows = "".join(
        f'<a class="row" href="/admin/chats/{u["id"]}"><div class="top">'
        f'<span class="name">{escape(u.get("name") or "नया व्यक्ति")} <span class="when">#{u["id"]}</span></span>'
        f'<span class="when">{_when(u.get("last_at") or u.get("created_at"))}</span></div>'
        f'<div class="last">{escape((u.get("last_text") or "")[:90])}</div>{_badges(u)}</a>'
        for u in users) or '<div class="empty">अभी तक किसी ने बात नहीं की।</div>'
    return f"<!doctype html><html lang='hi'><head>{STYLE}<title>बातचीत</title></head><body>" \
           f"<header><b>💬 सारी बातचीत ({len(users)})</b>" \
           f"<a href='/admin/payments'>💰{'<sup>' + str(to_check) + '</sup>' if to_check else ''}</a>" \
           f"<a href='/admin/status'>🔌</a></header>{rows}" \
           f"<script>setTimeout(() => location.reload(), 30000)</script></body></html>"


@router.get("/{user_id}", response_class=HTMLResponse)
def chat_detail(user_id: int, request: Request) -> str:
    svc = _svc(request)
    u = svc.store.user(user_id)
    if not u:
        raise HTTPException(404, "Chat not found")
    msgs = svc.store.messages(user_id, limit=500)
    bubbles = []
    for m in msgs:
        cls = {"user": "user", "owner": "owner"}.get(m["role"], "guruji")
        bits = [_when(m["created_at"])]
        if m["role"] == "owner":
            bits.insert(0, "आपने भेजा")
        if m.get("provider"):
            bits.append(f'{m["provider"]} {m["seconds"]:.1f}s')
        if m.get("flags"):
            bits.append("⚑ " + ", ".join(m["flags"]))
        if m.get("kind") == "pay":
            bits.append("💳 भुगतान कार्ड")
        if m["status"] == "queued":
            bits.append("🕓 AI व्यस्त — जवाब बाकी")
        bubbles.append(f'<div class="m {cls}">{escape(m["text"])}<div class="mm">{escape(" · ".join(bits))}</div></div>')

    s = u.get("state") or {}
    details = (f'<b>{escape(u.get("name") or "नाम अभी नहीं")}</b> · #{u["id"]}<br>'
               f'जन्म: {escape(str(u.get("dob") or "—"))} {escape(str(u.get("birth_time") or ("समय पता नहीं" if u.get("time_unknown") else "")))}'
               f' · {escape(u.get("place") or "—")}<br>'
               f'मुफ़्त सवाल इस्तेमाल: {u.get("free_used", 0)} · '
               f'सदस्यता: {_when(u["member_until"]) + " तक" if member_active(u) else "नहीं"} · step: {escape(str(s.get("step")))}'
               f'<br>{_badges(u)}')
    from app.payments.upi import rupees
    pays = svc.store.payments(user_id=user_id, limit=10)
    icons = {"pending": "🕓 कार्ड दिखाया", "claimed": "💰 भेजने की बात कही", "approved": "✅ मिला", "rejected": "❌ नहीं मिला"}
    pay_html = "".join(f'<div class="card">₹{rupees(p["amount_paise"])} · {icons.get(p["status"], p["status"])}'
                       f'{" · UTR " + escape(p["utr"]) if p.get("utr") else ""}'
                       f'{" · <a href=/admin/payments>जाँचें</a>" if p["status"] in ("pending", "claimed") else ""}</div>'
                       for p in pays)
    alerts = "".join(f'<div class="alert">⚠️ <b>{escape(a["kind"])}</b> — {escape(a.get("detail") or "")} '
                     f'({_when(a["created_at"])})</div>' for a in svc.store.alerts(user_id))
    pause_btn = ('<button class="btn resume" onclick="act(\'resume\')">▶️ गुरुजी चालू करें</button>' if u.get("paused")
                 else '<button class="btn pause" onclick="act(\'pause\')">⏸ गुरुजी रोकें</button>')
    mem_btn = ('<button class="btn mem" onclick="act(\'unmember\')">सदस्यता हटाएँ</button>' if member_active(u)
               else '<button class="btn mem" onclick="act(\'member\')">⭐ 30 दिन सदस्यता दें</button>')
    return f"""<!doctype html><html lang="hi"><head>{STYLE}<title>{escape(u.get("name") or "chat")}</title></head><body>
<header><a href="/admin/chats">←</a><b>{escape(u.get("name") or "नया व्यक्ति")}</b></header>
<div class="card">{details}</div>{alerts}{pay_html}
<div class="wrap" id="wrap">{''.join(bubbles)}</div>
<div class="bar">
 <textarea id="reply" rows="2" placeholder="गुरुजी के रूप में जवाब लिखें… (भेजने पर गुरुजी अपने-आप रुक जाएँगे)"></textarea>
 <div class="btns"><button class="btn send" onclick="act('reply')">भेजें</button>{pause_btn}{mem_btn}</div>
</div>
<script>
 window.scrollTo(0, document.body.scrollHeight);
 async function act(kind) {{
   const text = document.getElementById('reply').value.trim();
   if (kind === 'reply' && !text) return;
   const r = await fetch('/admin/chats/{user_id}/action', {{ method: 'POST', headers: {{'Content-Type': 'application/json'}},
                         body: JSON.stringify({{ kind, text }}) }});
   if (r.ok) location.reload(); else alert('नहीं हो पाया: ' + r.status);
 }}
 setTimeout(() => {{ if (!document.getElementById('reply').value) location.reload(); }}, 20000);
</script></body></html>"""


class ActionIn(BaseModel):
    kind: str = Field(pattern="^(reply|pause|resume|member|unmember)$")
    text: str = Field(default="", max_length=2000)


@router.post("/{user_id}/action")
def chat_action(user_id: int, body: ActionIn, request: Request) -> dict:
    svc = _svc(request)
    if not svc.store.user(user_id):
        raise HTTPException(404, "Chat not found")
    if body.kind == "reply":
        if not body.text.strip():
            raise HTTPException(400, "Empty reply")
        svc.set_paused(user_id, True)      # you're talking now; Guruji steps back
        svc.owner_reply(user_id, body.text)
    elif body.kind == "pause":
        svc.set_paused(user_id, True)
    elif body.kind == "resume":
        svc.set_paused(user_id, False)
    elif body.kind == "member":
        svc.set_member_days(user_id, 30)
    elif body.kind == "unmember":
        svc.set_member_days(user_id, 0)
    return {"ok": True}
