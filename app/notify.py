"""
Instant alerts to the owner's phone — free, private, and never in the way of a buyer.

  Telegram  (official Bot API):  TELEGRAM_BOT_TOKEN on Render; the owner's chat is linked once from
            /admin/notify. The bot only ever writes to that one chat and never answers anyone else.
  ntfy      (ntfy.sh, no account): NTFY_TOPIC on Render; the owner subscribes to that topic in the ntfy app.

Alerts carry only an amount, an order number and a link to the admin panel — no names or birth details.
Sending happens in a background thread; a failure is logged and forgotten.
"""

from __future__ import annotations

import logging
import threading

import httpx

log = logging.getLogger("guruji.notify")
TELEGRAM = "https://api.telegram.org/bot{token}/{method}"


class Notifier:
    def __init__(self, store, telegram_token: str | None = None, ntfy_topic: str | None = None,
                 base_url: str = "", client: httpx.Client | None = None, background: bool = True):
        self.store = store
        self.token = (telegram_token or "").strip() or None
        self.topic = (ntfy_topic or "").strip() or None
        self.base_url = base_url.rstrip("/")
        self.client = client
        self.background = background
        self._seen: set[str] = set()          # "once" keys already sent (e.g. one Pay-tap alert per order)
        self._lock = threading.Lock()

    # ------------------------------------------------------------ status
    def chat_id(self) -> str | None:
        try:
            return (self.store.get_settings().get("telegram_chat_id") or None)
        except Exception:  # noqa: BLE001
            return None

    def status(self) -> dict:
        return {"telegram_token": bool(self.token), "telegram_chat": bool(self.chat_id()), "ntfy": bool(self.topic)}

    @property
    def ready(self) -> bool:
        return bool((self.token and self.chat_id()) or self.topic)

    # ------------------------------------------------------------ sending
    def send(self, title: str, body: str = "", path: str = "/admin/payments", once: str | None = None) -> bool:
        """Queue an alert. Returns False if nothing is set up (or it was already sent once)."""
        if not self.ready:
            return False
        if once:
            with self._lock:
                if once in self._seen:
                    return False
                self._seen.add(once)
        link = f"{self.base_url}{path}" if self.base_url and path else ""
        if self.background:
            threading.Thread(target=self._deliver, args=(title, body, link), daemon=True).start()
        else:
            self._deliver(title, body, link)
        return True

    def _http(self) -> httpx.Client:
        return self.client or httpx.Client(timeout=10)

    def _deliver(self, title: str, body: str, link: str) -> None:
        http = self._http()
        chat = self.chat_id()
        if self.token and chat:
            text = "\n".join(x for x in (f"<b>{_esc(title)}</b>", _esc(body), link) if x)
            try:
                r = http.post(TELEGRAM.format(token=self.token, method="sendMessage"),
                              json={"chat_id": chat, "text": text, "parse_mode": "HTML",
                                    "disable_web_page_preview": True})
                if r.status_code != 200:
                    log.warning("Telegram alert failed: HTTP %s", r.status_code)
            except httpx.HTTPError as exc:
                log.warning("Telegram alert failed: %s", type(exc).__name__)
        if self.topic:
            params = {"title": title}            # query parameters carry Hindi/emoji safely (headers can't)
            if link:
                params["click"] = link
            try:
                http.post(f"https://ntfy.sh/{self.topic}", params=params, content=(body or title).encode("utf-8"))
            except httpx.HTTPError as exc:
                log.warning("ntfy alert failed: %s", type(exc).__name__)

    # ------------------------------------------------------------ linking Telegram (from /admin/notify)
    def connect_telegram(self) -> dict:
        """Find the private chat that last sent /start to the bot and remember it. Returns {"ok", "name"|"error"}."""
        if not self.token:
            return {"ok": False, "error": "no_token"}
        try:
            r = self._http().get(TELEGRAM.format(token=self.token, method="getUpdates"), params={"timeout": 0})
            data = r.json()
        except (httpx.HTTPError, ValueError):
            return {"ok": False, "error": "telegram_down"}
        if not data.get("ok"):
            return {"ok": False, "error": "bad_token"}
        chats = [u["message"]["chat"] for u in data.get("result", [])
                 if (u.get("message") or {}).get("chat", {}).get("type") == "private"]
        if not chats:
            return {"ok": False, "error": "no_start"}
        chat = chats[-1]
        self.store.set_setting("telegram_chat_id", str(chat["id"]))
        self.store.set_setting("telegram_name", chat.get("first_name") or "")
        self._deliver("✅ Connected", "Guruji alerts will come to this chat.", "")
        return {"ok": True, "name": chat.get("first_name") or ""}

    def disconnect_telegram(self) -> None:
        self.store.set_setting("telegram_chat_id", "")
        self.store.set_setting("telegram_name", "")


def _esc(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
