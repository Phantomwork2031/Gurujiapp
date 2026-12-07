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
    if (r.ok && d.ok) { toast('✅ सेव हो गया'); return d.settings; }
    toast('⚠️ ' + (d.message || 'सेव नहीं हुआ'));
  } catch (_) { toast('⚠️ इंटरनेट चेक करें'); }
  return null;
}
function paint(on) {
  document.getElementById('botstate').textContent = on ? 'चालू — सबको जवाब मिल रहे हैं' : 'बंद — लोगों को "पूजा में हैं" दिख रहा है';
}
document.getElementById('bot').onchange = async (e) => {
  const el = e.target; el.disabled = true;
  const s = await save({bot_enabled: el.checked});
  if (!s) el.checked = !el.checked; else paint(s.bot_enabled);
  el.disabled = false;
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
    "membership_price": "कीमत ₹1 से ₹1,00,000 के बीच रखें",
    "membership_days": "दिन 1 से 365 के बीच रखें",
    "free_questions": "मुफ़्त सवाल 0 से 20 के बीच रखें",
    "bot_enabled": "चालू/बंद ठीक से नहीं आया",
    "posting_enabled": "चालू/बंद ठीक से नहीं आया",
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
        ai.append("पेड AI (सदस्यों के लिए)")
    upi_ok = upi.valid_upi_id(svc.upi_id)
    upi_line = (f'<code>{escape(svc.upi_id)}</code> · {"बिज़नेस (बटन से भुगतान)" if svc.merchant else "पर्सनल (QR से भुगतान)"}'
                if upi_ok else '<span style="color:#b71c1c">सेट नहीं है — Render में <code>UPI_ID</code> डालें</span>')
    checked = "checked" if cfg["bot_enabled"] else ""
    body = f"""
<div class="sec">गुरुजी</div>
<div class="box sw"><div class="txt"><b>सबके लिए गुरुजी</b><span id="botstate"></span></div>
 <label class="tg"><input type="checkbox" id="bot" {checked}><i></i></label></div>

<div class="sec">सदस्यता</div>
<form id="form"><div class="box">
 <div class="f"><label for="p">कीमत</label><div class="pre"><span>₹</span>
  <input id="p" name="membership_price" type="number" inputmode="numeric" min="1" max="100000" value="{cfg["membership_price"]}"></div>
  <div class="h">नई कीमत नए भुगतानों पर लगेगी। (हर व्यक्ति को कुछ पैसे ऊपर-नीचे दिखते हैं ताकि भुगतान पहचान सकें)</div></div>
 <div class="f"><label for="d">कितने दिन की सदस्यता</label>
  <input id="d" name="membership_days" type="number" inputmode="numeric" min="1" max="365" value="{cfg["membership_days"]}"></div>
 <div class="f"><label for="q">मुफ़्त सवाल</label>
  <input id="q" name="free_questions" type="number" inputmode="numeric" min="0" max="20" value="{cfg["free_questions"]}">
  <div class="h">कुंडली बनने के बाद कितने सवालों के जवाब मुफ़्त मिलें</div></div>
</div><button class="save">सेव करें</button></form>

<div class="sec">जानकारी (ये Render में बदलती हैं)</div>
<div class="box info">
 <div><span class="k">UPI:</span> {upi_line}</div>
 <div><span class="k">AI सेवाएँ:</span> {escape(", ".join(ai)) if ai else '<span style="color:#b71c1c">कोई नहीं</span>'}</div>
 <div><span class="k">रोज़ की पोस्ट:</span> जल्द आ रही है</div>
</div>
<a class="logout" href="/admin/logout">🚪 लॉगआउट</a>
<div class="toast" id="toast"></div>{SCRIPT}"""
    return page("सेटिंग", "<b>⚙️ सेटिंग</b>", body, "settings", svc.store, EXTRA)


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
        return {"ok": False, "message": MESSAGES.get(problems[0], "कुछ गलत है"), "problems": problems}
    return {"ok": True, "settings": settings}
