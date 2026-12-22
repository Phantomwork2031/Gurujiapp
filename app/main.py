"""
AI Guruji — FastAPI entry point.

Public:   GET /            WhatsApp-style chat (app/web)
          /api/...         the chat page's small API
          GET /health      "I'm alive" check for hosting + keep-awake pings
Private:  /admin           owner's control panel (login at /admin/login):
                           home, chats, payments, alerts, settings + test tools

At startup we connect to the database (Supabase) and start a small background
job that answers questions which arrived while every AI was busy.

Run locally:  uvicorn app.main:app --reload
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from app.admin.alerts_page import router as admin_alerts_router
from app.admin.chats_page import router as admin_chats_router
from app.admin.guruji_page import router as admin_guruji_router
from app.admin.home_page import router as admin_home_router
from app.admin.kundli_page import router as admin_kundli_router
from app.admin.login_page import router as admin_login_router
from app.admin.payments_page import router as admin_payments_router
from app.admin.meta_page import router as admin_meta_router
from app.admin.reels_page import router as admin_reels_router
from app.admin.reports_page import router as admin_reports_router
from app.admin.notify_page import router as admin_notify_router
from app.admin.settings_page import router as admin_settings_router
from app.admin.status_page import router as admin_status_router
from app.config import get_settings
from app.db.store import MemoryStore, make_store
from app.web.chat import router as chat_router
from app.web.report_routes import router as report_router
from app.web.service import ChatService
from app.report.service import ReportService
from app.notify import Notifier
from app.brain.llm import LLMRouter

settings = get_settings()

logging.basicConfig(
    level=settings.log_level.upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("guruji")


async def _retry_worker(app: FastAPI) -> None:
    """Every minute: answer messages that came in while the AI services were busy."""
    while True:
        await asyncio.sleep(60)
        try:
            n = await run_in_threadpool(app.state.chat.retry_queued)
            if n:
                log.info("Answered %d queued question(s)", n)
        except Exception:  # noqa: BLE001 — never let the worker die
            log.exception("Retry worker failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("AI Guruji starting (env=%s)", settings.app_env)
    store = make_store(settings.database_dsn())
    try:
        await run_in_threadpool(store.init)
    except Exception:  # noqa: BLE001
        log.exception("DATABASE NOT REACHABLE — running with temporary memory storage")
        store = MemoryStore()
    app.state.chat = ChatService(store, free_questions=settings.free_questions,
                                 price=settings.membership_price, upi_id=settings.upi_id,
                                 payee=settings.upi_payee_name, merchant=settings.upi_merchant)
    app.state.notifier = Notifier(
        store, settings.telegram_bot_token.get_secret_value() if settings.telegram_bot_token else None,
        settings.ntfy_topic.get_secret_value() if settings.ntfy_topic else None,
        base_url=settings.public_link or settings.app_base_url or "")
    app.state.chat.notifier = app.state.notifier
    app.state.reports = ReportService(store, app.state.chat._cached_geocode, lambda: LLMRouter.from_settings(settings),
                                      price=settings.report_price, year=settings.report_year,
                                      upi_id=settings.upi_id, payee=settings.upi_payee_name,
                                      notifier=app.state.notifier)
    worker = asyncio.create_task(_retry_worker(app))
    yield
    worker.cancel()
    if hasattr(store, "close"):
        store.close()
    log.info("AI Guruji shutting down")


app = FastAPI(
    title="AI Guruji",
    version="0.6.0",
    lifespan=lifespan,
    # Hide the auto-generated API docs in production; keep them while developing.
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None,
)

app.include_router(chat_router)
app.include_router(report_router)
app.include_router(admin_login_router)          # the only /admin page without a password
app.include_router(admin_home_router)
app.include_router(admin_reports_router)
app.include_router(admin_notify_router)
app.include_router(admin_alerts_router)
app.include_router(admin_settings_router)
app.include_router(admin_reels_router)
app.include_router(admin_meta_router)
app.include_router(admin_chats_router)
app.include_router(admin_payments_router)
app.include_router(admin_kundli_router)
app.include_router(admin_guruji_router)
app.include_router(admin_status_router)

@app.get("/health")
def health() -> dict:
    # Deliberately minimal: never expose config or secrets on a public URL.
    return {"status": "ok"}
