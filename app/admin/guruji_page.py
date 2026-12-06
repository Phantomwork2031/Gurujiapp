"""
Private page: /admin/guruji — chat with Guruji to test Stage 2, no coding needed.

The page keeps the conversation in the browser and sends it with each message,
so nothing is stored yet (the database arrives in Stage 3). Each reply shows a
small grey line with which AI answered, how long it took, and any safety flags.
"""

from __future__ import annotations

from datetime import date as date_cls

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.admin.auth import require_admin
from app.brain.guardrails import age_on
from app.brain.guruji import GurujiBrain
from app.brain.prompt import WELCOME_HI, format_facts
from app.kundli import GeocoderUnavailable, PlaceNotFound, make_kundli
from app.kundli.chart import transits

router = APIRouter(prefix="/admin/guruji", dependencies=[Depends(require_admin)])
_brain = GurujiBrain()


class Turn(BaseModel):
    role: str
    content: str


class ChatIn(BaseModel):
    name: str = Field(max_length=60)
    date: str = Field(max_length=20)
    time: str = Field(default="", max_length=20)
    place: str = Field(max_length=120)
    message: str = Field(min_length=1, max_length=1500)
    history: list[Turn] = Field(default_factory=list, max_length=40)


@router.post("/api")
def chat_api(body: ChatIn) -> dict:
    try:
        chart, place = make_kundli(body.date, body.time or None, body.place)
    except PlaceNotFound:
        return {"error": "जन्म स्थान नहीं मिला — शहर या ज़िले का नाम लिखें।"}
    except GeocoderUnavailable as exc:
        return {"error": f"जगह खोजने की सेवा उपलब्ध नहीं: {exc}"}
    except ValueError as exc:
        return {"error": str(exc)}

    facts = chart.to_dict()
    age = age_on(chart.birth_local.date(), date_cls.today())
    facts_text = format_facts(facts, {"name": body.name, "age": age},
                              transits(chart.moon.rashi_index))
    reply = _brain.reply(body.message, facts_text, [t.model_dump() for t in body.history],
                         known_minor=age < 18)
    return {
        "reply": reply.text, "flags": reply.flags, "pause_chat": reply.pause_chat,
        "queued": reply.queued, "provider": reply.provider, "model": reply.model,
        "seconds": reply.seconds, "tokens": reply.input_tokens + reply.output_tokens,
        "place": place.display_name, "facts": facts_text,
    }


@router.get("/status")
def status() -> dict:
    return {"providers": _brain.router.status()}


@router.get("", response_class=HTMLResponse)
def page() -> str:
    return PAGE.replace("__WELCOME__", WELCOME_HI.replace("\n", "<br>"))


PAGE = """<!doctype html>
<html lang="hi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>गुरुजी (टेस्ट)</title>
<style>
 * { box-sizing: border-box; }
 body { margin: 0; font-family: system-ui, "Noto Sans Devanagari", sans-serif; background: #efeae2; height: 100vh; display: flex; flex-direction: column; }
 header { background: #075e54; color: #fff; padding: 10px 14px; display: flex; align-items: center; gap: 10px; }
 header .av { width: 40px; height: 40px; border-radius: 50%; background: #f4b400; display: grid; place-items: center; font-size: 22px; }
 header b { font-size: 18px; display: block; } header small { opacity: .85; }
 #setup { background: #fff; padding: 10px 14px; display: grid; grid-template-columns: 1fr 1fr; gap: 8px; border-bottom: 1px solid #ddd; }
 #setup input { padding: 9px; font-size: 16px; border: 1px solid #ccc; border-radius: 8px; width: 100%; }
 #setup .full { grid-column: 1 / -1; }
 #chat { flex: 1; overflow-y: auto; padding: 12px; display: flex; flex-direction: column; gap: 6px; }
 .msg { max-width: 82%; padding: 8px 10px; border-radius: 10px; font-size: 17px; line-height: 1.45; white-space: pre-wrap; box-shadow: 0 1px 1px rgba(0,0,0,.08); }
 .me { align-self: flex-end; background: #d9fdd3; } .gj { align-self: flex-start; background: #fff; }
 .meta { font-size: 11px; color: #888; margin-top: 4px; white-space: normal; }
 .warn { align-self: center; background: #ffe1e1; color: #900; font-size: 14px; padding: 6px 10px; border-radius: 8px; }
 .typing { align-self: flex-start; color: #075e54; font-style: italic; font-size: 14px; padding: 4px 8px; }
 footer { display: flex; gap: 8px; padding: 8px; background: #efeae2; }
 footer input { flex: 1; padding: 12px 14px; font-size: 17px; border: 0; border-radius: 24px; }
 footer button { width: 50px; height: 50px; border-radius: 50%; border: 0; background: #00a884; color: #fff; font-size: 22px; }
 details { font-size: 12px; color: #555; }
</style></head><body>
<header><div class="av">🙏</div><div><b>गुरुजी</b><small>AI ज्योतिषी · टेस्ट पेज (सिर्फ़ आपके लिए)</small></div></header>
<div id="setup">
 <input id="name" placeholder="नाम" class="full">
 <input id="date" placeholder="जन्म तिथि 15-08-1960">
 <input id="time" placeholder="समय 06:30 (पता नहीं तो खाली)">
 <input id="place" placeholder="जन्म स्थान, जैसे Varanasi" class="full">
</div>
<div id="chat"><div class="msg gj">__WELCOME__</div></div>
<footer><input id="text" placeholder="संदेश लिखें…" autocomplete="off"><button id="send">➤</button></footer>
<script>
const chat = document.getElementById('chat'), text = document.getElementById('text');
let history = [], paused = false;
function add(cls, html) { const d = document.createElement('div'); d.className = cls; d.innerHTML = html; chat.appendChild(d); chat.scrollTop = chat.scrollHeight; return d; }
function esc(s) { return s.replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
async function send() {
  const msg = text.value.trim(); if (!msg) return;
  const v = id => document.getElementById(id).value.trim();
  if (!v('name') || !v('date') || !v('place')) { add('warn', 'ऊपर नाम, जन्म तिथि और जन्म स्थान भरें'); return; }
  if (paused) { add('warn', 'यह चैट रुकी हुई है (संकट वाला संदेश)। पेज दोबारा खोलें।'); return; }
  text.value = ''; add('msg me', esc(msg));
  const typing = add('typing', 'गुरुजी लिख रहे हैं…');
  try {
    const r = await fetch('/admin/guruji/api', { method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ name: v('name'), date: v('date'), time: v('time'), place: v('place'), message: msg, history }) });
    const d = await r.json(); typing.remove();
    if (d.error || d.detail) { add('warn', esc(String(d.error || JSON.stringify(d.detail)))); return; }
    const meta = `${d.provider || '—'} ${d.model ? '· ' + d.model : ''} · ${d.seconds}s` + (d.flags.length ? ' · ⚑ ' + d.flags.join(', ') : '');
    add('msg gj', esc(d.reply) + `<div class="meta">${esc(meta)}<details><summary>कुंडली तथ्य (AI को भेजे गए)</summary>${esc(d.facts)}</details></div>`);
    history.push({role: 'user', content: msg}, {role: 'assistant', content: d.reply});
    if (d.pause_chat) { paused = true; add('warn', '⚠️ चैट रोकी गई और आपको अलर्ट भेजा गया (असली ऐप में)'); }
  } catch (e) { typing.remove(); add('warn', 'नेटवर्क की दिक्कत — दोबारा भेजें'); }
}
document.getElementById('send').onclick = send;
text.addEventListener('keydown', e => { if (e.key === 'Enter') send(); });
</script></body></html>"""
