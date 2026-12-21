"""
The first minute in the chat: instant free rashifal + one-tap kundli start, and the
Home-page "where people stop" funnel.
"""

from datetime import datetime, timezone

from app.web import hooks
from tests.test_stage3_store import store  # noqa: F401  (memory + Postgres fixture)
from tests.test_stage7_engagement import make, walk


def _seed_reel(st, rashi=0, text="आज मेष राशि के लिए काम में अच्छे संकेत हैं, हनुमान जी को प्रणाम करें।"):
    day = hooks.today_ist()
    st.reel_save({"day": day, "rashi": rashi, "name_hi": "मेष", "text": text, "source": "ai:test", "colour": "लाल",
                  "number": 9, "caption_fb": "c", "caption_ig": "c", "video_fb": "u", "video_ig": "u",
                  "post_at": datetime.now(timezone.utc)})


def test_start_buttons_then_free_rashifal_then_kundli():
    svc, router = make()
    _seed_reel(svc.store)
    _, user, msgs = svc.open(None)
    assert msgs[-1]["text"].endswith("आपका नाम क्या है?")          # the greeting is unchanged
    assert svc.chips(user) == [hooks.START_RASHIFAL, hooks.START_KUNDLI]

    out = svc.send(svc.store.user(user["id"]), hooks.START_RASHIFAL)
    assert out["messages"][-1]["text"] == hooks.t("pick", True)
    assert out["chips"] == hooks.CHIPS["pick"] and len(out["chips"]) == 13

    out = svc.send(svc.store.user(user["id"]), "मेष")
    reading, nudge = out["messages"][-2]["text"], out["messages"][-1]["text"]
    assert "मेष राशि · आज का राशिफल" in reading and "हनुमान जी" in reading and "लाल" in reading and "9" in reading
    assert "पहली रीडिंग बिल्कुल फ्री" in nudge and "मेष" in nudge
    assert out["chips"] == [hooks.YES_KUNDLI, hooks.OTHER_RASHI]
    u = svc.store.user(user["id"])
    assert u["state"]["rashi_seen"] == 0 and u["free_used"] == 0 and router.calls == []   # no AI, nothing used up

    out = svc.send(u, hooks.OTHER_RASHI)
    out = svc.send(svc.store.user(user["id"]), "kumbh rashi")         # typed, no reel made: safe fallback line
    assert "कुंभ राशि · आज का राशिफल" in out["messages"][-2]["text"]
    assert svc.store.user(user["id"])["state"]["rashi_seen"] == 10

    out = svc.send(svc.store.user(user["id"]), hooks.YES_KUNDLI)
    assert "आपका नाम क्या है?" in out["messages"][-1]["text"] and out["chips"] == []

    out = svc.send(svc.store.user(user["id"]), "Ramesh")             # the usual intake carries on
    u = svc.store.user(user["id"])
    assert u["state"]["name"] == "Ramesh" and u["state"]["step"] == "dob"


def test_typing_a_name_straight_away_still_works():
    svc, _ = make()
    u, _ = walk(svc)
    assert u["state"]["step"] == "chat" and u["name"] == "Ramesh"


def test_name_after_pick_is_not_mistaken_for_a_rashi():
    svc, _ = make()
    _, user, _ = svc.open(None)
    svc.send(svc.store.user(user["id"]), "aaj ka rashifal")
    svc.send(svc.store.user(user["id"]), "Ramesh Kumar Sharma")      # not a rashi: treated as their name
    u = svc.store.user(user["id"])
    assert u["state"]["name"] and "pick_rashi" not in u["state"]


def test_no_rashi_goes_to_kundli():
    svc, _ = make()
    _, user, _ = svc.open(None)
    svc.send(svc.store.user(user["id"]), hooks.START_RASHIFAL)
    out = svc.send(svc.store.user(user["id"]), hooks.NO_RASHI)
    assert "जन्म तारीख से मैं आपकी राशि" in out["messages"][-1]["text"] and out["chips"] == []


def test_buttons_only_before_the_name():
    svc, _ = make()
    u, _ = walk(svc)
    assert hooks.START_RASHIFAL not in svc.chips(u)
    assert hooks.intent("Mera rashifal kaisa hai?") == "rashifal"     # but in chat it's a normal question


def test_rashi_matching():
    assert hooks.match_rashi("मेष") == 0 and hooks.match_rashi("Meri rashi Simha hai") == 4
    assert hooks.match_rashi("vrishchik") == 7 and hooks.match_rashi("कुम्भ") == 10
    assert hooks.match_rashi("Ramesh") is None and hooks.match_rashi("tula meena singh rathore") is None
    assert hooks.intent("राशि नहीं पता 🤔") == "no_rashi" and hooks.intent("📜 मेरी कुंडली देखिए") == "kundli"
    assert hooks.intent("Ramesh") is None


def test_funnel_counts(store):  # noqa: F811
    from app.brain.conversation import new_state
    a = store.create_user("a")
    store.update_user(a["id"], state=new_state())
    b = store.create_user("b")
    store.add_message(b["id"], "user", "मेष")
    store.update_user(b["id"], state={"step": "name", "rashi_seen": 0})
    c = store.create_user("c")
    store.add_message(c["id"], "user", "Ramesh")
    store.update_user(c["id"], name="Ramesh", state={"step": "chat", "name": "Ramesh", "dob": "1990-01-01"},
                      free_used=1)
    store.create_payment(c["id"], 29937, days=30)
    f = store.funnel(7)
    assert f == {"opened": 3, "typed": 2, "rashifal": 1, "named": 1, "birth": 1, "reading": 1, "asked": 1,
                 "pay_card": 1, "paid": 0}


def test_home_page_shows_funnel():
    from app.admin.home_page import funnel_table
    from app.db.store import MemoryStore
    s = MemoryStore()
    s.create_user("x")
    html = funnel_table(s)
    assert "WHERE PEOPLE STOP" in html and "Opened the chat" in html and "Paid" in html
