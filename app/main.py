"""
AI Guruji — FastAPI entry point.

Stage 0 only has two routes:
  GET /        -> who we are (with the AI disclosure, from day one)
  GET /health  -> tiny "I'm alive" check used by hosting + keep-warm pings

Later stages plug their routers in here:
  Stage 3: /chat (website chat)   Stage 4: /membership (UPI pay + UTR)
  Stage 5: /admin/...             Stage 7: /privacy, /terms, /refunds

Run locally:  uvicorn app.main:app --reload
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.admin.guruji_page import router as admin_guruji_router
from app.admin.kundli_page import router as admin_kundli_router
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

# AGPL-3.0 requires offering the source code to everyone who uses the service.
SOURCE_CODE_URL = "https://github.com/Phantomwork2031/Gurujiapp"

AI_DISCLOSURE = (
    "AI Guruji ek AI (artificial intelligence) astrologer hai, insaan nahi. "
    "Readings sirf guidance aur entertainment ke liye hain."
)


@app.get("/")
def root() -> dict:
    return {"name": "AI Guruji", "status": "ok", "disclosure": AI_DISCLOSURE,
            "source_code": SOURCE_CODE_URL}


@app.get("/health")
def health() -> dict:
    # Deliberately minimal: never expose config or secrets on a public URL.
    return {"status": "ok"}
