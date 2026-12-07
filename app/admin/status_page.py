"""
Private page: /admin/status — a simple "is everything connected?" checklist.

Shows, without revealing any secret:
  - Database: can we connect? (and a plain-language hint if not)
  - AI services: which keys are set, and each one's last error
  - Other settings that are filled in
"""

from __future__ import annotations

from html import escape

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from app.admin.auth import require_admin
from app.admin.theme import theme_page
from app.config import get_settings

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


def check_database() -> tuple[bool, str]:
    try:
        return _check_database()
    except Exception as exc:  # noqa: BLE001 — this page must never crash
        return False, f"Check failed: {type(exc).__name__}: {str(exc)[:160]}"


def _check_database() -> tuple[bool, str]:
    s = get_settings()
    dsn = s.database_dsn()
    if not dsn:
        return False, "DATABASE_URL is not set on Render."
    if not s.database_summary().get("password_set"):
        return False, "DATABASE_PASSWORD is not set on Render."
    if "@db." in dsn and "pooler" not in dsn:
        return False, "This is the 'Direct connection' line — copy the 'Session pooler' line from Supabase instead."
    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=10) as conn:
            version = conn.execute("SHOW server_version").fetchone()[0]
        return True, f"Connected (Postgres {version})"
    except Exception as exc:  # noqa: BLE001 — show the owner what went wrong
        msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        low = msg.lower()
        info = s.database_summary()
        if ("password authentication failed" in low or "tenant or user not found" in low) \
                and "pooler.supabase.com" in info.get("host", "") and "." not in info.get("user", ""):
            hint = ("The username has no project ID. Add SUPABASE_PROJECT_REF on Render "
                    "(the XXXX part of your Supabase address https://XXXX.supabase.co).")
        elif "password authentication failed" in low:
            hint = ("Wrong password. Reset the database password in Supabase and paste the same one into "
                    "DATABASE_PASSWORD on Render (replacing the old one), then Save Changes.")
        elif "tenant or user not found" in low:
            hint = "The line is incomplete — copy the whole 'Session pooler' line from Supabase (the one with postgres.xxxx)."
        elif "could not translate host name" in low or "name or service not known" in low:
            hint = "The address is wrong — copy the whole line again."
        elif "timeout" in low or "timed out" in low:
            hint = "Can't reach the database — is the Supabase project paused?"
        else:
            hint = "Could not connect."
        return False, f"{hint} ({msg[:160]})"


def check_places() -> tuple[bool, str, str]:
    """Look up one real place through the map services (result is cached after the first time)."""
    from app.kundli import geo
    try:
        p = geo.geocode("Bhiwani, Haryana")
        errs = ", ".join(f"{k}: {v}" for k, v in geo.last_errors.items())
        note = f" (problem: {errs} — found using the backup service)" if errs else ""
        return True, "Place search", f"Working: {p.short_name}{note}"
    except geo.GeocoderUnavailable as exc:
        return False, "Place search", f"Both map services are not responding ({exc}). Guruji will still chat using an approximate place."
    except Exception as exc:  # noqa: BLE001
        return False, "Place search", f"{type(exc).__name__}: {str(exc)[:120]}"


def _row(ok: bool | None, name: str, detail: str) -> str:
    icon = "✅" if ok else ("⚪" if ok is None else "❌")
    return f"<tr><td>{icon}</td><td><b>{escape(name)}</b></td><td>{escape(detail)}</td></tr>"


@router.get("/status", response_class=HTMLResponse)
def status_page() -> str:
    s = get_settings()
    rows = []
    db_ok, db_msg = check_database()
    rows.append(_row(db_ok, "Database (Supabase)", db_msg))
    try:
        info = s.database_summary()
    except Exception:  # noqa: BLE001
        info = {}
    if info:
        rows.append(_row(None, "Database details",
                         f"user: {info['user']} · host: {info['host']}:{info['port']} · "
                         f"password: {'set' if info['password_set'] else 'not set'}"))

    from app.admin.guruji_page import _conversation
    statuses = {p["name"]: p for p in _conversation.brain.router.status()}
    for key, name in (("gemini_api_key", "gemini"), ("groq_api_key", "groq"), ("openrouter_api_key", "openrouter")):
        if getattr(s, key) is None:
            rows.append(_row(None, f"AI: {name}", "no key (optional)" if name != "gemini" else "GEMINI_API_KEY is not set"))
            continue
        st = statuses.get(name, {})
        if st.get("disabled"):
            rows.append(_row(False, f"AI: {name}", st.get("last_error") or "off"))
        elif st.get("last_error"):
            rows.append(_row(False, f"AI: {name}", st["last_error"]))
        else:
            rows.append(_row(True, f"AI: {name}", "key present, no errors"))

    rows.append(_row(*check_places()))
    rows.append(_row(s.upi_id is not None if s.upi_id else None, "UPI ID", "set" if s.upi_id else "not set"))

    return theme_page(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Status — Guruji</title>
<style>
 body {{ margin: 0; font-family: system-ui, "Noto Sans Devanagari", sans-serif; background: #efeae2; }}
 header {{ background: #075e54; color: #fff; padding: 14px 16px; font-size: 19px; font-weight: 700; }}
 table {{ width: calc(100% - 24px); margin: 12px; border-collapse: collapse; background: #fff; border-radius: 12px; overflow: hidden; }}
 td {{ padding: 12px 10px; border-bottom: 1px solid #eee; font-size: 16px; vertical-align: top; }}
 td:first-child {{ width: 28px; font-size: 20px; }}
 p {{ margin: 12px; color: #555; }}
</style></head><body>
<header><a href="/admin" style="color:inherit;text-decoration:none;margin-right:10px">←</a>🔌 Is everything connected?</header>
<table>{''.join(rows)}</table>
<p>Reload the page to check again. After changing anything on Render, wait about 3 minutes.</p>
</body></html>""")
