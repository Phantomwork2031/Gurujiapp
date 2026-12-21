"""
Daily promo reels — 2 a day, made fully automatically — selling the personal yearly
report (₹299, gurujiastro.org/2027):

  host   (12:30 PM)  a warm woman's voice, opening on stock footage of a woman in Indian dress
  guruji (7:30 PM)   Guruji's voice, over temple / diya / night-sky footage

Each script is a short ad in simple Hindi:
  1. HOOK   — stops the scroll in 2 seconds: a dream, a question about their own year
  2. DREAM  — what they hope for in the new year and how the kundli shows the right time
  3. OFFER  — written by code so it's always true: their own report, 12 months, lucky dates,
              3 golden months free to see first, ₹299
  4. NOW    — honest timing (the new year is starting) — never fake scarcity
  5. CTA    — the spoken "link in the comments / profile" ending

Never fear, fake scarcity ("only 10 left"), fake numbers ("1 lakh log"), fake reviews,
guarantees, health/legal/money promises or flirting — checked by code before anything is used.
The footage comes from Pexels (reels/stock.py); reels/promo_video.py renders the video.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date

from reels.rashifal import Day

log = logging.getLogger("reels.promo")


@dataclass(frozen=True)
class Presenter:
    key: str
    label: str            # shown in the admin panel
    slot: int             # position in the day's list (after the 12 rashis)
    post_hour: float      # India time
    persona: str          # for the script writer
    voice: str            # Gemini voice name


PRESENTERS = {
    "host": Presenter(
        key="host", label="प्रोमो · होस्ट", slot=12, post_hour=12.5,
        persona="a warm young woman's voice, like a close friend telling you about something that helped her "
                "understand herself — curious, confident, caring. She talks about Guruji in the third person "
                "(\"गुरुजी आपको बताएँगे\"). She never claims to be a customer and never tells a personal story.",
        voice="Kore"),
    "guruji": Presenter(
        key="guruji", label="प्रोमो · गुरुजी", slot=13, post_hour=19.5,
        persona="Guruji himself — a kind, wise elderly Vedic astrologer, calm and fatherly, speaking directly to "
                "the viewer in first person (\"मैं आपकी कुंडली देखूँगा\").",
        voice="Charon"),
}

PRODUCT_PATH = "/2027"
PRICE = 299

# The spoken call to action at the end (made once per voice, then reused).
ENDINGS = {
    "facebook": "अपनी निजी रिपोर्ट के लिए, कमेंट में दिए लिंक पर क्लिक करें।",
    "instagram": "अपनी निजी रिपोर्ट के लिए, प्रोफ़ाइल में दिए लिंक पर क्लिक करें।",
}
END_CARD = ("अपना 2027", "जानिए", f"निजी वर्षफल रिपोर्ट · ₹{PRICE}")

# The offer — always true, chosen by code (never invented by the AI).
OFFERS = {
    "host": [
        f"आपकी जन्म तारीख से बनी आपकी निजी 2027 रिपोर्ट, हर महीने का हाल और आपकी शुभ तारीखें, सिर्फ़ ₹{PRICE} में।",
        f"अपने तीन सुनहरे महीने पहले मुफ़्त में देखिए, और पूरी रिपोर्ट सिर्फ़ ₹{PRICE} में।",
        f"बारह महीने, शुभ तारीखें, काम, पैसा, रिश्ते और मन, सब आपकी अपनी कुंडली से, सिर्फ़ ₹{PRICE} में।",
    ],
    "guruji": [
        f"आपकी जन्म तारीख से मैं आपका पूरा 2027 लिखकर दूँगा, हर महीने का हाल और शुभ तारीखें, सिर्फ़ ₹{PRICE} में।",
        f"अपने तीन सुनहरे महीने पहले मुफ़्त में देखिए, और पूरी रिपोर्ट सिर्फ़ ₹{PRICE} में।",
        f"बारह महीने, आपकी शुभ तारीखें, काम, पैसा, रिश्ते और मन, सिर्फ़ ₹{PRICE} में।",
    ],
}

# Hook angles for the yearly report. Each day each presenter gets a different one.
# (key, instruction for the AI, ready-made safe example: hook, dream, now)   {when} = honest timing
FORMATS = [
    ("golden_months", "Imagine knowing in advance which month of 2027 is YOURS — the right time for every big step",
     ("सोचिए, अगर पहले से पता हो कि 2027 का कौन सा महीना आपका है।",
      "तो नौकरी, घर या रिश्ता, हर बड़ा क़दम आप सही समय पर उठा सकते हैं।",
      "{when}, अपने सुनहरे महीने जान लीजिए।")),
    ("your_year", "However 2026 went, 2027 can be their year — they just need to know when the stars support them",
     ("2026 जैसा भी गया, 2027 आपका साल बन सकता है।",
      "बस यह जानना ज़रूरी है कि सितारे आपका साथ कब देंगे।",
      "{when}, अपना 2027 देख लीजिए।")),
    ("three_months", "Which are THEIR 3 golden months of 2027? The kundli points to them",
     ("आपके 2027 के तीन सबसे सुनहरे महीने कौन से हैं?",
      "आपकी कुंडली इनकी तरफ़ इशारा करती है, और ये आप मुफ़्त में देख सकते हैं।",
      "{when}, एक बार देख लीजिए।")),
    ("dream_home", "Their dream for 2027 (own home, car, recognition) — every dream has its right time",
     ("अपना घर, अपनी गाड़ी, अपनी पहचान, 2027 में आपका सपना क्या है?",
      "हर सपने का एक सही समय होता है, आपकी कुंडली बताती है वह कब है।",
      "{when}, अपना समय जान लीजिए।")),
    ("lucky_dates", "Imagine having their own lucky dates for the whole year on their phone",
     ("सोचिए, आपके फ़ोन में पूरे साल की आपकी अपनी शुभ तारीखें हों।",
      "इंटरव्यू, नई शुरुआत, ज़रूरी बातचीत, हर काम के लिए सही दिन।",
      "{when}, अपनी तारीखें देख लीजिए।")),
    ("love", "Their best time for love and relationships in 2027 (no promises of marriage)",
     ("2027 में रिश्तों के लिए आपका सबसे अच्छा समय कब है?",
      "दिल की बात कहने का सही महीना, आपकी कुंडली में छुपा है।",
      "{when}, अपना महीना जान लीजिए।")),
    ("career", "Job change or promotion — which month of 2027 is golden for their work",
     ("नौकरी बदलनी है, या आगे बढ़ना है?",
      "2027 का कौन सा महीना आपके काम के लिए सुनहरा है, यह आपकी कुंडली बताती है।",
      "{when}, अपनी योजना बना लीजिए।")),
    ("year_question", "The one question everyone has at the turn of the year: what will next year bring me?",
     ("साल बदलने वाला है, और मन में एक ही सवाल है।",
      "नया साल मेरे लिए क्या लेकर आएगा? जवाब आपकी अपनी कुंडली में है।",
      "{when}, अपना जवाब देख लीजिए।")),
    ("whole_year", "Their whole 2027 in one place, with their name — 12 months, their own good days",
     ("आपका पूरा 2027, आपके नाम से, एक ही जगह।",
      "बारह महीने, हर महीने का हाल, और आपके अपने शुभ दिन।",
      "{when}, अपनी रिपोर्ट बनवाइए।")),
    ("rhythm", "Every year has months to run and months to rest — know which is which for you",
     ("हर साल में कुछ महीने दौड़ने के होते हैं, और कुछ रुकने के।",
      "जानिए 2027 में आपके लिए कौन सा महीना कौन सा है।",
      "{when}, अपना साल समझ लीजिए।")),
    ("new_start", "New year, new start — but from which month? The kundli shows their best start",
     ("नया साल, नई शुरुआत, पर किस महीने से?",
      "आपकी कुंडली बताती है कि नई शुरुआत के लिए आपका सबसे अच्छा समय कब है।",
      "{when}, अपना महीना जान लीजिए।")),
    ("gift", "A gift for parents: their own 2027 report from their birth date — a loving new-year gift",
     ("माँ-पापा का 2027 कैसा रहेगा?",
      "उनकी जन्म तारीख से उनकी अपनी रिपोर्ट बनवाइए, नए साल का सबसे प्यारा तोहफ़ा।",
      "{when}, अपनों को कुछ अनोखा दीजिए।")),
    ("effort", "Which month of 2027 will their hard work start to show — plan work and money wisely",
     ("2027 में मेहनत का फल किस महीने दिखेगा?",
      "आपके सुनहरे महीने, काम और पैसों की सही योजना बनाने में मदद करते हैं।",
      "{when}, अपने महीने देख लीजिए।")),
]
TURN_OF_YEAR_ONLY = {"year_question", "gift"}       # only around the new year (Nov 15 – Jan 20)

# Fear, health, legal, money promises, fake proof, pressure, flirting.
PROMO_BANNED = re.compile(
    r"100\s*%|सौ\s*प्रतिशत|गारंटी|पक्का\s*(होगा|मिलेगा)|ज़रूर\s*(होगा|मिलेगा)|जरूर\s*(होगा|मिलेगा)|चमत्कार|"
    r"मौत|मृत्यु|दुर्घटना|हादसा|बीमार|रोग|अस्पताल|डॉक्टर|दवा|इलाज|कोर्ट|मुकदमा|तलाक|गर्भ|प्रेगनें|"
    r"संकट|दोष|श्राप|बुरा\s*समय|ख़राब\s*समय|खराब\s*समय|बर्बाद|नुकसान|नुक़सान|लॉटरी|जैकपॉट|निवेश|शेयर\s*(बाज़ार|बाजार|मार्केट)|"
    r"करोड़|लाखों|हज़ारों|हजारों|\d+\s*(लाख|हज़ार|हजार)|ग्राहक|रिव्यू|मेरी\s*(दोस्त|सहेली|बहन|मौसी)|"
    r"सीमित|आखिरी\s*मौका|आख़िरी\s*मौका|अंतिम\s*मौका|सिर्फ़?\s*आज|जल्दी\s*करें|वरना|नहीं\s*तो|पछता|"
    r"सेक्सी|हॉट|खूबसूरत\s*लड़की|मुझसे\s*दोस्ती|डेट|AI|एआई|https?://|www\.|#")


def problems(lines: dict) -> list[str]:
    out = []
    text = " ".join(lines.get(k, "") for k in ("hook", "dream", "now"))
    if not all(lines.get(k, "").strip() for k in ("hook", "dream", "now")):
        return ["missing"]
    if len(lines["hook"].split()) > 14:
        out.append("hook_too_long")
    if len(lines["dream"].split()) > 18 or len(lines["now"].split()) > 12:
        out.append("too_long")
    words = len(text.split())
    if words < 14 or words > 40:
        out.append("length")
    if PROMO_BANNED.search(text):
        out.append("banned_claim")
    letters = [c for c in text if c.isalpha()]
    if not letters or any(not ("\u0900" <= c <= "\u097f") for c in letters):
        out.append("not_devanagari")
    return out


def facts_for(d: Day) -> str:
    good = [r.name_hi for r in d.rashis if r.tone == "good"][:3]
    return (f"आज: {d.weekday_hi}, {d.date_hi}; तिथि {d.tithi_hi} ({d.paksha_hi}); चंद्रमा {d.moon_rashi_hi} राशि में, "
            f"{d.nakshatra_hi} नक्षत्र। आज चंद्रमा इन राशियों के लिए अच्छा: {', '.join(good)}।")


def when(day: date) -> str:
    """Honest timing words for 'now' lines."""
    if day < date(2027, 1, 1):
        return "नया साल शुरू होने से पहले"
    if day.month == 1:
        return "नए साल की शुरुआत में ही"
    return "आज ही"


def _fill(text: str, d: Day) -> str:
    good = [r.name_hi for r in d.rashis if r.tone == "good"][:3]
    return text.format(moon=d.moon_rashi_hi, weekday=d.weekday_hi, nakshatra=d.nakshatra_hi,
                       good=", ".join(good) or "मेष, सिंह, धनु", when=when(d.day))


SYSTEM = """You write short Hindi ad scripts for Instagram/Facebook reels for "Guruji", a Vedic astrology service
in India. The product: a PERSONAL 2027 YEARLY REPORT (वर्षफल) made from the buyer's own birth details — all 12 months,
their 3 golden months (which anyone can see free first), their lucky dates for every month, work, money, relationships
and peace of mind, their lucky colour, number and mantra. The reel must STOP THE SCROLL in 2 seconds, make the viewer
DREAM about their own new year, and want to see their own 2027 right now.

Write three spoken lines, in simple everyday Hindi in Devanagari script (no English words, no Roman letters):
- "hook": max 12 words. Dreamy and personal: "सोचिए…", a direct question about THEIR 2027, or a surprising truth.
  No greetings.
- "dream": max 15 words. What they long for in the new year (own home, the right job, love, peace, recognition) and
  how their kundli shows the right time for it. Warm, hopeful, vivid.
- "now": max 10 words. Honest timing only — the new year is starting (use the words given) — e.g.
  "नया साल शुरू होने से पहले, अपने सुनहरे महीने जान लीजिए।"
An offer line (price etc.) and the "link in the comments" line are added by us after your lines — don't write them,
and don't mention the price.

NEVER: fear (bad times, dosh, curse, Sade Sati as a threat), death, illness, accidents, court cases, pregnancy,
money or lottery promises, "100%", guarantees ("ज़रूर होगा"), miracles, fake numbers ("लाखों लोग"), fake reviews or
customer stories, fake scarcity ("सीमित", "आखिरी मौका", "सिर्फ आज"), pressure ("वरना", "पछताएँगे"), anything flirty
or about looks, the word AI, hashtags, links or emojis.
Also write "caption": 1–2 short, dreamy Hindi lines for the post caption (no link, no hashtags, no price).
Return ONLY JSON: {"hook": "...", "dream": "...", "now": "...", "caption": "..."}"""


def pick_format(day: date, who: str) -> tuple[str, str, tuple[str, str, str]]:
    turn_of_year = (day.month == 11 and day.day >= 15) or day.month == 12 or (day.month == 1 and day.day <= 20)
    options = [f for f in FORMATS if f[0] not in TURN_OF_YEAR_ONLY or turn_of_year]
    i = (day.toordinal() * 2 + (0 if who == "host" else 5)) % len(options)
    return options[i]


def pick_offer(day: date, who: str) -> str:
    offers = OFFERS[who]
    return offers[(day.toordinal() + (0 if who == "host" else 1)) % len(offers)]


def write_script(d: Day, who: str, router=None, attempts: int = 2) -> dict:
    p = PRESENTERS[who]
    fmt_key, fmt_how, example = pick_format(d.day, who)
    ex = dict(zip(("hook", "dream", "now"), (_fill(t, d) for t in example)))
    offer = pick_offer(d.day, who)
    if router is not None:
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": (
            f"Speaker: {p.persona}\nAngle: {fmt_how}\nExample of the style (don't copy it): "
            f"{json.dumps(ex, ensure_ascii=False)}\nToday's astrology facts: {facts_for(d)}\n"
            f"Timing words to use in \"now\": {when(d.day)}\nThe offer line we add after yours: {offer}\n"
            "Write today's reel.")}]
        for _ in range(attempts):
            try:
                res = router.chat(messages, max_tokens=500, temperature=0.9, json_mode=True)
                data = json.loads(res.text)
                lines = {k: re.sub(r"\s+", " ", str(data.get(k, ""))).strip().strip("\"'") for k in
                         ("hook", "dream", "now", "caption")}
            except Exception as exc:  # noqa: BLE001 — busy or bad JSON: try again / fall back
                log.warning("Promo script for %s failed: %s", who, str(exc)[:150])
                continue
            bad = problems(lines)
            if lines["caption"] and PROMO_BANNED.search(lines["caption"]):
                bad.append("caption_claim")
            if not bad:
                return _script(who, fmt_key, lines, offer, f"ai:{res.provider}")
            log.info("Rewrite promo %s (%s)", who, ",".join(bad))
            messages = messages + [{"role": "assistant", "content": res.text},
                                   {"role": "user", "content": f"That broke the rules ({', '.join(bad)}). Rewrite."}]
    return _script(who, fmt_key, {**ex, "caption": ex["hook"]}, offer, "fallback")


def _script(who: str, fmt: str, lines: dict, offer: str, source: str) -> dict:
    return {"who": who, "format": fmt, "hook": lines["hook"], "dream": lines["dream"], "offer": offer,
            "now": lines["now"], "caption": lines.get("caption") or lines["hook"], "source": source}


def sentences(script: dict) -> list[str]:
    """What is spoken (before the ending), in order — also the on-screen captions."""
    return [script["hook"], script["dream"], script["offer"], script["now"]]


SAY = {f"₹{PRICE}": "दो सौ निन्यानवे रुपये", "2027": "दो हज़ार सत्ताईस", "2026": "दो हज़ार छब्बीस"}


def say(text: str) -> str:
    """Numbers written the way they should be heard (the voice reads Hindi words best)."""
    for k, v in SAY.items():
        text = text.replace(k, v)
    return text


def spoken(script: dict) -> str:
    return say(" ".join(s if s[-1:] in "।?!" else s + "।" for s in sentences(script)))


def caption(script: dict, link: str, platform: str, credit: str = "") -> str:
    """`link` is the site address; Facebook gets the counted /2027/fb link, Instagram the bio."""
    lines = [script["caption"], "", f"✨ अपना 2027 जानिए — आपकी निजी वर्षफल रिपोर्ट, सिर्फ़ ₹{PRICE}",
             "🌟 अपने 3 सुनहरे महीने पहले मुफ़्त में देखें"]
    lines.append(f"👉 {link}{PRODUCT_PATH}/fb" if platform == "facebook" else "👉 लिंक प्रोफ़ाइल में ☝️")
    lines += ["", "#2027 #वर्षफल #राशिफल2027 #ज्योतिष #कुंडली #astrology #horoscope2027 #newyear"]
    if credit:
        lines += ["", credit]
    return "\n".join(lines)
