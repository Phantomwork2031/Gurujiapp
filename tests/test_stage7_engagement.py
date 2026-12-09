"""
Keeping people engaged like a good astrologer — personal first reading,
remembering worries, a daily welcome back — without fear or pressure.
"""

from datetime import date, datetime, time, timedelta, timezone

from app.brain.conversation import Conversation, note_concern
from app.brain.guruji import GurujiBrain
from app.brain.prompt import first_reading_request, format_facts
from app.db.store import MemoryStore
from app.kundli.chart import compute_chart, transits
from app.web.service import ChatService, is_acknowledgement
from tests.test_stage3_chat import TODAY, FakeRouter, geocoder, texts

READING = "रमेश जी, आपकी चंद्र राशि कर्क है — आप सबका ख़याल रखते हैं, पर अपनी बात मन में रख लेते हैं। सही कहा न?"


def make(*replies, free=1, reading=True):
    router = FakeRouter(*replies)
    conv = Conversation(GurujiBrain(router), geocoder=geocoder, today=lambda: TODAY, smart_intake=False,
                        first_reading=reading)
    return ChatService(MemoryStore(), conv, free_questions=free, price=299), router


def walk(svc, birth="15/08/1960"):
    token, user, _ = svc.open(None)
    out = None
    for msg in ["Ramesh", birth, "subah 6 baje", "Prayagraj", "haan"]:
        out = svc.send(svc.store.user(user["id"]), msg)
    svc.last_token = token
    return svc.store.user(user["id"]), out


def test_swabhav_facts_in_prompt():
    c = compute_chart(date(1985, 8, 15), time(6, 0), 25.3, 83.0, "Asia/Kolkata")
    text = format_facts(c.to_dict(), {"name": "Ramesh"}, transits(c.moon.rashi_index))
    assert "Swabhav" in text and "andar ka swabhav" in text and "mahadasha —" in text
    assert "Devanagari" in first_reading_request(True) and "Hinglish" in first_reading_request(False)


def test_first_reading_after_kundli_is_free_and_personal():
    svc, router = make(READING, "answer 1")
    user, out = walk(svc)
    msgs = texts(out)
    assert msgs[-2] == "Dhanyavaad 🙏 Aapki kundli ban gayi." and msgs[-1] == READING
    assert user["free_used"] == 0                                    # the reading is a gift, not the free question
    assert "FIRST READING" in router.calls[0][-1]["content"]
    assert out["chips"][0].startswith("Haan, bilkul sahi")
    # "haan bilkul sahi" doesn't use the free question either; the real question does
    r = svc.send(user, "Haan, bilkul sahi 🙏")
    user = svc.store.user(user["id"])
    assert user["free_used"] == 0 and texts(r)[-1] == "answer 1"
    assert out["chips"] != svc.chips(user)                          # back to normal chips


def test_no_reading_when_ai_busy():
    svc, router = make()                                            # FakeRouter with no replies = busy
    user, out = walk(svc)
    assert "Ab poochhiye" in texts(out)[-1]


def test_thanks_after_free_question_gets_warmth_not_payment():
    svc, router = make(READING, "answer")
    user, _ = walk(svc)
    svc.send(user, "naukri kab lagegi?")
    r = svc.send(svc.store.user(user["id"]), "dhanyavaad guruji 🙏")
    assert "dhanyavaad" in texts(r)[-1] and all(m["kind"] != "pay" for m in r["messages"])
    r = svc.send(svc.store.user(user["id"]), "aur shaadi kab hogi?")
    assert "₹299" in texts(r)[-1]                                    # a real question does reach the paywall


def test_acknowledgement_words():
    assert is_acknowledgement("ji") and is_acknowledgement("हाँ, बिल्कुल सही 🙏") and is_acknowledgement("sahi kaha aapne")
    assert not is_acknowledgement("haan par naukri kab lagegi") and not is_acknowledgement("sahi hai?")


def test_concern_is_remembered():
    s = {}
    note_concern(s, "meri naukri kab lagegi")
    assert s["concern"] == "kaam"
    note_concern(s, "बेटी की शादी कब होगी")
    assert s["concern"] == "rishte"


def test_welcome_back_once_a_day():
    svc, router = make(READING, "answer")
    user, _ = walk(svc)
    svc.send(user, "naukri kab lagegi?")
    for m in svc.store.msgs:                                         # last message was 10 hours ago
        m["created_at"] = m["created_at"] - timedelta(hours=10)
    token, _, msgs = svc.open(svc.last_token)
    hello = msgs[-1]["text"]
    assert hello.startswith("Namaste Ramesh ji 🙏 Aaj Chandrama aapki rashi se") and "kaam-kaaj ki baat" in hello
    _, _, again = svc.open(token)
    assert len(again) == len(msgs)                                   # only once a day


def test_welcome_back_text_devanagari():
    c = Conversation(GurujiBrain(FakeRouter()), geocoder=geocoder, today=lambda: TODAY)
    state = {"step": "chat", "name": "सीता", "dob": "1970-01-01", "time": "06:00", "lat": 25.4, "lon": 81.8,
             "tz": "Asia/Kolkata", "deva": True, "concern": "mann"}
    text = c.welcome_back(state, datetime(2026, 12, 9, 3, 0, tzinfo=timezone.utc))
    assert text.startswith("नमस्ते सीता जी 🙏 आज चंद्रमा आपकी राशि से") and "मन थोड़ा परेशान था" in text
    assert c.welcome_back({"step": "intake"}, datetime.now(timezone.utc)) is None
