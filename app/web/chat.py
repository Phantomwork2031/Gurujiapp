"""
The public website: the chat page at "/" and the small API it talks to.

    GET  /chat         the WhatsApp-style chat page ("/" shows it too, except while the 2027 shop is the home page)
    GET  /fb, /ig, /wa, /go/<name>   counted short links (reels, bio, WhatsApp) → open the chat
    POST /api/open     start or continue a chat (returns the messages so far)
    POST /api/send     send one message, get Guruji's reply
    GET  /api/poll     fetch anything new (late AI answers, owner replies)

No login: the page keeps a random secret token in the browser (localStorage
plus a cookie as backup) and sends it with every request.
"""

from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

router = APIRouter()

PAGE = (Path(__file__).parent / "chat_page.html").read_text(encoding="utf-8")
ABOUT = (Path(__file__).parent / "about_page.html").read_text(encoding="utf-8")
PRIVACY = (Path(__file__).parent / "privacy_page.html").read_text(encoding="utf-8").replace("__UPDATED__", "8 December 2026")
COOKIE = "guruji_t"
SOURCE_CODE_URL = "https://github.com/Phantomwork2031/Gurujiapp"

# New chats per IP address per hour (stops someone from flooding us with fake chats).
_new_chats: dict[str, deque] = defaultdict(deque)
NEW_CHATS_PER_IP_PER_HOUR = 20


def _service(request: Request):
    svc = getattr(request.app.state, "chat", None)
    if svc is None:
        raise HTTPException(503, "Guruji is starting, please try again in a moment")
    return svc


def _token(request: Request) -> str | None:
    return request.headers.get("x-guruji-token") or request.cookies.get(COOKIE)


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")


def _allow_new_chat(ip: str) -> bool:
    q, cutoff = _new_chats[ip], time.monotonic() - 3600
    while q and q[0] < cutoff:
        q.popleft()
    if len(q) >= NEW_CHATS_PER_IP_PER_HOUR:
        return False
    q.append(time.monotonic())
    return True


def _set_cookie(request: Request, response: Response, token: str) -> None:
    # Render serves HTTPS and tells us so in X-Forwarded-Proto.
    https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(COOKIE, token, max_age=60 * 60 * 24 * 400, httponly=True, samesite="lax", secure=https)


@router.get("/chat", response_class=HTMLResponse)
def chat_page() -> str:
    return PAGE                    # "/" is served in report_routes.py (the shop until New Year, else this)


# ------------------------------------------------------------------ counted links
SOURCE_RX = re.compile(r"^[a-z0-9]{1,12}$")
BOT_UA = re.compile(r"bot|crawl|spider|facebookexternalhit|facebookcatalog|meta-externalagent|whatsapp|"
                    r"telegram|preview|slurp|curl|wget|python|headless", re.IGNORECASE)


def _count_and_open(request: Request, source: str, to: str = "/") -> RedirectResponse:
    source = source.lower()
    if not SOURCE_RX.match(source):
        source = "other"
    svc = getattr(request.app.state, "chat", None)
    # Link previews (Facebook/WhatsApp fetch the page to show a card) are not people — don't count them.
    if svc is not None and not BOT_UA.search(request.headers.get("user-agent", "")):
        try:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            svc.store.count_click(datetime.now(ZoneInfo("Asia/Kolkata")).date(), source)
        except Exception:  # noqa: BLE001 — never block someone over a counter
            pass
    return RedirectResponse(f"{to}?s={source}", status_code=302, headers={"Cache-Control": "no-store"})


@router.get("/fb", include_in_schema=False)
def link_fb(request: Request):
    return _count_and_open(request, "fb")


@router.get("/ig", include_in_schema=False)
def link_ig(request: Request):
    return _count_and_open(request, "ig")


@router.get("/wa", include_in_schema=False)
def link_wa(request: Request):
    return _count_and_open(request, "wa")


@router.get("/go/{source}", include_in_schema=False)
def link_any(source: str, request: Request):
    return _count_and_open(request, source)


@router.get("/privacy", response_class=HTMLResponse)
def privacy_page() -> str:
    # Also the "data deletion instructions" page Meta asks for (…/privacy#delete).
    return PRIVACY


@router.get("/about", response_class=HTMLResponse)
def about_page() -> str:
    # AGPL-3.0: the source code is offered to everyone who uses the service.
    return ABOUT.replace("__SOURCE__", SOURCE_CODE_URL)


class OpenIn(BaseModel):
    src: str | None = Field(default=None, max_length=12)


@router.post("/api/open")
def open_chat(request: Request, response: Response, body: OpenIn | None = None) -> dict:
    svc = _service(request)
    token = _token(request)
    if not (token and svc.user_for(token)) and not _allow_new_chat(_client_ip(request)):
        raise HTTPException(429, "Too many new chats from this network")
    src = body.src.lower() if body and body.src and SOURCE_RX.match(body.src.lower()) else None
    token, user, msgs = svc.open(token, source=src)
    _set_cookie(request, response, token)
    from app.web.service import public_message
    fresh = svc.store.user(user["id"])
    return {"token": token, "messages": [public_message(m, svc.store) for m in msgs], "chips": svc.chips(fresh),
            "waiting": svc._waiting(fresh)}


class SendIn(BaseModel):
    text: str = Field(min_length=1, max_length=1500)


@router.post("/api/send")
def send(body: SendIn, request: Request, response: Response) -> dict:
    svc = _service(request)
    user = svc.user_for(_token(request))
    if user is None:
        raise HTTPException(401, "Chat not found — please reload")
    result = svc.send(user, body.text)
    if result.get("deleted"):
        response.delete_cookie(COOKIE)
    return result


@router.get("/api/poll")
def poll(request: Request, after: int = 0) -> dict:
    svc = _service(request)
    user = svc.user_for(_token(request))
    if user is None:
        raise HTTPException(401, "Chat not found — please reload")
    return svc.poll(user, after)


class ClaimIn(BaseModel):
    payment_id: int


@router.post("/api/pay/claim")
def claim_payment(body: ClaimIn, request: Request) -> dict:
    svc = _service(request)
    user = svc.user_for(_token(request))
    if user is None:
        raise HTTPException(401, "Chat not found — please reload")
    result = svc.claim_payment(user, body.payment_id)
    if result.get("error"):
        raise HTTPException(404, "Payment not found")
    return result


@router.get("/api/pay/qr/{payment_id}.{fmt}")
def payment_qr(payment_id: int, fmt: str, request: Request, download: int = 0) -> Response:
    """QR code for this payment (only the payer's own browser can see it).
    .svg is shown on screen; .png can be saved and scanned from the phone's gallery."""
    from app.payments import upi
    if fmt not in ("svg", "png"):
        raise HTTPException(404, "Not found")
    svc = _service(request)
    user = svc.user_for(_token(request))
    pay = svc.store.payment(payment_id) if user else None
    if not pay or pay["user_id"] != user["id"] or not upi.valid_upi_id(svc.upi_id):
        raise HTTPException(404, "Not found")
    link = upi.upi_link(svc.upi_id, svc.payee, pay["amount_paise"], f"Guruji G{pay['id']}")
    headers = {"Cache-Control": "private, max-age=3600"}
    if fmt == "svg":
        return Response(upi.qr_svg(link), media_type="image/svg+xml", headers=headers)
    if download:
        headers["Content-Disposition"] = f'attachment; filename="Guruji-UPI-{upi.rupees(pay["amount_paise"])}.png"'
    return Response(upi.qr_png(link), media_type="image/png", headers=headers)
