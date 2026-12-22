"""
The yearly-report shop (public).

    GET  /                     the shop until New Year (owner's switch in ⚙️ Settings), else the chat
    GET  /2027                 the simple buy page (landing → birth details → free preview → UPI)
    GET  /2027/<src>           counted short link for reels (/2027/fb, /2027/ig) → /2027
    GET  /r/<token>            the buyer's own secret page: payment status, then their report
    POST /api/report/start     birth details → free preview + payment details
    GET  /api/report/view      current state of an order (polling)
    POST /api/report/claim     "मैंने पैसे भेज दिए" (+ optional UTR)
"""

from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from app.report.service import OrderError
from app.web.chat import PAGE as CHAT_PAGE
from app.web.chat import SOURCE_RX, _client_ip, _count_and_open

router = APIRouter()
PAGE = (Path(__file__).parent / "report_app.html").read_text(encoding="utf-8")
TOKEN_RX = re.compile(r"^[A-Za-z0-9_-]{10,60}$")
_starts: dict[str, deque] = defaultdict(deque)
STARTS_PER_IP_PER_HOUR = 12


def _svc(request: Request):
    svc = getattr(request.app.state, "reports", None)
    if svc is None:
        raise HTTPException(503, "starting")
    return svc


def _page(request: Request) -> str:
    svc = getattr(request.app.state, "reports", None)
    chat = getattr(request.app.state, "chat", None)
    wa = ""
    if chat is not None:
        try:
            wa = chat.settings().get("whatsapp_number") or ""
        except Exception:  # noqa: BLE001
            wa = ""
    return PAGE.replace("__PRICE__", str(svc.price if svc else 299)).replace("__WA__", wa)


@router.get("/", response_class=HTMLResponse)
def home(request: Request) -> str:
    """Until New Year (and while the owner's switch is on) the main link opens the 2027 shop; else the chat."""
    chat = getattr(request.app.state, "chat", None)
    try:
        shop = chat is not None and chat.shop_is_home()
    except Exception:  # noqa: BLE001 — never lose the home page over a setting
        shop = False
    return _page(request) if shop else CHAT_PAGE


@router.get("/2027", response_class=HTMLResponse)
def shop(request: Request) -> str:
    return _page(request)


@router.get("/2027/{src}", include_in_schema=False)
def shop_link(request: Request, src: str):
    src = src.lower()
    return _count_and_open(request, (src + "27") if SOURCE_RX.match(src + "27") else "other", to="/2027")


@router.get("/r/{token}", response_class=HTMLResponse)
def own_page(request: Request, token: str) -> str:
    if not TOKEN_RX.match(token):
        raise HTTPException(404)
    return _page(request)


def _allow(ip: str) -> bool:
    q, cutoff = _starts[ip], time.monotonic() - 3600
    while q and q[0] < cutoff:
        q.popleft()
    if len(q) >= STARTS_PER_IP_PER_HOUR:
        return False
    q.append(time.monotonic())
    return True


def _order(svc, token: str | None) -> dict:
    if not token or not TOKEN_RX.match(token):
        raise HTTPException(404, "not found")
    o = svc.find(token)
    if o is None:
        raise HTTPException(404, "not found")
    return o


@router.post("/api/report/start")
async def start(request: Request):
    svc = _svc(request)
    data = await request.json()
    if not isinstance(data, dict):
        raise HTTPException(400)
    if not _allow(_client_ip(request)):
        return JSONResponse({"error": "बहुत बार कोशिश हो गई, थोड़ी देर बाद फिर कोशिश कीजिए।"}, status_code=429)
    src = str(data.get("s") or "").lower()
    try:
        token, view = await run_in_threadpool(svc.start, data, src if SOURCE_RX.match(src) else None)
    except OrderError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"token": token, "view": view}


@router.get("/api/report/view")
async def view(request: Request, t: str | None = None):
    svc = _svc(request)
    o = await run_in_threadpool(_order, svc, t)
    return {"view": await run_in_threadpool(svc.view, o)}


@router.post("/api/report/tapped")
async def tapped(request: Request):
    svc = _svc(request)
    data = await request.json()
    o = await run_in_threadpool(_order, svc, (data or {}).get("t"))
    await run_in_threadpool(svc.tapped_pay, o)
    return {"ok": True}


@router.post("/api/report/claim")
async def claim(request: Request):
    svc = _svc(request)
    data = await request.json()
    o = await run_in_threadpool(_order, svc, (data or {}).get("t"))
    return {"view": await run_in_threadpool(svc.claim, o, str((data or {}).get("utr") or ""))}
