"""
/admin/login   phone-friendly login screen for the owner
/admin/logout  forget this device
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.admin import auth
from app.admin.theme import theme_page

router = APIRouter(prefix="/admin")

LOGIN_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>Guruji — Log in</title>
<style>
 body { margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
   font-family: system-ui, "Noto Sans Devanagari", sans-serif; background: linear-gradient(160deg, #075e54, #128c7e); }
 form { background: #fff; width: min(92vw, 380px); border-radius: 18px; padding: 26px 22px 22px; box-sizing: border-box;
   box-shadow: 0 10px 30px rgba(0,0,0,.25); }
 .om { font-size: 44px; text-align: center; }
 h1 { text-align: center; font-size: 21px; margin: 6px 0 2px; color: #111b21; }
 p.sub { text-align: center; color: #667781; margin: 0 0 18px; font-size: 14px; }
 label { display: block; font-size: 14px; color: #54656f; margin: 12px 0 5px; font-weight: 600; }
 input { width: 100%; box-sizing: border-box; font: inherit; font-size: 17px; padding: 12px 13px; border: 1.5px solid #d1d7db;
   border-radius: 11px; outline: none; }
 input:focus { border-color: #00a884; }
 .pw { position: relative; } .pw button { position: absolute; right: 6px; top: 6px; border: 0; background: none;
   font-size: 20px; padding: 6px; }
 button.go { width: 100%; margin-top: 20px; padding: 14px; font: inherit; font-size: 17px; font-weight: 700; color: #fff;
   background: #00a884; border: 0; border-radius: 12px; }
 button.go:disabled { opacity: .6; }
 .err { color: #b71c1c; background: #ffe1e1; border-radius: 10px; padding: 9px 12px; margin-top: 14px; font-size: 14.5px;
   display: none; }
</style></head><body>
<form id="f" autocomplete="on">
 <div class="om">🙏</div><h1>Guruji Admin</h1><p class="sub">Owner only</p>
 <label for="u">Username</label>
 <input id="u" name="username" autocomplete="username" autocapitalize="none" spellcheck="false" value="admin" required>
 <label for="p">Password</label>
 <div class="pw"><input id="p" name="password" type="password" autocomplete="current-password" required>
  <button type="button" id="eye" aria-label="Show password">👁️</button></div>
 <button class="go" id="go">Log in</button>
 <div class="err" id="err"></div>
</form>
<script>
const next = __NEXT__;
const f = document.getElementById('f'), err = document.getElementById('err'), go = document.getElementById('go');
document.getElementById('eye').onclick = () => { const p = document.getElementById('p'); p.type = p.type === 'password' ? 'text' : 'password'; };
document.getElementById('p').focus();
f.onsubmit = async (e) => {
  e.preventDefault(); err.style.display = 'none'; go.disabled = true; go.textContent = 'Please wait…';
  try {
    const r = await fetch('/admin/login', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({username: f.username.value.trim(), password: f.password.value, next})});
    const d = await r.json().catch(() => ({}));
    if (r.ok) { location.replace(d.next || '/admin'); return; }
    err.textContent = d.detail || 'Something went wrong, please try again';
  } catch (_) { err.textContent = 'Check your internet and try again'; }
  err.style.display = 'block'; go.disabled = false; go.textContent = 'Log in';
};
</script></body></html>"""


class LoginIn(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=300)
    next: str | None = Field(default=None, max_length=500)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str | None = None):
    import json
    if auth.read_session(request.cookies.get(auth.COOKIE)):
        return RedirectResponse(auth.safe_next(next), status_code=303)
    target = json.dumps(auth.safe_next(next)).replace("<", "\\u003c")
    return HTMLResponse(theme_page(LOGIN_HTML.replace("__NEXT__", target), button=False),
                        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})


@router.post("/login")
def login(body: LoginIn, request: Request):
    auth._password()                       # 503 if ADMIN_PASSWORD isn't set
    ip = auth.client_ip(request)
    if auth.locked_out(ip):
        raise HTTPException(429, "Too many wrong passwords — try again in 15 minutes")
    if not auth.check_password(body.username.strip(), body.password):
        auth.note_failure(ip)
        raise HTTPException(401, "Wrong username or password")
    auth.clear_failures(ip)
    resp = JSONResponse({"ok": True, "next": auth.safe_next(body.next)})
    auth.set_session_cookie(resp, request, body.username.strip())
    return resp


@router.get("/logout")
def logout():
    resp = RedirectResponse("/admin/login", status_code=303)
    resp.delete_cookie(auth.COOKIE, path="/admin")
    return resp

