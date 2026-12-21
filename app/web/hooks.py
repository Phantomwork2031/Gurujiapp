"""
The first minute in the chat — instant value before we ask for anything.

Under the greeting, two buttons:
  🔮 आज का मेरा राशिफल   → pick your rashi → today's rashifal at once (the same text as the
                           day's reel, no AI, no cost, no free question used) → an honest
                           nudge: "this is for every Mesh; your own kundli is only yours —
                           the first reading is free" → one tap to start it.
  📜 मेरी कुंडली देखिए    → straight into name → birth date → time → place.

Typing a name straight away still works exactly as before.
No fear, no fake urgency, no tricks: the hook is real value plus honest curiosity.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.kundli.constants import RASHIS

log = logging.getLogger("guruji.hooks")
IST = ZoneInfo("Asia/Kolkata")

START_RASHIFAL = "🔮 आज का मेरा राशिफल"
START_KUNDLI = "📜 मेरी कुंडली देखिए"
YES_KUNDLI = "📜 हाँ, मेरी कुंडली देखिए"
OTHER_RASHI = "दूसरी राशि देखें"
NO_RASHI = "राशि नहीं पता 🤔"

CHIPS = {
    "start": [START_RASHIFAL, START_KUNDLI],
    "pick": [hi for _, hi in RASHIS] + [NO_RASHI],
    "after_rashifal": [YES_KUNDLI, OTHER_RASHI],
}

ALIASES = [
    ("mesh", "mesha", "aries", "मेष"),
    ("vrishabh", "vrishabha", "vrishab", "vrushabh", "brishabh", "vrish", "taurus", "वृषभ", "वृष"),
    ("mithun", "mithuna", "gemini", "मिथुन"),
    ("kark", "karka", "karkat", "cancer", "कर्क"),
    ("singh", "simha", "sinh", "leo", "सिंह"),
    ("kanya", "virgo", "कन्या"),
    ("tula", "libra", "तुला"),
    ("vrishchik", "vrishchika", "vrischik", "vrushchik", "brishchik", "scorpio", "वृश्चिक"),
    ("dhanu", "dhanus", "sagittarius", "धनु"),
    ("makar", "makara", "capricorn", "मकर"),
    ("kumbh", "kumbha", "aquarius", "कुंभ", "कुम्भ"),
    ("meen", "meena", "pisces", "मीन"),
]
_WORD = re.compile(r"[a-z\u0900-\u097F]+")
_RASHI_WORDS = {"rashi", "rasi", "राशि", "meri", "mera", "मेरी", "मेरा", "hai", "है", "sign"}

TEXT = {
    "pick": ("बताइए, आपकी राशि कौन सी है? 👇", "Bataiye, aapki rashi kaun si hai? 👇"),
    "rashifal": ("🔮 {rashi} राशि · आज का राशिफल\n\n{text}{lucky}",
                 "🔮 {rashi} rashi · aaj ka rashifal\n\n{text}{lucky}"),
    "nudge": ("यह राशिफल हर {rashi} राशि वाले के लिए है 🙏\n"
              "पर आपकी कुंडली सिर्फ़ आपकी है — आपके जन्म के पल में ग्रह कहाँ थे, यही आपका असली स्वभाव "
              "और आपका आने वाला समय बताता है।\n"
              "अपनी निजी रीडिंग देखें? पहली रीडिंग बिल्कुल फ्री है।",
              "Yeh rashifal har {rashi} rashi wale ke liye hai 🙏\n"
              "Par aapki kundli sirf aapki hai — aapke janm ke pal mein grah kahan the, yahi aapka asli swabhav "
              "aur aapka aane wala samay batata hai.\n"
              "Apni niji reading dekhein? Pehli reading bilkul free hai."),
    "kundli": ("बहुत बढ़िया 🙏 बस 3 छोटी बातें चाहिए — आपका नाम, जन्म तारीख, और जन्म का समय और जगह। "
               "एक मिनट लगेगा।\nपहले, आपका नाम क्या है?",
               "Bahut badhiya 🙏 Bas 3 chhoti baatein chahiye — aapka naam, janm tareekh, aur janm ka samay aur "
               "jagah. Ek minute lagega.\nPehle, aapka naam kya hai?"),
    "no_rashi": ("कोई बात नहीं 🙏 आपकी जन्म तारीख से मैं आपकी राशि भी बता दूँगा और पूरी कुंडली भी।\n"
                 "बस 3 छोटी बातें चाहिए — नाम, जन्म तारीख, और जन्म का समय और जगह।\nपहले, आपका नाम क्या है?",
                 "Koi baat nahi 🙏 Aapki janm tareekh se main aapki rashi bhi bata doonga aur poori kundli bhi.\n"
                 "Bas 3 chhoti baatein chahiye — naam, janm tareekh, aur janm ka samay aur jagah.\n"
                 "Pehle, aapka naam kya hai?"),
}


def t(key: str, deva: bool, **kw) -> str:
    hi, en = TEXT[key]
    return (hi if deva else en).format(**kw)


def _plain(text: str) -> str:
    return " ".join(_WORD.findall(text.lower()))


def intent(text: str) -> str | None:
    """Which first-minute button (or the same words typed) this is."""
    p = _plain(text)
    if not p:
        return None
    if p == _plain(NO_RASHI) or re.search(r"(rashi|राशि)\s*(nahi|nahin|नहीं)\s*(pata|पता)", p):
        return "no_rashi"
    if p == _plain(OTHER_RASHI) or re.search(r"(dusri|doosri|दूसरी)\s*(rashi|राशि)", p):
        return "other"
    if re.search(r"राशिफल|rashifal|rashiphal|horoscope", p):
        return "rashifal"
    if re.search(r"कुंडली|कुण्डली|kundli|kundali|kundale", p) and len(p.split()) <= 6:
        return "kundli"
    return None


def match_rashi(text: str) -> int | None:
    words = [w for w in _plain(text).split() if w not in _RASHI_WORDS]
    if not words or len(words) > 2:
        return None
    for i, names in enumerate(ALIASES):
        if any(w in names for w in words):
            return i
    return None


def today_ist():
    return datetime.now(IST).date()


def rashifal_for(store, index: int, day=None) -> tuple[str, str, int | None]:
    """Today's text for one rashi: the day's reel text if it was made, else a safe line from the sky."""
    day = day or today_ist()
    try:
        row = next((r for r in store.reels_since(day) if r["day"] == day and r["rashi"] == index), None)
    except Exception:  # noqa: BLE001 — no reels table / DB hiccup: use the fallback
        row = None
    if row and row.get("text"):
        return row["text"], row.get("colour") or "", row.get("number")
    try:
        from reels.rashifal import compute_day, fallback_text
        d = compute_day(day)
        r = d.rashis[index]
        return fallback_text(d, r), r.colour, r.number
    except Exception as exc:  # noqa: BLE001
        log.warning("No rashifal for %s: %s", index, exc)
        return ("आज का दिन शांत मन से शुरू करें, अपनों से अच्छी बात करें और अपने काम पर भरोसा रखें। "
                "ईश्वर को प्रणाम करके दिन शुरू कीजिए।"), "", None


def rashifal_message(store, index: int, deva: bool = True, day=None) -> str:
    text, colour, number = rashifal_for(store, index, day)
    bits = []
    if colour:
        bits.append(f"🎨 शुभ रंग: {colour}")
    if number:
        bits.append(f"🔢 शुभ अंक: {number}")
    lucky = ("\n\n" + "   ".join(bits)) if bits else ""
    return t("rashifal", True, rashi=RASHIS[index][1], text=text, lucky=lucky)   # the text itself is Hindi
