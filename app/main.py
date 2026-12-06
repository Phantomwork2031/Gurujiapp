"""
AI Guruji — FastAPI entry point.

Stage 0 only has two routes:
  GET /        -> simple welcome page (becomes the chat in Stage 3)
  GET /health  -> tiny "I'm alive" check used by hosting + keep-warm pings

Later stages plug their routers in here:
  Stage 3: /chat (website chat)   Stage 4: /membership (UPI pay + UTR)
  Stage 5: /admin/...             Stage 7: /privacy, /terms, /refunds

Run locally:  uvicorn app.main:app --reload
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from app.admin.guruji_page import router as admin_guruji_router
from app.admin.kundli_page import router as admin_kundli_router
from app.admin.status_page import router as admin_status_router
from app.config import get_settings

settings = get_settings()

logging.basicConfig(
    level=settings.log_level.upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("guruji")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Code before `yield` runs once at startup; after `yield`, once at shutdown.
    # Later stages open DB pools / background workers here.
    log.info("AI Guruji starting (env=%s)", settings.app_env)
    yield
    log.info("AI Guruji shutting down")


app = FastAPI(
    title="AI Guruji",
    version="0.2.0",
    lifespan=lifespan,
    # Hide the auto-generated API docs in production; keep them while developing.
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None,
)

app.include_router(admin_kundli_router)
app.include_router(admin_guruji_router)
app.include_router(admin_status_router)

# AGPL-3.0 requires offering the source code to everyone who uses the service.
SOURCE_CODE_URL = "https://github.com/Phantomwork2031/Gurujiapp"

HOME_PAGE = """<!doctype html>
<html lang="hi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>गुरुजी</title>
<style>
 body { margin: 0; min-height: 100vh; display: flex; flex-direction: column; align-items: center;
        justify-content: center; background: #efeae2; font-family: system-ui, "Noto Sans Devanagari", sans-serif; }
 .av { width: 96px; height: 96px; border-radius: 50%; background: #f4b400; display: grid; place-items: center; font-size: 48px; }
 h1 { color: #075e54; margin: 16px 0 4px; } p { color: #444; font-size: 18px; margin: 0; }
 footer { position: fixed; bottom: 8px; font-size: 11px; } footer a { color: #999; }
</style></head><body>
<div class="av">🙏</div><h1>गुरुजी</h1><p>जल्द ही आपसे बात करेंगे</p>
<footer><a href="__SOURCE__">source code</a></footer>
</body></html>"""


@app.get("/", response_class=HTMLResponse)
def root() -> str:
    return HOME_PAGE.replace("__SOURCE__", SOURCE_CODE_URL)


@app.get("/health")
def health() -> dict:
    # Deliberately minimal: never expose config or secrets on a public URL.
    return {"status": "ok"}
