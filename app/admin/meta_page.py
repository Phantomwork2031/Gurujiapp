"""
/admin/meta   helper to connect Facebook + Instagram for auto-posting reels.

You paste the App ID, App Secret and a short-lived token from Meta's Graph API
Explorer. This page (using Meta's official API) turns it into a Page token
that never expires and shows the 3 values to put in GitHub secrets:
META_PAGE_ID, META_PAGE_ACCESS_TOKEN, META_IG_USER_ID.
Nothing you paste here is saved anywhere.
"""

from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.admin.auth import require_admin
from app.admin.layout import page
from app.config import get_settings

router = APIRouter(prefix="/admin/meta", dependencies=[Depends(require_admin)])
GRAPH = "https://graph.facebook.com"
NEEDED = ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "pages_manage_engagement",
          "instagram_basic", "instagram_content_publish"]

EXTRA = """<style>
 .box { background: #fff; margin: 8px 10px; border-radius: 12px; padding: 14px; font-size: 14.5px; line-height: 1.55; }
 .f { margin-bottom: 12px; } .f label { display: block; font-weight: 700; margin-bottom: 4px; }
 .f input { width: 100%; box-sizing: border-box; font: inherit; font-size: 15px; padding: 10px 11px; border: 1.5px solid #d1d7db;
   border-radius: 10px; font-family: ui-monospace, monospace; }
 .go { width: calc(100% - 20px); margin: 6px 10px; padding: 14px; font: inherit; font-size: 16px; font-weight: 700; color: #fff;
   background: #1877f2; border: 0; border-radius: 12px; }
 .val { display: flex; gap: 6px; align-items: center; margin: 4px 0 10px; }
 .val code { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; background: #f0f2f5; padding: 8px;
   border-radius: 8px; font-size: 13px; }
 .val button { border: 0; background: #e7f6f2; color: #075e54; font-weight: 700; padding: 8px 10px; border-radius: 8px; font: inherit; }
 .k { font-weight: 700; font-family: ui-monospace, monospace; font-size: 13.5px; }
 .bad { color: #b71c1c; background: #ffe1e1; border-radius: 8px; padding: 8px 10px; margin-top: 6px; }
 .good { color: #0b6b3a; background: #d9fdd3; border-radius: 8px; padding: 8px 10px; margin-top: 6px; }
</style>"""

FORM = """
<div class="box">Paste the 3 things from Meta below. Nothing is saved — this page only gives you the values for GitHub.</div>
<form id="f"><div class="box">
 <div class="f"><label>App ID</label><input name="app_id" inputmode="numeric" autocomplete="off" required></div>
 <div class="f"><label>App Secret</label><input name="app_secret" autocomplete="off" required></div>
 <div class="f"><label>Access token (from Graph API Explorer)</label><input name="user_token" autocomplete="off" required></div>
</div><button class="go" id="go">Get my keys</button></form>
<div id="out"></div>
<script>
function esc(s) { return String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
function row(name, value) {
  return `<div class="k">${name}</div><div class="val"><code>${esc(value)}</code>` +
         `<button type="button" onclick="navigator.clipboard.writeText(${esc(JSON.stringify(value))});this.textContent='✓ Copied'">Copy</button></div>`;
}
document.getElementById('f').onsubmit = async (e) => {
  e.preventDefault();
  const f = e.target, out = document.getElementById('out'), go = document.getElementById('go');
  go.disabled = true; go.textContent = 'Asking Meta…'; out.innerHTML = '';
  try {
    const r = await fetch('/admin/meta', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({app_id: f.app_id.value.trim(), app_secret: f.app_secret.value.trim(), user_token: f.user_token.value.trim()})});
    const d = await r.json();
    if (!r.ok) { out.innerHTML = `<div class="box bad">${esc(d.detail || 'Something went wrong')}</div>`; return; }
    if (!d.pages.length) {
      out.innerHTML = `<div class="box bad"><b>No Facebook page came with this token.</b><br><br>
        Facebook account used: <b>${esc(d.account || 'unknown')}</b> — is this the account that runs the Guruji page?<br><br>
        Permissions given: ${esc((d.granted || []).join(', ') || 'none')}<br>
        ${(d.missing_on_user || []).length ? 'Missing: <b>' + esc(d.missing_on_user.join(', ')) + '</b><br>' : ''}<br>
        Fix: in Facebook go to Settings → <b>Business integrations</b>, remove <b>Guruji Poster</b>, then in Graph API Explorer
        click Generate Access Token again and, when asked, choose your <b>Guruji page</b> (or "all current and future Pages").</div>`;
      return;
    }
    out.innerHTML = d.pages.map(p => `<div class="box"><b>📘 ${esc(p.name)}</b><br><br>` +
      row('META_PAGE_ID', p.id) + row('META_PAGE_ACCESS_TOKEN', p.token) +
      (p.ig_id ? row('META_IG_USER_ID', p.ig_id) + `<div>Instagram: @${esc(p.ig_username || '')}</div>`
               : '<div class="bad">No Instagram account is linked to this page yet — link it in Facebook page settings, then try again.</div>') +
      (p.never_expires ? '<div class="good">✅ This page token never expires.</div>' : '<div class="bad">This token will expire — check the App Secret and try again.</div>') +
      (p.missing.length ? `<div class="bad">Missing permissions: ${esc(p.missing.join(', '))}. In Graph API Explorer add them and generate the token again.</div>`
                        : '<div class="good">✅ All permissions are there.</div>') + '</div>').join('');
  } catch (_) { out.innerHTML = '<div class="box bad">Check your internet and try again.</div>'; }
  finally { go.disabled = false; go.textContent = 'Get my keys'; }
};
</script>"""


class MetaIn(BaseModel):
    app_id: str = Field(min_length=5, max_length=30, pattern=r"^\d+$")
    app_secret: str = Field(min_length=10, max_length=64, pattern=r"^[A-Za-z0-9]+$")
    user_token: str = Field(min_length=20, max_length=1000)


def _err(r: httpx.Response, what: str) -> HTTPException:
    try:
        msg = r.json().get("error", {}).get("message", "")
    except ValueError:
        msg = r.text[:150]
    return HTTPException(400, f"{what}: {msg}" if msg else what)


def exchange(body: MetaIn, http: httpx.Client | None = None) -> dict:
    http = http or httpx.Client(timeout=30)
    v = get_settings().graph_api_version
    r = http.get(f"{GRAPH}/{v}/oauth/access_token", params={
        "grant_type": "fb_exchange_token", "client_id": body.app_id, "client_secret": body.app_secret,
        "fb_exchange_token": body.user_token})
    if r.status_code != 200:
        raise _err(r, "Meta didn't accept the token (check App ID, App Secret, and make a fresh token)")
    long_user = r.json()["access_token"]
    app_token = f"{body.app_id}|{body.app_secret}"
    me = http.get(f"{GRAPH}/{v}/me", params={"fields": "id,name", "access_token": long_user})
    me = me.json() if me.status_code == 200 else {}
    dbg_user = http.get(f"{GRAPH}/{v}/debug_token", params={"input_token": long_user, "access_token": app_token})
    user_info = dbg_user.json().get("data", {}) if dbg_user.status_code == 200 else {}
    granted = sorted(user_info.get("scopes") or [])
    fields = "id,name,access_token,instagram_business_account{id,username}"
    r = http.get(f"{GRAPH}/{v}/me/accounts", params={"fields": fields, "access_token": long_user})
    if r.status_code != 200:
        raise _err(r, "Couldn't list your pages")
    found = {p["id"]: p for p in r.json().get("data", []) if p.get("access_token")}
    # Pages owned by a business portfolio don't appear in /me/accounts — but the pages you ticked
    # in the popup are listed in the token's "granular scopes". Ask for each of those directly.
    for g in user_info.get("granular_scopes") or []:
        if g.get("scope", "").startswith("pages_"):
            for pid in g.get("target_ids") or []:
                if pid not in found:
                    one = http.get(f"{GRAPH}/{v}/{pid}", params={"fields": fields, "access_token": long_user})
                    if one.status_code == 200 and one.json().get("access_token"):
                        found[pid] = one.json()
    pages = []
    for p in found.values():
        dbg = http.get(f"{GRAPH}/{v}/debug_token", params={"input_token": p["access_token"], "access_token": app_token})
        info = dbg.json().get("data", {}) if dbg.status_code == 200 else {}
        scopes = set(info.get("scopes") or [])
        ig = p.get("instagram_business_account") or {}
        pages.append({"name": p.get("name"), "id": p["id"], "token": p["access_token"],
                      "ig_id": ig.get("id"), "ig_username": ig.get("username"),
                      "never_expires": info.get("expires_at", -1) == 0,
                      "missing": [s for s in NEEDED if s not in scopes] if info else []})
    return {"pages": pages, "account": me.get("name"), "granted": granted,
            "missing_on_user": [s for s in NEEDED if granted and s not in granted]}
    return {"pages": pages}


@router.get("", response_class=HTMLResponse)
async def meta_page(request: Request) -> str:
    svc = getattr(request.app.state, "chat", None)
    header = '<a href="/admin/settings" style="color:inherit;text-decoration:none;margin-right:10px">←</a><b>Connect Facebook & Instagram</b>'
    return page("Connect Meta", header, FORM, "settings", svc.store if svc else None, EXTRA)


@router.post("")
async def meta_exchange(body: MetaIn) -> dict:
    return await run_in_threadpool(exchange, body)
