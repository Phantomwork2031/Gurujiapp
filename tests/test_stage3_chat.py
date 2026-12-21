"""
Stage 3 — the chat website: service rules and the public API.
AI and map lookups are faked; the store is in-memory (Postgres is covered
by test_stage3_store.py).
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.brain.conversation import Conversation
from app.brain.guruji import GurujiBrain
from app.brain.llm import AllProvidersBusy, LLMResult
from app.db.store import MemoryStore, now
from app.kundli.geo import Place, PlaceNotFound
from app.web.service import ChatService

TODAY = date(2026, 12, 6)
PRAYAGRAJ = Place("Prayagraj", "Prayagraj, Uttar Pradesh, India", 25.4358, 81.8463, "Asia/Kolkata")


class FakeRouter:
    """Answers astrology questions with scripted text; raises busy when the script runs out."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def chat(self, messages, paid_member=False, **kw):
        self.calls.append(messages)
        if not self.replies:
            raise AllProvidersBusy("none")
        return LLMResult(self.replies.pop(0), "fake", "fake-1", 5, 5, 0.1)

    def explain_busy(self, paid_member=False):
        return "busy (test)"

    def status(self):
        return []


def geocoder(q):
    if "nowhere" in q.lower():
        raise PlaceNotFound(q)
    return PRAYAGRAJ


def make(*replies, free=1):
    router = FakeRouter(*replies)
    conv = Conversation(GurujiBrain(router), geocoder=geocoder, today=lambda: TODAY, smart_intake=False)
    svc = ChatService(MemoryStore(), conv, free_questions=free, price=299)
    return svc, router


def ready_user(svc, birth="15/08/1960"):
    """Walk a new person through the details (rule-based backup flow, no AI needed)."""
    token, user, _ = svc.open(None)
    for msg in ["Ramesh", birth, "subah 6 baje", "Prayagraj", "haan"]:
        svc.send(user, msg)
    return token, svc.store.user(user["id"])


def texts(result):
    return [m["text"] for m in result["messages"]]


# ------------------------------------------------------------------ basics
def test_open_creates_and_resumes():
    svc, _ = make()
    token, user, msgs = svc.open(None)
    assert msgs[0]["role"] == "guruji" and "गुरुजी" in msgs[0]["text"]
    token2, user2, msgs2 = svc.open(token)
    assert token2 == token and user2["id"] == user["id"] and len(msgs2) == 1
    assert svc.store.users[user["id"]]["token_hash"] != token   # only the fingerprint is stored


def test_full_flow_then_free_question_then_paywall():
    svc, router = make("आपका समय अच्छा है 🙏")
    token, user = ready_user(svc)
    assert user["name"] == "Ramesh" and user["dob"] == date(1960, 8, 15) and user["state"]["step"] == "chat"

    r = svc.send(user, "मेरा आने वाला समय कैसा है?")
    assert texts(r)[-1] == "आपका समय अच्छा है 🙏"
    assert svc.store.user(user["id"])["free_used"] == 1

    r = svc.send(svc.store.user(user["id"]), "aur shaadi?")
    assert "₹299" in texts(r)[-1] and len(router.calls) == 1     # no AI call for the paywall
    assert r["chips"] == []


def test_member_keeps_chatting():
    svc, _ = make("one", "two")
    _, user = ready_user(svc)
    svc.send(user, "q1")
    svc.set_member_days(user["id"], 30)
    r = svc.send(svc.store.user(user["id"]), "q2")
    assert texts(r)[-1] == "two"


def test_minor_never_gets_membership_offer():
    svc, _ = make("ok")
    _, user = ready_user(svc, birth="10/10/2012")
    assert user["is_minor"]
    svc.send(user, "q1")
    r = svc.send(svc.store.user(user["id"]), "q2")
    assert "₹" not in texts(r)[-1] and "माता-पिता" in texts(r)[-1] or "mata-pita" in texts(r)[-1]


def test_crisis_pauses_alerts_and_bypasses_paywall():
    svc, router = make("ok")
    _, user = ready_user(svc)
    svc.send(user, "q1")                                   # free question used
    r = svc.send(svc.store.user(user["id"]), "मुझे अब जीना नहीं है")
    assert "14416" in texts(r)[-1]
    u = svc.store.user(user["id"])
    assert u["paused"] and u["paused_reason"] == "crisis"
    assert svc.store.alerts(user["id"])[0]["kind"] == "crisis"
    r = svc.send(u, "hello?")                               # paused: message kept, no reply
    assert texts(r) == ["hello?"]


def test_owner_takeover_and_resume():
    svc, _ = make("ok")
    _, user = ready_user(svc)
    svc.set_paused(user["id"], True)
    svc.owner_reply(user["id"], "मैं देख रहा हूँ 🙏")
    r = svc.poll(svc.store.user(user["id"]), after_id=0)
    assert r["messages"][-1]["text"] == "मैं देख रहा हूँ 🙏" and r["messages"][-1]["from"] == "guruji"
    svc.set_paused(user["id"], False)
    assert not svc.store.user(user["id"])["paused"]


def test_resume_after_crisis_continues_chat():
    svc, _ = make("ok")
    _, user = ready_user(svc)
    svc.send(user, "jeena nahi hai mujhe")
    assert svc.store.user(user["id"])["state"]["step"] == "paused"
    svc.set_paused(user["id"], False)
    u = svc.store.user(user["id"])
    assert u["state"]["step"] == "chat" and svc.store.alerts(user["id"]) == []


def test_busy_ai_then_background_retry_answers():
    svc, router = make()                                    # no replies -> busy
    _, user = ready_user(svc)
    r = svc.send(user, "naukri kab lagegi?")
    assert r["messages"][0]["pending"] and r["waiting"]
    assert svc.store.user(user["id"])["free_used"] == 0     # not counted while unanswered
    router.replies.append("Naukri ke yog agle saal 🙏")
    assert svc.retry_queued() == 1
    msgs = svc.store.messages(user["id"])
    assert msgs[-1]["text"] == "Naukri ke yog agle saal 🙏" and all(m["status"] == "ok" for m in msgs)
    assert svc.store.user(user["id"])["free_used"] == 1
    assert svc.retry_queued() == 0


def test_delete_my_data():
    svc, _ = make()
    token, user = ready_user(svc)
    r = svc.send(user, "मेरी जानकारी मिटा दो")
    assert "हाँ या नहीं" in texts(r)[-1] and r["chips"] == ["हाँ", "नहीं"]
    r = svc.send(svc.store.user(user["id"]), "हाँ")
    assert r["deleted"] and svc.store.user(user["id"]) is None and svc.user_for(token) is None


def test_delete_can_be_cancelled():
    svc, _ = make()
    _, user = ready_user(svc)
    svc.send(user, "mera data delete karo")
    r = svc.send(svc.store.user(user["id"]), "nahi")
    assert "surakshit" in texts(r)[-1] and svc.store.user(user["id"]) is not None


def test_rate_limit():
    svc, _ = make()
    token, user, _ = svc.open(None)
    for i in range(40):
        svc.store.add_message(user["id"], "user", f"m{i}")
    r = svc.send(user, "one more")
    assert "rukiye" in texts(r)[-1].lower() or "रुकिए" in texts(r)[-1]


def test_chips_follow_the_conversation():
    svc, _ = make()
    token, user, _ = svc.open(None)
    svc.send(user, "Ramesh")
    r = svc.send(svc.store.user(user["id"]), "15/08/1960")
    assert r["chips"] == ["pata nahi"]
    r = svc.send(svc.store.user(user["id"]), "6:30")
    assert r["chips"] == ["subah", "dopahar", "shaam", "raat"]


def test_places_are_cached_in_the_store():
    svc, _ = make()
    calls = []

    def counting(q):
        calls.append(q)
        return PRAYAGRAJ

    import app.web.service as service_mod
    orig = service_mod.geocode
    service_mod.geocode = counting
    try:
        svc.conversation.geocoder = svc._cached_geocode
        svc._cached_geocode("Prayagraj")
        svc._cached_geocode("  prayagraj ")
        assert len(calls) == 1
    finally:
        service_mod.geocode = orig


# ------------------------------------------------------------------ web API
@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "correct-horse-battery")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from app.config import get_settings
    get_settings.cache_clear()
    from app.main import app
    import app.web.chat as chat_mod
    chat_mod._new_chats.clear()
    with TestClient(app) as c:
        svc, router = make("नमस्ते 🙏 समय अच्छा है।")
        app.state.chat = svc
        c.svc, c.router = svc, router
        yield c
    get_settings.cache_clear()


def test_page_is_mobile_chat(client):
    page = client.get("/chat").text
    assert "गुरुजी" in page and 'name="viewport"' in page and "/api/send" in page


def test_api_flow(client):
    d = client.post("/api/open", json={}).json()
    token = d["token"]
    assert d["messages"][0]["from"] == "guruji"
    h = {"X-Guruji-Token": token}
    for msg in ["Ramesh", "15/08/1960", "subah 6 baje", "Prayagraj", "haan"]:
        r = client.post("/api/send", json={"text": msg}, headers=h)
        assert r.status_code == 200
    r = client.post("/api/send", json={"text": "मेरा समय कैसा है?"}, headers=h).json()
    assert r["messages"][-1]["text"] == "नमस्ते 🙏 समय अच्छा है।"
    last = r["messages"][-1]["id"]
    assert client.get(f"/api/poll?after={last}", headers=h).json()["messages"] == []
    # same browser comes back later (cookie only, no header) -> same chat
    again = client.post("/api/open", json={}).json()
    assert again["token"] == token and len(again["messages"]) > 5


def test_api_rejects_unknown_token(client):
    r = client.post("/api/send", json={"text": "hi"}, headers={"X-Guruji-Token": "made-up"})
    assert r.status_code == 401


def test_api_new_chat_flood_limit(client):
    import app.web.chat as chat_mod
    chat_mod._new_chats.clear()
    codes = []
    for _ in range(22):
        client.cookies.clear()
        codes.append(client.post("/api/open", json={}).status_code)
    assert codes.count(200) == 20 and codes[-1] == 429


def test_admin_chats_and_takeover(client):
    auth = ("admin", "correct-horse-battery")
    token = client.post("/api/open", json={}).json()["token"]
    client.post("/api/send", json={"text": "Ramesh"}, headers={"X-Guruji-Token": token})
    assert client.get("/admin/chats").status_code == 401
    listing = client.get("/admin/chats", auth=auth).text
    assert "Ramesh" in listing
    uid = client.svc.user_for(token)["id"]
    page = client.get(f"/admin/chats/{uid}", auth=auth).text
    assert "Pause Guruji" in page
    assert client.post(f"/admin/chats/{uid}/action", auth=auth, json={"kind": "reply", "text": "मैं हूँ 🙏"}).json()["ok"]
    assert client.svc.store.user(uid)["paused"]
    polled = client.get("/api/poll?after=0", headers={"X-Guruji-Token": token}).json()["messages"]
    assert polled[-1]["text"] == "मैं हूँ 🙏"
    client.post(f"/admin/chats/{uid}/action", auth=auth, json={"kind": "member"})
    assert client.svc.store.user(uid)["member_until"] > now() + timedelta(days=29)
    assert client.post(f"/admin/chats/{uid}/action", auth=auth, json={"kind": "hack"}).status_code == 422


def test_about_page_has_privacy_helpline_and_source(client):
    page = client.get("/about").text
    assert "14416" in page and "मिटाएँ" in page and "github.com/Phantomwork2031/Gurujiapp" in page


def test_chat_menu_has_about_not_source(client):
    page = client.get("/chat").text
    assert 'href="/about"' in page and "Source code" not in page
