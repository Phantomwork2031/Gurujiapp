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


def convo(*replies, smart=False):
    """smart=False tests the rule-based backup mode; smart=True the AI-led intake."""
    router = FakeRouter(*replies)
    return Conversation(GurujiBrain(router), geocoder=fake_geocoder, today=lambda: TODAY,
                        smart_intake=smart), router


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
    assert t.state["time_unknown"] and "(samay pata nahi)" in t.replies[0]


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

    c, router = convo("नमस्ते 🙏 समय अच्छा है।")   # AI busy for intake -> backup flow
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



# ================================================================ smart (AI-led) intake
import json as _json


def J(reply, **fields):
    base = {"reply": reply, "name": None, "birth_date": None, "birth_time": None, "time_unknown": False,
            "time_needs_period": False, "place": None, "question": None}
    base.update(fields)
    return _json.dumps(base, ensure_ascii=False)


def test_smart_intake_feels_natural_and_completes():
    c, router = convo(
        J("Raj ji, aapse milkar achha laga 🙏 Aapka janm kab hua tha?", name="Raj"),
        J("Achha, 8 January 2000. Samay yaad hai?", name="Raj", birth_date="2000-01-08"),
        J("Koi baat nahi ji. Kis shehar mein janm hua?", name="Raj", birth_date="2000-01-08", time_unknown=True),
        J("Varanasi, badhiya!", name="Raj", birth_date="2000-01-08", time_unknown=True,
          place="Varanasi, Uttar Pradesh"),
        smart=True)
    s = new_state()
    t = c.handle(s, "raj"); assert "milkar achha laga" in t.replies[0] and t.state["name"] == "Raj"
    t = c.handle(t.state, "01 mahina 8va 2000"); assert t.state["dob"] == "2000-01-08"
    t = c.handle(t.state, "pata nahi"); assert t.state["time_unknown"]
    t = c.handle(t.state, "varanasi zila pata nahi")
    assert t.state["step"] == "chat" and "kundli dekh li" in t.replies[0]
    assert "intake_log" not in t.state
    assert router.calls[0][0]["content"].startswith("You are \"Guruji\"")


def test_smart_intake_rejects_invented_date():
    c, _ = convo(J("Aapka naam?", birth_date="1990-05-05"), smart=True)
    t = c.handle(new_state(), "namaste guruji")
    assert "dob" not in t.state and "intake:date_rejected" in t.flags


def test_our_parser_wins_over_ai_for_clear_dates():
    c, _ = convo(J("Theek hai", name="Raj", birth_date="2000-01-01"), smart=True)
    t = c.handle({"step": "intake", "history": [], "name": "Raj"}, "19/01/2000")
    assert t.state["dob"] == "2000-01-19" and "intake:date_from_parser" in t.flags


def test_smart_intake_place_not_found_is_natural():
    c, _ = convo(J("Achha!", place="Nowhere Gaon"), smart=True)
    t = c.handle({"step": "intake", "history": [], "name": "Raj", "dob": "2000-01-19", "time_unknown": True},
                 "nowhere gaon")
    assert "nahi mila" in t.replies[0] and t.state.get("lat") is None


def test_smart_intake_answers_early_question_at_the_end():
    c, router = convo(
        J("Zaroor bataunga 🙏 Pehle aapka naam?", question="meri shaadi kab hogi?"),
        J("Shukriya ji", name="Priya", birth_date="1998-10-10", birth_time="07:00",
          place="Prayagraj", question="meri shaadi kab hogi?"),
        "Shaadi ke yog achhe lagte hain 🙏",
        smart=True)
    t = c.handle(new_state(), "meri shaadi kab hogi?")
    t = c.handle(t.state, "Priya, 10/10/1998 subah 7 baje Prayagraj")
    assert t.state["step"] == "chat" and len(t.replies) == 2
    assert "kundli dekh li" in t.replies[0] and t.replies[1].startswith("Shaadi ke yog")


def test_smart_intake_falls_back_when_ai_busy():
    c, _ = convo(smart=True)   # no AI replies -> busy
    t = c.handle(new_state(), "Ramesh")
    assert t.state["name"] == "Ramesh" and "janm tithi" in t.replies[0]


def test_smart_intake_bad_json_falls_back():
    c, _ = convo("sorry I can't do JSON", smart=True)
    t = c.handle(new_state(), "Ramesh")
    assert t.state["name"] == "Ramesh"


def test_correction_during_chat():
    c, _ = convo(J("Theek kiya", birth_date="2000-01-20"), smart=True)
    state = {"step": "chat", "history": [], "name": "Raj", "dob": "2000-01-19", "time_unknown": True,
             "place": "Prayagraj, Uttar Pradesh", "lat": 25.4, "lon": 81.8, "tz": "Asia/Kolkata"}
    t = c.handle(state, "meri date galat hai, 20/01/2000 hai")
    assert t.state["dob"] == "2000-01-20" and t.state["step"] == "chat" and "20 January 2000" in t.replies[0]


def test_unsafe_intake_reply_is_replaced():
    c, _ = convo(J("Aapko pukhraj pehnna chahiye. Naam?"), smart=True)
    t = c.handle(new_state(), "hello")
    assert "pukhraj" not in t.replies[0].lower()


@pytest.mark.parametrize("text, first", [
    ("varanasi zila pata nahi", "varanasi"), ("mera janm Ballia ke paas ek gaon mein hua", "Ballia"),
    ("वाराणसी ज़िला", "वाराणसी"), ("मेरा जन्म बलिया में हुआ", "बलिया"), ("Mumbai mein", "Mumbai"),
])
def test_place_cleanup(text, first):
    assert P.place_candidates(text)[0] == first


def test_backup_place_step_uses_cleanup():
    seen = []

    def geocoder(q):
        seen.append(q)
        if q != "varanasi":
            raise PlaceNotFound(q)
        return PRAYAGRAJ

    c = Conversation(GurujiBrain(FakeRouter()), geocoder=geocoder, today=lambda: TODAY, smart_intake=False)
    t = c.handle({"step": "place", "history": [], "name": "Raj", "dob": "2000-01-01", "time_unknown": True},
                 "varanasi zila pata nahi")
    assert seen[0] == "varanasi" and t.state["step"] == "confirm"


@pytest.mark.parametrize("text", ["hanji", "haan ji", "ok", "theek hai", "हाँ जी", "accha", "hello", "Guruji"])
def test_filler_words_are_not_names(text):
    assert P.extract_name(text) is None


def test_backup_mode_is_flagged_with_reason():
    c, _ = convo(smart=True)
    t = c.handle(new_state(), "Ramesh")
    assert "intake:backup" in t.flags and "GEMINI_API_KEY" in t.detail


# ================================================================ place can't be found -> carry on warmly
from app.kundli.geo import GeocoderUnavailable


def _ready_for_place():
    return {"step": "intake", "history": [], "name": "Lakshay", "dob": "2000-10-15", "time_unknown": True, "deva": False}


def test_map_service_down_uses_approx_place_immediately():
    def down(q):
        raise GeocoderUnavailable("blocked")
    c = Conversation(GurujiBrain(FakeRouter()), geocoder=down, today=lambda: TODAY, smart_intake=False)
    t = c.handle({**_ready_for_place(), "step": "place"}, "Bhiwani")
    assert t.state["place_approx"] and t.state["place"] == "Bhiwani" and t.state["lat"] == 22.5
    assert "rashi aur nakshatra" in t.replies[0]


def test_unknown_village_asks_once_then_carries_on():
    c, _ = convo(J("Achha", place="Nowhere Gaon"), J("Theek", place="Nowhere Kalan"), smart=True)
    t = c.handle(_ready_for_place(), "nowhere gaon")
    assert "naqshe par nahi mila" in t.replies[0] and t.state.get("lat") is None
    t = c.handle(t.state, "nowhere kalan")
    assert t.state["step"] == "chat" and t.state["place_approx"]
    assert "rashi aur nakshatra" in t.replies[0] and "kundli dekh li" in t.replies[1]


def test_pata_nahi_for_place_carries_on():
    c, _ = convo(J("Koi baat nahi"), smart=True)
    t = c.handle(_ready_for_place(), "pata nahi")
    assert t.state["step"] == "chat" and t.state["place_approx"] and t.state["place"] == "Bharat"


def test_pata_nahi_for_time_is_not_place():
    c, _ = convo(J("Koi baat nahi, janm kahan hua?", time_unknown=True), smart=True)
    state = {"step": "intake", "history": [], "name": "Raj", "dob": "2000-10-15", "deva": False}
    t = c.handle(state, "pata nahi")
    assert t.state["time_unknown"] and "lat" not in t.state and t.state["step"] == "intake"


def test_approx_place_drops_lagna_from_facts():
    c, _ = convo()
    state = {**_ready_for_place(), "time": "06:30", "time_unknown": False}
    Conversation._approx_place(state, None, False)
    facts = c.facts_text(state)
    import re
    assert "Janm sthan pakka nahi" in facts and "Lagna:" not in facts and not re.search(r"bhav \d", facts)


@pytest.mark.parametrize("text, unknown", [("pata nahi", True), ("mujhe nahi pata", True), ("पता नहीं", True),
                                           ("varanasi zila pata nahi", False), ("Bhiwani", False)])
def test_says_unknown(text, unknown):
    from app.brain.conversation import _says_unknown
    assert _says_unknown(text) is unknown
