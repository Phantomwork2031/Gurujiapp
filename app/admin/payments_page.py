"""
Private page: /admin/payments — check UPI payments by hand.

Top: people who tapped "maine bhej diya". Look in your bank / UPI app for the
EXACT amount shown (the paise identify the person), then tap Approve.
Never approve from a screenshot alone — only when the money is in your account.
"""

from __future__ import annotations

from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.admin.auth import require_admin
from app.admin.chats_page import STYLE, _when
from app.payments.upi import rupees

router = APIRouter(prefix="/admin/payments", dependencies=[Depends(require_admin)])

EXTRA_STYLE = """<style>
 .pay { background: #fff; margin: 10px; padding: 14px; border-radius: 12px; box-shadow: 0 1px .5px rgba(0,0,0,.1); }
 .amt { font-size: 28px; font-weight: 800; letter-spacing: .5px; color: #0b6b3a; }
 .who { font-size: 16px; margin: 4px 0; } .who a { color: #075e54; }
 .small { color: #667781; font-size: 13.5px; }
 .h { margin: 16px 12px 4px; font-size: 15px; color: #54656f; font-weight: 700; }
 .row2 { display: flex; gap: 8px; margin-top: 10px; }
 .ok { background: #00a884; color: #fff; } .no { background: #ffe1e1; color: #b71c1c; }
 .tip { background: #fff5c4; margin: 10px; padding: 10px 14px; border-radius: 10px; font-size: 14.5px; line-height: 1.5; }
 .done { display: flex; justify-content: space-between; background: #fff; margin: 0 10px; padding: 10px 14px;
         border-bottom: 1px solid #eee; font-size: 14.5px; }
</style>"""


def _svc(request: Request):
    svc = getattr(request.app.state, "chat", None)
    if svc is None:
        raise HTTPException(503, "Not ready")
    return svc


def _card(p: dict, waiting: bool) -> str:
    utr = f'<div class="small">UTR: <b>{escape(p["utr"])}</b></div>' if p.get("utr") else ""
    when = (f'भेजने की बात कही: {_when(p["claimed_at"])}' if p.get("claimed_at")
            else f'कार्ड दिखाया: {_when(p["created_at"])} (अभी "भेज दिया" नहीं दबाया)')
    return f"""<div class="pay">
 <div class="amt">₹{rupees(p["amount_paise"])}</div>
 <div class="who"><a href="/admin/chats/{p["user_id"]}">{escape(p.get("name") or "नया व्यक्ति")} #{p["user_id"]}</a>
   · {p["days"]} दिन</div>
 <div class="small">{when}</div>{utr}
 <div class="row2">
   <button class="btn ok" onclick="act({p["id"]}, 'approve', '{rupees(p["amount_paise"])}')">✅ पैसा मिल गया — Approve</button>
   <button class="btn no" onclick="act({p["id"]}, 'reject', '{rupees(p["amount_paise"])}')">❌ नहीं मिला</button>
 </div></div>""" if waiting else ""


@router.get("", response_class=HTMLResponse)
def payments_page(request: Request) -> str:
    store = _svc(request).store
    claimed = store.payments(("claimed",))
    pending = store.payments(("pending",), limit=30)
    done = store.payments(("approved", "rejected"), limit=30)
    claimed_html = "".join(_card(p, True) for p in claimed) or '<div class="empty">अभी कोई भुगतान जाँचना बाकी नहीं 🙏</div>'
    pending_html = "".join(_card(p, True) for p in pending) or '<div class="empty">—</div>'
    done_html = "".join(
        f'<div class="done"><span>{"✅" if p["status"] == "approved" else "❌"} ₹{rupees(p["amount_paise"])} · '
        f'{escape(p.get("name") or "")} #{p["user_id"]}</span><span class="small">{_when(p.get("decided_at"))}</span></div>'
        for p in done) or '<div class="empty">—</div>'
    approved_total = sum(p["amount_paise"] for p in done if p["status"] == "approved")
    return f"""<!doctype html><html lang="hi"><head>{STYLE}{EXTRA_STYLE}<title>भुगतान</title></head><body>
<header><a href="/admin/chats">←</a><b>💰 भुगतान ({len(claimed)} जाँचने हैं)</b></header>
<div class="tip">अपने बैंक/UPI ऐप में <b>ठीक यही रकम</b> (पैसे समेत) ढूँढिए। मिल जाए तभी Approve दबाएँ —
 सिर्फ़ स्क्रीनशॉट देखकर कभी नहीं।</div>
<div class="h">"मैंने भेज दिया" दबाया — जाँचें</div>{claimed_html}
<div class="h">कार्ड देखा, पर "भेज दिया" नहीं दबाया</div>{pending_html}
<div class="h">हाल के फ़ैसले · Approve कुल: ₹{rupees(approved_total)}</div>{done_html}
<script>
 async function act(id, kind, amt) {{
   const q = kind === 'approve' ? `₹${{amt}} आपके खाते में आ गया? Approve करें?` : `₹${{amt}} नहीं मिला — Reject करें?`;
   if (!confirm(q)) return;
   const r = await fetch(`/admin/payments/${{id}}/${{kind}}`, {{ method: 'POST' }});
   if (r.ok) location.reload(); else alert('नहीं हो पाया: ' + r.status);
 }}
 setTimeout(() => location.reload(), 30000);
</script></body></html>"""


@router.post("/{payment_id}/{kind}")
def payment_action(payment_id: int, kind: str, request: Request) -> dict:
    svc = _svc(request)
    if kind == "approve":
        ok = svc.approve_payment(payment_id)
    elif kind == "reject":
        ok = svc.reject_payment(payment_id)
    else:
        raise HTTPException(404, "Unknown action")
    if not ok:
        raise HTTPException(409, "Payment already decided or not found")
    return {"ok": True}
