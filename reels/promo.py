"""
Daily promo reels — realistic video made by the owner in the Gemini app (Veo).

Every morning this writes, for the host (a woman in a saree) and for Guruji:
  1. a scroll-stopping hook script (Gemini, from today's real astrology facts,
     one of 12 rotating hook formats, strict safety checks), and
  2. a ready-to-paste Veo prompt: keep-the-same-person instructions, scene,
     framing, voice, and the exact Hindi dialogue ending with "कमेंट में लिंक है।"

The owner copies the prompt (🎬 Reels tab), makes the 8-second video in the
Gemini app with the presenter's photo attached, and uploads it in the panel.
reels-post then posts it at 12:30 PM (host) and 7:30 PM (Guruji) — only when
"Auto-post promo reels" is ON in ⚙️ Settings.
(Veo in the Gemini app has no free official API, so this one step stays manual.)
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date

from reels.rashifal import Day
from reels.rashifal import problems as base_problems

log = logging.getLogger("reels.promo")
ENDING_TEXT = "कमेंट में लिंक है।"


@dataclass(frozen=True)
class Presenter:
    key: str
    label: str            # shown in the admin panel
    slot: int             # position in the day's list (after the 12 rashis)
    post_hour: float      # India time
    persona: str          # for the script writer
    look: str             # for Veo: keep the same person
    scene: str            # for Veo: where and how
    voice: str            # for Veo: how they sound


PRESENTERS = {
    "host": Presenter(
        key="host", label="प्रोमो · होस्ट", slot=12, post_hour=12.5,
        persona="a warm, graceful young Indian woman who introduces Guruji. She speaks like a close friend "
                "sharing something intriguing — curious, confident, a little mysterious. Never flirty, never about "
                "her own looks or romance with the viewer.",
        look="the woman in the attached photo. Keep her face, long wavy black hair, bindi, gold jewellery and "
             "purple saree exactly the same as in the photo",
        scene="a warm, softly lit room with a framed golden zodiac chart and a glowing brass diya behind her. "
              "Elegant medium close-up from the shoulders up, graceful and tasteful. She looks straight into the "
              "camera with a warm, knowing smile, small natural head movements and one gentle hand gesture",
        voice="a soft, warm, confident young Indian woman's voice"),
    "guruji": Presenter(
        key="guruji", label="प्रोमो · गुरुजी", slot=13, post_hour=19.5,
        persona="Guruji himself — a kind, wise elderly Vedic astrologer, calm and fatherly, speaking directly "
                "to the viewer.",
        look="the elderly man in the attached photo. Keep his face, white hair and beard, round gold glasses, red "
             "tilak, saffron kurta, rudraksha mala and cream shawl exactly the same as in the photo",
        scene="his study with old books, brass pots and marigold garlands in warm morning light. Medium shot, "
              "seated at his wooden table with a kundli chart and a small diya. He looks into the camera with a "
              "kind smile and natural, slow movements",
        voice="a calm, deep, warm elderly Indian man's voice, speaking slowly"),
}

# Hook formats that stop the scroll. Each day each presenter gets a different one.
FORMATS = [
    ("secret", "What their Moon sign says they hide from others",
     "आपकी चंद्र राशि बताती है कि आप दिल की कौन-सी बात किसी से नहीं कहते…"),
    ("question", "A relatable emotional question the viewer instantly says yes to",
     "क्या आप भी सबका ख़याल रखते हैं… पर आपका ख़याल कोई नहीं रखता?"),
    ("three_rashis", "Name 3 rashis for which today's/this week's Moon is supportive (use the facts given)",
     "इस हफ़्ते इन तीन राशियों के लिए चंद्रमा साथ दे रहा है…"),
    ("myth", "Bust a common astrology fear with a calm, positive truth",
     "लोग कहते हैं साढ़ेसाती हमेशा बुरी होती है… पर सच कुछ और है।"),
    ("rashi_spotlight", "Spotlight the 'rashi of the day' — its biggest strength",
     "अगर आपकी राशि कर्क है, तो यह आपके लिए है…"),
    ("nakshatra", "Spotlight today's nakshatra and the nature of people born in it",
     "आज ज्येष्ठा नक्षत्र है — इस नक्षत्र में जन्मे लोग अपना दर्द छुपा लेते हैं…"),
    ("free_reading", "Invite them to get their first kundli reading free (the first reading IS free)",
     "सिर्फ़ अपनी जन्म तारीख़ बताइए — गुरुजी आपका स्वभाव बता देंगे, बिल्कुल मुफ़्त।"),
    ("day", "Today's weekday and its deity/planet, with one free simple remedy",
     "आज बुधवार है — गणेश जी का दिन। एक छोटा-सा काम आपका दिन बदल सकता है…"),
    ("mulank", "Numerology mulank (sum of birth date digits) — the nature of one mulank",
     "अगर आपका जन्म 1, 10, 19 या 28 तारीख़ को हुआ है…"),
    ("people_ask", "A question many people ask astrologers (shaadi, naukri) and how a kundli looks at it — "
                   "general, no promises, no individual stories",
     "बहुत लोग पूछते हैं — मेरी शादी में देरी क्यों हो रही है? कुंडली में यह बात देखी जाती है…"),
    ("tithi", "Today's tithi and what it is traditionally good for",
     "आज अमावस्या है — इस दिन किया गया एक छोटा-सा काम मन को हल्का करता है…"),
    ("pov", "'If you are like this, your Moon is probably…' — trait first, sign reveal second",
     "अगर आप अकेले में बहुत सोचते हैं, पर किसी को बताते नहीं… तो आपकी राशि शायद यह है…"),
]

# Ready-made safe scripts, used when the AI is busy — the reel still goes out.
FALLBACK = {
    "host": [
        ("आपकी राशि बताती है आप क्या छुपाते हैं",
         "आपकी चंद्र राशि बताती है कि आप दिल की कौन-सी बात छुपाते हैं…"),
        ("सबका ख़याल… पर आपका?",
         "क्या आप भी सबका ख़याल रखते हैं, पर अपनी बात मन में रख लेते हैं?"),
    ],
    "guruji": [
        ("आपकी कुंडली क्या कहती है?",
         "बेटा, आपकी कुंडली में आपकी सबसे बड़ी ताक़त छुपी है… आइए, साथ में देखें।"),
        ("डरिए मत, समझिए",
         "ग्रहों से डरिए मत, उन्हें समझिए… हर समय कुछ अच्छा सिखाता है।"),
    ],
}

PROMO_BANNED = re.compile(
    r"100\s*%|सौ\s*प्रतिशत|गारंटी|guarantee|पक्का\s*(होगा|मिलेगा)|ज़रूर\s*होगा|चमत्कार|मेरी\s*(दोस्त|सहेली|मौसी|बहन)|"
    r"एक\s*(आंटी|अंकल|लड़की|लड़के|महिला|आदमी)\s*ने|ग्राहक|रिव्यू|सेक्सी|हॉट|ख़ूबसूरत\s*लड़की|मुझसे\s*बात|डेट|"
    r"सीमित\s*समय|जल्दी\s*करें|आख़िरी\s*मौका|अभी\s*नहीं\s*तो\s*कभी\s*नहीं",
    re.IGNORECASE)


def problems(hook: str, spoken: str) -> list[str]:
    out = [p for p in base_problems(spoken) if p != "length"]
    words = len(spoken.split())
    if words < 7 or words > 17:
        out.append("length")
    if not hook or len(hook.split()) > 9:
        out.append("hook_length")
    if PROMO_BANNED.search(hook + " " + spoken):
        out.append("banned_claim")
    letters = [c for c in hook if c.isalpha()]
    if any(not ("\u0900" <= c <= "\u097f") for c in letters):
        out.append("hook_not_hindi")
    return out


def facts_for(d: Day) -> str:
    good = [r.name_hi for r in d.rashis if r.tone == "good"][:4]
    spot = d.rashis[d.day.toordinal() % 12]
    return (f"आज: {d.weekday_hi}, {d.date_hi}; तिथि {d.tithi_hi} ({d.paksha_hi}); चंद्रमा {d.moon_rashi_hi} राशि में, "
            f"{d.nakshatra_hi} नक्षत्र। आज चंद्रमा इन राशियों के लिए अच्छा: {', '.join(good)}। "
            f"आज की ख़ास राशि: {spot.name_hi}। आज का मुफ़्त उपाय: {d.remedy}।")


SYSTEM = """You write scripts for short Instagram/Facebook reels (8–15 seconds of speech) for "Guruji", a Vedic
astrology chat service in India. The goal: STOP THE SCROLL in the first 2 seconds, keep them watching, and make
them want to talk to Guruji.

Rules:
- Spoken script: simple everyday Hindi in Devanagari, 9–15 words — it must fit in an 8-second video
  together with the closing line. One or two short sentences.
- The FIRST sentence is the hook — curiosity, a relatable feeling, or a surprising truth. No greetings like
  "नमस्ते दोस्तों".
- Do NOT say where the link is — "कमेंट में लिंक है" is added after your script.
- Use only the astrology facts given. Positive and hopeful. NEVER: fear (bad times coming, dosh, curse), death,
  illness, accidents, court cases, pregnancy, money guarantees, "100%", "guaranteed", miracles, fake reviews or
  stories about real customers, urgency ("last chance", "limited time"), anything flirty or about looks.
- Never mention AI. No hashtags, links or emojis in the spoken script.
- "hook": the on-screen headline, 3–7 Hindi words, the most intriguing part.
- "caption": 1–2 short Hindi lines for the post caption (no link, no hashtags).
Return ONLY JSON: {"hook": "...", "spoken": "...", "caption": "..."}"""


def pick_format(day: date, who: str) -> tuple[str, str, str]:
    i = (day.toordinal() * 2 + (0 if who == "host" else 5)) % len(FORMATS)
    return FORMATS[i]


def write_script(d: Day, who: str, router=None, attempts: int = 2) -> dict:
    p = PRESENTERS[who]
    fmt_key, fmt_how, fmt_example = pick_format(d.day, who)
    if router is not None:
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": (
            f"Speaker: {p.persona}\nHook format: {fmt_how}\nExample of the style (don't copy): {fmt_example}\n"
            f"Today's astrology facts: {facts_for(d)}\nWrite today's reel.")}]
        for _ in range(attempts):
            try:
                res = router.chat(messages, max_tokens=400, temperature=0.9, json_mode=True)
                data = json.loads(res.text)
                hook = str(data.get("hook", "")).strip().strip("\"'")
                spoken = re.sub(r"\s+", " ", str(data.get("spoken", ""))).strip()
                caption = str(data.get("caption", "")).strip()
            except Exception as exc:  # noqa: BLE001 — busy or bad JSON: try again / fall back
                log.warning("Promo script for %s failed: %s", who, str(exc)[:150])
                continue
            bad = problems(hook, spoken)
            if not bad:
                return {"who": who, "format": fmt_key, "hook": hook, "spoken": spoken,
                        "caption": caption or hook, "source": f"ai:{res.provider}"}
            log.info("Rewrite promo %s (%s)", who, ",".join(bad))
            messages = messages + [{"role": "assistant", "content": res.text},
                                   {"role": "user", "content": f"That broke the rules ({', '.join(bad)}). Rewrite."}]
    hook, spoken = FALLBACK[who][d.day.toordinal() % len(FALLBACK[who])]
    return {"who": who, "format": "fallback", "hook": hook, "spoken": spoken, "caption": hook, "source": "fallback"}


def caption(script: dict, d: Day, link: str, platform: str) -> str:
    lines = [script["caption"], ""]
    lines.append(f"🙏 गुरुजी से अपनी कुंडली पर बात करें 👉 {link}" if platform == "facebook"
                 else "🙏 गुरुजी से अपनी कुंडली पर बात करें — लिंक प्रोफ़ाइल में ☝️")
    lines += ["", "#ज्योतिष #कुंडली #राशिफल #astrology #jyotish #kundli #horoscope #guruji"]
    return "\n".join(lines)


def dialogue(script: dict) -> str:
    return f"{script['spoken'].rstrip()} {ENDING_TEXT}"


def veo_prompt(script: dict) -> str:
    """Ready to paste into the Gemini app (Video / Veo), with the presenter's photo attached."""
    p = PRESENTERS[script["who"]]
    return (f"Create a photorealistic vertical 9:16 video, 8 seconds long, using {p.look}.\n"
            f"Scene: {p.scene}.\n"
            f"Speech: in clear, natural Hindi, in {p.voice}, with perfect lip sync, say exactly:\n"
            f"\"{dialogue(script)}\"\n"
            "On the last line, gently point downwards.\n"
            "No subtitles, no on-screen text, no logos, no background music. Natural lighting, real skin texture, "
            "cinematic but realistic.")
