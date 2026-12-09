"""
Private page: /admin/guruji — chat with Guruji exactly like a user will.

Guruji asks for name, birth date, time and place himself. The conversation
state lives in the browser and is sent with each message (the database
arrives in Stage 3). Under each reply, a small grey line shows the owner which
AI answered, how long it took, any safety flags, and why the AI was busy.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.admin.auth import require_admin
from app.admin.theme import theme_page
from app.brain.conversation import Conversation, new_state
from app.brain.prompt import WELCOME_HI

router = APIRouter(prefix="/admin/guruji", dependencies=[Depends(require_admin)])
_conversation = Conversation(first_reading=True)


class ChatIn(BaseModel):
    state: dict = Field(default_factory=new_state)
    message: str = Field(min_length=1, max_length=1500)


@router.post("/api")
def chat_api(body: ChatIn) -> dict:
    if len(json.dumps(body.state, ensure_ascii=False)) > 40_000:
        raise HTTPException(413, "Conversation too long — start a new one")
    return _conversation.handle(body.state, body.message).to_dict()


@router.get("/status")
def status() -> dict:
    return {"providers": _conversation.brain.router.status()}


@router.get("", response_class=HTMLResponse)
def page() -> str:
    return theme_page(PAGE.replace("__WELCOME__", WELCOME_HI.replace("\n", "<br>")))


PAGE = """<!doctype html>
<html lang="hi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>Guruji (test)</title>
<style>
 * { box-sizing: border-box; }
 body { margin: 0; font-family: system-ui, "Noto Sans Devanagari", sans-serif; background: #efeae2; height: 100vh; display: flex; flex-direction: column; }
 header { background: #075e54; color: #fff; padding: 10px 14px; display: flex; align-items: center; gap: 10px; }
 header .av { width: 40px; height: 40px; border-radius: 50%; background: #f4b400; display: grid; place-items: center; font-size: 22px; }
 header b { font-size: 18px; display: block; } header small { opacity: .85; }
 header .grow { flex: 1; }
 #reset { background: #fff; color: #075e54; border: 0; border-radius: 22px; padding: 10px 16px;
          font-size: 16px; font-weight: 700; cursor: pointer; min-height: 44px; box-shadow: 0 1px 3px rgba(0,0,0,.25);
          touch-action: manipulation; -webkit-tap-highlight-color: rgba(0,0,0,.1); }
 #reset:active { transform: scale(.96); background: #dcf8c6; }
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
<header><a href="/admin" style="color:inherit;text-decoration:none;margin-right:10px">←</a><div class="av">🙏</div><div class="grow"><b>Guruji</b><small>online · test page (owner only)</small></div>
<button id="reset" type="button">🔄 New chat</button></header>
<div id="chat"><div class="msg gj">__WELCOME__</div></div>
<footer><input id="text" placeholder="Type a message…" autocomplete="off"><button id="send">➤</button></footer>
<script>
const chat = document.getElementById('chat'), text = document.getElementById('text');
let state = {step: 'name', history: []}, busy = false;
function add(cls, html) { const d = document.createElement('div'); d.className = cls; d.innerHTML = html; chat.appendChild(d); chat.scrollTop = chat.scrollHeight; return d; }
function esc(s) { return String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
async function send() {
  const msg = text.value.trim(); if (!msg || busy) return;
  busy = true; text.value = ''; add('msg me', esc(msg));
  const typing = add('typing', 'Guruji is typing…');
  try {
    const r = await fetch('/admin/guruji/api', { method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ state, message: msg }) });
    const d = await r.json(); typing.remove();
    if (!r.ok) { add('warn', esc(d.detail ? JSON.stringify(d.detail) : 'error ' + r.status)); return; }
    state = d.state;
    const parts = [`step: ${state.step}`];
    if (d.provider) parts.push(`${d.provider} · ${d.model} · ${d.seconds}s · ${d.tokens} tokens`);
    if (d.flags.length) parts.push('⚑ ' + d.flags.join(', '));
    if (d.detail) parts.push('Reason: ' + d.detail);
    d.replies.forEach((rep, i) => {
      const meta = i === d.replies.length - 1 ? `<div class="meta">${esc(parts.join(' · '))}</div>` : '';
      add('msg gj', esc(rep) + meta);
    });
    if (d.pause_chat) add('warn', '⚠️ This chat was paused — in the real app you would get an alert and Guruji would stay silent');
  } catch (e) { typing.remove(); add('warn', 'Network problem — send again'); }
  finally { busy = false; }
}
document.getElementById('send').onclick = send;
text.addEventListener('keydown', e => { if (e.key === 'Enter') send(); });
// Start over: reloading the page gives a completely fresh conversation.
document.getElementById('reset').addEventListener('click', () => { window.location.reload(); });
</script></body></html>"""
