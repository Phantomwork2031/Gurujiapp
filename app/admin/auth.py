"""
Login for the owner's control panel (/admin/...).

On a phone or laptop: open /admin, type the username + password once, and the
browser stays logged in for 30 days (a signed cookie — nothing is stored on
the server). "Logout" or changing ADMIN_PASSWORD on Render logs out everywhere.

Scripts and tests can still send the username + password directly (HTTP Basic).

The password lives only in Render's environment settings (ADMIN_PASSWORD).
Too many wrong passwords from one internet address → locked for 15 minutes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from app.config import get_settings

COOKIE = "guruji_admin"
SESSION_DAYS = 30
MAX_FAILS = 10
FAIL_WINDOW = 15 * 60

_basic = HTTPBasic(realm="AI Guruji admin", auto_error=False)
_fails: dict[str, deque] = defaultdict(deque)
_fails_lock = threading.Lock()


# ------------------------------------------------------------------ helpers
def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "?"


def is_https(request: Request) -> bool:
    return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"


def _password() -> str:
    s = get_settings()
    if s.admin_password is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "ADMIN_PASSWORD is not set on the server")
    return s.admin_password.get_secret_value()


def _key() -> bytes:
    # Derived from the password: changing ADMIN_PASSWORD logs every device out.
    s = get_settings()
    extra = s.session_secret.get_secret_value() if getattr(s, "session_secret", None) else ""
    return hashlib.sha256(f"guruji-admin-session|{_password()}|{extra}".encode()).digest()


def check_password(username: str, password: str) -> bool:
    s = get_settings()
    # compare_digest takes the same time whether the guess is close or not.
    user_ok = secrets.compare_digest(username.encode(), s.admin_username.encode())
    pass_ok = secrets.compare_digest(password.encode(), _password().encode())
    return user_ok and pass_ok


def locked_out(ip: str) -> bool:
    with _fails_lock:
        q = _fails[ip]
        cutoff = time.time() - FAIL_WINDOW
        while q and q[0] < cutoff:
            q.popleft()
        return len(q) >= MAX_FAILS


def note_failure(ip: str) -> None:
    with _fails_lock:
        _fails[ip].append(time.time())


def clear_failures(ip: str) -> None:
    with _fails_lock:
        _fails.pop(ip, None)


# ------------------------------------------------------------------ session cookie
def make_session(username: str) -> str:
    body = base64.urlsafe_b64encode(json.dumps(
        {"u": username, "exp": int(time.time()) + SESSION_DAYS * 86400}).encode()).decode().rstrip("=")
    sig = hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def read_session(value: str | None) -> str | None:
    if not value or "." not in value:
        return None
    body, sig = value.rsplit(".", 1)
    if not hmac.compare_digest(sig, hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError:
        return None
    if data.get("exp", 0) < time.time() or data.get("u") != get_settings().admin_username:
        return None
    return data["u"]


def set_session_cookie(response, request: Request, username: str) -> None:
    response.set_cookie(COOKIE, make_session(username), max_age=SESSION_DAYS * 86400, httponly=True,
                        samesite="strict", secure=is_https(request), path="/admin")


def safe_next(target: str | None) -> str:
    """Only ever send people back to an /admin page on this site."""
    if target and target.startswith("/admin") and not target.startswith("//") and "\\" not in target:
        return target
    return "/admin"


# ------------------------------------------------------------------ the guard used by every admin page
def require_admin(request: Request, credentials: HTTPBasicCredentials | None = Depends(_basic)) -> str:
    _password()                                   # 503 if not configured
    user = read_session(request.cookies.get(COOKIE))
    if user:
        return user
    if credentials is not None:
        ip = client_ip(request)
        if locked_out(ip):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong passwords — wait 15 minutes")
        if check_password(credentials.username, credentials.password):
            return credentials.username
        note_failure(ip)
    # A browser opening a page → show the login screen. Anything else → 401.
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        from urllib.parse import quote
        raise HTTPException(status.HTTP_303_SEE_OTHER, headers={"Location": f"/admin/login?next={quote(target)}"})
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please log in")
