"""
The chat service: everything that happens when a person sends a message on the
website, in one place.

    send(token, text)  ->  new messages to show (and quick-reply buttons)

Rules applied here (in this order):
  1. No login: a random secret token lives in the person's browser; we store
     only its fingerprint (hash). Same phone = same person.
  2. Paused chat (crisis or owner took over): save the message, bot stays quiet.
  3. Crisis words: caring reply + helpline, chat paused, owner alerted.
  4. "Mera data delete karo": confirm, then delete everything about them.
  5. Too many messages in an hour: polite "thoda rukiye" (protects free AI limits).
  6. Free question used up and not a member: membership message (never for
     under-18s — they get a kind goodbye instead). Payment arrives in Stage 4.
  7. Otherwise: the conversation (intake or astrology answer).
  8. AI busy: message is kept and answered automatically within a minute or two.
"""

from __future__ import annotations

import logging
import re
import secrets
from datetime import date, time

from app.brain import guardrails as g
from app.brain.conversation import CORRECTION, Conversation, Turn, new_state
from app.brain.parsing import yes_no
from app.brain.prompt import WELCOME_HI
from app.db.store import hash_token, hour_ago, member_active, now
from app.kundli.geo import Place, PlaceNotFound, geocode

log = logging.getLogger("guruji.chat")

MAX_MESSAGES_PER_HOUR = 40

DELETE_RX = re.compile(
    r"(mera|meri|mere|my|मेरा|मेरी|मेरे).{0,25}(data|details|jaankari|jankari|जानकारी|डेटा|baatein|बातें|chat|चैट)"
    r".{0,25}(delete|hata|mita|remove|हटा|मिटा|डिलीट)", re.IGNORECASE)

TEXT = {
    "paywall": ("आपका मुफ़्त सवाल पूरा हुआ 🙏\nआगे बात जारी रखने के लिए ₹{price} में 30 दिन की सदस्यता लेनी होगी। "
                "भुगतान का आसान तरीका जल्द ही यहीं आ रहा है।",
                "Aapka muft sawaal poora hua 🙏\nAage baat jaari rakhne ke liye ₹{price} mein 30 din ki sadasyata "
                "leni hogi. Bhugtaan ka aasaan tareeka jald hi yahin aa raha hai."),
    "minor_end": ("आपसे बात करके अच्छा लगा 🙏 आगे की सलाह के लिए अपने माता-पिता या किसी बड़े से बात कीजिए। "
                  "आपको ढेर सारी शुभकामनाएँ!",
                  "Aapse baat karke achha laga 🙏 Aage ki salah ke liye apne mata-pita ya kisi bade se baat kijiye. "
                  "Aapko dher saari shubhkamnayein!"),
    "slow_down": ("थोड़ा रुकिए 🙏 बहुत सारे संदेश आ गए हैं। कुछ देर बाद फिर पूछिए।",
                  "Thoda rukiye 🙏 Bahut saare sandesh aa gaye hain. Kuch der baad phir poochhiye."),
    "delete_confirm": ("क्या आप सच में अपनी सारी जानकारी और बातचीत मिटाना चाहते हैं? यह वापस नहीं आएगी।\nहाँ या नहीं लिखें।",
                       "Kya aap sach mein apni saari jaankari aur baatcheet mitana chahte hain? Yeh wapas nahi aayegi.\n"
                       "Haan ya nahi likhein."),
    "delete_done": ("आपकी सारी जानकारी मिटा दी गई है 🙏 जब चाहें, फिर से बात कर सकते हैं।",
                    "Aapki saari jaankari mita di gayi hai 🙏 Jab chahein, phir se baat kar sakte hain."),
    "delete_cancel": ("ठीक है 🙏 आपकी जानकारी सुरक्षित है।", "Theek hai 🙏 Aapki jaankari surakshit hai."),
}

CHIPS = {
    "time": (["पता नहीं"], ["pata nahi"]),
    "time_period": (["सुबह", "दोपहर", "शाम", "रात"], ["subah", "dopahar", "shaam", "raat"]),
    "dob_which": (["1", "2"], ["1", "2"]),
    "confirm": (["हाँ", "नहीं"], ["haan", "nahi"]),
    "delete": (["हाँ", "नहीं"], ["haan", "nahi"]),
    "chat": (["मेरा आने वाला समय कैसा है?", "शादी कब होगी?", "काम / नौकरी", "पैसा कब आएगा?"],
             ["Mera aane wala samay kaisa hai?", "Shaadi kab hogi?", "Kaam / naukri", "Paisa kab aayega?"]),
}


def _t(key: str, deva: bool, **kw) -> str:
    hi, en = TEXT[key]
    return (hi if deva else en).format(**kw)


def public_message(m: dict) -> dict:
    """What the person's phone is allowed to see about a message."""
    return {"id": m["id"], "from": "me" if m["role"] == "user" else "guruji", "text": m["text"],
            "at": m["created_at"].isoformat(), "pending": m["status"] == "queued"}


class ChatService:
    def __init__(self, store, conversation: Conversation | None = None,
                 free_questions: int = 1, price: int = 299):
        self.store = store
        self.conversation = conversation or Conversation(geocoder=self._cached_geocode)
        self.free_questions = free_questions
        self.price = price

    # ------------------------------------------------------------ places (cached in the DB)
    def _cached_geocode(self, query: str) -> Place:
        key = " ".join(query.lower().split())
        hit = self.store.geocode_get(key)
        if hit:
            return Place(query, hit["display_name"], hit["lat"], hit["lon"], hit["tz"])
        place = geocode(query)            # raises PlaceNotFound / GeocoderUnavailable
        self.store.geocode_put(key, place.display_name, place.latitude, place.longitude, place.tz_name)
        return place

    # ------------------------------------------------------------ session
    def open(self, token: str | None) -> tuple[str, dict, list[dict]]:
        """Find the person by their browser token, or start a new chat."""
        user = self.store.user_by_token(hash_token(token)) if token else None
        if user is None:
            token = secrets.token_urlsafe(32)
            user = self.store.create_user(hash_token(token))
            self.store.update_user(user["id"], state=new_state())
            self.store.add_message(user["id"], "guruji", WELCOME_HI)
            user = self.store.user(user["id"])
        else:
            self.store.update_user(user["id"], last_seen=now())
        return token, user, self.store.messages(user["id"])

    def user_for(self, token: str | None) -> dict | None:
        return self.store.user_by_token(hash_token(token)) if token else None

    def chips(self, user: dict) -> list[str]:
        state = user.get("state") or {}
        if user.get("paused"):
            return []
        deva = state.get("deva", True)
        if state.get("awaiting_delete"):
            key = "delete"
        elif state.get("step") == "chat":
            if not member_active(user) and user.get("free_used", 0) >= self.free_questions:
                return []
            key = "chat"
        elif state.get("dob") and not state.get("time") and not state.get("time_unknown"):
            key = "time_period" if state.get("time_guess") else "time"
        else:
            key = state.get("step", "")
        options = CHIPS.get(key)
        return list(options[0] if deva else options[1]) if options else []

    # ------------------------------------------------------------ the main entry point
    def send(self, user: dict, text: str) -> dict:
        text = (text or "").strip()[:1500]
        if not text:
            return {"messages": [], "chips": self.chips(user)}
        with self.store.locks.hold(user["id"]):
            user = self.store.user(user["id"])   # fresh copy inside the lock
            return self._send_locked(user, text)

    def _send_locked(self, user: dict, text: str) -> dict:
        uid = user["id"]
        state = user.get("state") or new_state()
        if any(ch.isalpha() for ch in text):
            state["deva"] = g.is_devanagari(text)
        deva = state.get("deva", True)
        new: list[dict] = []
        updates: dict = {"last_seen": now()}

        def say(reply: str, **meta) -> None:
            new.append(self.store.add_message(uid, "guruji", reply, **meta))

        # 2. Paused: keep the message for the owner; Guruji stays quiet.
        if user.get("paused"):
            new.append(self.store.add_message(uid, "user", text))
            self.store.update_user(uid, **updates)
            return self._result(uid, new)

        # 3. Crisis is checked before anything else (including the paywall).
        if g.check_input(text).crisis:
            return self._run_turn(user, state, text, updates)

        # 4. Delete my data.
        if state.get("awaiting_delete"):
            new.append(self.store.add_message(uid, "user", text))
            if yes_no(text) is True:
                self.store.delete_user(uid)
                return {"messages": [{"id": 0, "from": "guruji", "text": _t("delete_done", deva),
                                      "at": now().isoformat(), "pending": False}], "chips": [], "deleted": True}
            state.pop("awaiting_delete", None)
            say(_t("delete_cancel", deva))
            self.store.update_user(uid, state=state, **updates)
            return self._result(uid, new)
        if DELETE_RX.search(text):
            new.append(self.store.add_message(uid, "user", text))
            state["awaiting_delete"] = True
            say(_t("delete_confirm", deva))
            self.store.update_user(uid, state=state, **updates)
            return self._result(uid, new)

        # 5. Slow down.
        if self.store.count_user_messages_since(uid, hour_ago()) >= MAX_MESSAGES_PER_HOUR:
            new.append(self.store.add_message(uid, "user", text))
            say(_t("slow_down", deva), flags=["rate_limited"])
            self.store.update_user(uid, state=state, **updates)
            return self._result(uid, new)

        # 6. Free question used up.
        if (state.get("step") == "chat" and not CORRECTION.search(text) and not member_active(user)
                and user.get("free_used", 0) >= self.free_questions):
            new.append(self.store.add_message(uid, "user", text))
            if state.get("is_minor") or user.get("is_minor"):
                say(_t("minor_end", deva), flags=["minor", "no_sale"])
            else:
                say(_t("paywall", deva, price=self.price), flags=["paywall"])
            self.store.update_user(uid, state=state, **updates)
            return self._result(uid, new)

        # 7. Normal conversation.
        return self._run_turn(user, state, text, updates)

    def _run_turn(self, user: dict, state: dict, text: str, updates: dict) -> dict:
        uid = user["id"]
        turn = self.conversation.handle(state, text)
        user_msg = self.store.add_message(uid, "user", text, status="queued" if turn.queued else "ok")
        new = [user_msg] + self._store_turn(user, turn)
        self._save_state(user, turn, updates)
        return self._result(uid, new)

    def _store_turn(self, user: dict, turn: Turn) -> list[dict]:
        uid = user["id"]
        out = []
        for i, reply in enumerate(turn.replies):
            last = i == len(turn.replies) - 1
            out.append(self.store.add_message(
                uid, "guruji", reply, flags=turn.flags if last else [],
                provider=turn.provider if last else None, model=turn.model if last else None,
                tokens=turn.tokens if last else 0, seconds=turn.seconds if last else 0))
        if "crisis" in turn.flags:
            self.store.add_alert(uid, "crisis", "Crisis words — chat paused. Please check on this person.")
        elif turn.alert_owner:
            self.store.add_alert(uid, "guardrail", ", ".join(turn.flags))
        return out

    def _save_state(self, user: dict, turn: Turn, updates: dict) -> None:
        s = turn.state
        fields = dict(updates, state=s, name=s.get("name"), place=s.get("place"),
                      is_minor=bool(s.get("is_minor")), time_unknown=bool(s.get("time_unknown")),
                      dob=date.fromisoformat(s["dob"]) if s.get("dob") else None,
                      birth_time=time.fromisoformat(s["time"]) if s.get("time") else None)
        if turn.pause_chat:
            fields.update(paused=True, paused_reason="crisis")
        if turn.answered and not member_active(user):
            fields["free_used"] = user.get("free_used", 0) + 1
        self.store.update_user(user["id"], **fields)

    def _result(self, uid: int, new: list[dict]) -> dict:
        user = self.store.user(uid)
        return {"messages": [public_message(m) for m in new], "chips": self.chips(user),
                "waiting": bool((user.get("state") or {}).get("queued_question")) or bool(user.get("paused"))}

    # ------------------------------------------------------------ polling + background work
    def poll(self, user: dict, after_id: int) -> dict:
        msgs = self.store.messages(user["id"], after_id=after_id)
        fresh = self.store.user(user["id"])
        return {"messages": [public_message(m) for m in msgs], "chips": self.chips(fresh),
                "waiting": bool((fresh.get("state") or {}).get("queued_question")) or bool(fresh.get("paused"))}

    def retry_queued(self) -> int:
        """Answer questions that arrived while every AI was busy. Called every minute."""
        answered = 0
        for user in self.store.users_with_queued():
            with self.store.locks.hold(user["id"]):
                user = self.store.user(user["id"])
                if not user or user.get("paused"):
                    continue
                turn = self.conversation.answer_queued(user.get("state") or {})
                if turn is None or turn.queued:
                    continue
                for m in self.store.messages(user["id"]):
                    if m["status"] == "queued":
                        self.store.set_message_status(m["id"], "ok")
                self._store_turn(user, turn)
                self._save_state(user, turn, {})
                answered += 1
        return answered

    # ------------------------------------------------------------ owner actions (takeover)
    def owner_reply(self, user_id: int, text: str) -> dict:
        return self.store.add_message(user_id, "owner", text.strip()[:2000])

    def set_paused(self, user_id: int, paused: bool) -> None:
        self.store.update_user(user_id, paused=paused, paused_reason="owner" if paused else None)
        if not paused:
            user = self.store.user(user_id)
            state = user.get("state") or {}
            if state.get("step") == "paused":   # crisis pause: continue the chat from where it was
                state["step"] = "chat" if state.get("lat") is not None and state.get("dob") else "intake"
                self.store.update_user(user_id, state=state)
            self.store.resolve_alerts(user_id)

    def set_member_days(self, user_id: int, days: int) -> None:
        from datetime import timedelta
        self.store.update_user(user_id, member_until=(now() + timedelta(days=days)) if days > 0 else None)
