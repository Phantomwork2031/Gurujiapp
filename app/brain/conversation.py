"""
The conversation: Guruji asks for birth details himself, then answers questions.
No forms, no boxes.

HOW IT WORKS
  Normal mode ("smart intake"): the AI chats naturally and, with every message,
  also hands back the details it heard (name, date, time, place) as JSON.
  CODE then checks each detail before accepting it:
    - dates/times must be real and must actually appear in what the user typed
      (so the AI can't invent them); our own parser wins if it disagrees
    - the place must be found on the map (Nominatim)
  When all four are known, code makes the kundli and Guruji moves to answering.

  Backup mode: if every AI service is busy, the rule-based flow below takes
  over (name -> date -> time -> place -> "sahi hai?"), so the chat never stops.

Keeping people engaged (like a good astrologer, without fear or pressure):
  - right after the kundli: a personal FIRST READING (their nature from Moon sign,
    lagna, nakshatra, dasha — "aap apni takleef mann mein rakh lete hain…")
  - Guruji remembers what they worry about (kaam, rishte, paisa…) and asks
    about it when they come back the next day, with today's Moon for their rashi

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

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time
from typing import Callable

from app.brain import guardrails as g
from app.brain import parsing as P
from app.brain import traits
from app.brain.guruji import GurujiBrain
from app.brain.llm import AllProvidersBusy
from app.brain.prompt import INTAKE_PROMPT, WELCOME_HI, first_reading_request, format_facts
from app.kundli.chart import Position, _julian_day, _planet_longitudes, compute_chart, transits
from app.kundli.geo import GeocoderUnavailable, Place, PlaceNotFound, geocode

log = logging.getLogger("guruji.conversation")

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
    "confirm": ("तो {name} जी, आपका जन्म {date}{time} को {place} में हुआ।\nसही है? हाँ या नहीं लिखें।",
                "To {name} ji, aapka janm {date}{time} ko {place} mein hua.\nSahi hai? Haan ya nahi likhein."),
    "confirm_no_time": ("तो {name} जी, आपका जन्म {date} को {place} में हुआ (समय पता नहीं)।\nसही है? हाँ या नहीं लिखें।",
                        "To {name} ji, aapka janm {date} ko {place} mein hua (samay pata nahi).\nSahi hai? Haan ya nahi likhein."),
    "time_unknown_words": ("समय पता नहीं", "samay pata nahi"),
    "confirm_unclear": ("बस हाँ या नहीं लिख दीजिए 🙏", "Bas haan ya nahi likh dijiye 🙏"),
    "restart": ("कोई बात नहीं 🙏 फिर से बताइए, आपकी जन्म तिथि क्या है?",
                "Koi baat nahi 🙏 Phir se bataiye, aapki janm tithi kya hai?"),
    "ready": ("धन्यवाद 🙏 आपकी कुंडली बन गई।\nअब पूछिए, आप क्या जानना चाहते हैं? काम, शादी, परिवार, पैसा — कुछ भी।",
              "Dhanyavaad 🙏 Aapki kundli ban gayi.\nAb poochhiye, aap kya jaanna chahte hain? Kaam, shaadi, parivaar, paisa — kuch bhi."),
    "place_approx": ("कोई बात नहीं 🙏 जगह के बिना भी आपकी राशि और नक्षत्र से अच्छी बात हो सकती है।",
                     "Koi baat nahi 🙏 Jagah ke bina bhi aapki rashi aur nakshatra se achhi baat ho sakti hai."),
    "india": ("भारत", "Bharat"),
    "place_not_found_soft": ("{place} मुझे नक्शे पर नहीं मिला 🙏 पास का कोई बड़ा शहर या ज़िला बता दीजिए?",
                             "{place} mujhe naqshe par nahi mila 🙏 Paas ka koi bada shehar ya zila bata dijiye?"),
    "done": ("{name} जी, {date}{time}, {place} — आपकी कुंडली देख ली 🙏\nअब बताइए, क्या जानना चाहते हैं?",
             "{name} ji, {date}{time}, {place} — aapki kundli dekh li 🙏\nAb bataiye, kya jaanna chahte hain?"),
    "done_pending": ("{name} जी, {date}{time}, {place} — आपकी कुंडली देख ली 🙏",
                     "{name} ji, {date}{time}, {place} — aapki kundli dekh li 🙏"),
    "ready_short": ("धन्यवाद 🙏 आपकी कुंडली बन गई।", "Dhanyavaad 🙏 Aapki kundli ban gayi."),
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
    answered: bool = False        # an astrology question was answered (counts toward free questions)

    def to_dict(self) -> dict:
        return asdict(self)


def new_state() -> dict:
    return {"step": "name", "history": []}


class Conversation:
    def __init__(self, brain: GurujiBrain | None = None,
                 geocoder: Callable[[str], Place] = geocode,
                 today: Callable[[], date] = date.today,
                 smart_intake: bool = True, first_reading: bool = False):
        self.brain = brain or GurujiBrain()
        self.geocoder = geocoder
        self.today = today
        self.smart_intake = smart_intake
        self.first_reading = first_reading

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
        if step == "chat":
            state.pop("after_reading", None)
            if not CORRECTION.search(text):
                note_concern(state, text)
                return self._answer(state, text)
            state["step"] = step = "intake"          # "meri date galat hai" -> update details
        if step == "confirm":                         # only reached in backup mode
            return self._step_confirm(state, text, deva)

        backup_reason = None
        if self.smart_intake:
            turn = self._smart_intake(state, text, deva)
            if isinstance(turn, Turn):
                return turn
            backup_reason = turn

        # Backup mode: rule-based questions.
        step = self._backup_step(state)
        state["step"] = step
        handler = getattr(self, f"_step_{step}", self._step_name)
        turn = handler(state, text, deva)
        if backup_reason:
            turn.flags.append("intake:backup")
            turn.detail = turn.detail or backup_reason
        return turn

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
        intro = []
        if _says_unknown(text):
            self._approx_place(state, None, deva)
            intro.append(say("place_approx", deva))
        else:
            outcome = self._place_or_approx(state, text, P.place_candidates(text))
            if outcome == "ask_again":
                return Turn([say("place_unclear", deva)], state)
            if outcome == "approx":
                intro.append(say("place_approx", deva))
        state["step"] = "confirm"
        return Turn(intro + [self._confirm_text(state, deva)], state)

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
            reading = self._reading(state, deva)
            if reading:
                reading.replies.insert(0, say("ready_short", deva))
                return reading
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
        if not state.get("time"):
            return say("confirm_no_time", deva, name=state["name"], date=d, place=state["place"])
        t = ", " + P.say_time(time.fromisoformat(state["time"]), deva)
        return say("confirm", deva, name=state["name"], date=d, time=t, place=state["place"])

    def _find_place(self, candidates: list[str]) -> Place | None:
        """Try a few cleaned-up versions of what the user typed (max 3 map lookups)."""
        for q in candidates[:3]:
            try:
                return self.geocoder(q)
            except PlaceNotFound:
                continue
        return None

    def _place_or_approx(self, state: dict, label: str, candidates: list[str]) -> str:
        """'found', 'ask_again' (first miss: ask for a nearby town) or 'approx' (carry on without it)."""
        try:
            found = self._find_place(candidates)
        except GeocoderUnavailable:
            found = None
            state["place_tries"] = 99          # map service is down: don't make the person wait
        if found:
            self._set_place(state, label, found)
            return "found"
        state["place_tries"] = state.get("place_tries", 0) + 1
        if state["place_tries"] >= 2:
            self._approx_place(state, label, state.get("deva", True))
            return "approx"
        return "ask_again"

    @staticmethod
    def _approx_place(state: dict, label: str | None, deva: bool) -> None:
        """Unknown place: use the middle of India. Moon sign, nakshatra and dasha barely change;
        lagna and houses are left out of the reading."""
        state.update(place=label or say("india", deva), place_query=label or "", lat=22.5, lon=79.0,
                     tz="Asia/Kolkata", place_approx=True)

    def _set_place(self, state: dict, query: str, place: Place) -> None:
        state.pop("place_approx", None)
        state.update(place_query=query, place=place.short_name, lat=place.latitude,
                     lon=place.longitude, tz=place.tz_name)

    @staticmethod
    def _backup_step(state: dict) -> str:
        if state.get("dob_options"):
            return "dob_which"
        if state.get("time_guess"):
            return "time_period"
        if not state.get("name"):
            return "name"
        if not state.get("dob"):
            return "dob"
        if not state.get("time") and not state.get("time_unknown"):
            return "time"
        if state.get("lat") is None:
            return "place"
        return "confirm"

    @staticmethod
    def _complete(state: dict) -> bool:
        return bool(state.get("name") and state.get("dob")
                    and (state.get("time") or state.get("time_unknown"))
                    and state.get("lat") is not None)

    # ------------------------------------------------------------ smart intake
    def _smart_intake(self, state: dict, text: str, deva: bool) -> Turn | str:
        """Natural AI conversation + code-checked details. Returns a reason string to use backup mode."""
        log_ = state.setdefault("intake_log", [])
        was_asking_place = self._backup_step(state) == "place"   # before this message changes anything
        prompt = INTAKE_PROMPT.format(known=self._known(state, deva), missing=self._missing(state),
                                      today=self.today().isoformat())
        messages = [{"role": "system", "content": prompt}, *log_[-10:], {"role": "user", "content": text}]
        try:
            result = self.brain.router.chat(messages, json_mode=True, max_tokens=300, temperature=0.5)
        except AllProvidersBusy as exc:
            explain = getattr(self.brain.router, "explain_busy", None)
            return explain() if explain else str(exc)
        data = _parse_json(result.text)
        if data is None:
            log.warning("Intake reply was not valid JSON; using backup mode for this message")
            return f"{result.provider}/{result.model} reply was not valid JSON"

        user_texts = [m["content"] for m in log_ if m["role"] == "user"][-3:] + [text]
        flags: list[str] = []
        reply = str(data.get("reply") or "").strip()[:400]

        # --- name
        name = data.get("name")
        if isinstance(name, str) and P.extract_name(name):
            state["name"] = P.extract_name(name)

        # --- birth date: must be real, and the user must have typed a date-like thing
        ours = P.parse_date(text, self.today())
        llm_date = _iso_date(data.get("birth_date"), self.today())
        if ours and not ours.ambiguous:
            if llm_date and llm_date != ours.value:
                flags.append("intake:date_from_parser")
            llm_date = ours.value
        if llm_date and any(_has_date_hint(u) for u in user_texts):
            self._set_dob(state, llm_date)
        elif llm_date:
            flags.append("intake:date_rejected")

        # --- birth time
        our_time = P.parse_time(text)
        if data.get("time_unknown") is True and any(P.parse_time(u) and P.parse_time(u).unknown for u in user_texts):
            state.update(time=None, time_unknown=True)
        elif not data.get("time_needs_period"):
            llm_time = _hhmm(data.get("birth_time"))
            if our_time and our_time.value and not our_time.needs_period:
                llm_time = our_time.value
            if llm_time and any(_has_time_hint(u) for u in user_texts):
                state.update(time=llm_time.isoformat(timespec="minutes"), time_unknown=False)

        # --- place: found on the map, or (if it can't be found) approximate — never get stuck
        intro: list[str] = []
        place_text = data.get("place")
        if isinstance(place_text, str) and place_text.strip() and place_text != state.get("place_query"):
            outcome = self._place_or_approx(state, place_text.strip(), [place_text.strip(), *P.place_candidates(text)])
            if outcome == "approx":
                flags.append("intake:place_approx")
                intro.append(say("place_approx", deva))
            elif outcome == "ask_again":
                flags.append("intake:place_not_found")
                reply = say("place_not_found_soft", deva, place=place_text.strip())
        elif was_asking_place and _says_unknown(text):
            self._approx_place(state, None, deva)
            flags.append("intake:place_approx")
            intro.append(say("place_approx", deva))

        # --- early question to answer later
        q = data.get("question")
        if isinstance(q, str) and q.strip() and not state.get("pending_question"):
            state["pending_question"] = q.strip()[:500]

        log_ += [{"role": "user", "content": text}]
        turn_meta = dict(provider=result.provider, model=result.model, seconds=result.seconds,
                         tokens=result.input_tokens + result.output_tokens)

        if self._complete(state):
            state["step"] = "chat"
            state.pop("intake_log", None)
            done = self._finish_intake(state, deva, flags, turn_meta)
            done.replies[:0] = intro
            return done

        if not reply or g.check_output(reply):
            reply = self._ask_next(state, deva)
        log_ += [{"role": "assistant", "content": reply}]
        state["intake_log"] = log_[-12:]
        state["step"] = "intake"
        return Turn([reply], state, flags=flags, is_minor=bool(state.get("is_minor")), **turn_meta)

    def _finish_intake(self, state: dict, deva: bool, flags: list[str], meta: dict) -> Turn:
        d = P.say_date(date.fromisoformat(state["dob"]), deva)
        tm = (", " + P.say_time(time.fromisoformat(state["time"]), deva)) if state.get("time") else ""
        pending = state.pop("pending_question", None)
        reading = None if pending else self._reading(state, deva)
        key = "done_pending" if (pending or reading) else "done"
        summary = say(key, deva, name=state["name"], date=d, time=tm, place=state["place"])
        if reading:
            reading.replies.insert(0, summary)
            reading.flags = flags + reading.flags
            return reading
        if not pending:
            return Turn([summary], state, flags=flags, is_minor=bool(state.get("is_minor")), **meta)
        answer = self._answer(state, pending)
        answer.replies.insert(0, summary)
        answer.flags = flags + answer.flags
        return answer

    def _ask_next(self, state: dict, deva: bool) -> str:
        step = self._backup_step(state)
        if step == "name":
            return say("ask_name_again", deva)
        if step == "dob":
            return say("ask_dob", deva, name=state["name"])
        if step == "time":
            return say("ask_time", deva, date=P.say_date(date.fromisoformat(state["dob"]), deva))
        return say("ask_place", deva)

    @staticmethod
    def _missing(state: dict) -> str:
        need = []
        if not state.get("name"):
            need.append("name")
        if not state.get("dob"):
            need.append("birth date")
        if not state.get("time") and not state.get("time_unknown"):
            need.append("birth time (or that they don't know it)")
        if state.get("lat") is None:
            need.append("birth place")
        return ", ".join(need) or "nothing — all known"

    @staticmethod
    def _known(state: dict, deva: bool) -> str:
        bits = []
        if state.get("name"):
            bits.append(f"name={state['name']}")
        if state.get("dob"):
            bits.append(f"birth_date={state['dob']}")
        if state.get("time"):
            bits.append(f"birth_time={state['time']}")
        elif state.get("time_unknown"):
            bits.append("birth_time=unknown")
        if state.get("place"):
            bits.append(f"place={state['place']}")
        if state.get("pending_question"):
            bits.append(f"question to answer later={state['pending_question']}")
        bits.append("user writes in " + ("Devanagari" if deva else "Hinglish (English letters)"))
        return "; ".join(bits)

    def facts_text(self, state: dict) -> str:
        birth_time = time.fromisoformat(state["time"]) if state.get("time") else None
        chart = compute_chart(date.fromisoformat(state["dob"]), birth_time,
                              state["lat"], state["lon"], state.get("tz", "Asia/Kolkata"))
        age = g.age_on(chart.birth_local.date(), self.today())
        facts = chart.to_dict(on=datetime.now(chart.birth_utc.tzinfo))
        approx = bool(state.get("place_approx"))
        if approx:
            facts["lagna"] = facts["lagna_lord"] = None
            for p in facts["planets"]:
                p["house"] = None
        return format_facts(facts, {"name": state.get("name"), "age": age},
                            transits(chart.moon.rashi_index), place_approx=approx)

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
                    tokens=reply.input_tokens + reply.output_tokens, detail=reply.detail,
                    answered=not reply.queued and not reply.pause_chat)

    def _reading(self, state: dict, deva: bool) -> Turn | None:
        """Guruji's first personal reading. None if switched off or the AI can't do it right now."""
        if not self.first_reading:
            return None
        try:
            reply = self.brain.reply(first_reading_request(deva), self.facts_text(state), [],
                                     known_minor=bool(state.get("is_minor")))
        except Exception:  # noqa: BLE001 — never block the chat over the extra reading
            log.exception("First reading failed")
            return None
        if reply.queued or reply.pause_chat or not reply.text or any(f.startswith("fallback") for f in reply.flags):
            return None
        state["history"] = [{"role": "user", "content": "(kundli ban gayi — pehli baat)"},
                            {"role": "assistant", "content": reply.text}]
        state["after_reading"] = True
        return Turn([reply.text], state, flags=["first_reading", *reply.flags], is_minor=reply.is_minor,
                    provider=reply.provider, model=reply.model, seconds=reply.seconds,
                    tokens=reply.input_tokens + reply.output_tokens, answered=False)

    def welcome_back(self, state: dict, at: datetime) -> str | None:
        """A short daily hello when someone returns: today's Moon for their rashi + their last worry."""
        if state.get("step") != "chat" or not state.get("dob") or state.get("lat") is None:
            return None
        deva = state.get("deva", True)
        try:
            birth_time = time.fromisoformat(state["time"]) if state.get("time") else None
            natal = compute_chart(date.fromisoformat(state["dob"]), birth_time, state["lat"], state["lon"],
                                  state.get("tz", "Asia/Kolkata")).moon.rashi_index
            today_moon = Position("Moon", _planet_longitudes(_julian_day(at))["Moon"][0]).rashi_index
        except Exception:  # noqa: BLE001
            log.exception("welcome_back failed")
            return None
        house = (today_moon - natal) % 12 + 1
        theme = traits.HOUSE_THEME[house][0 if deva else 1]
        if house in traits.GOOD_HOUSES:
            tone = ("के लिए अच्छा दिन है" if deva else "ke liye achha din hai")
        elif house in traits.CAREFUL_HOUSES:
            tone = ("में आज धीरज से चलें, शाम तक मन हल्का होगा" if deva else
                    "mein aaj dheeraj se chalein, shaam tak mann halka hoga")
        else:
            tone = ("पर ध्यान देने का दिन है" if deva else "par dhyaan dene ka din hai")
        name = state.get("name") or ""
        concern = state.get("concern")
        if concern == "mann":
            ask = ("पिछली बार आपका मन थोड़ा परेशान था — अब कैसा है?" if deva else
                   "Pichhli baar aapka mann thoda pareshaan tha — ab kaisa hai?")
        elif concern in traits.CONCERN_WORDS:
            word = traits.CONCERN_WORDS[concern][0 if deva else 1]
            ask = (f"पिछली बार आपने {word} की बात की थी — अब कैसा चल रहा है?" if deva else
                   f"Pichhli baar aapne {word} ki baat ki thi — ab kaisa chal raha hai?")
        else:
            ask = "आज मन में क्या चल रहा है?" if deva else "Aaj mann mein kya chal raha hai?"
        if deva:
            return f"नमस्ते {name} जी 🙏 आज चंद्रमा आपकी राशि से {house}वें भाव में है — {theme} {tone}।\n{ask}"
        return f"Namaste {name} ji 🙏 Aaj Chandrama aapki rashi se {house}ve bhaav mein hai — {theme} {tone}.\n{ask}"

    def answer_queued(self, state: dict) -> Turn | None:
        """Try again to answer a question that arrived while the AI was busy."""
        state = dict(state)
        question = state.pop("queued_question", None)
        if not question or state.get("step") != "chat":
            return None
        return self._answer(state, question)


# ---------------------------------------------------------------- module helpers
_CONCERN_RX = {k: re.compile(v, re.IGNORECASE) for k, v in traits.CONCERNS.items()}


def note_concern(state: dict, text: str) -> None:
    """Remember what the person is worried about (first match wins), to ask about it next time."""
    for key, rx in _CONCERN_RX.items():
        if rx.search(text):
            state["concern"] = key
            return
CORRECTION = re.compile(
    r"(galat|गलत|ग़लत|sahi\s*nahi|सही\s*नहीं|wrong|badal|बदल|change|actually|asal\s*mein|असल\s*में)"
    r".{0,40}(date|tareekh|tarikh|तारीख|tithi|तिथि|janm|जन्म|samay|time|समय|baje|बजे|jagah|जगह|place|shehar|शहर|naam|नाम)"
    r"|(date|tareekh|tarikh|तारीख|tithi|तिथि|janm|जन्म|samay|time|समय|jagah|जगह|place|naam|नाम)"
    r".{0,40}(galat|गलत|ग़लत|sahi\s*nahi|सही\s*नहीं|wrong|badal|बदल|change)", re.IGNORECASE)

_MONTH_WORDS = re.compile("|".join(sorted(map(re.escape, P._MONTH_LOOKUP), key=len, reverse=True)), re.IGNORECASE)
_TIME_WORDS = re.compile(r"\d|sadhe|saadhe|साढ़े|sawa|सवा|paune|पौने|dedh|डेढ़|dhai|ढाई|baje|बजे|subah|सुबह|shaam|शाम|"
                         r"raat|रात|dopahar|दोपहर|noon|midnight", re.IGNORECASE)


_FILLER = {"mujhe", "muje", "mujhko", "mujhko", "bhi", "sir", "ji", "guruji", "sach", "mein", "yaar", "toh", "to",
           "मुझे", "भी", "जी", "गुरुजी", "तो", "सच", "में"}


def _says_unknown(text: str) -> bool:
    """True for 'pata nahi' / 'मुझे नहीं पता' — but not for 'varanasi zila pata nahi' (that names a place)."""
    t = P.normalise(text).lower()
    if not P._UNKNOWN.search(t) or any(c.isdigit() for c in t):
        return False
    rest = [w for w in P._UNKNOWN.sub(" ", t).replace("?", " ").split() if len(w) > 2 and w not in _FILLER]
    return not rest


def _has_date_hint(text: str) -> bool:
    t = P.normalise(text)
    return any(c.isdigit() for c in t) or bool(_MONTH_WORDS.search(t))


def _has_time_hint(text: str) -> bool:
    return bool(_TIME_WORDS.search(P.normalise(text)))


def _iso_date(value, today: date) -> date | None:
    try:
        d = date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return d if date(1900, 1, 1) <= d <= today else None


def _hhmm(value) -> time | None:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(value or "").strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return time(int(m.group(1)), int(m.group(2)))


def _parse_json(text: str) -> dict | None:
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None
