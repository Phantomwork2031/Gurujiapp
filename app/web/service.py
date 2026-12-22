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
  4b. "Paise wapas chahiye" / refund: owner alerted, polite fixed reply (no AI).
  5. Too many messages in an hour: polite "thoda rukiye" (protects free AI limits).
  6. Free question used up and not a member: UPI pay card (never for
     under-18s — they get a kind goodbye instead). The person taps
     "maine bhej diya", the owner approves on /admin/payments, membership
     starts, and the question they were stuck on is answered automatically.
  6b. Owner switched Guruji off (⚙️ settings): message kept, "Guruji abhi pooja
     mein hain" notice; questions are answered when Guruji is switched on again.
  7. Otherwise: the conversation (intake or astrology answer).

Price, free questions, membership days and the on/off switch come from the
owner's ⚙️ settings page (saved in the database); Render's environment values
are only the starting defaults.
  8. AI busy: message is kept and answered automatically within a minute or two.
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time as _time
from zoneinfo import ZoneInfo
from datetime import date, time, timedelta

from app.brain import guardrails as g
from app.brain.conversation import CORRECTION, Conversation, Turn, new_state
from app.brain.parsing import yes_no
from app.brain.prompt import WELCOME_HI
from app.db.store import hash_token, hour_ago, member_active, now
from app.kundli.geo import Place, geocode
from app.payments import upi
from app.web import hooks

log = logging.getLogger("guruji.chat")

MAX_MESSAGES_PER_HOUR = 40

DELETE_RX = re.compile(
    r"(mera|meri|mere|my|मेरा|मेरी|मेरे).{0,25}(data|details|jaankari|jankari|जानकारी|डेटा|baatein|बातें|chat|चैट)"
    r".{0,25}(delete|hata|mita|remove|हटा|मिटा|डिलीट)", re.IGNORECASE)

WELCOME_AFTER_HOURS = 8
IST = ZoneInfo("Asia/Kolkata")
# Short replies like "haan, bilkul sahi 🙏" or "dhanyavaad" don't use up a free question.
ACK_WORDS = {"haan", "han", "haa", "ha", "hanji", "ji", "jee", "sahi", "hai", "bilkul", "ekdum", "ok", "okay",
             "theek", "thik", "accha", "achha", "acha", "dhanyavaad", "dhanyawad", "dhanyavad", "shukriya",
             "thanks", "thank", "you", "guruji", "pranam", "namaste", "yes", "right", "true", "sach", "baat",
             "हाँ", "हां", "हा", "जी", "सही", "है", "बिल्कुल", "बिलकुल", "एकदम", "ठीक", "अच्छा", "धन्यवाद",
             "शुक्रिया", "गुरुजी", "प्रणाम", "नमस्ते", "सच", "बात", "कहा", "kaha", "aapne", "आपने"}


def is_acknowledgement(text: str) -> bool:
    words = re.findall(r"[\w\u0900-\u097F]+", text.lower())
    return bool(words) and len(words) <= 6 and all(w in ACK_WORDS for w in words) and "?" not in text


REFUND_RX = re.compile(
    r"refund|रिफ़ंड|रिफंड|money\s*back|(paise?|paisa|rupa?ye|पैसे?|पैसा|रुपये?)\s*(wa?apa?s|vapas|wapis|lauta|वापस|वापिस|लौटा)",
    re.IGNORECASE)

# What the owner can change on /admin/settings, with safe limits.
NUMBER_SETTINGS = {"membership_price": (1, 100000), "free_questions": (0, 20), "membership_days": (1, 365)}
SWITCH_SETTINGS = ("bot_enabled", "posting_enabled", "promo_enabled", "shop_home")
# The owner's WhatsApp Business number (for "buy on WhatsApp" buttons and captions): 91 + 10 digits.
WHATSAPP_RX = re.compile(r"^91[6-9]\d{9}$")
SHOP_HOME_UNTIL = date(2027, 1, 1)        # the home page shows the 2027 shop until New Year


def clean_whatsapp(value) -> str | None:
    """'98765 43210' / '+91-9876543210' → '919876543210'; '' → ''; anything else → None (invalid)."""
    digits = re.sub(r"\D", "", str(value or ""))
    if not digits:
        return ""
    if len(digits) == 10:
        digits = "91" + digits
    return digits if WHATSAPP_RX.match(digits) else None
SETTINGS_CACHE_SECONDS = 10

TEXT = {
    "paywall_soon": ("आपका मुफ़्त सवाल पूरा हुआ 🙏\nआगे बात जारी रखने के लिए ₹{price} में {days} दिन की सदस्यता लेनी होगी। "
                     "भुगतान का आसान तरीका जल्द ही यहीं आ रहा है।",
                     "Aapka muft sawaal poora hua 🙏\nAage baat jaari rakhne ke liye ₹{price} mein {days} din ki sadasyata "
                     "leni hogi. Bhugtaan ka aasaan tareeka jald hi yahin aa raha hai."),
    "paywall": ("आपका मुफ़्त सवाल पूरा हुआ 🙏 आपका सवाल मैंने संभाल कर रखा है।\n"
                "₹{price} में {days} दिन जितनी चाहें बात कीजिए — नीचे बटन दबाकर UPI से भरें।",
                "Aapka muft sawaal poora hua 🙏 Aapka sawaal maine sambhaal kar rakha hai.\n"
                "₹{price} mein {days} din jitni chahein baat kijiye — neeche button dabakar UPI se bharein."),
    "claimed": ("धन्यवाद 🙏 आपका भुगतान देखा जा रहा है। पुष्टि होते ही सदस्यता शुरू हो जाएगी और आपके सवाल का जवाब मिलेगा।\n"
                "अगर UPI ऐप में 12 अंकों का UTR नंबर दिखे, तो यहाँ भेज दीजिए (ज़रूरी नहीं)।",
                "Dhanyavaad 🙏 Aapka bhugtaan dekha ja raha hai. Pushti hote hi sadasyata shuru ho jayegi aur aapke "
                "sawaal ka jawab milega.\nAgar UPI app mein 12 ankon ka UTR number dikhe, to yahan bhej dijiye (zaroori nahi)."),
    "waiting_payment": ("आपका भुगतान देखा जा रहा है 🙏 पुष्टि होते ही आपके सवाल का जवाब दूँगा।",
                        "Aapka bhugtaan dekha ja raha hai 🙏 Pushti hote hi aapke sawaal ka jawab doonga."),
    "utr_thanks": ("UTR नंबर मिल गया 🙏 पुष्टि होते ही बता दूँगा।", "UTR number mil gaya 🙏 Pushti hote hi bata doonga."),
    "approved": ("🎉 आपकी सदस्यता शुरू हो गई! {until} तक आप गुरुजी से जितना चाहें बात कर सकते हैं 🙏",
                 "🎉 Aapki sadasyata shuru ho gayi! {until} tak aap Guruji se jitna chahein baat kar sakte hain 🙏"),
    "approved_ask": ("अब पूछिए, क्या जानना चाहते हैं?", "Ab poochhiye, kya jaanna chahte hain?"),
    "rejected": ("माफ़ कीजिए 🙏 हमें ₹{amount} का भुगतान अभी नहीं मिला। अगर आपने भेजा है, तो कुछ देर बाद फिर से "
                 "\"मैंने भेज दिया\" दबाइए। नीचे फिर से भरने का बटन है।",
                 "Maaf kijiye 🙏 Humein ₹{amount} ka bhugtaan abhi nahi mila. Agar aapne bheja hai, to kuch der baad "
                 "phir se \"Maine bhej diya\" dabaiye. Neeche phir se bharne ka button hai."),
    "renew": ("आपकी सदस्यता {until} को पूरी हो रही है 🙏 चाहें तो अभी आगे बढ़ा लें — नए दिन पुराने के बाद जुड़ेंगे।",
              "Aapki sadasyata {until} ko poori ho rahi hai 🙏 Chahein to abhi aage badha lein — naye din purane ke baad judenge."),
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
    "ack": ("🙏 आपका भी बहुत-बहुत धन्यवाद। जब भी मन करे, यहीं लिखिए — मैं यहीं हूँ।",
            "🙏 Aapka bhi bahut-bahut dhanyavaad. Jab bhi mann kare, yahin likhiye — main yahin hoon."),
    "refund": ("आपकी बात मैंने आगे पहुँचा दी है 🙏 इसे खुद देखा जाएगा और यहीं जवाब मिलेगा। थोड़ा धैर्य रखिए।",
               "Aapki baat maine aage pahuncha di hai 🙏 Ise khud dekha jayega aur yahin jawab milega. "
               "Thoda dhairya rakhiye."),
    "break_chat": ("गुरुजी अभी पूजा में हैं 🙏 आपका सवाल मैंने संभाल कर रखा है — थोड़ी देर में यहीं जवाब मिलेगा।",
                   "Guruji abhi pooja mein hain 🙏 Aapka sawaal maine sambhaal kar rakha hai — thodi der mein "
                   "yahin jawab milega."),
    "break_intake": ("गुरुजी अभी पूजा में हैं 🙏 थोड़ी देर बाद फिर से लिखिए।",
                     "Guruji abhi pooja mein hain 🙏 Thodi der baad phir se likhiye."),
}

CHIPS = {
    "time": (["पता नहीं"], ["pata nahi"]),
    "time_period": (["सुबह", "दोपहर", "शाम", "रात"], ["subah", "dopahar", "shaam", "raat"]),
    "dob_which": (["1", "2"], ["1", "2"]),
    "confirm": (["हाँ", "नहीं"], ["haan", "nahi"]),
    "delete": (["हाँ", "नहीं"], ["haan", "nahi"]),
    "chat": (["मेरा स्वभाव कैसा है?", "आने वाला समय कैसा है?", "काम / नौकरी", "शादी / रिश्ते"],
             ["Mera swabhav kaisa hai?", "Aane wala samay kaisa hai?", "Kaam / naukri", "Shaadi / rishte"]),
    "after_reading": (["हाँ, बिल्कुल सही 🙏", "आने वाला समय कैसा है?", "काम / नौकरी", "शादी / रिश्ते"],
                      ["Haan, bilkul sahi 🙏", "Aane wala samay kaisa hai?", "Kaam / naukri", "Shaadi / rishte"]),
}


def _t(key: str, deva: bool, **kw) -> str:
    hi, en = TEXT[key]
    return (hi if deva else en).format(**kw)


def public_message(m: dict, store=None) -> dict:
    """What the person's phone is allowed to see about a message."""
    out = {"id": m["id"], "from": "me" if m["role"] == "user" else "guruji", "text": m["text"],
           "at": m["created_at"].isoformat(), "pending": m["status"] == "queued", "kind": m.get("kind", "text")}
    if out["kind"] == "pay":
        data = dict(m.get("data") or {})
        pay = store.payment(data.get("payment_id")) if store else None
        data["status"] = pay["status"] if pay else data.get("status", "pending")
        out["data"] = data
    return out


class ChatService:
    def __init__(self, store, conversation: Conversation | None = None,
                 free_questions: int = 1, price: int = 299,
                 upi_id: str | None = None, payee: str = "Guruji", days: int = 30, merchant: bool = False):
        self.store = store
        self.conversation = conversation or Conversation(geocoder=self._cached_geocode, first_reading=True)
        self.defaults = {"membership_price": price, "free_questions": free_questions, "membership_days": days,
                         "bot_enabled": True, "posting_enabled": False, "promo_enabled": False,
                         "shop_home": True, "whatsapp_number": ""}
        self.upi_id = upi_id.strip() if upi_id else None
        self.payee = payee
        self.merchant = merchant
        self._cfg: tuple[float, dict] | None = None
        self._cfg_lock = threading.Lock()

    # ------------------------------------------------------------ owner's settings (⚙️ page)
    def settings(self) -> dict:
        """Defaults from Render, overridden by whatever the owner saved on the settings page."""
        with self._cfg_lock:
            if self._cfg and _time.monotonic() - self._cfg[0] < SETTINGS_CACHE_SECONDS:
                return dict(self._cfg[1])
            merged = dict(self.defaults)
            try:
                saved = self.store.get_settings()
            except Exception:  # noqa: BLE001 — database hiccup: keep working with the defaults
                log.exception("Could not read settings")
                saved = {}
            for key, value in saved.items():
                if key in NUMBER_SETTINGS and isinstance(value, int) and not isinstance(value, bool):
                    lo, hi = NUMBER_SETTINGS[key]
                    merged[key] = min(max(value, lo), hi)
                elif key in SWITCH_SETTINGS and isinstance(value, bool):
                    merged[key] = value
                elif key == "whatsapp_number" and isinstance(value, str) and clean_whatsapp(value) is not None:
                    merged[key] = clean_whatsapp(value)
            self._cfg = (_time.monotonic(), merged)
            return dict(merged)

    def save_settings(self, changes: dict) -> tuple[dict, list[str]]:
        """Check and save settings from the panel. Returns (new settings, problems)."""
        problems = []
        clean = {}
        for key, value in changes.items():
            if key in NUMBER_SETTINGS:
                lo, hi = NUMBER_SETTINGS[key]
                try:
                    number = int(str(value).strip())
                except ValueError:
                    problems.append(key)
                    continue
                if not lo <= number <= hi:
                    problems.append(key)
                    continue
                clean[key] = number
            elif key in SWITCH_SETTINGS:
                if not isinstance(value, bool):
                    problems.append(key)
                    continue
                clean[key] = value
            elif key == "whatsapp_number":
                number = clean_whatsapp(value)
                if number is None:
                    problems.append(key)
                    continue
                clean[key] = number
        if not problems:
            for key, value in clean.items():
                self.store.set_setting(key, value)
            with self._cfg_lock:
                self._cfg = None
        return self.settings(), problems

    def shop_is_home(self) -> bool:
        """Should "/" open the 2027 shop instead of the chat? (owner's switch, and only until New Year)"""
        return bool(self.settings().get("shop_home")) and now().astimezone(IST).date() < SHOP_HOME_UNTIL

    def _setter(key):  # noqa: N805 — small helper to build properties
        def get(self):
            return self.settings()[key]

        def put(self, value):
            self.defaults[key] = value
            with self._cfg_lock:
                self._cfg = None
        return property(get, put)

    price = _setter("membership_price")
    free_questions = _setter("free_questions")
    days = _setter("membership_days")
    bot_enabled = _setter("bot_enabled")
    del _setter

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
    def open(self, token: str | None, source: str | None = None) -> tuple[str, dict, list[dict]]:
        """Find the person by their browser token, or start a new chat (remembering which link brought them)."""
        user = self.store.user_by_token(hash_token(token)) if token else None
        if user is None:
            token = secrets.token_urlsafe(32)
            user = self.store.create_user(hash_token(token))
            self.store.update_user(user["id"], state=new_state(), **({"source": source} if source else {}))
            self.store.add_message(user["id"], "guruji", WELCOME_HI)
            user = self.store.user(user["id"])
        else:
            self.store.update_user(user["id"], last_seen=now())
            self._welcome_back(user)
        return token, user, self.store.messages(user["id"])

    def _welcome_back(self, user: dict) -> None:
        """Once a day, when someone comes back after a while: a personal hello (no AI, no cost)."""
        state = user.get("state") or {}
        if user.get("paused") or state.get("step") != "chat" or not self.bot_enabled:
            return
        today = now().astimezone(IST).date().isoformat()
        if state.get("welcome_day") == today:
            return
        msgs = self.store.messages(user["id"])
        if not msgs or now() - msgs[-1]["created_at"] < timedelta(hours=WELCOME_AFTER_HOURS):
            return
        with self.store.locks.hold(user["id"]):
            text = self.conversation.welcome_back(state, now())
            if not text:
                return
            state = dict(state, welcome_day=today)
            self.store.add_message(user["id"], "guruji", text, flags=["welcome_back"])
            self.store.update_user(user["id"], state=state)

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
            key = "after_reading" if state.get("after_reading") else "chat"
        elif state.get("dob") and not state.get("time") and not state.get("time_unknown"):
            key = "time_period" if state.get("time_guess") else "time"
        elif state.get("step", "name") == "name" and not state.get("name"):
            if state.get("pick_rashi"):
                return list(hooks.CHIPS["pick"])
            if state.get("kundli_started"):
                return []
            return list(hooks.CHIPS["after_rashifal" if "rashi_seen" in state else "start"])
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

        # 4b. Refund requests go straight to the owner — no AI, no arguing.
        if REFUND_RX.search(text):
            new.append(self.store.add_message(uid, "user", text))
            if not any(a["kind"] == "refund" for a in self.store.alerts(uid)):
                self.store.add_alert(uid, "refund", text[:300])
            say(_t("refund", deva), flags=["refund"])
            self.store.update_user(uid, state=state, **updates)
            return self._result(uid, new)

        # Payment being checked: keep a UTR if they send one; hold questions until approval.
        open_pay = self.store.open_payment(uid)
        if open_pay and open_pay["status"] == "claimed" and not member_active(user):
            new.append(self.store.add_message(uid, "user", text))
            utr = upi.find_utr(text)
            if utr:
                self.store.update_payment(open_pay["id"], utr=utr)
                say(_t("utr_thanks", deva))
            else:
                if state.get("step") == "chat":
                    state["after_pay_question"] = text
                say(_t("waiting_payment", deva))
            self.store.update_user(uid, state=state, **updates)
            return self._result(uid, new)

        # 5. Slow down.
        if self.store.count_user_messages_since(uid, hour_ago()) >= MAX_MESSAGES_PER_HOUR:
            new.append(self.store.add_message(uid, "user", text))
            say(_t("slow_down", deva), flags=["rate_limited"])
            self.store.update_user(uid, state=state, **updates)
            return self._result(uid, new)

        # 5b. The first minute: free rashifal / start-kundli buttons (no AI, no free question used).
        if state.get("step", "name") == "name" and not state.get("name"):
            first = self._first_minute(uid, state, text, deva)
            if first is not None:
                new.append(self.store.add_message(uid, "user", text))
                for reply in first:
                    say(reply, flags=["hook"])
                self.store.update_user(uid, state=state, **updates)
                return self._result(uid, new)

        # 6. Free question used up.
        if (state.get("step") == "chat" and not CORRECTION.search(text) and not member_active(user)
                and user.get("free_used", 0) >= self.free_questions):
            new.append(self.store.add_message(uid, "user", text))
            if is_acknowledgement(text):            # "dhanyavaad 🙏" gets warmth, not a payment card
                say(_t("ack", deva), flags=["ack"])
                self.store.update_user(uid, state=state, **updates)
                return self._result(uid, new)
            if state.get("is_minor") or user.get("is_minor"):
                say(_t("minor_end", deva), flags=["minor", "no_sale"])
            elif not upi.valid_upi_id(self.upi_id):
                say(_t("paywall_soon", deva, price=self.price, days=self.days), flags=["paywall"])
            else:
                state["after_pay_question"] = text
                say(_t("paywall", deva, price=self.price, days=self.days), flags=["paywall"])
                new.append(self._pay_card(uid, deva))
            self.store.update_user(uid, state=state, **updates)
            return self._result(uid, new)

        # 6b. Owner switched Guruji off: keep the question, answer it when switched on.
        if not self.bot_enabled:
            in_chat = state.get("step") == "chat"
            new.append(self.store.add_message(uid, "user", text, status="queued" if in_chat else "ok"))
            if in_chat:
                held = state.get("queued_question")
                state["queued_question"] = f"{held}\n{text}" if held else text
                last = state.get("break_notice_at")
                if not last or now().timestamp() - float(last) > 3600:
                    state["break_notice_at"] = now().timestamp()
                    say(_t("break_chat", deva), flags=["bot_off"])
            else:
                say(_t("break_intake", deva), flags=["bot_off"])
            self.store.update_user(uid, state=state, **updates)
            return self._result(uid, new)

        # 7. Normal conversation.
        return self._run_turn(user, state, text, updates)

    def _first_minute(self, uid: int, state: dict, text: str, deva: bool) -> list[str] | None:
        """Replies for the first-minute buttons (see app/web/hooks.py), or None for the normal flow."""
        want = hooks.intent(text)
        if state.get("pick_rashi") and want is None:
            idx = hooks.match_rashi(text)
            if idx is not None:
                state.pop("pick_rashi", None)
                state["rashi_seen"] = idx
                rashi = hooks.RASHIS[idx][1]
                return [hooks.rashifal_message(self.store, idx, deva), hooks.t("nudge", deva, rashi=rashi)]
            state.pop("pick_rashi", None)        # not a rashi: probably their name — carry on as usual
            return None
        if want in ("rashifal", "other"):
            state["pick_rashi"] = True
            state.pop("kundli_started", None)
            return [hooks.t("pick", deva)]
        if want == "no_rashi":
            state.pop("pick_rashi", None)
            state["kundli_started"] = True
            return [hooks.t("no_rashi", deva)]
        if want == "kundli":
            state.pop("pick_rashi", None)
            state["kundli_started"] = True
            return [hooks.t("kundli", deva)]
        return None

    def _run_turn(self, user: dict, state: dict, text: str, updates: dict) -> dict:
        uid = user["id"]
        turn = self.conversation.handle(state, text)
        user_msg = self.store.add_message(uid, "user", text, status="queued" if turn.queued else "ok")
        new = [user_msg] + self._store_turn(user, turn)
        new += self._renewal_reminder(user, turn.state)
        self._save_state(user, turn, updates, counts=not is_acknowledgement(text))
        return self._result(uid, new)

    # ------------------------------------------------------------ payments
    def _pay_card(self, uid: int, deva: bool) -> dict:
        """The UPI card in the chat. Reuses the person's open payment so the amount stays the same."""
        pay = self.store.open_payment(uid)
        if pay is None or pay["status"] != "pending":
            taken = self.store.open_amounts_since(now() - timedelta(days=7))
            pay = self.store.create_payment(uid, upi.choose_amount(self.price, taken), days=self.days)
        amount = upi.rupees(pay["amount_paise"])
        data = {"payment_id": pay["id"], "amount": amount, "days": pay["days"], "upi_id": self.upi_id,
                "payee": self.payee, "deva": deva, "merchant": self.merchant,
                "link": upi.upi_link(self.upi_id, self.payee, pay["amount_paise"], f"Guruji G{pay['id']}")}
        return self.store.add_message(uid, "guruji", f"₹{amount} · {pay['days']} दिन की सदस्यता", kind="pay", data=data)

    def _renewal_reminder(self, user: dict, state: dict) -> list[dict]:
        """Once a day in the last 3 days of a membership: a gentle reminder with a pay card."""
        if not member_active(user) or not upi.valid_upi_id(self.upi_id):
            return []
        left = user["member_until"] - now()
        today = now().date().isoformat()
        if left > timedelta(days=3) or state.get("renew_day") == today:
            return []
        state["renew_day"] = today
        deva = state.get("deva", True)
        until = user["member_until"].astimezone().strftime("%d-%m-%Y")
        msg = self.store.add_message(user["id"], "guruji", _t("renew", deva, until=until), flags=["renewal"])
        return [msg, self._pay_card(user["id"], deva)]

    notifier = None                     # app.notify.Notifier, set in main.py

    def _notify(self, title: str, body: str = "", path: str = "/admin/payments") -> None:
        if self.notifier is not None:
            try:
                self.notifier.send(title, body, path)
            except Exception:  # noqa: BLE001 — an alert must never break a chat
                log.warning("Alert failed", exc_info=True)

    def claim_payment(self, user: dict, payment_id: int) -> dict:
        """The person tapped "maine bhej diya"."""
        with self.store.locks.hold(user["id"]):
            pay = self.store.payment(payment_id)
            if not pay or pay["user_id"] != user["id"]:
                return {"messages": [], "chips": [], "waiting": False, "error": "not_found"}
            user = self.store.user(user["id"])
            deva = (user.get("state") or {}).get("deva", True)
            new = []
            if pay["status"] == "pending":
                self.store.update_payment(payment_id, status="claimed", claimed_at=now())
                self.store.add_alert(user["id"], "payment",
                                     f"₹{upi.rupees(pay['amount_paise'])} — {user.get('name') or 'नया व्यक्ति'} ने भेजने की बात कही")
                self._notify(f"💰 Chat membership: ₹{upi.rupees(pay['amount_paise'])}",
                             "Someone tapped “I have paid”. Check your bank, then Approve.")
                new.append(self.store.add_message(user["id"], "guruji", _t("claimed", deva)))
            return self._result(user["id"], new)

    def approve_payment(self, payment_id: int) -> bool:
        """Owner saw the money: start/extend membership and answer the waiting question."""
        pay = self.store.payment(payment_id)
        if not pay or pay["status"] in ("approved",):
            return False
        uid = pay["user_id"]
        with self.store.locks.hold(uid):
            user = self.store.user(uid)
            start = max(now(), user["member_until"]) if member_active(user) else now()
            until = start + timedelta(days=pay["days"])
            self.store.update_payment(payment_id, status="approved", decided_at=now())
            self.store.update_user(uid, member_until=until)
            self.store.resolve_alerts(uid, kind="payment")
            state = user.get("state") or {}
            deva = state.get("deva", True)
            self.store.add_message(uid, "guruji", _t("approved", deva, until=until.astimezone().strftime("%d-%m-%Y")))
            question = state.pop("after_pay_question", None)
            user = self.store.user(uid)
            if question and state.get("step") == "chat" and not user.get("paused") and not self.bot_enabled:
                state["queued_question"] = question          # answered when Guruji is switched on again
                self.store.update_user(uid, state=state)
            elif question and state.get("step") == "chat" and not user.get("paused"):
                turn = self.conversation.handle(state, question)
                self._store_turn(user, turn)
                self._save_state(user, turn, {})
            else:
                self.store.add_message(uid, "guruji", _t("approved_ask", deva))
                self.store.update_user(uid, state=state)
        return True

    def reject_payment(self, payment_id: int) -> bool:
        pay = self.store.payment(payment_id)
        if not pay or pay["status"] not in ("pending", "claimed"):
            return False
        uid = pay["user_id"]
        with self.store.locks.hold(uid):
            self.store.update_payment(payment_id, status="rejected", decided_at=now())
            self.store.resolve_alerts(uid, kind="payment")
            user = self.store.user(uid)
            deva = (user.get("state") or {}).get("deva", True)
            self.store.add_message(uid, "guruji", _t("rejected", deva, amount=upi.rupees(pay["amount_paise"])))
            if upi.valid_upi_id(self.upi_id):
                self._pay_card(uid, deva)
        return True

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
            self._notify("⚠️ Crisis alert in a chat", "The chat is paused. Please check on this person.", "/admin/alerts")
        elif turn.alert_owner:
            self.store.add_alert(uid, "guardrail", ", ".join(turn.flags))
        return out

    def _save_state(self, user: dict, turn: Turn, updates: dict, counts: bool = True) -> None:
        s = turn.state
        fields = dict(updates, state=s, name=s.get("name"), place=s.get("place"),
                      is_minor=bool(s.get("is_minor")), time_unknown=bool(s.get("time_unknown")),
                      dob=date.fromisoformat(s["dob"]) if s.get("dob") else None,
                      birth_time=time.fromisoformat(s["time"]) if s.get("time") else None)
        if turn.pause_chat:
            fields.update(paused=True, paused_reason="crisis")
        if turn.answered and counts and not member_active(user):
            fields["free_used"] = user.get("free_used", 0) + 1
        self.store.update_user(user["id"], **fields)

    def _waiting(self, user: dict) -> bool:
        """Should the page check for news often? (late answer, owner, or a payment being checked)"""
        if (user.get("state") or {}).get("queued_question") or user.get("paused"):
            return True
        pay = self.store.open_payment(user["id"])
        return bool(pay and pay["status"] == "claimed")

    def _result(self, uid: int, new: list[dict]) -> dict:
        user = self.store.user(uid)
        return {"messages": [public_message(m, self.store) for m in new], "chips": self.chips(user),
                "waiting": self._waiting(user)}

    # ------------------------------------------------------------ polling + background work
    def poll(self, user: dict, after_id: int) -> dict:
        msgs = self.store.messages(user["id"], after_id=after_id)
        fresh = self.store.user(user["id"])
        return {"messages": [public_message(m, self.store) for m in msgs], "chips": self.chips(fresh),
                "waiting": self._waiting(fresh)}

    def retry_queued(self) -> int:
        """Answer questions that arrived while every AI was busy (or Guruji was off). Called every minute."""
        answered = 0
        if not self.bot_enabled:
            return 0
        for user in self.store.users_with_queued():
            with self.store.locks.hold(user["id"]):
                user = self.store.user(user["id"])
                if not user or user.get("paused"):
                    continue
                turn = self.conversation.answer_queued(user.get("state") or {})
                if turn is None or turn.queued:
                    continue
                turn.state.pop("break_notice_at", None)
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
        self.store.update_user(user_id, member_until=(now() + timedelta(days=days)) if days > 0 else None)
