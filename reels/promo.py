"""
Daily promo reels — 2 a day, made fully automatically (no manual step):

  host   (12:30 PM)  a woman's voice, opening on stock footage of a woman in Indian dress
  guruji (7:30 PM)   Guruji's voice, over temple / diya / night-sky footage

Each script follows a classic short-ad structure, in simple Hindi:
  1. HOOK   — stops the scroll in 2 seconds (a relatable feeling, a question, a surprising truth)
  2. DREAM  — what they hope for: peace of mind, the right job, the right partner, clarity
  3. OFFER  — what Guruji really gives (written by code, so it's always true): free first reading,
              no app or sign-up, any time of day
  4. NOW    — honest urgency tied to today's real date/sky ("आज चंद्रमा…", "साल ख़त्म होने से पहले")
  5. CTA    — the spoken "link in the comments / profile" ending

Never fear, fake scarcity ("only 10 slots"), fake numbers ("1 lakh log"), fake reviews,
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

# The spoken call to action at the end (made once per voice, then reused).
ENDINGS = {
    "facebook": "गुरुजी से बात करने के लिए, कमेंट में लिंक पर क्लिक करें।",
    "instagram": "गुरुजी से बात करने के लिए, प्रोफ़ाइल में लिंक पर क्लिक करें।",
}

# The offer — always true, chosen by code (never invented by the AI).
OFFERS = {
    "host": [
        "बस अपनी जन्म तारीख बताइए, गुरुजी आपकी कुंडली देखकर आपका स्वभाव बताएँगे, बिल्कुल फ्री।",
        "न कोई ऐप, न साइन-अप, सीधे गुरुजी से अपनी कुंडली पर बात कीजिए, पहली रीडिंग फ्री।",
        "दिन हो या रात, गुरुजी आपकी बात सुनते हैं, और पहली रीडिंग बिल्कुल फ्री है।",
    ],
    "guruji": [
        "बस अपनी जन्म तारीख बताइए, मैं आपकी कुंडली देखकर आपका स्वभाव बताऊँगा, बिल्कुल फ्री।",
        "न कोई ऐप, न साइन-अप, सीधे मुझसे अपनी कुंडली पर बात कीजिए, पहली रीडिंग फ्री।",
        "दिन हो या रात, मैं आपकी बात सुनता हूँ, और पहली रीडिंग बिल्कुल फ्री है।",
    ],
}

# Hook angles. Each day each presenter gets a different one.
# (key, instruction for the AI, ready-made safe example: hook, dream, now)
FORMATS = [
    ("hidden_feelings", "A feeling they hide from everyone (Moon sign), then what their heart really wants",
     ("आप सबके सामने मुस्कुराते हैं, पर अपने मन की बात किसी से नहीं कहते?",
      "आपकी चंद्र राशि बताती है कि आपके मन को सच में किस चीज़ की तलाश है।",
      "आज चंद्रमा {moon} राशि में है, मन की बात समझने का अच्छा दिन है।")),
    ("dream_life", "Their dreams — own home, good job, the right partner — and what the stars point towards",
     ("अपना घर, अच्छी नौकरी, सही जीवनसाथी, आपका सपना क्या है?",
      "आपकी कुंडली बताती है कि आपकी असली ताक़त कहाँ है, और किस दिशा में मेहनत रंग लाएगी।",
      "आज {weekday} है, नई शुरुआत की सोच के लिए अच्छा दिन।")),
    ("year_ahead", "The coming year — what kind of year it could be for them (positive, no predictions of events)",
     ("आने वाला साल आपके लिए कैसा रहेगा?",
      "कौन सा समय नई शुरुआत के लिए अच्छा है, और किस बात पर ध्यान देना है, कुंडली इसका इशारा देती है।",
      "साल बदलने से पहले, एक बार अपनी कुंडली ज़रूर देख लीजिए।")),
    ("career", "Career confusion — change jobs or stay? The 10th house of the kundli",
     ("नौकरी बदलें या रुकें, यही सोचते रहते हैं?",
      "कुंडली का दसवाँ घर आपके काम और आपकी असली ताक़त के बारे में बहुत कुछ कहता है।",
      "आज ही जानिए, फ़ैसला लेने से पहले।")),
    ("marriage", "Marriage talks in the family — what the 7th house says about relationships (no promises)",
     ("घर में शादी की बात चल रही है?",
      "कुंडली का सातवाँ घर बताता है कि आपको कैसा साथी समझ पाएगा, और रिश्तों में आपकी ताक़त क्या है।",
      "बात आगे बढ़ने से पहले, एक बार अपनी कुंडली देख लीजिए।")),
    ("late_night", "Thoughts that keep them awake at night; Guruji is there any time",
     ("रात को नींद नहीं आती, मन में सवाल घूमते रहते हैं?",
      "कभी-कभी बस किसी से बात करने से मन हल्का हो जाता है, और रास्ता साफ़ दिखने लगता है।",
      "आज रात ही अपने मन का सवाल पूछिए।")),
    ("three_rashis", "Name 3 rashis the Moon supports today (from the facts) — 'is yours one of them?'",
     ("आज चंद्रमा इन राशियों का साथ दे रहा है, {good}।",
      "क्या आपकी राशि भी इनमें है? और आपकी कुंडली में आज कौन सा ग्रह आपके साथ है?",
      "यह बात आज के दिन की है, आज ही जानिए।")),
    ("nakshatra", "Their birth nakshatra reveals their true nature",
     ("आप किस नक्षत्र में पैदा हुए, क्या आप जानते हैं?",
      "जन्म का नक्षत्र आपका असली स्वभाव बताता है, जो शायद आप भी पूरी तरह नहीं जानते।",
      "आज {nakshatra} नक्षत्र है, अपना नक्षत्र जानने का अच्छा दिन।")),
    ("mulank", "Numerology mulank from the birth date — the nature of their number",
     ("आपकी जन्म तारीख का अंक, आपके बारे में बहुत कुछ कहता है।",
      "मूलांक बताता है कि आप फ़ैसले कैसे लेते हैं, और किस काम में आप सबसे आगे निकलते हैं।",
      "आज ही अपना मूलांक और अपनी कुंडली देखिए।")),
    ("myth", "Calm a common astrology fear (Sade Sati, Mangal) — understand it, don't fear it",
     ("साढ़े साती के नाम से डर लगता है?",
      "ग्रह डराने के लिए नहीं, समझाने के लिए होते हैं, हर समय कुछ अच्छा सिखाता है।",
      "डरिए मत, आज ही समझिए कि आपकी कुंडली असल में क्या कहती है।")),
    ("private", "Hesitant to share their problems with anyone? Talking to Guruji is private",
     ("अपनी बात किसी से कहने में झिझक होती है?",
      "गुरुजी से बात पूरी तरह निजी है, बस आप और आपकी कुंडली।",
      "मन की बात मन में मत रखिए, आज ही पूछिए।")),
    ("strength", "Their biggest hidden strength according to the kundli",
     ("आपकी सबसे बड़ी ताक़त क्या है, आप जानते हैं?",
      "हर कुंडली में एक ऐसी ताक़त छुपी होती है, जो सही समय पर सब बदल देती है।",
      "आज {weekday} है, अपनी ताक़त जानने का अच्छा दिन।")),
]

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
    if len(lines["dream"].split()) > 22 or len(lines["now"].split()) > 14:
        out.append("too_long")
    words = len(text.split())
    if words < 14 or words > 46:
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


def _fill(text: str, d: Day) -> str:
    good = [r.name_hi for r in d.rashis if r.tone == "good"][:3]
    return text.format(moon=d.moon_rashi_hi, weekday=d.weekday_hi, nakshatra=d.nakshatra_hi,
                       good=", ".join(good) or "मेष, सिंह, धनु")


SYSTEM = """You write short Hindi ad scripts for Instagram/Facebook reels for "Guruji", a Vedic astrology
chat service in India (people chat with Guruji on a website about their kundli). The reel must STOP THE SCROLL
in 2 seconds, make the viewer feel understood, make them dream a little, and want to talk to Guruji today.

Write three spoken lines, in simple everyday Hindi in Devanagari script (no English words, no Roman letters):
- "hook": max 12 words. A relatable feeling, a direct question, or a surprising truth. No greetings.
- "dream": max 20 words. What they truly hope for (peace of mind, the right job, the right partner, clarity
  about themselves) and how the kundli helps them understand it. Warm and hopeful.
- "now": max 12 words. Honest urgency tied to TODAY (today's weekday, Moon or nakshatra from the facts, or the
  year ending) — e.g. "आज चंद्रमा कर्क राशि में है, मन की बात समझने का अच्छा दिन।"
An offer line and the "link in the comments" line are added by us after your lines — don't write them.

NEVER: fear (bad times, dosh, curse, Sade Sati as a threat), death, illness, accidents, court cases, pregnancy,
money or lottery promises, "100%", guarantees, miracles, fake numbers ("लाखों लोग"), fake reviews or customer
stories, fake scarcity ("सीमित", "आखिरी मौका", "सिर्फ आज"), pressure ("वरना", "पछताएँगे"), anything flirty or
about looks, the word AI, hashtags, links or emojis.
Also write "caption": 1–2 short, catchy Hindi lines for the post caption (no link, no hashtags).
Return ONLY JSON: {"hook": "...", "dream": "...", "now": "...", "caption": "..."}"""


def pick_format(day: date, who: str) -> tuple[str, str, tuple[str, str, str]]:
    options = [f for f in FORMATS if f[0] != "year_ahead" or day.month in (11, 12, 1)]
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
            f"The offer line we add after yours: {offer}\nWrite today's reel.")}]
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


def spoken(script: dict) -> str:
    return " ".join(s if s[-1:] in "।?!" else s + "।" for s in sentences(script))


def caption(script: dict, link: str, platform: str, credit: str = "") -> str:
    lines = [script["caption"], ""]
    lines.append(f"🙏 गुरुजी से अपनी कुंडली पर बात करें, पहली रीडिंग फ्री 👉 {link}" if platform == "facebook"
                 else "🙏 गुरुजी से अपनी कुंडली पर बात करें, पहली रीडिंग फ्री — लिंक प्रोफ़ाइल में ☝️")
    lines += ["", "#ज्योतिष #कुंडली #राशिफल #astrology #jyotish #kundli #horoscope #guruji"]
    if credit:
        lines += ["", credit]
    return "\n".join(lines)
