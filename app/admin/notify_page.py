"""
Private page: /admin/notify — phone alerts for payments (Telegram bot or the ntfy app).
"""

from __future__ import annotations

from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from app.admin.auth import require_admin
from app.admin.layout import page

router = APIRouter(prefix="/admin/notify", dependencies=[Depends(require_admin)])

STYLE = """<style>
 .box { background:#fff; margin:10px; padding:14px; border-radius:12px; box-shadow:0 1px .5px rgba(0,0,0,.1);
        font-size:15px; line-height:1.6; }
 .box h3 { margin:0 0 6px; font-size:16px; }
 .box ol { margin:6px 0 0; padding-left:20px; } .box li { margin:4px 0; }
 .st { display:inline-block; padding:2px 10px; border-radius:20px; font-size:13px; font-weight:700; }
 .on { background:#dcfce7; color:#14532d; } .off { background:#f1f5f9; color:#475569; }
 .b { display:inline-block; margin:8px 6px 0 0; padding:10px 14px; border:0; border-radius:10px; font:inherit;
      font-weight:700; background:#00a884; color:#fff; }
 .b.grey { background:#e9edef; color:#111b21; }
 code { background:#f0f2f5; padding:1px 6px; border-radius:6px; }
 .msg { margin-top:8px; font-weight:700; }
</style>"""

ERRORS = {
    "no_token": "Add TELEGRAM_BOT_TOKEN on Render first (step 3), wait for it to restart, then try again.",
    "bad_token": "Telegram says the token is wrong. Copy it again from @BotFather.",
    "no_start": "Open your new bot in Telegram and tap START (or send any message), then tap Connect again.",
    "telegram_down": "Couldn't reach Telegram just now — try again in a minute.",
}


def _notifier(request: Request):
    n = getattr(request.app.state, "notifier", None)
    if n is None:
        raise HTTPException(503, "Not ready")
    return n


@router.get("", response_class=HTMLResponse)
def notify_page(request: Request) -> str:
    n = _notifier(request)
    st = n.status()
    cfg = n.store.get_settings()
    tg = ('<span class="st on">✅ Connected' + (f" to {escape(cfg.get('telegram_name') or '')}" if cfg.get("telegram_name") else "")
          + "</span>") if st["telegram_chat"] else (
        '<span class="st off">Token added — tap Connect</span>' if st["telegram_token"] else '<span class="st off">Not set up</span>')
    ntfy = '<span class="st on">✅ On</span>' if st["ntfy"] else '<span class="st off">Not set up</span>'
    body = f"""<div class="box"><b>Get a phone alert</b> the moment someone taps <b>Pay</b> or <b>“I have paid”</b> (2027 report
 or chat membership), and for crisis alerts. Alerts only say the amount and order number — no names or birth details.
 Both options are free.</div>

<div class="box"><h3>📨 Telegram {tg}</h3>
 Private: making a bot tells nobody, and it doesn't touch your personal chats. The bot only writes to you and never answers
 anyone else.
 <ol>
  <li>In Telegram, search <b>@BotFather</b> (blue tick) → <b>Start</b> → send <code>/newbot</code>.</li>
  <li>Name: <code>Guruji Alerts</code>. Username: anything ending in <code>bot</code>, e.g. <code>guruji_alerts_2027_bot</code>.
      BotFather replies with a <b>token</b> (looks like <code>123456:ABC-…</code>). Copy it.</li>
  <li>Render → your service → <b>Environment</b> → <b>Add Environment Variable</b>: key <code>TELEGRAM_BOT_TOKEN</code>,
      value = the token → <b>Save</b>. Wait ~2 minutes for the restart.</li>
  <li>Open your new bot (BotFather gives a <code>t.me/…</code> link) → tap <b>START</b>.</li>
  <li>Come back here and tap <b>Connect Telegram</b>, then <b>Send a test</b>.</li>
 </ol>
 <button class="b" onclick="act('connect')">Connect Telegram</button>
 <button class="b grey" onclick="act('test')">Send a test</button>
 {'<button class="b grey" onclick="act(&#39;disconnect&#39;)">Disconnect</button>' if st["telegram_chat"] else ''}
 <div class="msg" id="msg"></div>
</div>

<div class="box"><h3>🔔 ntfy app (no account at all) {ntfy}</h3>
 <ol>
  <li>Install <b>ntfy</b> from the Play Store / App Store.</li>
  <li>Make up a long secret name, e.g. <code>guruji-alerts-7x2kq9m4p</code> (anyone who knows it can read the alerts,
      so don't share it). In the app tap <b>+</b> and subscribe to that name.</li>
  <li>Render → <b>Environment</b>: key <code>NTFY_TOPIC</code>, value = that same name → <b>Save</b>.</li>
  <li>After the restart, tap <b>Send a test</b> above.</li>
 </ol></div>
<script>
 async function act(kind) {{
   const m = document.getElementById('msg'); m.textContent = '…';
   const r = await fetch('/admin/notify/' + kind, {{method: 'POST'}});
   const d = await r.json().catch(() => ({{}}));
   m.textContent = d.message || ('Failed: ' + r.status);
   if (d.reload) setTimeout(() => location.reload(), 1200);
 }}
</script>"""
    return page("Alerts on phone", "<b>🔔 Alerts on your phone</b>", body, "settings", n.store, STYLE)


@router.post("/connect")
async def connect(request: Request) -> dict:
    res = await run_in_threadpool(_notifier(request).connect_telegram)
    if res["ok"]:
        return {"message": f"✅ Connected{(' to ' + res['name']) if res.get('name') else ''} — check Telegram.", "reload": True}
    return {"message": "❌ " + ERRORS.get(res["error"], res["error"])}


@router.post("/test")
async def test(request: Request) -> dict:
    n = _notifier(request)
    if not n.ready:
        return {"message": "❌ Nothing is set up yet — follow the steps first."}
    n.send("🔔 Test alert from Guruji", "If you can read this, payment alerts will reach you.", "/admin")
    return {"message": "✅ Sent — it should arrive in a few seconds."}


@router.post("/disconnect")
def disconnect(request: Request) -> dict:
    _notifier(request).disconnect_telegram()
    return {"message": "Disconnected.", "reload": True}
