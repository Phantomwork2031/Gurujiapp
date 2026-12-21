"""
Today's rashifal for all 12 rashis.

1. Code works out the day (Swiss Ephemeris, sidereal Lahiri — same engine as
   the kundlis): where the Moon is, tithi, nakshatra, and for each rashi which
   house the Moon / Jupiter / Saturn are passing through (gochar).
2. The AI only turns those facts into 2–3 warm lines of simple Hindi.
3. Every line goes through Guruji's safety check (no fear, no death/illness,
   no paid remedies...). If the AI is busy or writes something unsafe twice,
   a ready-made line built from the same facts is used — the reel is never
   skipped.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

from app.brain.guardrails import check_output
from app.kundli.chart import Position, _julian_day, _planet_longitudes
from app.kundli.constants import NAKSHATRAS, RASHIS

log = logging.getLogger("reels.rashifal")
IST = ZoneInfo("Asia/Kolkata")

WEEKDAYS_HI = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
MONTHS_HI = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर",
             "नवंबर", "दिसंबर"]
WEEKDAY_LORD = ["Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Sun"]   # Monday first
TITHIS = ["प्रतिपदा", "द्वितीया", "तृतीया", "चतुर्थी", "पंचमी", "षष्ठी", "सप्तमी", "अष्टमी", "नवमी", "दशमी",
          "एकादशी", "द्वादशी", "त्रयोदशी", "चतुर्दशी"]
RASHI_SLUG = ["mesh", "vrishabh", "mithun", "kark", "singh", "kanya", "tula", "vrishchik", "dhanu", "makar",
              "kumbh", "meen"]
# Fire, earth, air, water — used for the reel's colours.
ELEMENT = ["fire", "earth", "air", "water"] * 3

# What each house (counted from the person's rashi) is about — kept to safe, everyday themes.
HOUSE_THEME = {
    1: "मन और आत्मविश्वास", 2: "परिवार, वाणी और बचत", 3: "हिम्मत, भाई-बहन और छोटी यात्राएँ",
    4: "घर, माँ और मन की शांति", 5: "बच्चे, पढ़ाई और नए विचार", 6: "काम-काज और रोज़ की दिनचर्या",
    7: "जीवनसाथी और साझेदारी", 8: "पुराने अधूरे काम और गहरी सोच", 9: "भाग्य, धर्म और बड़ों का आशीर्वाद",
    10: "करियर और मान-सम्मान", 11: "लाभ, दोस्त और इच्छाएँ", 12: "आराम, खर्च पर ध्यान और साधना",
}
# Classical Chandra-gochar: Moon in 1, 3, 6, 7, 10, 11 from the rashi is supportive.
GOOD, MIXED, CAREFUL = "good", "mixed", "careful"
MOON_TONE = {1: GOOD, 3: GOOD, 6: GOOD, 7: GOOD, 10: GOOD, 11: GOOD, 2: MIXED, 5: MIXED, 9: MIXED,
             4: CAREFUL, 8: CAREFUL, 12: CAREFUL}

COLOURS = ["लाल", "सफ़ेद", "हरा", "पीला", "गुलाबी", "नीला", "नारंगी", "आसमानी", "क्रीम"]
# A free, simple remedy for each weekday (never paid puja, gems or donations).
REMEDY = {
    "Sun": "सुबह सूर्य को जल चढ़ाएँ", "Moon": "ॐ नमः शिवाय का 11 बार जाप करें",
    "Mars": "हनुमान चालीसा का पाठ करें", "Mercury": "गणेश जी का ध्यान करके काम शुरू करें",
    "Jupiter": "बड़ों का आशीर्वाद लें", "Venus": "माँ लक्ष्मी का ध्यान करें",
    "Saturn": "शाम को एक दीया जलाकर प्रार्थना करें",
}


RASHI_LORD = ["Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury", "Venus", "Mars", "Jupiter", "Saturn",
              "Saturn", "Jupiter"]
LORD_REMEDY = {
    "Sun": "सुबह सूर्य को जल चढ़ाएँ", "Moon": "ॐ नमः शिवाय का जाप करें", "Mars": "हनुमान चालीसा पढ़ें",
    "Mercury": "गणेश जी का नाम लेकर काम शुरू करें", "Jupiter": "ॐ गुरवे नमः का जाप करें या बड़ों का आशीर्वाद लें",
    "Venus": "माँ लक्ष्मी का ध्यान करें", "Saturn": "शाम को दीया जलाकर प्रार्थना करें",
}


@dataclass
class RashiDay:
    index: int                    # 0 = Mesh (Aries)
    name_hi: str
    name_en: str
    slug: str
    moon_house: int
    jupiter_house: int
    saturn_house: int
    tone: str
    theme: str
    remedy: str
    colour: str
    number: int
    text: str = ""
    source: str = ""              # "ai:<provider>" or "fallback"


@dataclass
class Day:
    day: date
    weekday_hi: str
    date_hi: str                  # "9 दिसंबर 2026"
    tithi_hi: str
    paksha_hi: str
    moon_rashi_hi: str
    nakshatra_hi: str
    weekday_lord: str
    remedy: str
    rashis: list[RashiDay] = field(default_factory=list)


def compute_day(day: date) -> Day:
    """Planet facts at 6 AM India time for the given date."""
    at = datetime.combine(day, time(6, 0), tzinfo=IST).astimezone(timezone.utc)
    lons = _planet_longitudes(_julian_day(at))
    moon = Position("Moon", lons["Moon"][0])
    jup = Position("Jupiter", lons["Jupiter"][0])
    sat = Position("Saturn", lons["Saturn"][0])
    elong = (lons["Moon"][0] - lons["Sun"][0]) % 360
    t = int(elong // 12)                      # 0..29
    if t == 14:
        tithi, paksha = "पूर्णिमा", "शुक्ल पक्ष"
    elif t == 29:
        tithi, paksha = "अमावस्या", "कृष्ण पक्ष"
    else:
        tithi, paksha = TITHIS[t % 15], ("शुक्ल पक्ष" if t < 15 else "कृष्ण पक्ष")
    lord = WEEKDAY_LORD[day.weekday()]
    out = Day(day=day, weekday_hi=WEEKDAYS_HI[day.weekday()],
              date_hi=f"{day.day} {MONTHS_HI[day.month - 1]} {day.year}",
              tithi_hi=tithi, paksha_hi=paksha, moon_rashi_hi=moon.rashi_hi,
              nakshatra_hi=NAKSHATRAS[moon.nakshatra_index][1], weekday_lord=lord, remedy=REMEDY[lord])
    doy = day.timetuple().tm_yday
    for r in range(12):
        mh = (moon.rashi_index - r) % 12 + 1
        out.rashis.append(RashiDay(
            index=r, name_hi=RASHIS[r][1], name_en=RASHIS[r][0], slug=RASHI_SLUG[r],
            moon_house=mh, jupiter_house=(jup.rashi_index - r) % 12 + 1,
            saturn_house=(sat.rashi_index - r) % 12 + 1, tone=MOON_TONE[mh], theme=HOUSE_THEME[mh],
            remedy=LORD_REMEDY[RASHI_LORD[r]] if (r + doy) % 3 else REMEDY[lord],
            colour=COLOURS[(r * 5 + doy) % len(COLOURS)], number=(r * 7 + doy) % 9 + 1))
    return out


# ------------------------------------------------------------------ writing
SYSTEM = """तुम "गुरुजी" हो — एक गर्मजोशी वाले, सकारात्मक वैदिक ज्योतिषी। तुम Instagram/Facebook रील के लिए आज का राशिफल लिखते हो।

नियम:
- सिर्फ़ सरल हिंदी (देवनागरी) में, 2 छोटे वाक्य (ज़्यादा से ज़्यादा 3), कुल 18 से 30 शब्द।
- आशा और हिम्मत देने वाली बात। डर, अशुभ, संकट, दुर्घटना, बीमारी, मृत्यु, कोर्ट-केस, गर्भ, पैसे की पक्की गारंटी — इनका ज़िक्र बिल्कुल नहीं।
- "सावधान" वाले दिन भी नरमी से कहो (जैसे "धैर्य रखें", "जल्दबाज़ी न करें") और अच्छी बात से ख़त्म करो।
- कोई पैसे वाला उपाय नहीं: पूजा करवाना, रत्न, यंत्र, दान माँगना — कुछ नहीं। दिया गया मुफ़्त उपाय चाहो तो एक छोटे वाक्यांश में जोड़ सकते हो।
- सेहत/स्वास्थ्य, निवेश, पैसे बढ़ने या धन-लाभ की भविष्यवाणी नहीं। "प्रिय", "मित्रों" जैसे संबोधन से शुरू मत करो।
- "AI", लिंक, हैशटैग, इमोजी, राशि का नाम या तारीख़ मत लिखो — वो रील पर अलग से है।
- सिर्फ़ राशिफल का पाठ लौटाओ, और कुछ नहीं।"""

TONE_HI = {GOOD: "अच्छा, उत्साह वाला दिन", MIXED: "सामान्य, संतुलित दिन", CAREFUL: "धैर्य से चलने वाला दिन, पर अंत अच्छा"}


def _prompt(d: Day, r: RashiDay, earlier: list[str] | None = None) -> str:
    earlier = earlier or []
    return (f"राशि: {r.name_hi}\nदिन: {d.weekday_hi}, {d.tithi_hi} ({d.paksha_hi}), चंद्रमा {d.moon_rashi_hi} राशि में, "
            f"{d.nakshatra_hi} नक्षत्र\n"
            f"चंद्रमा इस राशि से {r.moon_house}वें भाव में — विषय: {r.theme}। दिन का स्वभाव: {TONE_HI[r.tone]}।\n"
            f"गुरु (बृहस्पति) इस राशि से {r.jupiter_house}वें भाव में, शनि {r.saturn_house}वें भाव में "
            f"(चाहो तो हल्का-सा इशारा करो, ज़रूरी नहीं)।\nमुफ़्त उपाय (वैकल्पिक, जँचे तो ही): {r.remedy}।\n"
            + ("\nआज बाकी राशियों के लिए ये लिखा जा चुका है — शब्द, शुरुआत और अंत इनसे अलग रखो:\n"
               + "\n".join(f"- {x}" for x in earlier[-3:]) + "\n" if earlier else "")
            + "\nआज का राशिफल लिखो।")


_DEVA = re.compile(r"[ऀ-ॿ]")
_JUNK = re.compile(r"[#*_`\[\]<>]|https?://|www\.|\bAI\b", re.IGNORECASE)
# Words a daily rashifal for the public must never use (fear, health, death, legal, money promises).
_DARK = re.compile(
    r"दुर्घटना|हादसा|बीमार|रोग|मृत्यु|मौत|संकट|अशुभ|दुर्भाग्य|हानि|नुकसान|नुक़सान|कोर्ट|मुक़?दमा|गर्भ|अस्पताल|"
    r"ऑपरेशन|ख़?तरा|ख़?तरे|चोट|शत्रु|दुश्मन|तलाक|धोखा|ग्रह\s*दोष|पितृ\s*दोष|कालसर्प|मांगलिक|"
    r"लॉटरी|जैकपॉट|पक्का\s*(लाभ|फ़?ायदा)|सेहत|स्वास्थ्य|तबीयत|दवा|डॉक्टर|^प्रिय|"
    r"निवेश|शेयर|सट्टा|प्रॉपर्टी|ज़?मीन[- ]जायदाद|लोन|क़?र्ज़?|उधार|धन\s*(में\s*)?(वृद्धि|लाभ)|आर्थिक\s*लाभ|"
    r"पैसा\s*मिलेगा|धन\s*प्राप्ति|आमदनी\s*बढ़")


def clean(text: str) -> str:
    text = text.strip().strip('"“”\'').strip()
    text = re.sub(r"^(राशिफल|आज का राशिफल)\s*[:：-]\s*", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿️]", "", text)       # no emoji on the reel
    return re.sub(r"\s+", " ", text).strip()


def problems(text: str) -> list[str]:
    out = list(check_output(text))
    letters = [c for c in text if c.isalpha()]
    if not letters or any(not _DEVA.match(c) for c in letters):     # every letter must be Hindi
        out.append("not_hindi")
    words = len(text.split())
    if words < 12 or words > 40:
        out.append("length")
    if _JUNK.search(text):
        out.append("junk")
    if _DARK.search(text):
        out.append("dark_words")
    return out


def fallback_text(d: Day, r: RashiDay) -> str:
    """A safe line straight from the facts, used when the AI can't help."""
    first = {
        GOOD: f"आज {r.theme} के मामलों में अच्छे संकेत हैं, मन उत्साह से भरा रहेगा।",
        MIXED: f"आज {r.theme} पर ध्यान देने का दिन है, संतुलन से हर काम बनेगा।",
        CAREFUL: f"आज {r.theme} से जुड़े मामलों में जल्दबाज़ी न करें, सोच-समझकर आगे बढ़ें।",
    }[r.tone]
    second = {
        GOOD: "अपनों के साथ समय बिताएँ, छोटी कोशिश भी बड़ा फल दे सकती है।",
        MIXED: "शांत मन से फ़ैसले लें, शाम तक माहौल और अच्छा होगा।",
        CAREFUL: "शांत रहकर चलेंगे तो दिन का अंत सुकून भरा होगा।",
    }[r.tone]
    return f"{first} {second} {r.remedy}।"


def write_all(d: Day, router=None, attempts: int = 2) -> Day:
    """Fill r.text for all 12 rashis (AI first, safe fallback always available)."""
    written: list[str] = []
    for r in d.rashis:
        r.text, r.source = "", ""
        if router is not None:
            messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": _prompt(d, r, written)}]
            for _ in range(attempts):
                try:
                    res = router.chat(messages, max_tokens=220, temperature=0.8)
                except Exception as exc:  # noqa: BLE001 — AI busy: use the fallback
                    log.warning("AI unavailable for %s: %s", r.slug, exc)
                    break
                text = clean(res.text)
                bad = problems(text)
                if not bad:
                    r.text, r.source = text, f"ai:{res.provider}"
                    break
                log.info("Rewrite %s (%s): %s", r.slug, ",".join(bad), text[:80])
                messages = messages + [{"role": "assistant", "content": res.text},
                                       {"role": "user", "content": "यह नियमों पर खरा नहीं उतरा "
                                        f"({', '.join(bad)})। फिर से लिखो — सिर्फ़ देवनागरी, 18–30 शब्द, पूरी तरह सकारात्मक।"}]
        if not r.text:
            r.text, r.source = fallback_text(d, r), "fallback"
        written.append(r.text)
    return d


def shop_lines(link: str, platform: str, whatsapp: str = "") -> list[str]:
    """Until New Year the reels sell the ₹299 yearly report (the main link opens the shop)."""
    out = ["✨ अपना 2027 जानिए — आपकी निजी वर्षफल रिपोर्ट, सिर्फ़ ₹299", "🌟 अपने 3 सुनहरे महीने पहले मुफ़्त में देखें"]
    out.append(f"👉 {link}" if platform == "facebook" else "👉 लिंक प्रोफ़ाइल में ☝️")
    if whatsapp:
        out.append(f"💬 WhatsApp पर ख़रीदें: wa.me/{whatsapp}" if platform == "facebook"
                   else f"💬 WhatsApp पर ख़रीदें: {whatsapp[2:7]} {whatsapp[7:]}")
    return out


def caption(d: Day, r: RashiDay, link: str, platform: str, shop: bool = False, whatsapp: str = "") -> str:
    """Post caption. Facebook: link works in the caption/comment. Instagram: links aren't clickable."""
    tag = r.name_hi.replace(" ", "")
    lines = [f"{r.name_hi} राशिफल — {d.weekday_hi}, {d.date_hi}", "", r.text, "",
             f"शुभ रंग: {r.colour} · शुभ अंक: {r.number}", ""]
    if shop:
        lines += shop_lines(link, platform, whatsapp)
    elif platform == "facebook":
        lines.append(f"🙏 गुरुजी से अपनी कुंडली पर बात करें 👉 {link}")
    else:
        lines.append("🙏 गुरुजी से अपनी कुंडली पर बात करें — लिंक प्रोफ़ाइल में ☝️")
    lines += ["", f"#{tag}राशि #राशिफल #आजकाराशिफल #rashifal #{r.slug}rashi #horoscope #jyotish #astrology"]
    return "\n".join(lines)
