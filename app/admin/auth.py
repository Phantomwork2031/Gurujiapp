"""
Protects every /admin page with a username + password (HTTP Basic auth).
The browser shows its own small login box; nothing to build.

The password lives only in Render's environment settings (ADMIN_PASSWORD).
Stage 5 replaces this with a proper login screen.
"""

import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from app.config import get_settings

_basic = HTTPBasic(realm="AI Guruji admin")


def require_admin(credentials: HTTPBasicCredentials = Depends(_basic)) -> str:
    s = get_settings()
    if s.admin_password is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "ADMIN_PASSWORD is not set on the server")
    # compare_digest takes the same time whether the guess is close or not,
    # so attackers can't learn the password from response timing.
    user_ok = secrets.compare_digest(credentials.username.encode(), s.admin_username.encode())
    pass_ok = secrets.compare_digest(credentials.password.encode(), s.admin_password.get_secret_value().encode())
    if not (user_ok and pass_ok):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Wrong username or password",
            headers={"WWW-Authenticate": 'Basic realm="AI Guruji admin"'},
        )
    return credentials.username
