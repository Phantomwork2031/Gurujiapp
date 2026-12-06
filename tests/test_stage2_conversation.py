"""
Stage 2 tests — Guruji asks for details himself, and understands any format.
"""

from datetime import date, time

import pytest
from fastapi.testclient import TestClient

from app.brain import parsing as P
from app.brain.conversation import Conversation, new_state
from app.brain.guruji import GurujiBrain
from app.brain.llm import AllProvidersBusy, LLMResult
from app.kundli.geo import Place, PlaceNotFound

TODAY = date(2026, 12, 6)


# ================================================================ dates
@pytest.mark.parametrize("text", [
    "01/19/2000", "19/01/2000", "19-1-2000", "2000-01-19", "19012000", "19/1/00", "19.01.2000",
    "19 jan 2000", "January 19, 2000", "19 जनवरी 2000", "१९/०१/२०००", "19 janvari 2000",
    "mera janm 19 january 2000 ko hua", "19th Jan 2000",
])
def test_dates_any_format(text):
    d = P.parse_date(text, TODAY)
    assert d and d.value == date(2000, 1, 19) and not d.ambiguous


def test_ambiguous_date_offers_both():
    d = P.parse_date("05/06/2000", TODAY)
    assert d.ambiguous and d.value == date(2000, 6, 5) and d.alternative == date(2000, 5, 6)


@pytest.mark.parametrize("text", ["31/02/2000", "hello", "01/01/2999", "15 august"])
def test_bad_dates(text):
    assert P.parse_date(text, TODAY) is None


# ================================================================ times
@pytest.mark.parametrize("text, expected", [
    ("18:30", time(18, 30)), ("6:30 pm", time(18, 30)), ("subah 6 baje", time(6, 0)),
    ("शाम 7 बजे", time(19, 0)), ("raat 11", time(23, 0)), ("raat 2 baje", time(2, 0)),
    ("paune 8 shaam", time(19, 45)), ("dhai baje dopahar", time(14, 30)), ("10 am", time(10, 0)),
    ("12 baje raat", time(0, 0)), ("dopahar 12:15", time(12, 15)), ("सुबह ५:४५", time(5, 45)),
])
def test_times(text, expected):
    pt = P.parse_time(text)
    assert pt.value == expected and not pt.needs_period


@pytest.mark.parametrize("text", ["6:30", "साढ़े 6", "sawa 7 baje", "7"])
def test_times_needing_subah_or_shaam(text):
    assert P.parse_time(text).needs_period


@pytest.mark.parametrize("text", ["pata nahi", "पता नहीं", "yaad nahi", "nahi pata", "don't know"])
def test_unknown_time(text):
    assert P.parse_time(text).unknown


def test_period_answer():
    assert P.apply_period_answer(time(6, 30), "shaam") == time(18, 30)
    assert P.apply_period_answer(time(6, 30), "सुबह") == time(6, 30)
    assert P.apply_period_answer(time(6, 30), "pata nahi") is None


# ================================================================ names / yes-no
@pytest.mark.parametrize("text, name", [
    ("Ramesh", "Ramesh"), ("mera naam anshika hai", "Anshika"), ("मेरा नाम सीता है", "सीता"),
    ("I am Rahul Kumar", "Rahul Kumar"), ("main priya hoon", "Priya"), ("Anshika ji", "Anshika"),
])
def test_names(text, name):
    assert P.extract_name(text) == name


@pytest.mark.parametrize("text", ["namaste", "Radhe Radhe", "नमस्ते गुरुजी", "hello sir", "meri shaadi kab hogi?"])
def test_not_names(text):
    assert P.extract_name(text) is None


@pytest.mark.parametrize("text, answer", [("haan", True), ("हाँ जी", True), ("sahi hai 🙏", True),
                                          ("nahi galat hai", False), ("नहीं", False), ("shayad", None)])
def test_yes_no(text, answer):
    assert P.yes_no(text) is answer


# ================================================================ conversation
class FakeRouter:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def chat(self, messages, paid_member=False, **kw):
        self.calls.append(messages)
        if not self.replies:
            raise AllProvidersBusy("none")
        return LLMResult(self.replies.pop(0), "fake", "fake-1", 5, 5, 0.1)

    def explain_busy(self, paid_member=False):
        return "No AI key found. Add GEMINI_API_KEY in Render → Environment."


PRAYAGRAJ = Place("Prayagraj", "Prayagraj, Prayagraj Tahsil, Uttar Pradesh, 211001, India",
                  25.4358, 81.8463, "Asia/Kolkata")


def fake_geocoder(q):
    if "nowhere" in q.lower():
        raise PlaceNotFound(q)
    return PRAYAGRAJ


def convo(*replies):
    router = FakeRouter(*replies)
    return Conversation(GurujiBrain(router), geocoder=fake_geocoder, today=lambda: TODAY), router


def run(c, messages, state=None):
    state = state or new_state()
    turn = None
    for m in messages:
        turn = c.handle(state, m)
        state = turn.state
    return turn


def test_full_conversation_in_hindi():
    c, router = convo("नमस्ते अंशिका जी 🙏 आपका समय अच्छा है।")
    turn = run(c, ["नमस्ते", "मेरा नाम अंशिका है", "19/01/2000", "सुबह 6:30 बजे", "प्रयागराज", "हाँ"])
    assert turn.state["step"] == "chat"
    assert "कुंडली बन गई" in turn.replies[0]
    turn = c.handle(turn.state, "मेरा आने वाला समय कैसा है?")
    assert turn.replies == ["नमस्ते अंशिका जी 🙏 आपका समय अच्छा है।"]
    facts = router.calls[0][0]["content"]
    assert "अंशिका" in facts and "Lagna" in facts and "mahadasha" in facts
    assert turn.state["history"][-1]["role"] == "assistant"


def test_each_step_asks_the_next_question():
    c, _ = convo()
    s = new_state()
    t = c.handle(s, "Radhe Radhe"); assert "naam" in t.replies[0] and t.state["step"] == "name"
    t = c.handle(t.state, "Anshika"); assert "Anshika" in t.replies[0] and t.state["step"] == "dob"
    t = c.handle(t.state, "01/19/2000"); assert "19 January 2000" in t.replies[0] and t.state["step"] == "time"
    t = c.handle(t.state, "6:30"); assert t.state["step"] == "time_period"
    t = c.handle(t.state, "shaam"); assert t.state["time"] == "18:30" and t.state["step"] == "place"
    t = c.handle(t.state, "nowhere land"); assert t.state["step"] == "place"
    t = c.handle(t.state, "Prayagraj UP")
    assert t.state["step"] == "confirm"
    assert "Prayagraj, Uttar Pradesh" in t.replies[0] and "shaam 6:30" in t.replies[0]


def test_date_and_time_in_one_message():
    c, _ = convo()
    t = run(c, ["Ramesh", "19 jan 2000 subah 6 baje"])
    assert t.state["dob"] == "2000-01-19" and t.state["time"] == "06:00" and t.state["step"] == "place"


def test_ambiguous_date_is_confirmed():
    c, _ = convo()
    t = run(c, ["Ramesh", "05/06/1980"])
    assert t.state["step"] == "dob_which" and "5 June 1980" in t.replies[0] and "6 May 1980" in t.replies[0]
    t = c.handle(t.state, "2")
    assert t.state["dob"] == "1980-05-06" and t.state["step"] == "time"


def test_unknown_time_skips_to_place():
    c, _ = convo("ok")
    t = run(c, ["Ramesh", "15 aug 1960", "pata nahi", "Prayagraj"])
    assert t.state["time_unknown"] and "samay pata nahi" in t.replies[0]


def test_no_at_confirm_restarts_details():
    c, _ = convo()
    t = run(c, ["Ramesh", "15 aug 1960", "subah 6 baje", "Prayagraj", "nahi"])
    assert t.state["step"] == "dob" and "dob" not in t.state and t.state["name"] == "Ramesh"


def test_early_question_is_remembered_and_answered():
    c, router = convo("Shaadi ke yog achhe hain 🙏")
    t = run(c, ["meri shaadi kab hogi?", "Priya", "10/10/1998", "subah 7 baje", "Prayagraj", "haan"])
    assert len(t.replies) == 2 and "sawaal par aate hain" in t.replies[0]
    assert t.replies[1] == "Shaadi ke yog achhe hain 🙏"
    assert router.calls[0][-1]["content"].startswith("meri shaadi kab hogi?")


def test_crisis_at_any_step_pauses():
    c, router = convo("x")
    t = run(c, ["Ramesh", "mujhe ab jeena nahi hai"])
    assert t.pause_chat and t.alert_owner and "14416" in t.replies[0]
    assert router.calls == []
    t2 = c.handle(t.state, "hello?")
    assert t2.replies == [] and t2.pause_chat


def test_minor_from_birth_date():
    c, _ = convo("ok")
    t = run(c, ["Riya", "10/10/2012", "subah 7 baje", "Prayagraj", "haan"])
    assert t.state["is_minor"] and t.is_minor


def test_busy_explains_reason_to_owner():
    c, _ = convo()  # no replies -> busy
    t = run(c, ["Ramesh", "15 aug 1960", "subah 6 baje", "Prayagraj", "haan", "naukri kab lagegi"])
    assert t.queued and "dhyaan" in t.replies[0]
    assert "GEMINI_API_KEY" in t.detail
    assert t.state["queued_question"] == "naukri kab lagegi"


# ================================================================ admin page
def test_admin_chat_page(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "correct-horse-battery")
    from app.config import get_settings
    get_settings.cache_clear()
    from app.admin import guruji_page
    from app.main import app

    c, router = convo("नमस्ते 🙏 समय अच्छा है।")
    monkeypatch.setattr(guruji_page, "_conversation", c)
    client = TestClient(app)
    auth = ("admin", "correct-horse-battery")

    assert client.get("/admin/guruji").status_code == 401
    page = client.get("/admin/guruji", auth=auth).text
    assert "गुरुजी" in page and 'id="name"' not in page     # no form boxes any more

    state = {"step": "name", "history": []}
    for msg in ["मेरा नाम अंशिका है", "19/01/2000", "सुबह 6 बजे", "प्रयागराज", "हाँ", "मेरा समय कैसा है?"]:
        d = client.post("/admin/guruji/api", auth=auth, json={"state": state, "message": msg}).json()
        state = d["state"]
    assert d["replies"] == ["नमस्ते 🙏 समय अच्छा है।"] and d["provider"] == "fake"
    get_settings.cache_clear()
