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
from app.config import get_settings

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


def check_database() -> tuple[bool, str]:
    try:
        return _check_database()
    except Exception as exc:  # noqa: BLE001 — this page must never crash
        return False, f"जाँच नहीं हो पाई: {type(exc).__name__}: {str(exc)[:160]}"


def _check_database() -> tuple[bool, str]:
    s = get_settings()
    dsn = s.database_dsn()
    if not dsn:
        return False, "DATABASE_URL Render में नहीं डाला गया।"
    if not s.database_summary().get("password_set"):
        return False, "DATABASE_PASSWORD Render में नहीं डाला गया।"
    if "@db." in dsn and "pooler" not in dsn:
        return False, "यह 'Direct connection' वाली लाइन है — Supabase में 'Session pooler' वाली लाइन कॉपी करें।"
    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=10) as conn:
            version = conn.execute("SHOW server_version").fetchone()[0]
        return True, f"जुड़ गया (Postgres {version})"
    except Exception as exc:  # noqa: BLE001 — show the owner what went wrong
        msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        low = msg.lower()
        info = s.database_summary()
        if ("password authentication failed" in low or "tenant or user not found" in low) \
                and "pooler.supabase.com" in info.get("host", "") and "." not in info.get("user", ""):
            hint = ("यूज़रनेम में प्रोजेक्ट ID नहीं है। Render में SUPABASE_PROJECT_REF डालें "
                    "(आपके Supabase पते https://XXXX.supabase.co का XXXX वाला हिस्सा)।")
        elif "password authentication failed" in low:
            hint = ("पासवर्ड ग़लत है। Supabase में नया पासवर्ड बनाएँ और वही Render के DATABASE_PASSWORD में डालें "
                    "(पुराना हटाकर), फिर Save Changes।")
        elif "tenant or user not found" in low:
            hint = "लाइन अधूरी है — Supabase से 'Session pooler' वाली लाइन पूरी कॉपी करें (postgres.xxxx वाली)।"
        elif "could not translate host name" in low or "name or service not known" in low:
            hint = "पता ग़लत है — लाइन दोबारा पूरी कॉपी करें।"
        elif "timeout" in low or "timed out" in low:
            hint = "डेटाबेस तक पहुँच नहीं हो रही — क्या Supabase प्रोजेक्ट 'paused' है?"
        else:
            hint = "जुड़ नहीं पाया।"
        return False, f"{hint} ({msg[:160]})"


def check_places() -> tuple[bool, str, str]:
    """Look up one real place through the map services (result is cached after the first time)."""
    from app.kundli import geo
    try:
        p = geo.geocode("Bhiwani, Haryana")
        errs = ", ".join(f"{k}: {v}" for k, v in geo.last_errors.items())
        note = f" (रुकावट: {errs} — दूसरी सेवा से मिला)" if errs else ""
        return True, "जगह खोज", f"काम कर रहा है: {p.short_name}{note}"
    except geo.GeocoderUnavailable as exc:
        return False, "जगह खोज", f"दोनों मैप सेवाएँ अभी जवाब नहीं दे रहीं ({exc}). गुरुजी फिर भी बिना जगह के बात करेंगे।"
    except Exception as exc:  # noqa: BLE001
        return False, "जगह खोज", f"{type(exc).__name__}: {str(exc)[:120]}"


def _row(ok: bool | None, name: str, detail: str) -> str:
    icon = "✅" if ok else ("⚪" if ok is None else "❌")
    return f"<tr><td>{icon}</td><td><b>{escape(name)}</b></td><td>{escape(detail)}</td></tr>"


@router.get("/status", response_class=HTMLResponse)
def status_page() -> str:
    s = get_settings()
    rows = []
    db_ok, db_msg = check_database()
    rows.append(_row(db_ok, "डेटाबेस (Supabase)", db_msg))
    try:
        info = s.database_summary()
    except Exception:  # noqa: BLE001
        info = {}
    if info:
        rows.append(_row(None, "डेटाबेस विवरण",
                         f"user: {info['user']} · host: {info['host']}:{info['port']} · "
                         f"password: {'डाला है' if info['password_set'] else 'नहीं डाला'}"))

    from app.admin.guruji_page import _conversation
    statuses = {p["name"]: p for p in _conversation.brain.router.status()}
    for key, name in (("gemini_api_key", "gemini"), ("groq_api_key", "groq"), ("openrouter_api_key", "openrouter")):
        if getattr(s, key) is None:
            rows.append(_row(None, f"AI: {name}", "key नहीं डाली (ज़रूरी नहीं)" if name != "gemini" else "GEMINI_API_KEY नहीं डाली"))
            continue
        st = statuses.get(name, {})
        if st.get("disabled"):
            rows.append(_row(False, f"AI: {name}", st.get("last_error") or "बंद"))
        elif st.get("last_error"):
            rows.append(_row(False, f"AI: {name}", st["last_error"]))
        else:
            rows.append(_row(True, f"AI: {name}", "key मौजूद है, कोई error नहीं"))

    rows.append(_row(*check_places()))
    rows.append(_row(s.upi_id is not None if s.upi_id else None, "UPI ID", "सेट है" if s.upi_id else "Stage 4 में चाहिए"))

    return f"""<!doctype html><html lang="hi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>स्थिति — गुरुजी</title>
<style>
 body {{ margin: 0; font-family: system-ui, "Noto Sans Devanagari", sans-serif; background: #efeae2; }}
 header {{ background: #075e54; color: #fff; padding: 14px 16px; font-size: 19px; font-weight: 700; }}
 table {{ width: calc(100% - 24px); margin: 12px; border-collapse: collapse; background: #fff; border-radius: 12px; overflow: hidden; }}
 td {{ padding: 12px 10px; border-bottom: 1px solid #eee; font-size: 16px; vertical-align: top; }}
 td:first-child {{ width: 28px; font-size: 20px; }}
 p {{ margin: 12px; color: #555; }}
</style></head><body>
<header><a href="/admin" style="color:inherit;text-decoration:none;margin-right:10px">←</a>🔌 सब कुछ जुड़ा है?</header>
<table>{''.join(rows)}</table>
<p>पेज दोबारा खोलें तो फिर से जाँच होगी। Render में बदलाव के बाद ~3 मिनट रुकें।</p>
</body></html>"""
