"""
Daily promo reels — realistic video made by the owner in the Gemini app (Veo).

Every morning this writes, for the host (a woman in a saree) and for Guruji:
  1. a scroll-stopping hook script (Gemini, from today's real astrology facts,
     one of 12 rotating hook formats, strict safety checks), and
  2. a ready-to-paste Veo prompt: keep-the-same-person instructions, scene,
     framing, voice, and the exact Hindi dialogue ending with "कमेंट में लिंक है।"

The owner copies the prompt (🎬 Reels tab), makes the 8-second video in the
Gemini app (text only — no photo attached: Google doesn't make videos from
photos of realistic-looking people, so the character is described in words,
the same way every day), and uploads it in the panel.
The dialogue is Hinglish (Hindi in English letters) — Veo speaks it most naturally.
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

log = logging.getLogger("reels.promo")
ENDING_TEXT = "Comment mein link hai."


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
        look="a graceful Indian woman in her late twenties with long, wavy black hair, warm brown eyes, a small "
             "red bindi, gold jhumka earrings and a gold choker necklace, wearing an elegant plum-purple saree "
             "with gold embroidery",
        scene="a warm, softly lit room with a framed golden zodiac chart and a glowing brass diya in the "
              "background. Medium close-up from the shoulders up. She looks into the camera with a warm, friendly "
              "smile, small natural head movements and one gentle hand gesture",
        voice="a soft, warm, confident female voice with a natural Indian accent"),
    "guruji": Presenter(
        key="guruji", label="प्रोमो · गुरुजी", slot=13, post_hour=19.5,
        persona="Guruji himself — a kind, wise elderly Vedic astrologer, calm and fatherly, speaking directly "
                "to the viewer.",
        look="a kind Indian man in his late sixties with neatly combed white hair, a short white beard, round "
             "gold-rimmed glasses and a small red tilak, wearing a saffron kurta, a rudraksha mala and a cream "
             "shawl",
        scene="his study with old books, brass pots and marigold garlands in warm morning light. Medium shot, "
              "seated at his wooden table with a kundli chart and a small diya. He looks into the camera with a "
              "kind smile and natural, slow movements",
        voice="a calm, deep, warm older male voice with a natural Indian accent, speaking slowly"),
}

# Hook formats that stop the scroll. Each day each presenter gets a different one.
FORMATS = [
    ("secret", "What their Moon sign says they hide from others",
     "Aapki Chandra rashi batati hai ki aap dil ki kaunsi baat kisi se nahi kehte…"),
    ("question", "A relatable emotional question the viewer instantly says yes to",
     "Kya aap bhi sabka khayal rakhte ho… par aapka khayal koi nahi rakhta?"),
    ("three_rashis", "Name 3 rashis for which today's/this week's Moon is supportive (use the facts given)",
     "Is hafte in teen rashiyon ke liye Chandrama saath de raha hai…"),
    ("myth", "Bust a common astrology fear with a calm, positive truth",
     "Log kehte hain Sade Sati hamesha mushkil hoti hai… par sach kuch aur hai."),
    ("rashi_spotlight", "Spotlight the 'rashi of the day' — its biggest strength",
     "Agar aapki rashi Kark hai, toh yeh aapke liye hai…"),
    ("nakshatra", "Spotlight today's nakshatra and the nature of people born in it",
     "Aaj Jyeshtha nakshatra hai — is nakshatra ke log apni baat dil mein rakhte hain…"),
    ("free_reading", "Invite them to get their first kundli reading free (the first reading IS free)",
     "Bas apni janam tareekh bataiye — Guruji aapka swabhav bata denge, bilkul free."),
    ("day", "Today's weekday and its deity/planet, with one free simple remedy",
     "Aaj Budhwar hai — Ganesh ji ka din. Ek chhota sa kaam aapka din badal sakta hai…"),
    ("mulank", "Numerology mulank (sum of birth date digits) — the nature of one mulank",
     "Agar aapka janam 1, 10, 19 ya 28 tareekh ko hua hai…"),
    ("people_ask", "A question many people ask astrologers (shaadi, naukri) and how a kundli looks at it — "
                   "general, no promises, no individual stories",
     "Bahut log poochte hain — shaadi mein der kyun? Kundli mein yeh baat dekhi jaati hai…"),
    ("tithi", "Today's tithi and what it is traditionally good for",
     "Aaj Amavasya hai — is din ek chhota sa kaam mann ko halka karta hai…"),
    ("pov", "'If you are like this, your Moon is probably…' — trait first, sign reveal second",
     "Agar aap akele mein bahut sochte ho, par kisi ko batate nahi… toh aapki rashi shayad yeh hai…"),
]

# Ready-made safe scripts, used when the AI is busy — the reel still goes out.
FALLBACK = {
    "host": [
        ("Aap kya chhupate ho?",
         "Aapki Chandra rashi batati hai ki aap dil ki kaunsi baat kisi se nahi kehte…"),
        ("Sabka khayal… par aapka?",
         "Kya aap bhi sabka khayal rakhte ho, par apni baat mann mein rakh lete ho?"),
    ],
    "guruji": [
        ("Aapki kundli kya kehti hai?",
         "Beta, aapki kundli mein aapki sabse badi taakat chhupi hai… aaiye, saath mein dekhein."),
        ("Daro mat, samjho",
         "Grahon se dariye mat, unhe samjhiye… har samay kuch achha sikhata hai."),
    ],
}

# Fear, health, legal, money promises, fake stories, pressure, flirting — in Hinglish and Hindi.
PROMO_BANNED = re.compile(
    r"100\s*%|guarant|pakka\s*(hoga|milega)|zaroor\s*hoga|chamatkar|miracle|"
    r"\b(maut|mrityu|death|accident|durghatna|haadsa|bimar|beemar|bimari|rog\b|hospital|doctor|dawai|"
    r"court|case|mukadma|divorce|talaq|garbh|pregnan|sankat|dosh|shraap|shrap|curse|bura\s*samay|kharab\s*samay|"
    r"barbad|nuksan|nuksaan|loss|lottery|jackpot|investment|nivesh|share\s*market)|"
    r"meri\s*(dost|saheli|mausi|behen)|ek\s*(aunty|uncle|ladki|ladke|mahila|aadmi)\s*ne|customer|review|"
    r"sexy|\bhot\b|beautiful\s*girl|mujhse\s*baat|\bdate\b|limited\s*time|jaldi\s*karo|last\s*chance|"
    r"aakhri\s*mauka|abhi\s*nahi\s*to|"
    r"सौ\s*प्रतिशत|गारंटी|चमत्कार|दुर्घटना|मौत|मृत्यु|बीमार|संकट|दोष|सेक्सी|हॉट",
    re.IGNORECASE)


def problems(hook: str, spoken: str) -> list[str]:
    out = []
    words = len(spoken.split())
    if words < 7 or words > 18:
        out.append("length")
    if not hook or len(hook.split()) > 9:
        out.append("hook_length")
    if PROMO_BANNED.search(hook + " " + spoken):
        out.append("banned_claim")
    letters = [c for c in hook + spoken if c.isalpha()]
    if not letters or sum(c.isascii() for c in letters) / len(letters) < 0.95:
        out.append("not_hinglish")             # Hindi written in English letters
    if re.search(r"https?://|www\.|#|\bAI\b", spoken):
        out.append("junk")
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
- Spoken script: HINGLISH — everyday Hindi written in English letters, the way people type on WhatsApp
  (e.g. "Kya aap bhi sabka khayal rakhte ho?"). 9–15 words — it must fit in an 8-second video together
  with the closing line. One or two short sentences. Simple, friendly, professional words.
- The FIRST sentence is the hook — curiosity, a relatable feeling, or a surprising truth. No greetings like
  "Namaste doston".
- Do NOT say where the link is — "Comment mein link hai." is added after your script.
- Use only the astrology facts given. Positive and hopeful. NEVER: fear (bad times coming, dosh, curse), death,
  illness, accidents, court cases, pregnancy, money guarantees, "100%", "guaranteed", miracles, fake reviews or
  stories about real customers, urgency ("last chance", "limited time"), anything flirty or about looks.
- Never mention AI. No hashtags, links or emojis in the spoken script.
- "hook": a 3–7 word Hinglish headline, the most intriguing part.
- "caption": 1–2 short Hinglish lines for the post caption (no link, no hashtags).
The astrology facts are given in Hindi — write your answer in Hinglish anyway.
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
    lines.append(f"🙏 Guruji se apni kundli par baat karein 👉 {link}" if platform == "facebook"
                 else "🙏 Guruji se apni kundli par baat karein — link profile mein hai ☝️")
    lines += ["", "#ज्योतिष #कुंडली #राशिफल #astrology #jyotish #kundli #horoscope #guruji"]
    return "\n".join(lines)


def dialogue(script: dict) -> str:
    return f"{script['spoken'].rstrip()} {ENDING_TEXT}"


def veo_prompt(script: dict) -> str:
    """Ready to paste into the Gemini app (Video). Text only — do NOT attach a photo."""
    p = PRESENTERS[script["who"]]
    who = "She" if script["who"] == "host" else "He"
    return (f"A vertical 9:16 video, 8 seconds, cinematic and natural-looking. {p.look[0].upper()}{p.look[1:]}.\n"
            f"Setting: {p.scene}.\n"
            f"{who} speaks to the camera in Hinglish, in {p.voice}:\n"
            f"\"{dialogue(script)}\"\n"
            f"On the last sentence, {who.lower()} gently points downwards.\n"
            "No subtitles, no on-screen text, no logos, no background music. Soft natural light.")
