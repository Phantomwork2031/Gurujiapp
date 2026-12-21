"""
Writes the words of the yearly report from the facts in year.py.

Two AI calls (Gemini → Groq → OpenRouter): one for "your nature, your year, four life
areas, advice", one for the 12 months. Every text is checked with the same safety rules
as the chat (no death/illness/accident/pregnancy/legal predictions, no paid remedies, no
money tips). Anything missing or unsafe is replaced by a ready-made line built from the
facts, so a paying customer always gets a complete report.
"""

from __future__ import annotations

import json
import logging
import re

from app.brain import guardrails as g
from app.report.year import LEVEL_HI, MONTHS_HI, YearFacts

log = logging.getLogger("guruji.report")

AREAS = ("kaam", "paisa", "rishte", "man")
AREA_HI = {"kaam": "काम और करियर", "paisa": "पैसा और बचत", "rishte": "रिश्ते और परिवार", "man": "मन और सुकून"}

EXTRA_BANNED = re.compile(r"\bAI\b|एआई|गारंटी|100\s*%|पक्का\s*(होगा|मिलेगा)|लॉटरी|शेयर\s*(बाज़ार|बाजार)|"
                          r"तलाक|मृत्यु|मौत|दुर्घटना|ऑपरेशन|अस्पताल", re.IGNORECASE)

SYSTEM = """You are Guruji, a kind and wise Vedic astrologer, writing a personal yearly report (वर्षफल) in simple,
warm everyday Hindi (Devanagari script only, no English words). Use ONLY the facts given — never invent
planets, houses or dates. Speak to the person directly ("आप"), use their name sometimes, be hopeful and
practical. Each month or area must feel personal, not generic.

STRICT RULES: never predict death, illness, accidents, surgery, pregnancy or a child's gender, court results or
divorce; no medical, legal or money/investment advice; no "guarantee", "100%", lottery or shares; no fear words;
no paid remedies (no gemstones, yantras, paid puja, donations of money). Free practices like prayer, mantra,
helping someone, or lighting a diya are fine. Never mention AI or computers.
Return ONLY JSON."""


def _facts_text(f: YearFacts) -> str:
    lines = [f"नाम: {f.name}", f"चंद्र राशि: {f.moon_rashi}, नक्षत्र: {f.nakshatra}"
             + (f", लग्न: {f.lagna}" if f.lagna else " (जन्म समय पता नहीं)"), f"सूर्य राशि: {f.sun_rashi}",
             f"{f.year} में मुख्य महादशा: {f.main_dasha} — {f.main_dasha_theme}"]
    lines += [f"दशा: {d['md']}–{d['ad']} ({d['from']} से {d['to']})" for d in f.dashas]
    lines += [f"गुरु {j['from_hi']} से: {j['line']}" for j in f.jupiter]
    lines += [f"शनि {s['from_hi']} से: {s['line']}" for s in f.saturn]
    lines.append("सबसे अच्छे महीने: " + ", ".join(MONTHS_HI[m - 1] for m in f.best_months))
    lines.append("धैर्य के महीने: " + ", ".join(MONTHS_HI[m - 1] for m in f.gentle_months))
    return "\n".join(lines)


def _months_text(f: YearFacts) -> str:
    return "\n".join(f"{m.index}. {m.name_hi}: {LEVEL_HI[m.level]}; ध्यान का विषय: {m.focus}; "
                     f"गुरु {m.houses['Jupiter']}वें, शनि {m.houses['Saturn']}वें, मंगल {m.houses['Mars']}वें, "
                     f"शुक्र {m.houses['Venus']}वें भाव में (चंद्र राशि से)" for m in f.months)


def safe(text: str, low: int = 12, high: int = 140) -> bool:
    if not isinstance(text, str):
        return False
    words = len(text.split())
    letters = [c for c in text if c.isalpha()]
    if words < low or words > high or not letters:
        return False
    deva = sum(1 for c in letters if "\u0900" <= c <= "\u097f")
    return deva / len(letters) > 0.97 and not g.check_output(text) and not EXTRA_BANNED.search(text)


# ------------------------------------------------------------------ ready-made lines (no AI)
LEVEL_LINE = {
    "great": "यह आपके साल के सुनहरे महीनों में से एक है — नई शुरुआत, ज़रूरी बातचीत और बड़े क़दम के लिए अच्छा समय।",
    "good": "धीरे-धीरे काम बनते दिखेंगे; अपनी मेहनत और अपने फ़ैसलों पर भरोसा रखें।",
    "mixed": "संतुलन से चलें; जल्दबाज़ी के बजाय सोच-समझकर क़दम उठाएँ, तो महीना अच्छा बीतेगा।",
    "slow": "यह धैर्य का महीना है — पुराने काम पूरे करें, आराम और योजना पर ध्यान दें, बड़े नए फ़ैसले अगले अच्छे महीने तक टालें।",
}


def fallback_month(f: YearFacts, m) -> str:
    return (f"{m.name_hi} में आपका ध्यान {m.focus} पर रहेगा। {LEVEL_LINE[m.level]} "
            f"{f.lucky['practice']}")


def fallback_parts(f: YearFacts) -> dict:
    best = ", ".join(MONTHS_HI[m - 1] for m in f.best_months)
    jup = f.jupiter[0]["line"] if f.jupiter else ""
    sat = f.saturn[0]["line"] if f.saturn else ""
    return {
        "swabhav": (f"{f.name} जी, आपकी चंद्र राशि {f.moon_rashi} और नक्षत्र {f.nakshatra} है। आप दिल से सच्चे हैं और "
                    "अपनों के लिए बहुत कुछ करते हैं, पर अपने मन की हर बात हर किसी से नहीं कहते। जब आप किसी काम को ठान "
                    "लेते हैं, तो उसे पूरा करके ही छोड़ते हैं।"),
        "year": (f"{f.year} आपके लिए {f.main_dasha} की महादशा में बीतेगा — {f.main_dasha_theme}। {jup} {sat} "
                 f"आपके साल के सबसे अच्छे महीने {best} हैं; इन महीनों में ज़रूरी काम शुरू करना अच्छा रहेगा।"),
        "areas": {
            "kaam": "काम में इस साल मेहनत और धैर्य दोनों आपके साथी रहेंगे। सुनहरे महीनों में नई ज़िम्मेदारी या नया क़दम उठाएँ, "
                    "और धैर्य के महीनों में अपना हुनर निखारें।",
            "paisa": "पैसों के मामले में इस साल योजना बनाकर चलना सबसे अच्छा रहेगा। बचत की आदत बनाएँ और बड़े ख़र्च "
                     "सुनहरे महीनों में सोच-समझकर करें।",
            "rishte": "रिश्तों में इस साल खुलकर बात करना आपको सबसे ज़्यादा सुकून देगा। अपनों के साथ समय बिताएँ, छोटी बातों "
                      "को दिल पर न लें।",
            "man": "मन को शांत रखने के लिए रोज़ कुछ मिनट अपने लिए निकालें — प्रार्थना, ध्यान या टहलना। आपका मन जितना शांत "
                   "रहेगा, फ़ैसले उतने अच्छे होंगे।",
        },
        "advice": [f"अपने शुभ दिन {f.lucky['day']} को ज़रूरी काम शुरू करें।",
                   f"रोज़ सुबह 11 बार मंत्र जपें: {f.lucky['mantra']}",
                   f.lucky["practice"],
                   "हर महीने की शुभ तारीखों पर ज़रूरी बातचीत और नई शुरुआत रखें।",
                   "धैर्य के दिनों में बड़े फ़ैसले टालें और आराम से चलें।"],
    }


# ------------------------------------------------------------------ AI
def _ask(router, prompt: str, max_tokens: int) -> dict | None:
    try:
        res = router.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
                          max_tokens=max_tokens, temperature=0.75, json_mode=True)
        return json.loads(res.text)
    except Exception as exc:  # noqa: BLE001 — busy / bad JSON: the ready-made lines cover it
        log.warning("Report AI call failed: %s", str(exc)[:200])
        return None


def write(f: YearFacts, router=None) -> dict:
    """{"swabhav", "year", "areas": {...}, "advice": [...], "months": [12 texts], "source"}."""
    parts = fallback_parts(f)
    months = [fallback_month(f, m) for m in f.months]
    used_ai = 0
    if router is not None:
        a = _ask(router, f"FACTS:\n{_facts_text(f)}\n\nWrite JSON: {{\"swabhav\": 70-100 words about their nature "
                         f"(from Moon sign + nakshatra{' + lagna' if f.lagna else ''}), \"year\": 70-100 words: the big "
                         f"picture of {f.year} (dasha, Jupiter, Saturn, best months), \"areas\": {{\"kaam\", \"paisa\", "
                         "\"rishte\", \"man\"}: 45-70 words each, \"advice\": 5 short practical lines (free practices "
                         "only)}", 4000)
        if a:
            for k in ("swabhav", "year"):
                if safe(a.get(k), 30):
                    parts[k], used_ai = a[k].strip(), used_ai + 1
            for k in AREAS:
                v = (a.get("areas") or {}).get(k)
                if safe(v, 25):
                    parts["areas"][k], used_ai = v.strip(), used_ai + 1
            adv = [x.strip() for x in (a.get("advice") or []) if isinstance(x, str) and safe(x, 2, 30)]
            if len(adv) >= 4:
                parts["advice"] = adv[:6]
        b = _ask(router, f"FACTS:\n{_facts_text(f)}\n\nMONTHS of {f.year} (level = how good the month is for them, "
                         f"keep that tone):\n{_months_text(f)}\n\nWrite JSON: {{\"months\": [12 texts, 35-60 words each, "
                         "January first: the mood of the month, what to focus on, one small practical tip]}", 5000)
        texts = (b or {}).get("months") or []
        for i in range(min(12, len(texts))):
            if safe(texts[i], 20, 90):
                months[i], used_ai = texts[i].strip(), used_ai + 1
    parts["months"] = months
    parts["source"] = f"ai:{used_ai}" if used_ai else "fallback"
    return parts
