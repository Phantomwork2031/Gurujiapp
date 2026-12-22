"""
/admin/settings   things the owner can change without touching Render:
                  Guruji on/off for everyone, price, membership days,
                  free questions. Saved in the database, live within seconds.
"""

from __future__ import annotations

from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from app.admin.auth import require_admin
from app.admin.layout import page
from app.config import get_settings
from app.payments import upi

router = APIRouter(prefix="/admin/settings", dependencies=[Depends(require_admin)])

EXTRA = """<style>
 .box { background: #fff; margin: 8px 10px; border-radius: 12px; padding: 14px; }
 .sw { display: flex; align-items: center; gap: 12px; }
 .sw .txt { flex: 1; } .sw .txt b { font-size: 16.5px; display: block; } .sw .txt span { font-size: 13.5px; color: #667781; }
 .tg { position: relative; width: 58px; height: 32px; flex: none; }
 .tg input { opacity: 0; width: 0; height: 0; }
 .tg i { position: absolute; inset: 0; background: #c4cdd2; border-radius: 16px; transition: .2s; }
 .tg i::after { content: ""; position: absolute; width: 26px; height: 26px; left: 3px; top: 3px; background: #fff;
   border-radius: 50%; transition: .2s; box-shadow: 0 1px 3px rgba(0,0,0,.3); }
 .tg input:checked + i { background: #00a884; } .tg input:checked + i::after { left: 29px; }
 .tg input:disabled + i { opacity: .5; }
 .f { margin-bottom: 14px; } .f:last-child { margin-bottom: 0; }
 .f label { display: block; font-weight: 700; font-size: 15px; margin-bottom: 5px; }
 .f .h { font-size: 13px; color: #667781; margin-top: 4px; }
 .f input { width: 100%; box-sizing: border-box; font: inherit; font-size: 18px; padding: 11px 12px; border: 1.5px solid #d1d7db;
   border-radius: 10px; }
 .f input:focus { border-color: #00a884; outline: none; }
 .pre { display: flex; align-items: center; border: 1.5px solid #d1d7db; border-radius: 10px; overflow: hidden; }
 .pre span { padding: 0 12px; font-size: 18px; color: #54656f; background: #f5f6f6; align-self: stretch; display: flex;
   align-items: center; } .pre input { border: 0; border-radius: 0; }
 .save { width: calc(100% - 20px); margin: 6px 10px; padding: 14px; font: inherit; font-size: 16.5px; font-weight: 700;
   color: #fff; background: #00a884; border: 0; border-radius: 12px; }
 .info { font-size: 14.5px; line-height: 1.7; } .info .k { color: #667781; }
 .info code { background: #f0f2f5; padding: 1px 6px; border-radius: 5px; font-size: 13.5px; }
 .toast { position: fixed; left: 50%; bottom: 86px; transform: translateX(-50%); background: #111b21; color: #fff;
   padding: 10px 16px; border-radius: 20px; font-size: 14.5px; opacity: 0; transition: .25s; pointer-events: none;
   z-index: 9; white-space: nowrap; }
 .toast.show { opacity: .93; }
 .logout { display: block; margin: 16px 10px 8px; padding: 13px; text-align: center; background: #fff; color: #b71c1c;
   border-radius: 12px; text-decoration: none; font-weight: 700; }
</style>"""

SCRIPT = """<script>
const toastEl = document.getElementById('toast');
function toast(t) { toastEl.textContent = t; toastEl.classList.add('show'); clearTimeout(window._tt);
  window._tt = setTimeout(() => toastEl.classList.remove('show'), 2200); }
async function save(changes) {
  try {
    const r = await fetch('/admin/settings', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                              body: JSON.stringify(changes)});
    const d = await r.json();
    if (r.ok && d.ok) { toast('✅ Saved'); return d.settings; }
    toast('⚠️ ' + (d.message || 'Not saved'));
  } catch (_) { toast('⚠️ Check your internet'); }
  return null;
}
function paint(on) {
  document.getElementById('botstate').textContent = on ? 'ON — everyone is getting replies' : 'OFF — people are told Guruji is at prayer';
}
document.getElementById('bot').onchange = async (e) => {
  const el = e.target; el.disabled = true;
  const s = await save({bot_enabled: el.checked});
  if (!s) el.checked = !el.checked; else paint(s.bot_enabled);
  el.disabled = false;
};
document.getElementById('post').onchange = async (e) => {
  const el = e.target; el.disabled = true;
  const s = await save({posting_enabled: el.checked});
  if (!s) el.checked = !el.checked;
  el.disabled = false;
};
document.getElementById('promo').onchange = async (e) => {
  const el = e.target; el.disabled = true;
  const s = await save({promo_enabled: el.checked});
  if (!s) el.checked = !el.checked;
  el.disabled = false;
};
document.getElementById('shop').onchange = async (e) => {
  const el = e.target; el.disabled = true;
  const s = await save({shop_home: el.checked});
  if (!s) el.checked = !el.checked;
  el.disabled = false;
};
document.getElementById('waform').onsubmit = async (e) => {
  e.preventDefault();
  const s = await save({whatsapp_number: e.target.whatsapp_number.value});
  if (s) e.target.whatsapp_number.value = s.whatsapp_number ? s.whatsapp_number.slice(2) : '';
};
document.getElementById('form').onsubmit = async (e) => {
  e.preventDefault();
  const f = e.target;
  const s = await save({membership_price: f.membership_price.value, membership_days: f.membership_days.value,
                        free_questions: f.free_questions.value});
  if (s) { f.membership_price.value = s.membership_price; f.membership_days.value = s.membership_days;
           f.free_questions.value = s.free_questions; }
};
paint(document.getElementById('bot').checked);
</script>"""

MESSAGES = {
    "membership_price": "Price must be between ₹1 and ₹1,00,000",
    "membership_days": "Days must be between 1 and 365",
    "free_questions": "Free questions must be between 0 and 20",
    "bot_enabled": "On/off value was not valid",
    "posting_enabled": "On/off value was not valid",
    "whatsapp_number": "WhatsApp number must be a 10-digit Indian mobile number",
}


def _svc(request: Request):
    svc = getattr(request.app.state, "chat", None)
    if svc is None:
        raise HTTPException(503, "Not ready")
    return svc


def build_settings(svc) -> str:
    cfg = svc.settings()
    env = get_settings()
    ai = [name for name, key in (("Google Gemini", env.gemini_api_key), ("Groq", env.groq_api_key),
                                 ("OpenRouter", env.openrouter_api_key)) if key]
    if env.llm_paid_mode:
        ai.append("Paid AI (for members)")
    upi_ok = upi.valid_upi_id(svc.upi_id)
    upi_line = (f'<code>{escape(svc.upi_id)}</code> · {"business (pay button)" if svc.merchant else "personal (QR code)"}'
                if upi_ok else '<span style="color:#b71c1c">not set — add <code>UPI_ID</code> on Render</span>')
    checked = "checked" if cfg["bot_enabled"] else ""
    post_checked = "checked" if cfg["posting_enabled"] else ""
    promo_checked = "checked" if cfg["promo_enabled"] else ""
    shop_checked = "checked" if cfg.get("shop_home") else ""
    wa = cfg.get("whatsapp_number") or ""
    body = f"""
<div class="sec">GURUJI</div>
<div class="box sw"><div class="txt"><b>Guruji for everyone</b><span id="botstate"></span></div>
 <label class="tg"><input type="checkbox" id="bot" {checked}><i></i></label></div>

<div class="sec">2027 SHOP</div>
<div class="box sw"><div class="txt"><b>Home page opens the 2027 shop</b><span>Until New Year, your main link
 (gurujiastro.org, …/fb, …/ig) opens the ₹299 report shop. The chat stays at …/chat. From 1 January it goes
 back to the chat by itself.</span></div>
 <label class="tg"><input type="checkbox" id="shop" {shop_checked}><i></i></label></div>
<form id="waform"><div class="box">
 <div class="f"><label for="wa">Your WhatsApp Business number</label>
  <input id="wa" name="whatsapp_number" inputmode="tel" placeholder="98765 43210" value="{escape(wa[2:] if wa else "")}">
  <div class="h">Shows a "Buy on WhatsApp" button on the shop page and a WhatsApp link in reel captions.
   Leave empty to hide them.</div></div>
</div><button class="save">Save</button></form>
<a class="box" href="/admin/reports" style="display:block;text-decoration:none;color:#0b6b3a;font-weight:700">
 📜 Make a report for a WhatsApp buyer →</a>
<a class="box" href="/admin/notify" style="display:block;text-decoration:none;color:#0b6b3a;font-weight:700">
 🔔 Payment alerts on your phone (Telegram / ntfy) →</a>

<div class="sec">REELS</div>
<div class="box sw"><div class="txt"><b>Auto-post rashifal reels</b><span>One reel every hour, 6 AM–5 PM, to your Facebook page
 (+ Instagram). Needs the Meta keys on GitHub. When off, reels are still made — see 🎬 Reels.</span></div>
 <label class="tg"><input type="checkbox" id="post" {post_checked}><i></i></label></div>
<div class="box sw"><div class="txt"><b>Auto-post promo reels</b><span>The 2 daily ad reels (host at 12:30 PM,
 Guruji at 7:30 PM). Watch them in 🎬 Reels first; switch on when you're happy.</span></div>
 <label class="tg"><input type="checkbox" id="promo" {promo_checked}><i></i></label></div>
<a class="box" href="/admin/meta" style="display:block;text-decoration:none;color:#1877f2;font-weight:700">
 🔗 Connect Facebook & Instagram (get the keys for GitHub) →</a>

<div class="sec">MEMBERSHIP</div>
<form id="form"><div class="box">
 <div class="f"><label for="p">Price</label><div class="pre"><span>₹</span>
  <input id="p" name="membership_price" type="number" inputmode="numeric" min="1" max="100000" value="{cfg["membership_price"]}"></div>
  <div class="h">The new price applies to new payments. (Each person sees a few paise extra so you can tell payments apart.)</div></div>
 <div class="f"><label for="d">Membership length (days)</label>
  <input id="d" name="membership_days" type="number" inputmode="numeric" min="1" max="365" value="{cfg["membership_days"]}"></div>
 <div class="f"><label for="q">Free questions</label>
  <input id="q" name="free_questions" type="number" inputmode="numeric" min="0" max="20" value="{cfg["free_questions"]}">
  <div class="h">How many questions are answered free after the kundli is made</div></div>
</div><button class="save">Save</button></form>

<div class="sec">INFO (CHANGED ON RENDER)</div>
<div class="box info">
 <div><span class="k">UPI:</span> {upi_line}</div>
 <div><span class="k">AI services:</span> {escape(", ".join(ai)) if ai else '<span style="color:#b71c1c">none</span>'}</div>
</div>
<a class="logout" href="/admin/logout">🚪 Log out</a>
<div class="toast" id="toast"></div>{SCRIPT}"""
    return page("Settings", "<b>⚙️ Settings</b>", body, "settings", svc.store, EXTRA)


@router.get("", response_class=HTMLResponse)
async def settings_page(request: Request) -> str:
    return await run_in_threadpool(build_settings, _svc(request))


@router.post("")
async def save_settings(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(400, "Send a JSON object")
    settings, problems = await run_in_threadpool(_svc(request).save_settings, body)
    if problems:
        return {"ok": False, "message": MESSAGES.get(problems[0], "Something is not right"), "problems": problems}
    return {"ok": True, "settings": settings}
