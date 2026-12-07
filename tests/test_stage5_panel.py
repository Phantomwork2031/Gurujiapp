"""
Stage 5 — the owner's control panel: login, home, alerts, settings,
the on/off switch for Guruji and refund requests.
"""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.admin import auth
from app.db.store import now
from tests.test_stage3_chat import make, ready_user, texts
from tests.test_stage4_payments import UPI, hit_paywall, make_paid

PW = "correct-horse-battery"
HTML = {"accept": "text/html,application/xhtml+xml"}


# ------------------------------------------------------------------ settings in the service
def test_settings_override_defaults_and_validate():
    svc, _ = make()
    assert svc.price == 299 and svc.free_questions == 1 and svc.days == 30 and svc.bot_enabled
    cfg, problems = svc.save_settings({"membership_price": "199", "membership_days": 15, "free_questions": 2})
    assert problems == [] and cfg["membership_price"] == 199
    assert svc.price == 199 and svc.days == 15 and svc.free_questions == 2
    for bad in ({"membership_price": 0}, {"membership_days": 999}, {"free_questions": "abc"}, {"bot_enabled": "yes"}):
        _, problems = svc.save_settings(bad)
        assert problems == list(bad)
    assert svc.price == 199                                   # nothing bad was saved
    svc.store.set_setting("membership_price", 10 ** 9)        # even a bad value in the DB is clamped
    svc._cfg = None
    assert svc.price == 100000


def test_new_price_and_days_used_on_pay_card():
    svc, _ = make_paid("a1")
    svc.save_settings({"membership_price": 149, "membership_days": 7})
    _, _, r = hit_paywall(svc)
    assert "₹149 में 7 दिन" in texts(r)[-2] or "₹149 mein 7 din" in texts(r)[-2]
    card = r["messages"][-1]
    assert card["data"]["days"] == 7 and 149 <= float(card["data"]["amount"]) < 150


def test_extra_free_questions():
    svc, router = make("a1", "a2", free=1)
    svc.save_settings({"free_questions": 2})
    _, user = ready_user(svc)
    svc.send(user, "q1")
    r = svc.send(svc.store.user(user["id"]), "q2")
    assert texts(r)[-1] == "a2"


# ------------------------------------------------------------------ on/off switch
def test_switch_off_holds_questions_and_answers_later():
    svc, router = make("held answer")
    _, user = ready_user(svc)
    svc.save_settings({"bot_enabled": False})
    r = svc.send(svc.store.user(user["id"]), "mera bhavishya?")
    assert "पूजा" in texts(r)[-1] or "pooja" in texts(r)[-1]
    assert r["messages"][0]["pending"] and r["waiting"]
    r2 = svc.send(svc.store.user(user["id"]), "aur naukri?")
    assert len(r2["messages"]) == 1                          # no second notice within the hour
    assert router.calls == [] and svc.retry_queued() == 0    # nothing answered while off
    svc.save_settings({"bot_enabled": True})
    assert svc.retry_queued() == 1
    msgs = svc.store.messages(user["id"])
    assert msgs[-1]["text"] == "held answer" and not any(m["status"] == "queued" for m in msgs)
    assert "naukri" in router.calls[0][-1]["content"]         # both held messages reached Guruji


def test_switch_off_during_intake_and_crisis_still_handled():
    svc, router = make()
    _, user, _ = svc.open(None)
    svc.save_settings({"bot_enabled": False})
    r = svc.send(user, "Ramesh")
    assert "phir se likhiye" in texts(r)[-1]
    r = svc.send(svc.store.user(user["id"]), "main marna chahta hoon")
    assert "14416" in " ".join(texts(r))
    assert svc.store.user(user["id"])["paused"]


def test_switch_off_after_payment_keeps_question_for_later():
    svc, router = make_paid("free", "held")
    _, user, r = hit_paywall(svc)
    pid = r["messages"][-1]["data"]["payment_id"]
    svc.claim_payment(user, pid)
    svc.save_settings({"bot_enabled": False})
    assert svc.approve_payment(pid)
    assert svc.store.messages(user["id"])[-1]["text"].startswith("🎉")
    svc.save_settings({"bot_enabled": True})
    assert svc.retry_queued() == 1 and svc.store.messages(user["id"])[-1]["text"] == "held"


# ------------------------------------------------------------------ refunds
@pytest.mark.parametrize("text", ["mujhe refund chahiye", "paise wapas karo", "मेरे पैसे वापस करो", "रिफंड"])
def test_refund_request_alerts_owner(text):
    svc, router = make("x")
    _, user = ready_user(svc)
    r = svc.send(user, text)
    assert "आगे पहुँचा" in texts(r)[-1] or "aage pahuncha" in texts(r)[-1]
    svc.send(svc.store.user(user["id"]), text)
    refunds = [a for a in svc.store.alerts(user["id"]) if a["kind"] == "refund"]
    assert len(refunds) == 1 and router.calls == []


# ------------------------------------------------------------------ login
def test_session_cookie_sign_and_tamper(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", PW)
    from app.config import get_settings
    get_settings.cache_clear()
    good = auth.make_session("admin")
    assert auth.read_session(good) == "admin"
    body, sig = good.rsplit(".", 1)
    assert auth.read_session(body + "." + "0" * len(sig)) is None
    assert auth.read_session("garbage") is None and auth.read_session(None) is None
    monkeypatch.setenv("ADMIN_PASSWORD", "a-new-password")     # changing the password logs everyone out
    get_settings.cache_clear()
    assert auth.read_session(good) is None
    get_settings.cache_clear()


def test_safe_next():
    assert auth.safe_next("/admin/chats/3") == "/admin/chats/3"
    for bad in ("https://evil.com", "//evil.com", "/", None, "/admin\\..", "javascript:x"):
        assert auth.safe_next(bad) == "/admin"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", PW)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from app.config import get_settings
    get_settings.cache_clear()
    from app.main import app
    import app.web.chat as chat_mod
    chat_mod._new_chats.clear()
    auth._fails.clear()
    with TestClient(app) as c:
        svc, router = make_paid("free answer", "held answer")
        app.state.chat = svc
        c.svc = svc
        yield c
    auth._fails.clear()
    get_settings.cache_clear()


def test_browser_is_sent_to_login_then_back(client):
    r = client.get("/admin/alerts", headers=HTML, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/login?next=/admin/alerts"
    page = client.get("/admin/login?next=/admin/alerts").text
    assert "Password" in page and '"/admin/alerts"' in page
    assert client.post("/admin/login", json={"username": "admin", "password": "nope"}).status_code == 401
    r = client.post("/admin/login", json={"username": "admin", "password": PW, "next": "/admin/alerts"})
    assert r.status_code == 200 and r.json()["next"] == "/admin/alerts"
    assert "guruji_admin" in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]
    assert client.get("/admin/alerts", headers=HTML).status_code == 200      # cookie now works
    assert client.get("/admin/login", follow_redirects=False).status_code == 303   # already logged in
    client.get("/admin/logout")
    assert client.get("/admin", headers=HTML, follow_redirects=False).status_code == 303


def test_login_lockout(client):
    for _ in range(auth.MAX_FAILS):
        client.post("/admin/login", json={"username": "admin", "password": "wrong"})
    r = client.post("/admin/login", json={"username": "admin", "password": PW})
    assert r.status_code == 429
    assert client.get("/admin", auth=("admin", PW)).status_code == 429


def test_api_calls_get_401_not_redirect(client):
    assert client.post("/admin/settings", json={"bot_enabled": False}).status_code == 401
    assert client.svc.bot_enabled


# ------------------------------------------------------------------ pages
def _login(client):
    assert client.post("/admin/login", json={"username": "admin", "password": PW}).status_code == 200


def test_home_page_numbers_and_todo(client):
    _login(client)
    page = client.get("/admin/").text
    assert "All good" in page and "Guruji Admin" in page and 'class="tabbar"' in page
    _, user, r = hit_paywall(client.svc)
    client.svc.claim_payment(user, r["messages"][-1]["data"]["payment_id"])
    client.svc.store.add_alert(user["id"], "crisis", "x")
    page = client.get("/admin").text
    assert "Payments to check" in page and "needs help" in page
    assert "fake" in page                                # AI usage table (provider of the test router)
    assert '<span class="dot">1</span>' in page          # tab bar badge


def test_alerts_page_and_resolve(client):
    _login(client)
    _, user = ready_user(client.svc)
    client.svc.send(user, "refund do")
    page = client.get("/admin/alerts").text
    assert "Refund requested" in page and "Ramesh" in page and "refund do" in page
    alert_id = client.svc.store.alerts(user["id"])[0]["id"]
    assert client.post(f"/admin/alerts/{alert_id}/resolve").json()["ok"]
    assert "No alerts" in client.get("/admin/alerts").text
    assert "refund do" in client.get("/admin/alerts?all=1").text


def test_alerts_page_shows_stale_payments(client):
    _login(client)
    _, user, r = hit_paywall(client.svc)
    pid = r["messages"][-1]["data"]["payment_id"]
    client.svc.claim_payment(user, pid)
    client.svc.store.update_payment(pid, claimed_at=now() - timedelta(hours=3))
    assert "waiting over 2 hours" in client.get("/admin/alerts").text


def test_settings_page_save_and_switch(client):
    _login(client)
    page = client.get("/admin/settings").text
    assert 'value="299"' in page and UPI in page and "checked" in page
    r = client.post("/admin/settings", json={"membership_price": "0"}).json()
    assert not r["ok"] and "₹1" in r["message"]
    r = client.post("/admin/settings", json={"membership_price": "249", "membership_days": "30",
                                             "free_questions": "1"}).json()
    assert r["ok"] and r["settings"]["membership_price"] == 249 and client.svc.price == 249
    assert client.post("/admin/settings", json={"bot_enabled": False}).json()["ok"]
    assert "Guruji is <b>OFF</b>" in client.get("/admin").text
    assert client.post("/admin/settings", content=b"[1]", headers={"content-type": "application/json"}).status_code == 400


def test_chats_and_payments_have_tabs(client):
    _login(client)
    for url in ("/admin/chats", "/admin/payments"):
        assert 'class="tabbar"' in client.get(url).text
