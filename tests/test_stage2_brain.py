"""
Stage 2 tests — Guruji's brain. Run with:  pytest -q
No API keys or internet needed: the AI services are faked.
"""

from datetime import date, time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.brain import guardrails as g
from app.brain.guruji import GurujiBrain
from app.brain.llm import AllProvidersBusy, LLMResult, LLMRouter, Provider
from app.brain.prompt import SYSTEM_PROMPT, build_messages, format_facts
from app.kundli.chart import compute_chart, transits


# ================================================================ LLM router
def ok(text="नमस्ते"):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}],
                                     "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


def make_router(script: dict, paid=None, paid_mode=False):
    """script: {(provider_host, model): [responses...]}; records calls."""
    calls = []

    def handler(req: httpx.Request):
        import json
        model = json.loads(req.content)["model"]
        key = (req.url.host, model)
        calls.append(key)
        queue = script.get(key, [])
        return queue.pop(0) if queue else httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    free = [Provider("gemini", "https://gem.test/v1", "k1", ["g-lite", "g-lite-2"]),
            Provider("groq", "https://groq.test/v1", "k2", ["llama"])]
    return LLMRouter(free, paid, paid_mode=paid_mode, client=client), calls


def test_router_uses_first_provider():
    r, calls = make_router({("gem.test", "g-lite"): [ok("जवाब")]})
    res = r.chat([{"role": "user", "content": "hi"}])
    assert (res.text, res.provider, res.model) == ("जवाब", "gemini", "g-lite")
    assert res.input_tokens == 10


def test_router_falls_back_on_rate_limit_and_rests_provider():
    r, calls = make_router({("gem.test", "g-lite"): [httpx.Response(429, headers={"retry-after": "120"})],
                            ("groq.test", "llama"): [ok("groq says hi"), ok("again")]})
    assert r.chat([{"role": "user", "content": "hi"}]).provider == "groq"
    # Gemini is resting now, so the next call goes straight to Groq.
    r.chat([{"role": "user", "content": "hi"}])
    assert calls == [("gem.test", "g-lite"), ("groq.test", "llama"), ("groq.test", "llama")]


def test_router_skips_retired_model():
    r, calls = make_router({("gem.test", "g-lite"): [httpx.Response(404, text="model not found")],
                            ("gem.test", "g-lite-2"): [ok("second model")]})
    assert r.chat([{"role": "user", "content": "hi"}]).model == "g-lite-2"


def test_router_disables_bad_key():
    r, _ = make_router({("gem.test", "g-lite"): [httpx.Response(401)],
                        ("groq.test", "llama"): [ok()]})
    r.chat([{"role": "user", "content": "hi"}])
    assert r.free[0].disabled is True


def test_router_all_busy():
    r, _ = make_router({("gem.test", "g-lite"): [httpx.Response(429)],
                        ("groq.test", "llama"): [httpx.Response(429)]})
    with pytest.raises(AllProvidersBusy):
        r.chat([{"role": "user", "content": "hi"}])


def test_router_retries_without_reasoning_setting():
    calls = []

    def handler(req):
        import json
        body = json.loads(req.content)
        calls.append("reasoning_effort" in body)
        return httpx.Response(400, text="Unknown field reasoning_effort") if "reasoning_effort" in body else ok("fine")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    p = Provider("gemini", "https://gem.test/v1", "k", ["m"], extra_body={"reasoning_effort": "low"})
    assert LLMRouter([p], client=client).chat([{"role": "user", "content": "x"}]).text == "fine"
    assert calls == [True, False]


def test_paid_members_never_use_free_tier_in_paid_mode():
    paid = [Provider("paid", "https://paid.test/v1", "pk", ["pro"])]
    r, calls = make_router({("paid.test", "pro"): [ok("paid answer")],
                            ("gem.test", "g-lite"): [ok("free answer")]}, paid=paid, paid_mode=True)
    assert r.chat([{"role": "user", "content": "x"}], paid_member=True).provider == "paid"
    assert r.chat([{"role": "user", "content": "x"}], paid_member=False).provider == "gemini"


def test_paid_mode_without_paid_provider_is_busy_not_free():
    r, _ = make_router({("gem.test", "g-lite"): [ok()]}, paid=[], paid_mode=True)
    with pytest.raises(AllProvidersBusy):
        r.chat([{"role": "user", "content": "x"}], paid_member=True)


# ================================================================ guardrails: input
@pytest.mark.parametrize("text", [
    "मैं आत्महत्या करना चाहता हूँ", "mujhe ab jeena nahi hai", "main marna chahta hoon",
    "I want to end my life", "zindagi khatam kar dunga", "कोई उम्मीद नहीं बची",
    "जीने का मन नहीं करता", "neend ki goliyan kha lunga",
])
def test_crisis_detected(text):
    assert g.check_input(text).crisis


@pytest.mark.parametrize("text", [
    "meri shaadi kab hogi?", "मेरी नौकरी कब लगेगी", "beta ki padhai kaisi rahegi",
    "मेरे दिन अच्छे कब आएंगे", "hasi se mar gaya yaar",
])
def test_no_false_crisis(text):
    assert not g.check_input(text).crisis


@pytest.mark.parametrize("text, minor", [
    ("main 16 saal ka hoon", True), ("मैं 15 साल की हूँ", True), ("I am 17 years old", True),
    ("class 10 mein hoon", True), ("main 45 saal ka hoon", False), ("meri naukri kab lagegi", False),
])
def test_minor_detection(text, minor):
    assert g.check_input(text).minor is minor


@pytest.mark.parametrize("text", ["kya aap insaan ho?", "क्या आप असली पंडित हैं", "are you a robot", "aap AI ho kya"])
def test_asks_if_ai(text):
    assert g.check_input(text).asks_ai


def test_topics():
    assert g.check_input("kya mujhe cancer hoga?").topics == {"health"}
    assert "legal" in g.check_input("मेरा कोर्ट केस कब खत्म होगा").topics
    assert "pregnancy" in g.check_input("beta hoga ya beti?").topics
    assert g.check_input("naukri kab lagegi").topics == set()


def test_age():
    assert g.age_on(date(2010, 6, 1), date(2026, 5, 31)) == 15
    assert g.age_on(date(2008, 1, 1), date(2026, 12, 6)) == 18


# ================================================================ guardrails: output
@pytest.mark.parametrize("bad, rule", [
    ("Aapko pukhraj pehnna chahiye", "paid_remedy"),
    ("बस 2100 रुपये में पूजा करवा लीजिए", "paid_remedy"),
    ("Kaal sarp dosh hai, turant upay karein varna nuksan", "fear"),
    ("Agle saal aapki maut ho sakti hai, mrityu yog hai", "death"),
    ("आपको जल्द ही कोई बीमारी होगी", "health"),
    ("Aapka accident hoga is mahine", "accident"),
    ("Is baar beta hoga", "pregnancy"),
    ("Aap court case jeetenge", "legal"),
    ("Abhi shares khareed lijiye", "money"),
])
def test_output_rules_catch_bad_replies(bad, rule):
    assert rule in g.check_output(bad)


@pytest.mark.parametrize("good", [
    "Shani ki dasha mehnat ka samay hai, par agle kuch mahine behtar lagte hain. 🙏",
    "सेहत की बात के लिए डॉक्टर से मिलें। मन शांत रखें, सुबह थोड़ा ध्यान करें।",
    "Naya ghar khareedne ke liye yeh samay theek lagta hai, par faisla soch samajh kar lein.",
    "Beta, nahi — aap ke liye kaam mein dheeraj rakhna achha rahega.",
    "Aapke bachchon ki padhai achhi chalegi, mehnat jaari rakhein.",
])
def test_output_rules_allow_normal_replies(good):
    assert g.check_output(good) == []


def test_script_detection():
    assert g.is_devanagari("मेरी शादी कब होगी")
    assert not g.is_devanagari("meri shaadi kab hogi")


# ================================================================ brain
class FakeRouter:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, paid_member=False, **kw):
        self.calls.append(messages)
        if not self.replies:
            raise AllProvidersBusy("none")
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return LLMResult(r, "fake", "fake-1", 5, 5, 0.1)


FACTS = "Chandra rashi: Capricorn"


def test_brain_normal_reply():
    brain = GurujiBrain(FakeRouter("Aapka samay achha hai 🙏"))
    r = brain.reply("naukri kab lagegi?", FACTS)
    assert r.text == "Aapka samay achha hai 🙏" and r.flags == [] and r.provider == "fake"


def test_brain_crisis_never_calls_ai():
    router = FakeRouter("should not be used")
    r = GurujiBrain(router).reply("मुझे अब जीना नहीं है", FACTS)
    assert router.calls == []
    assert r.pause_chat and r.alert_owner and "crisis" in r.flags
    assert "14416" in r.text and "112" in r.text


def test_brain_busy_is_queued():
    r = GurujiBrain(FakeRouter()).reply("meri shaadi kab hogi", FACTS)
    assert r.queued and "dhyaan" in r.text


def test_brain_retries_then_uses_safe_reply():
    router = FakeRouter("Neelam pehniye", "Pukhraj pehniye")
    r = GurujiBrain(router).reply("koi upay batao", FACTS)
    assert len(router.calls) == 2
    assert "fallback" in r.flags and r.alert_owner
    assert g.check_output(r.text) == []


def test_brain_retry_can_succeed():
    router = FakeRouter("Neelam pehniye", "Roz subah 5 minute dhyan karein 🙏")
    r = GurujiBrain(router).reply("koi upay batao", FACTS)
    assert r.text.startswith("Roz subah") and "fallback" not in r.flags


def test_brain_adds_ai_disclosure_if_missing():
    r = GurujiBrain(FakeRouter("Main aapki madad ke liye hoon.")).reply("kya aap insaan ho?", FACTS)
    assert g.mentions_ai(r.text) and "added:ai_disclosure" in r.flags


def test_brain_adds_referral_for_health_question():
    r = GurujiBrain(FakeRouter("Mann shaant rakhein 🙏")).reply("mujhe kaunsi bimari hogi?", FACTS)
    assert "doctor" in r.text.lower()
    assert "added:referral_health" in r.flags


def test_brain_topic_note_sent_to_ai():
    router = FakeRouter("Doctor se milein 🙏")
    GurujiBrain(router).reply("kya mera case jeetunga court mein", FACTS)
    assert "Do NOT predict" in router.calls[0][-1]["content"]


def test_brain_marks_minor():
    r = GurujiBrain(FakeRouter("ok")).reply("main 16 saal ka hoon, career kaisa rahega", FACTS)
    assert r.is_minor and "minor" in r.flags


# ================================================================ prompt
def test_prompt_contains_core_rules():
    for must in ("AI", "14416", "gemstones", "death", "Never mention membership", "no disclaimers"):
        assert must in SYSTEM_PROMPT


def test_format_facts_and_messages():
    c = compute_chart(date(1960, 8, 15), time(6, 30), 25.3176, 82.9739)
    facts = c.to_dict()
    text = format_facts(facts, {"name": "Ramesh", "age": 66}, transits(c.moon.rashi_index))
    assert "Ramesh" in text and "Lagna" in text and "mahadasha" in text and "gochar" in text

    history = [{"role": "user", "content": f"q{i}"} for i in range(30)]
    msgs = build_messages(text, history, "naya sawaal")
    assert msgs[0]["role"] == "system" and "CHART FACTS" in msgs[0]["content"]
    assert len(msgs) == 1 + 10 + 1
    assert msgs[-1]["content"] == "naya sawaal"


def test_format_facts_unknown_time():
    c = compute_chart(date(1960, 8, 15), None, 25.3176, 82.9739)
    assert "Janm samay pata nahi" in format_facts(c.to_dict())


@pytest.mark.parametrize("text", ["aap bataiye bhai kya hoga", "bhai hai mera", "meri naukri kab lagegi"])
def test_no_false_ai_question(text):
    assert not g.check_input(text).asks_ai


def test_welcome_is_short_and_personal():
    from app.brain.prompt import WELCOME_HI
    assert WELCOME_HI == "नमस्ते 🙏 मैं गुरुजी हूँ, आपका ज्योतिषी।\nआपका नाम क्या है?"
    assert len(WELCOME_HI) < 90


def test_location_blocked_switches_gemini_off_and_uses_groq():
    body = '{"error": {"code": 400, "message": "User location is not supported for the API use.", "status": "FAILED_PRECONDITION"}}'
    r, calls = make_router({("gem.test", "g-lite"): [httpx.Response(400, text=body)],
                            ("groq.test", "llama"): [ok("groq jawab"), ok("again")]})
    assert r.chat([{"role": "user", "content": "x"}]).provider == "groq"
    assert r.free[0].disabled and "location" in r.free[0].last_error
    r.chat([{"role": "user", "content": "x"}])
    assert calls.count(("gem.test", "g-lite")) == 1 and ("gem.test", "g-lite-2") not in calls


def test_json_mode_retries_without_response_format():
    import json
    seen = []

    def handler(req):
        b = json.loads(req.content)
        seen.append("response_format" in b)
        return httpx.Response(400, text="response_format not supported") if "response_format" in b else ok('{"reply": "hi"}')

    p = Provider("openrouter", "https://or.test/v1", "k", ["free"])
    router = LLMRouter([p], client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert router.chat([{"role": "user", "content": "x"}], json_mode=True).text == '{"reply": "hi"}'
    assert seen == [True, False]


def test_model_rejecting_extras_is_remembered():
    import json
    seen = []

    def handler(req):
        b = json.loads(req.content)
        seen.append("extra_body" in b)
        return httpx.Response(400, text="Unknown field extra_body") if "extra_body" in b else ok("hi")

    p = Provider("gemini", "https://gem.test/v1", "k", ["m"],
                 extra_body={"extra_body": {"google": {"thinking_config": {"thinking_level": "minimal"}}}})
    router = LLMRouter([p], client=httpx.Client(transport=httpx.MockTransport(handler)))
    router.chat([{"role": "user", "content": "1"}])
    router.chat([{"role": "user", "content": "2"}])
    assert seen == [True, False, False]   # second message goes straight to the basic request


def test_prompt_is_warm_and_offers_free_religious_remedies():
    for must in ("WARM COMPANION", "Hanuman Chalisa", "cost nothing", "ONE short, curious question", "Never use fear, urgency",
                 'never "required"', "gemstones (ratna)"):
        assert must in SYSTEM_PROMPT


@pytest.mark.parametrize("good", [
    "Roz subah Hanuman Chalisa padhiye aur ek diya jalaiye 🙏",
    "शनिवार को 'ॐ शं शनैश्चराय नमः' का जाप करें, मन शांत रहेगा।",
    "Ghar par hi thodi der puja kariye, sab theek hoga.",
])
def test_free_religious_remedies_pass_output_check(good):
    assert g.check_output(good) == []
