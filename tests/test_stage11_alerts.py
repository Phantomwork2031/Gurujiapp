"""Phone alerts for the owner: Telegram bot or ntfy — private, free, never in a buyer's way."""

import json

import httpx

from app.db.store import MemoryStore
from app.notify import Notifier
from tests.test_stage10_report import UPI, form, geo
from tests.test_stage5_panel import PW

TOKEN = "123456:ABC-test"


def fake_telegram(calls, updates=None, ok=True):
    def handler(req):
        calls.append(req)
        if req.url.host == "ntfy.sh":
            return httpx.Response(200, json={})
        if req.url.path.endswith("/getUpdates"):
            if not ok:
                return httpx.Response(401, json={"ok": False})
            return httpx.Response(200, json={"ok": True, "result": updates or []})
        return httpx.Response(200, json={"ok": True})
    return httpx.Client(transport=httpx.MockTransport(handler))


START = [{"update_id": 1, "message": {"chat": {"id": 555, "type": "private", "first_name": "Owner"}, "text": "/start"}},
         {"update_id": 2, "message": {"chat": {"id": -100, "type": "group"}, "text": "hi"}}]


def test_nothing_set_up_sends_nothing():
    n = Notifier(MemoryStore(), background=False)
    assert not n.ready and n.send("x") is False


def test_connect_telegram_then_alerts_go_only_to_owner():
    calls = []
    st = MemoryStore()
    n = Notifier(st, TOKEN, base_url="https://gurujiastro.org", client=fake_telegram(calls, START), background=False)
    assert n.status() == {"telegram_token": True, "telegram_chat": False, "ntfy": False}
    assert n.connect_telegram() == {"ok": True, "name": "Owner"}
    assert st.get_settings()["telegram_chat_id"] == "555"
    calls.clear()
    assert n.send("💰 Payment ₹299.37 <R1>", "check bank", "/admin/payments")
    body = json.loads(calls[0].content)
    assert body["chat_id"] == "555" and "&lt;R1&gt;" in body["text"] and "https://gurujiastro.org/admin/payments" in body["text"]
    assert n.send("tap", once="tap-1") and not n.send("tap", once="tap-1")        # once per order


def test_connect_errors():
    assert Notifier(MemoryStore()).connect_telegram()["error"] == "no_token"
    n = Notifier(MemoryStore(), TOKEN, client=fake_telegram([], []), background=False)
    assert n.connect_telegram()["error"] == "no_start"
    n = Notifier(MemoryStore(), TOKEN, client=fake_telegram([], ok=False), background=False)
    assert n.connect_telegram()["error"] == "bad_token"


def test_ntfy_carries_hindi_safely():
    calls = []
    n = Notifier(MemoryStore(), ntfy_topic="guruji-secret-x", base_url="https://g.org", client=fake_telegram(calls),
                 background=False)
    assert n.send("💰 भुगतान ₹299", "देखिए")
    req = calls[0]
    assert req.url.host == "ntfy.sh" and req.url.path == "/guruji-secret-x"
    assert req.url.params["title"] == "💰 भुगतान ₹299" and req.url.params["click"] == "https://g.org/admin/payments"
    assert req.content.decode() == "देखिए"


def test_report_pay_tap_and_claim_alert():
    from app.report.service import ReportService
    calls = []
    st = MemoryStore()
    st.set_setting("telegram_chat_id", "555")
    n = Notifier(st, TOKEN, client=fake_telegram(calls), background=False)
    s = ReportService(st, geo, None, upi_id=UPI, background=False, notifier=n)
    token, _ = s.start(form())
    o = s.find(token)
    s.tapped_pay(o)
    s.tapped_pay(o)                                    # second tap: no second alert
    s.claim(o, "412345678901")
    texts = [json.loads(c.content)["text"] for c in calls]
    assert len(texts) == 2 and "tapped Pay" in texts[0] and "412345678901" in texts[1]
    assert "सुनीता" not in " ".join(texts)              # no names in alerts


def test_routes(monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("ADMIN_PASSWORD", PW)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from app.config import get_settings
    get_settings.cache_clear()
    from app.main import app
    from app.report.service import ReportService
    calls = []
    with TestClient(app) as c:
        st = app.state.chat.store
        n = Notifier(st, TOKEN, client=fake_telegram(calls, START), background=False)
        app.state.notifier = n
        app.state.chat.notifier = n
        app.state.reports = ReportService(st, geo, None, upi_id=UPI, background=False, notifier=n)
        auth = ("admin", PW)
        assert "@BotFather" in c.get("/admin/notify", auth=auth).text
        assert "Connected" in c.post("/admin/notify/connect", auth=auth).json()["message"]
        assert "Sent" in c.post("/admin/notify/test", auth=auth).json()["message"]
        token = c.post("/api/report/start", json=form()).json()["token"]
        assert c.post("/api/report/tapped", json={"t": token}).json() == {"ok": True}
        assert any("tapped Pay" in json.loads(x.content).get("text", "") for x in calls if x.content)
        assert "Payment alerts on your phone" in c.get("/admin/settings", auth=auth).text
    get_settings.cache_clear()
