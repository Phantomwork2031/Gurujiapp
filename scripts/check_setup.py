"""
Stage 0 setup checker.

Run from the project root:
    python -m scripts.check_setup            # checks keys AND pings each service
    python -m scripts.check_setup --offline  # only checks which keys are filled in

What it does, per service, using only FREE read-only calls:
  - Supabase   : connects and runs `SELECT version()`
  - Gemini     : lists available models (no generation, no tokens used)
  - Groq       : lists available models
  - OpenRouter : reads your key's limits (shows the free daily quota)
  - UPI        : checks your UPI ID looks valid and prints a sample pay link (offline)
  - Meta       : OPTIONAL — asks Graph API "who am I?" with the Page token (Stage 6 auto-posting)
  - Nominatim  : geocodes one place name (1 request, within their usage policy)

It NEVER prints secret values. Exit code is 1 if any check FAILS.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import urlencode

import httpx

from app.config import Settings, get_settings

OK, FAIL, SKIP, WARN = "PASS", "FAIL", "SKIP", "WARN"
ICONS = {OK: "[ OK ]", FAIL: "[FAIL]", SKIP: "[SKIP]", WARN: "[WARN]"}
TIMEOUT = httpx.Timeout(15.0)

results: list[tuple[str, str, str]] = []
OPTIONAL = {"meta"}  # not needed to finish Stage 0


def report(name: str, status: str, detail: str) -> None:
    results.append((name, status, detail))
    print(f"{ICONS[status]} {name:<12} {detail}")


def secret(value) -> str | None:
    return value.get_secret_value() if value is not None else None


# ---------------------------------------------------------------- safety checks
def check_gitignore() -> None:
    gi = Path(".gitignore")
    if gi.exists() and ".env" in gi.read_text(encoding="utf-8").split():
        report("gitignore", OK, ".env is git-ignored")
    else:
        report("gitignore", FAIL, ".env is NOT in .gitignore — your secrets could be committed!")


def check_generated_secrets(s: Settings) -> None:
    ss = secret(s.session_secret)
    if ss is None:
        report("session", SKIP, "SESSION_SECRET not set yet")
    elif len(ss) < 32:
        report("session", WARN, "SESSION_SECRET is short; use the generator in SETUP.md")
    else:
        report("session", OK, "SESSION_SECRET looks random enough")


# ---------------------------------------------------------------- service checks
def check_database(s: Settings) -> None:
    url = s.database_dsn()
    if not url:
        return report("database", SKIP, "DATABASE_URL not set")
    if not s.database_summary().get("password_set"):
        return report("database", FAIL, "DATABASE_URL still has [YOUR-PASSWORD]: add DATABASE_PASSWORD")
    try:
        import psycopg

        with psycopg.connect(url, connect_timeout=10) as conn:
            version = conn.execute("SELECT version()").fetchone()[0]
        report("database", OK, f"connected: {version.split(',')[0]}")
    except Exception as exc:  # noqa: BLE001 — we want any failure reported
        report("database", FAIL, f"{type(exc).__name__}: {str(exc).splitlines()[0][:120]}")


def check_gemini(s: Settings) -> None:
    key = secret(s.gemini_api_key)
    if not key:
        return report("gemini", SKIP, "GEMINI_API_KEY not set")
    try:
        r = httpx.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": key},
            params={"pageSize": 200},
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        names = [m["name"].removeprefix("models/") for m in r.json().get("models", [])]
        lite = [n for n in names if "flash-lite" in n]
        detail = f"{len(names)} models visible; flash-lite: {', '.join(lite[:3]) or 'none found'}"
        report("gemini", OK, detail)
    except httpx.HTTPStatusError as exc:
        report("gemini", FAIL, f"HTTP {exc.response.status_code} — key wrong or API not enabled")
    except httpx.HTTPError as exc:
        report("gemini", FAIL, f"network error: {exc}")


def check_groq(s: Settings) -> None:
    key = secret(s.groq_api_key)
    if not key:
        return report("groq", SKIP, "GROQ_API_KEY not set")
    try:
        r = httpx.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        report("groq", OK, f"{len(r.json().get('data', []))} models visible")
    except httpx.HTTPStatusError as exc:
        report("groq", FAIL, f"HTTP {exc.response.status_code} — key wrong?")
    except httpx.HTTPError as exc:
        report("groq", FAIL, f"network error: {exc}")


def check_openrouter(s: Settings) -> None:
    key = secret(s.openrouter_api_key)
    if not key:
        return report("openrouter", SKIP, "OPENROUTER_API_KEY not set")
    try:
        r = httpx.get(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {key}"},
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        data = r.json().get("data", {})
        quota = data.get("free_model_daily_requests") or {}
        extra = ""
        if quota:
            extra = f"; free-model requests today {quota.get('used')}/{quota.get('limit')}"
        report("openrouter", OK, f"key valid (free tier: {data.get('is_free_tier')}){extra}")
    except httpx.HTTPStatusError as exc:
        report("openrouter", FAIL, f"HTTP {exc.response.status_code} — key wrong?")
    except httpx.HTTPError as exc:
        report("openrouter", FAIL, f"network error: {exc}")


def check_meta(s: Settings) -> None:
    token = secret(s.meta_page_access_token)
    if not token:
        return report("meta", SKIP, "optional — only needed to auto-post reels in Stage 6")
    try:
        r = httpx.get(
            f"https://graph.facebook.com/{s.graph_api_version}/me",
            params={"fields": "id,name", "access_token": token},
            timeout=TIMEOUT,
        )
        body = r.json()
        if r.status_code != 200:
            msg = body.get("error", {}).get("message", "unknown error")
            return report("meta", FAIL, f"HTTP {r.status_code}: {msg[:120]}")
        if s.meta_page_id and body.get("id") != s.meta_page_id:
            return report(
                "meta", WARN,
                f"token belongs to '{body.get('name')}' ({body.get('id')}), "
                f"but META_PAGE_ID is {s.meta_page_id}. Is this a USER token instead of a PAGE token?",
            )
        report("meta", OK, f"Page token works for '{body.get('name')}' (id {body.get('id')})")
    except httpx.HTTPError as exc:
        report("meta", FAIL, f"network error: {exc}")


UPI_ID_PATTERN = re.compile(r"^[A-Za-z0-9.\-_]{2,256}@[A-Za-z]{2,64}$")


def check_upi(s: Settings) -> None:
    if not s.upi_id:
        return report("upi", SKIP, "UPI_ID not set")
    if not UPI_ID_PATTERN.match(s.upi_id):
        return report("upi", FAIL, f"'{s.upi_id}' doesn't look like a UPI ID (name@bank)")
    sample = "upi://pay?" + urlencode(
        {"pa": s.upi_id, "pn": s.upi_payee_name, "am": "1.00", "cu": "INR", "tn": "AI Guruji test"},
        safe="@",  # UPI apps expect a literal @ in the payee address
    )
    report("upi", OK, f"format ok. Sample link: {sample}")


def check_nominatim(s: Settings) -> None:
    ua = s.nominatim_user_agent
    if not ua or "example.com" in ua:
        return report("nominatim", SKIP, "set NOMINATIM_USER_AGENT with YOUR contact email")
    try:
        r = httpx.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": "Varanasi, India", "format": "jsonv2", "limit": 1},
            headers={"User-Agent": ua},
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        hits = r.json()
        if not hits:
            return report("nominatim", WARN, "reachable, but no result for test query")
        h = hits[0]
        report("nominatim", OK, f"Varanasi -> lat {float(h['lat']):.4f}, lon {float(h['lon']):.4f}")
    except httpx.HTTPError as exc:
        report("nominatim", FAIL, f"error: {exc}")


# ---------------------------------------------------------------- presence only
GROUPS = {
    "database": ["database_url"],
    "llm": ["gemini_api_key", "groq_api_key", "openrouter_api_key"],
    "upi": ["upi_id"],
    "meta": ["meta_app_id", "meta_app_secret", "meta_page_id", "meta_page_access_token"],
    "geocoding": ["nominatim_user_agent"],
    "admin": ["admin_password"],
}


def check_presence(s: Settings) -> None:
    for group, fields in GROUPS.items():
        missing = [
            f.upper() for f in fields
            if getattr(s, f) is None or "example.com" in str(getattr(s, f))
        ]
        if missing:
            note = " (optional)" if group in OPTIONAL else ""
            report(group, SKIP, "missing" + note + ": " + ", ".join(missing))
        else:
            report(group, OK, "all values present")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check AI Guruji Stage 0 setup")
    parser.add_argument("--offline", action="store_true", help="don't call any external service")
    args = parser.parse_args()

    s = get_settings()
    print(f"\nAI Guruji setup check (env={s.app_env}, graph={s.graph_api_version})\n")

    check_gitignore()
    check_generated_secrets(s)
    if args.offline:
        check_presence(s)
    else:
        for check in (check_database, check_gemini, check_groq, check_openrouter,
                      check_upi, check_meta, check_nominatim):
            check(s)

    counts = {k: sum(1 for _, st, _ in results if st == k) for k in (OK, WARN, SKIP, FAIL)}
    print(f"\nSummary: {counts[OK]} ok, {counts[WARN]} warn, {counts[SKIP]} skipped, {counts[FAIL]} failed")
    required_skips = sum(1 for n, st, _ in results if st == SKIP and n not in OPTIONAL)
    if counts[FAIL] == 0 and required_skips == 0 and counts[WARN] == 0:
        print("Stage 0 complete — everything is connected.")
    return 1 if counts[FAIL] else 0


if __name__ == "__main__":
    sys.exit(main())
