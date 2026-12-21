"""
Stage 3 — the database layer. The same tests run against the in-memory store
and, when TEST_DATABASE_URL is set (GitHub Actions starts a real Postgres),
against Postgres too.
"""

import os
from datetime import date, time, timedelta

import pytest

from app.db.store import MemoryStore, PgStore, hash_token, member_active, now

PG_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(params=["memory", "postgres"])
def store(request):
    if request.param == "memory":
        yield MemoryStore()
        return
    if not PG_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    import psycopg
    with psycopg.connect(PG_URL, autocommit=True) as c:
        c.execute("drop table if exists orders, reel_videos, link_clicks, reels, settings, payments, messages, alerts, geocode_cache, users cascade")
    s = PgStore(PG_URL, max_size=2)
    s.init()
    s.init()          # running the schema twice must be harmless
    yield s
    s.close()


def test_users_roundtrip(store):
    u = store.create_user(hash_token("abc"))
    assert store.user_by_token(hash_token("abc"))["id"] == u["id"]
    assert store.user_by_token(hash_token("nope")) is None
    store.update_user(u["id"], name="Raj", dob=date(2000, 1, 19), birth_time=time(6, 30),
                      place="Prayagraj", state={"step": "chat", "history": [{"role": "user", "content": "हिंदी"}]},
                      free_used=1, is_minor=False)
    got = store.user(u["id"])
    assert got["name"] == "Raj" and got["dob"] == date(2000, 1, 19) and got["birth_time"] == time(6, 30)
    assert got["state"]["history"][0]["content"] == "हिंदी" and got["free_used"] == 1
    with pytest.raises(ValueError):
        store.update_user(u["id"], token_hash="hack")


def test_messages_and_polling(store):
    u = store.create_user(hash_token("t"))
    m1 = store.add_message(u["id"], "user", "namaste")
    m2 = store.add_message(u["id"], "guruji", "नमस्ते 🙏", flags=["x"], provider="gemini", model="m", tokens=10, seconds=1.5)
    assert [m["id"] for m in store.messages(u["id"])] == [m1["id"], m2["id"]]
    assert [m["text"] for m in store.messages(u["id"], after_id=m1["id"])] == ["नमस्ते 🙏"]
    assert store.messages(u["id"])[1]["flags"] == ["x"]
    store.set_message_status(m1["id"], "queued")
    assert store.messages(u["id"])[0]["status"] == "queued"
    assert store.count_user_messages_since(u["id"], now() - timedelta(minutes=5)) == 1


def test_list_users_and_alerts(store):
    a = store.create_user(hash_token("a"))
    b = store.create_user(hash_token("b"))
    store.add_message(a["id"], "user", "first")
    store.add_message(b["id"], "user", "latest")
    store.add_alert(b["id"], "crisis", "जीना नहीं")
    rows = store.list_users()
    assert rows[0]["id"] == b["id"] and rows[0]["last_text"] == "latest" and rows[0]["open_alerts"] == 1
    assert len(store.alerts()) == 1
    store.resolve_alerts(b["id"])
    assert store.alerts() == []


def test_queued_and_delete(store):
    u = store.create_user(hash_token("q"))
    store.update_user(u["id"], state={"queued_question": "naukri?"})
    assert [x["id"] for x in store.users_with_queued()] == [u["id"]]
    store.update_user(u["id"], paused=True)
    assert store.users_with_queued() == []
    store.add_message(u["id"], "user", "x")
    store.add_alert(u["id"], "crisis", "")
    store.delete_user(u["id"])
    assert store.user(u["id"]) is None and store.messages(u["id"]) == [] and store.alerts() == []


def test_geocode_cache(store):
    assert store.geocode_get("varanasi") is None
    store.geocode_put("varanasi", "Varanasi, Uttar Pradesh, India", 25.3, 82.9, "Asia/Kolkata")
    store.geocode_put("varanasi", "dupe", 0, 0, "UTC")   # first one wins
    assert store.geocode_get("varanasi")["display_name"].startswith("Varanasi")


def test_member_active():
    assert not member_active({"member_until": None})
    assert member_active({"member_until": now() + timedelta(days=1)})
    assert not member_active({"member_until": now() - timedelta(days=1)})


def test_payments(store):
    u = store.create_user(hash_token("p"))
    store.update_user(u["id"], name="Raj")
    pay = store.create_payment(u["id"], 29937)
    assert pay["status"] == "pending" and store.open_payment(u["id"])["id"] == pay["id"]
    assert 29937 in store.open_amounts_since(now() - timedelta(days=1))
    store.update_payment(pay["id"], status="claimed", claimed_at=now(), utr="123456789012")
    rows = store.payments(("claimed",))
    assert rows[0]["name"] == "Raj" and rows[0]["utr"] == "123456789012"
    store.update_payment(pay["id"], status="approved", decided_at=now())
    assert store.open_payment(u["id"]) is None and store.payments(("claimed",)) == []
    assert store.payments(user_id=u["id"])[0]["status"] == "approved"
    with pytest.raises(ValueError):
        store.update_payment(pay["id"], amount_paise=1)


def test_message_kind_and_data(store):
    u = store.create_user(hash_token("k"))
    m = store.add_message(u["id"], "guruji", "pay", kind="pay", data={"payment_id": 7, "amount": "299.37"})
    got = store.messages(u["id"])[0]
    assert got["kind"] == "pay" and got["data"]["amount"] == "299.37" and m["id"] == got["id"]


def test_settings(store):
    assert store.get_settings() == {}
    store.set_setting("membership_price", 199)
    store.set_setting("bot_enabled", False)
    store.set_setting("membership_price", 249)
    assert store.get_settings() == {"membership_price": 249, "bot_enabled": False}


def test_stats_and_alerts_panel(store):
    u = store.create_user(hash_token("s"))
    store.update_user(u["id"], name="Sita", member_until=now() + timedelta(days=10))
    store.add_message(u["id"], "user", "q")
    store.add_message(u["id"], "guruji", "a", provider="gemini", model="m", tokens=120)
    store.add_message(u["id"], "guruji", "b", provider="groq", model="m", tokens=80)
    pay = store.create_payment(u["id"], 29937)
    store.update_payment(pay["id"], status="approved", decided_at=now())
    store.add_alert(u["id"], "refund", "paise wapas")
    s = store.stats(days=7)
    assert s["users_total"] == 1 and s["members_active"] == 1 and s["revenue_total_paise"] == 29937
    today = s["days"][-1]
    assert len(s["days"]) == 7 and today["new_users"] == 1 and today["ai_replies"] == 2 and today["tokens"] == 200
    assert today["revenue_paise"] == 29937
    assert {p["provider"]: p["tokens"] for p in s["providers"]} == {"gemini": 120, "groq": 80}
    rows = store.alerts_with_names()
    assert rows[0]["name"] == "Sita" and rows[0]["kind"] == "refund"
    store.resolve_alert(rows[0]["id"])
    assert store.alerts_with_names() == []
