"""
Private page: /admin/reports — make a 2027 report for someone who paid you on WhatsApp,
and get a fresh link for any buyer who lost theirs.
"""

from __future__ import annotations

from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from app.admin.auth import require_admin
from app.admin.chats_page import _when
from app.admin.layout import page
from app.payments.upi import rupees
from app.report.service import OrderError

router = APIRouter(prefix="/admin/reports", dependencies=[Depends(require_admin)])

STYLE = """<style>
 .box { background:#fff; margin:10px; padding:14px; border-radius:12px; box-shadow:0 1px .5px rgba(0,0,0,.1); }
 .box label { display:block; font-weight:700; margin:10px 0 4px; font-size:14.5px; }
 .box input { box-sizing:border-box; width:100%; padding:11px; font:inherit; font-size:16px; border:1px solid #d1d7db; border-radius:10px; }
 .row { display:flex; gap:8px; align-items:center; } .row input[type=checkbox] { width:auto; }
 .go { width:100%; margin-top:14px; padding:14px; border:0; border-radius:12px; background:#00a884; color:#fff;
       font:inherit; font-size:17px; font-weight:700; }
 .h { margin:16px 12px 4px; font-size:15px; color:#54656f; font-weight:700; }
 .tip { background:#fff5c4; margin:10px; padding:10px 14px; border-radius:10px; font-size:14.5px; line-height:1.5; }
 .done { background:#e7f8f2; margin:10px; padding:14px; border-radius:12px; display:none; }
 .done input { width:100%; padding:10px; font-size:14px; margin:6px 0; }
 .wa { display:block; text-align:center; background:#25d366; color:#fff; padding:12px; border-radius:10px;
       text-decoration:none; font-weight:700; margin-top:6px; }
 .line { display:flex; justify-content:space-between; gap:8px; background:#fff; margin:0 10px; padding:10px 14px;
         border-bottom:1px solid #eee; font-size:14.5px; align-items:center; }
 .line button { border:0; background:#f0f2f5; border-radius:8px; padding:6px 10px; font:inherit; font-size:13px; }
 .err { color:#b71c1c; margin-top:8px; }
</style>"""

STATE = {"none": "⏳", "making": "✍️ writing", "ready": "✅ ready", "failed": "⚠️ failed"}


def _reports(request: Request):
    svc = getattr(request.app.state, "reports", None)
    if svc is None:
        raise HTTPException(503, "Not ready")
    return svc


@router.get("", response_class=HTMLResponse)
def reports_page(request: Request) -> str:
    svc = _reports(request)
    rows = []
    for o in svc.store.orders(("approved",), limit=40):
        rows.append(f'<div class="line"><span>{escape(o["name"])} · ₹{rupees(o["amount_paise"])} · '
                    f'{"💬 WhatsApp" if o.get("source") == "whatsapp" else "🌐 site"} · '
                    f'{STATE.get(o.get("report_status") or "none", "")}<br><span style="color:#667781;font-size:12.5px">'
                    f'{_when(o.get("decided_at"))}</span></span>'
                    f'<button onclick="newLink({o["id"]})">🔗 New link</button></div>')
    body = f"""<div class="tip">Someone paid you <b>₹{svc.price}</b> on WhatsApp? Fill their birth details here. The report is made
 at once — then send them the link. (Only do this after the money is in your account.)</div>
<form class="box" id="f">
 <label>Name</label><input name="name" required placeholder="Sunita Sharma">
 <label>Birth date</label><input name="dob" type="date" required>
 <label>Birth time</label><input name="time" type="time">
 <div class="row"><input type="checkbox" name="time_unknown" id="tu"><label for="tu" style="margin:0;font-weight:400">
   Birth time not known</label></div>
 <label>Birth place (city / village)</label><input name="place" required placeholder="Varanasi">
 <button class="go">📜 Make the report</button><div class="err" id="err"></div>
</form>
<div class="done" id="done"><b>✅ Report is being made — send this link:</b>
 <input id="link" readonly onclick="this.select()"><a class="wa" id="wa" target="_blank" rel="noopener">Send on WhatsApp</a></div>
<div class="h">Paid reports (newest first) — "New link" if someone lost theirs (the old link stops working)</div>
{"".join(rows) or '<div class="empty">No reports yet</div>'}
<script>
 function showLink(token) {{
   const link = location.origin + '/r/' + token;
   document.getElementById('link').value = link;
   document.getElementById('wa').href = 'https://wa.me/?text=' + encodeURIComponent(
     '🙏 आपकी 2027 वर्षफल रिपोर्ट तैयार है। यहाँ खोलिए: ' + link);
   document.getElementById('done').style.display = 'block';
   document.getElementById('done').scrollIntoView({{behavior: 'smooth'}});
 }}
 document.getElementById('f').onsubmit = async (e) => {{
   e.preventDefault();
   const f = e.target, err = document.getElementById('err'); err.textContent = '';
   const body = {{name: f.name.value, dob: f.dob.value, time: f.time.value, time_unknown: f.time_unknown.checked,
                 place: f.place.value}};
   const b = f.querySelector('button'); b.disabled = true; b.textContent = 'Working…';
   const r = await fetch('/admin/reports', {{method: 'POST', headers: {{'Content-Type': 'application/json'}},
                                            body: JSON.stringify(body)}});
   const d = await r.json().catch(() => ({{}}));
   b.disabled = false; b.textContent = '📜 Make the report';
   if (r.ok) {{ showLink(d.token); f.reset(); }} else err.textContent = d.error || ('Failed: ' + r.status);
 }};
 async function newLink(id) {{
   if (!confirm('Make a new link? The old link will stop working.')) return;
   const r = await fetch(`/admin/reports/${{id}}/link`, {{method: 'POST'}});
   const d = await r.json().catch(() => ({{}}));
   if (r.ok) showLink(d.token); else alert('Failed: ' + r.status);
 }}
</script>"""
    return page("Reports", "<b>📜 2027 reports</b>", body, "payments", svc.store, STYLE)


@router.post("")
async def make_report(request: Request):
    svc = _reports(request)
    data = await request.json()
    if not isinstance(data, dict):
        raise HTTPException(400)
    try:
        token, _ = await run_in_threadpool(svc.sell_directly, data)
    except OrderError as exc:
        from fastapi.responses import JSONResponse
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"token": token}


@router.post("/{order_id}/link")
def new_link(order_id: int, request: Request) -> dict:
    token = _reports(request).new_link(order_id)
    if token is None:
        raise HTTPException(404)
    return {"token": token}
