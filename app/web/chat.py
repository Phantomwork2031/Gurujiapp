"""
The public website: the chat page at "/" and the small API it talks to.

    GET  /             the WhatsApp-style chat page
    POST /api/open     start or continue a chat (returns the messages so far)
    POST /api/send     send one message, get Guruji's reply
    GET  /api/poll     fetch anything new (late AI answers, owner replies)

No login: the page keeps a random secret token in the browser (localStorage
plus a cookie as backup) and sends it with every request.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

router = APIRouter()

PAGE = (Path(__file__).parent / "chat_page.html").read_text(encoding="utf-8")
ABOUT = (Path(__file__).parent / "about_page.html").read_text(encoding="utf-8")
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


@router.get("/", response_class=HTMLResponse)
def chat_page() -> str:
    return PAGE


@router.get("/about", response_class=HTMLResponse)
def about_page() -> str:
    # AGPL-3.0: the source code is offered to everyone who uses the service.
    return ABOUT.replace("__SOURCE__", SOURCE_CODE_URL)


@router.post("/api/open")
def open_chat(request: Request, response: Response) -> dict:
    svc = _service(request)
    token = _token(request)
    if not (token and svc.user_for(token)) and not _allow_new_chat(_client_ip(request)):
        raise HTTPException(429, "Too many new chats from this network")
    token, user, msgs = svc.open(token)
    _set_cookie(request, response, token)
    from app.web.service import public_message
    fresh = svc.store.user(user["id"])
    return {"token": token, "messages": [public_message(m) for m in msgs], "chips": svc.chips(fresh),
            "waiting": bool((fresh.get("state") or {}).get("queued_question")) or bool(fresh.get("paused"))}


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
