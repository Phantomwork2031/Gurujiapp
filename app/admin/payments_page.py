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

from app.admin.auth import require_admin
from app.admin.chats_page import _when
from app.admin.layout import page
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
    when = (f'Says paid: {_when(p["claimed_at"])}' if p.get("claimed_at")
            else f'Card shown: {_when(p["created_at"])} (has not tapped "I have paid" yet)')
    return f"""<div class="pay">
 <div class="amt">₹{rupees(p["amount_paise"])}</div>
 <div class="who"><a href="/admin/chats/{p["user_id"]}">{escape(p.get("name") or "New person")} #{p["user_id"]}</a>
   · {p["days"]} days</div>
 <div class="small">{when}</div>{utr}
 <div class="row2">
   <button class="btn ok" onclick="act({p["id"]}, 'approve', '{rupees(p["amount_paise"])}')">✅ Received — Approve</button>
   <button class="btn no" onclick="act({p["id"]}, 'reject', '{rupees(p["amount_paise"])}')">❌ Not received</button>
 </div></div>""" if waiting else ""


REPORT_STATE = {"none": "⏳ not made yet", "making": "✍️ being written…", "ready": "✅ ready", "failed": "⚠️ failed"}


def _order_card(o: dict, base: str) -> str:
    utr = f'<div class="small">UTR: <b>{escape(o["utr"])}</b></div>' if o.get("utr") else ""
    when = (f'Says paid: {_when(o["claimed_at"])}' if o.get("claimed_at")
            else f'Opened the payment: {_when(o["created_at"])} (has not tapped "I have paid" yet)')
    return f"""<div class="pay">
 <div class="amt">₹{rupees(o["amount_paise"])}</div>
 <div class="who">📜 2027 report · <b>{escape(o["name"])}</b> · {escape(o.get("place") or "")}</div>
 <div class="small">{when} · order R{o["id"]}</div>{utr}
 <div class="row2">
   <button class="btn ok" onclick="act({o["id"]}, 'approve', '{rupees(o["amount_paise"])}', 'orders')">✅ Received — Approve</button>
   <button class="btn no" onclick="act({o["id"]}, 'reject', '{rupees(o["amount_paise"])}', 'orders')">❌ Not received</button>
 </div></div>"""


def _orders_html(store) -> tuple[str, int]:
    try:
        claimed = store.orders(("claimed",))
        pending = store.orders(("pending",), limit=15)
        done = store.orders(("approved", "rejected"), limit=20)
    except Exception:  # noqa: BLE001 — never break the page over the shop
        return "", 0
    out = ['<div class="h">📜 2027 reports — tapped "I have paid"</div>',
           "".join(_order_card(o, "") for o in claimed) or '<div class="empty">No report payments to check 🙏</div>']
    if pending:
        out += ['<div class="h">📜 2027 reports — saw the payment, not tapped "I have paid"</div>',
                "".join(_order_card(o, "") for o in pending)]
    if done:
        rows = []
        for o in done:
            fix = (f' <button class="btn" style="padding:2px 8px;font-size:12px" onclick="remake({o["id"]})">Make again</button>'
                   if o["status"] == "approved" and o.get("report_status") == "failed" else "")
            state = REPORT_STATE.get(o.get("report_status") or "none", "") if o["status"] == "approved" else "rejected"
            rows.append(f'<div class="done"><span>{"✅" if o["status"] == "approved" else "❌"} ₹{rupees(o["amount_paise"])} · '
                        f'{escape(o["name"])} · R{o["id"]} · {state}{fix}</span>'
                        f'<span class="small">{_when(o.get("decided_at"))}</span></div>')
        out += ['<div class="h">📜 Recent report orders</div>', "".join(rows)]
    return "".join(out), len(claimed)


@router.get("", response_class=HTMLResponse)
def payments_page(request: Request) -> str:
    store = _svc(request).store
    claimed = store.payments(("claimed",))
    pending = store.payments(("pending",), limit=30)
    done = store.payments(("approved", "rejected"), limit=30)
    claimed_html = "".join(_card(p, True) for p in claimed) or '<div class="empty">No payments to check right now 🙏</div>'
    pending_html = "".join(_card(p, True) for p in pending) or '<div class="empty">—</div>'
    done_html = "".join(
        f'<div class="done"><span>{"✅" if p["status"] == "approved" else "❌"} ₹{rupees(p["amount_paise"])} · '
        f'{escape(p.get("name") or "")} #{p["user_id"]}</span><span class="small">{_when(p.get("decided_at"))}</span></div>'
        for p in done) or '<div class="empty">—</div>'
    approved_total = sum(p["amount_paise"] for p in done if p["status"] == "approved")
    orders_html, orders_waiting = _orders_html(store)
    body = f"""<a class="tip" style="display:block;text-decoration:none;color:#0b6b3a;font-weight:700" href="/admin/reports">
 📜 Paid on WhatsApp? Make a report for them / get a lost link →</a>
<div class="tip">Find <b>this exact amount</b> (including paise) in your bank/UPI app. Tap Approve only once you see it —
 never from a screenshot alone.</div>
{orders_html}
<div class="h">💬 Chat memberships — tapped "I have paid"</div>{claimed_html}
<div class="h">Saw the card but has not tapped "I have paid"</div>{pending_html}
<div class="h">Recent decisions · approved total: ₹{rupees(approved_total)}</div>{done_html}
<script>
 async function act(id, kind, amt, what) {{
   const q = kind === 'approve' ? `Did ₹${{amt}} reach your account? Approve?` : `₹${{amt}} not received — Reject?`;
   if (!confirm(q)) return;
   const r = await fetch(what === 'orders' ? `/admin/payments/orders/${{id}}/${{kind}}` : `/admin/payments/${{id}}/${{kind}}`,
                         {{ method: 'POST' }});
   if (r.ok) location.reload(); else alert('Failed: ' + r.status);
 }}
 async function remake(id) {{
   const r = await fetch(`/admin/payments/orders/${{id}}/remake`, {{ method: 'POST' }});
   if (r.ok) location.reload(); else alert('Failed: ' + r.status);
 }}
 setTimeout(() => location.reload(), 30000);
</script>"""
    return page("Payments", f"<b>💰 Payments ({len(claimed) + orders_waiting} to check)</b>", body, "payments", store,
                EXTRA_STYLE)


@router.post("/orders/{order_id}/{kind}")
def order_action(order_id: int, kind: str, request: Request) -> dict:
    reports = getattr(request.app.state, "reports", None)
    if reports is None:
        raise HTTPException(503, "Not ready")
    actions = {"approve": reports.approve, "reject": reports.reject, "remake": reports.remake}
    if kind not in actions:
        raise HTTPException(404, "Unknown action")
    if not actions[kind](order_id):
        raise HTTPException(409, "Order already decided or not found")
    return {"ok": True}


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
