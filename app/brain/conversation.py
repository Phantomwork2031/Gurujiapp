"""
The conversation: Guruji asks for birth details himself, one at a time,
then answers questions. No forms, no boxes.

    name -> birth date -> birth time -> birth place -> "sahi hai?" -> chat

Extras that make it feel natural:
  - "namaste" / "radhe radhe" gets a greeting back, not treated as a name
  - a question asked early ("meri shaadi kab hogi?") is remembered and answered
    as soon as the kundli is ready
  - date + time in one message ("19 jan 2000 subah 6 baje") are both understood
  - unclear dates (05/06/2000) and times (6:30 — subah ya shaam?) are confirmed
  - Guruji replies in the user's script (Devanagari or Hinglish)
  - crisis messages are caught at EVERY step, not only in the chat

All conversation state is a plain dict, so it can live in the browser (test
page) or in the database (Stage 3) without any change here.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time
from typing import Callable

from app.brain import guardrails as g
from app.brain import parsing as P
from app.brain.guruji import GurujiBrain
from app.brain.prompt import WELCOME_HI, format_facts
from app.kundli.chart import compute_chart, transits
from app.kundli.geo import GeocoderUnavailable, Place, PlaceNotFound, geocode

# (Devanagari, Hinglish) pairs. Guruji answers in the script the user writes in.
S = {
    "greet": ("नमस्ते 🙏 आपका नाम क्या है?", "Namaste 🙏 Aapka naam kya hai?"),
    "ask_name_again": ("आपका नाम क्या है? 🙏 बस नाम लिख दीजिए।", "Aapka naam kya hai? 🙏 Bas naam likh dijiye."),
    "question_first": ("ज़रूर बताऊँगा 🙏 उसके लिए पहले आपकी कुंडली देखनी होगी।\nआपका नाम क्या है?",
                       "Zaroor bataunga 🙏 Uske liye pehle aapki kundli dekhni hogi.\nAapka naam kya hai?"),
    "ask_dob": ("{name} जी, आपकी जन्म तिथि क्या है?\nजैसे: 15 अगस्त 1985",
                "{name} ji, aapki janm tithi kya hai?\nJaise: 15 August 1985"),
    "dob_unclear": ("माफ़ कीजिए, तारीख समझ नहीं आई 🙏\nऐसे लिखिए: 15 अगस्त 1985",
                    "Maaf kijiye, tareekh samajh nahi aayi 🙏\nAise likhiye: 15 August 1985"),
    "dob_which": ("आपका जन्म किस दिन हुआ?\n1 लिखें: {a}\n2 लिखें: {b}",
                  "Aapka janm kis din hua?\n1 likhein: {a}\n2 likhein: {b}"),
    "ask_time": ("{date} 👍\nजन्म का समय याद है? जैसे: सुबह 6:30 बजे\nयाद न हो तो लिखें: पता नहीं",
                 "{date} 👍\nJanm ka samay yaad hai? Jaise: subah 6:30 baje\nYaad na ho to likhein: pata nahi"),
    "time_unclear": ("समय समझ नहीं आया 🙏 ऐसे लिखिए: सुबह 6 बजे\nया लिखें: पता नहीं",
                     "Samay samajh nahi aaya 🙏 Aise likhiye: subah 6 baje\nYa likhein: pata nahi"),
    "ask_period": ("{hm} बजे — सुबह, दोपहर, शाम या रात?", "{hm} baje — subah, dopahar, shaam ya raat?"),
    "ask_place": ("और जन्म किस शहर या गाँव में हुआ? साथ में ज़िला भी लिख दें।",
                  "Aur janm kis shehar ya gaon mein hua? Saath mein zila bhi likh dein."),
    "place_unclear": ("यह जगह नहीं मिली 🙏 पास के बड़े शहर या ज़िले का नाम लिखिए।",
                      "Yeh jagah nahi mili 🙏 Paas ke bade shehar ya zile ka naam likhiye."),
    "place_down": ("अभी जगह ढूँढने में थोड़ी दिक्कत है 🙏 एक मिनट बाद फिर से लिखिए।",
                   "Abhi jagah dhoondhne mein thodi dikkat hai 🙏 Ek minute baad phir se likhiye."),
    "confirm": ("तो {name} जी, आपका जन्म {date}, {time} को {place} में हुआ।\nसही है? हाँ या नहीं लिखें।",
                "To {name} ji, aapka janm {date}, {time} ko {place} mein hua.\nSahi hai? Haan ya nahi likhein."),
    "time_unknown_words": ("समय पता नहीं", "samay pata nahi"),
    "confirm_unclear": ("बस हाँ या नहीं लिख दीजिए 🙏", "Bas haan ya nahi likh dijiye 🙏"),
    "restart": ("कोई बात नहीं 🙏 फिर से बताइए, आपकी जन्म तिथि क्या है?",
                "Koi baat nahi 🙏 Phir se bataiye, aapki janm tithi kya hai?"),
    "ready": ("धन्यवाद 🙏 आपकी कुंडली बन गई।\nअब पूछिए, आप क्या जानना चाहते हैं? काम, शादी, परिवार, पैसा — कुछ भी।",
              "Dhanyavaad 🙏 Aapki kundli ban gayi.\nAb poochhiye, aap kya jaanna chahte hain? Kaam, shaadi, parivaar, paisa — kuch bhi."),
    "ready_pending": ("धन्यवाद 🙏 आपकी कुंडली बन गई। अब आपके सवाल पर आते हैं…",
                      "Dhanyavaad 🙏 Aapki kundli ban gayi. Ab aapke sawaal par aate hain…"),
}


def say(key: str, devanagari: bool, **kw) -> str:
    hi, en = S[key]
    return (hi if devanagari else en).format(**kw)


@dataclass
class Turn:
    replies: list[str]
    state: dict
    flags: list[str] = field(default_factory=list)
    pause_chat: bool = False
    alert_owner: bool = False
    queued: bool = False
    is_minor: bool = False
    provider: str | None = None
    model: str | None = None
    seconds: float = 0.0
    tokens: int = 0
    detail: str | None = None     # e.g. why the AI was busy (shown to the owner only)

    def to_dict(self) -> dict:
        return asdict(self)


def new_state() -> dict:
    return {"step": "name", "history": []}


class Conversation:
    def __init__(self, brain: GurujiBrain | None = None,
                 geocoder: Callable[[str], Place] = geocode,
                 today: Callable[[], date] = date.today):
        self.brain = brain or GurujiBrain()
        self.geocoder = geocoder
        self.today = today

    # ------------------------------------------------------------ public
    def start(self) -> Turn:
        return Turn([WELCOME_HI], new_state())

    def handle(self, state: dict, text: str) -> Turn:
        state = dict(state or new_state())
        state.setdefault("history", [])
        text = (text or "").strip()[:1500]
        # Reply in the user's script. Messages with only numbers ("19/01/2000")
        # keep whatever script they were using before.
        if any(ch.isalpha() for ch in text):
            state["deva"] = g.is_devanagari(text)
        deva = state.get("deva", True)

        if state.get("step") == "paused":
            # Owner must look at this chat first (crisis). The bot stays quiet.
            return Turn([], state, flags=["paused"], pause_chat=True)

        if g.check_input(text).crisis:
            state["step"] = "paused"
            return Turn([g.pick(g.CRISIS_REPLY_HI, g.CRISIS_REPLY_EN, text)], state,
                        flags=["crisis"], pause_chat=True, alert_owner=True,
                        is_minor=bool(state.get("is_minor")))

        step = state.get("step", "name")
        handler = getattr(self, f"_step_{step}", self._step_name)
        return handler(state, text, deva)

    # ------------------------------------------------------------ steps
    def _step_name(self, state, text, deva) -> Turn:
        name = P.extract_name(text)
        if name:
            state.update(name=name, step="dob")
            return Turn([say("ask_dob", deva, name=name)], state)
        if P.looks_like_question(text) and len(text) > 8:
            state["pending_question"] = text
            return Turn([say("question_first", deva)], state)
        key = "greet" if P.is_greeting(text) else "ask_name_again"
        return Turn([say(key, deva)], state)

    def _step_dob(self, state, text, deva) -> Turn:
        parsed = P.parse_date(text, self.today())
        if not parsed:
            if P.looks_like_question(text) and len(text) > 8 and "pending_question" not in state:
                state["pending_question"] = text
            return Turn([say("dob_unclear", deva)], state)
        if parsed.ambiguous:
            state.update(step="dob_which", dob_options=[parsed.value.isoformat(), parsed.alternative.isoformat()])
            return Turn([say("dob_which", deva, a=P.say_date(parsed.value, deva),
                             b=P.say_date(parsed.alternative, deva))], state)
        self._set_dob(state, parsed.value)
        # Maybe they gave the time in the same message: "19 jan 2000 subah 6 baje"
        rest = P.text_without_date(text, parsed)
        pt = P.parse_time(rest) if rest else None
        if pt and (pt.value or pt.unknown):
            return self._accept_time(state, pt, deva)
        state["step"] = "time"
        return Turn([say("ask_time", deva, date=P.say_date(parsed.value, deva))], state)

    def _step_dob_which(self, state, text, deva) -> Turn:
        options = state.get("dob_options", [])
        t = P.normalise(text)
        choice = None
        if t.startswith("1"):
            choice = options[0]
        elif t.startswith("2"):
            choice = options[1] if len(options) > 1 else None
        else:
            parsed = P.parse_date(text, self.today())
            if parsed and not parsed.ambiguous:
                choice = parsed.value.isoformat()
        if not choice:
            a, b = (date.fromisoformat(o) for o in options)
            return Turn([say("dob_which", deva, a=P.say_date(a, deva), b=P.say_date(b, deva))], state)
        d = date.fromisoformat(choice)
        self._set_dob(state, d)
        state.pop("dob_options", None)
        state["step"] = "time"
        return Turn([say("ask_time", deva, date=P.say_date(d, deva))], state)

    def _step_time(self, state, text, deva) -> Turn:
        pt = P.parse_time(text)
        if not pt or not (pt.value or pt.unknown):
            return Turn([say("time_unclear", deva)], state)
        return self._accept_time(state, pt, deva)

    def _step_time_period(self, state, text, deva) -> Turn:
        guess = time.fromisoformat(state["time_guess"])
        fixed = P.apply_period_answer(guess, text)
        if not fixed:
            # Maybe they typed the whole time again ("shaam 6:30")
            pt = P.parse_time(text)
            if pt and pt.value and not pt.needs_period:
                fixed = pt.value
        if not fixed:
            return Turn([say("ask_period", deva, hm=f"{guess.hour % 12 or 12}:{guess.minute:02d}")], state)
        state.pop("time_guess", None)
        state.update(time=fixed.isoformat(timespec="minutes"), step="place")
        return Turn([say("ask_place", deva)], state)

    def _step_place(self, state, text, deva) -> Turn:
        try:
            place = self.geocoder(text)
        except PlaceNotFound:
            return Turn([say("place_unclear", deva)], state)
        except GeocoderUnavailable as exc:
            return Turn([say("place_down", deva)], state, flags=["geocoder_down"], detail=str(exc))
        state.update(place_query=text, place=place.short_name, lat=place.latitude,
                     lon=place.longitude, tz=place.tz_name, step="confirm")
        return Turn([self._confirm_text(state, deva)], state)

    def _step_confirm(self, state, text, deva) -> Turn:
        answer = P.yes_no(text)
        if answer is None:
            return Turn([say("confirm_unclear", deva)], state)
        if answer is False:
            for k in ("dob", "time", "time_unknown", "place", "place_query", "lat", "lon", "tz"):
                state.pop(k, None)
            state["step"] = "dob"
            return Turn([say("restart", deva)], state)
        state["step"] = "chat"
        pending = state.pop("pending_question", None)
        if not pending:
            return Turn([say("ready", deva)], state, is_minor=bool(state.get("is_minor")))
        answer_turn = self._answer(state, pending)
        answer_turn.replies.insert(0, say("ready_pending", deva))
        return answer_turn

    def _step_chat(self, state, text, deva) -> Turn:
        return self._answer(state, text)

    # ------------------------------------------------------------ helpers
    def _set_dob(self, state: dict, d: date) -> None:
        state["dob"] = d.isoformat()
        state["is_minor"] = g.age_on(d, self.today()) < 18

    def _accept_time(self, state, pt: P.ParsedTime, deva) -> Turn:
        if pt.unknown:
            state.update(time=None, time_unknown=True, step="place")
            return Turn([say("ask_place", deva)], state)
        if pt.needs_period:
            state.update(time_guess=pt.value.isoformat(timespec="minutes"), step="time_period")
            hm = f"{pt.value.hour % 12 or 12}:{pt.value.minute:02d}"
            return Turn([say("ask_period", deva, hm=hm)], state)
        state.update(time=pt.value.isoformat(timespec="minutes"), time_unknown=False, step="place")
        return Turn([say("ask_place", deva)], state)

    def _confirm_text(self, state: dict, deva: bool) -> str:
        d = P.say_date(date.fromisoformat(state["dob"]), deva)
        t = (P.say_time(time.fromisoformat(state["time"]), deva) if state.get("time")
             else say("time_unknown_words", deva))
        return say("confirm", deva, name=state["name"], date=d, time=t, place=state["place"])

    def facts_text(self, state: dict) -> str:
        birth_time = time.fromisoformat(state["time"]) if state.get("time") else None
        chart = compute_chart(date.fromisoformat(state["dob"]), birth_time,
                              state["lat"], state["lon"], state.get("tz", "Asia/Kolkata"))
        age = g.age_on(chart.birth_local.date(), self.today())
        return format_facts(chart.to_dict(on=datetime.now(chart.birth_utc.tzinfo)),
                            {"name": state.get("name"), "age": age},
                            transits(chart.moon.rashi_index))

    def _answer(self, state: dict, question: str) -> Turn:
        reply = self.brain.reply(question, self.facts_text(state), state.get("history", []),
                                 known_minor=bool(state.get("is_minor")))
        if reply.pause_chat:
            state["step"] = "paused"
        if reply.queued:
            state["queued_question"] = question
        else:
            state["history"] = (state.get("history", []) + [
                {"role": "user", "content": question},
                {"role": "assistant", "content": reply.text},
            ])[-20:]
        return Turn([reply.text], state, flags=reply.flags, pause_chat=reply.pause_chat,
                    alert_owner=reply.alert_owner, queued=reply.queued, is_minor=reply.is_minor,
                    provider=reply.provider, model=reply.model, seconds=reply.seconds,
                    tokens=reply.input_tokens + reply.output_tokens, detail=reply.detail)
