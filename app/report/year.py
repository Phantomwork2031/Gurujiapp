"""
The astrology maths for the personal yearly report (all by code, nothing by AI).

For one person and one year it works out:
  - their Moon sign, nakshatra, ascendant (if the birth time is known) and Sun sign;
  - the Vimshottari dasha periods running during the year;
  - for every month: where Sun, Mars, Mercury, Venus, Jupiter, Saturn and Rahu stand,
    counted from their birth Moon (classic gochar), a score, the month's focus area,
    good dates (Chandra bala + Tara bala) and "go gently" dates (Moon in the 8th);
  - their 3 best months, the year's Jupiter/Saturn picture, and lucky colour, number,
    day and mantra (from their Moon-sign lord).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.kundli.chart import _julian_day, _planet_longitudes, compute_chart
from app.kundli.constants import NAKSHATRAS, PLANET_HINDI, RASHI_LORDS, RASHIS
from app.kundli.dasha import antardashas, mahadashas

IST = ZoneInfo("Asia/Kolkata")
MONTHS_HI = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर",
             "नवंबर", "दिसंबर"]

# Gochar: houses (counted from the birth Moon) where each planet is helpful, and its weight.
GOOD_FROM_MOON = {
    "Jupiter": ({2, 5, 7, 9, 11}, 3.0),
    "Saturn": ({3, 6, 11}, 3.0),
    "Sun": ({3, 6, 10, 11}, 1.5),
    "Mars": ({3, 6, 11}, 1.5),
    "Venus": ({1, 2, 3, 4, 5, 8, 9, 11, 12}, 1.0),
    "Mercury": ({2, 4, 6, 8, 10, 11}, 1.0),
    "Rahu": ({3, 6, 11}, 1.0),
}
CHANDRA_GOOD = {1, 3, 6, 7, 10, 11}
TARA_GOOD = {2, 4, 6, 8, 9}             # sampat, kshema, sadhaka, mitra, parama mitra

FOCUS = {                                # the area the Sun lights up in that month
    1: "आत्मविश्वास और अपनी पहचान", 2: "परिवार और बचत", 3: "हिम्मत और नए क़दम", 4: "घर और मन की शांति",
    5: "पढ़ाई, बच्चे और नए विचार", 6: "काम-काज, सेहतमंद दिनचर्या और मेहनत", 7: "जीवनसाथी और साझेदारी",
    8: "पुराने अधूरे काम और धैर्य", 9: "भाग्य, बड़ों का आशीर्वाद और यात्रा", 10: "करियर और मान-सम्मान",
    11: "लाभ, दोस्त और इच्छाएँ", 12: "आराम, साधना और ख़र्चों पर ध्यान",
}
JUPITER_LINE = {
    1: "गुरु आपकी चंद्र राशि में हैं — सीखने और ख़ुद को बेहतर बनाने का समय।",
    2: "गुरु दूसरे भाव में — परिवार और बचत के मामलों में साथ देने वाला समय।",
    3: "गुरु तीसरे भाव में — मेहनत ज़्यादा, पर हिम्मत से रास्ते बनते हैं।",
    4: "गुरु चौथे भाव में — घर और मन पर ध्यान देने का समय।",
    5: "गुरु पाँचवें भाव में — नए विचारों, पढ़ाई और ख़ुशियों के लिए अच्छा समय।",
    6: "गुरु छठे भाव में — दिनचर्या और काम में अनुशासन से फ़ायदा।",
    7: "गुरु सातवें भाव में — रिश्तों और साझेदारी के लिए अच्छा समय।",
    8: "गुरु आठवें भाव में — धैर्य और अंदर की समझ बढ़ाने का समय।",
    9: "गुरु नौवें भाव में — भाग्य और बड़ों के आशीर्वाद का साथ।",
    10: "गुरु दसवें भाव में — काम में ज़िम्मेदारी बढ़ती है, सोच-समझकर क़दम उठाएँ।",
    11: "गुरु ग्यारहवें भाव में — लाभ और इच्छाएँ पूरी होने की दिशा में अच्छा समय।",
    12: "गुरु बारहवें भाव में — साधना, आराम और सोच-समझकर ख़र्च का समय।",
}
SATURN_LINE = {
    1: "शनि आपकी चंद्र राशि पर — मेहनत और धैर्य से पक्की नींव बनाने का समय।",
    2: "शनि दूसरे भाव में — बचत और वाणी में संयम रखें।",
    3: "शनि तीसरे भाव में — मेहनत का अच्छा फल मिलने वाला समय।",
    4: "शनि चौथे भाव में — घर के कामों में धैर्य रखें।",
    5: "शनि पाँचवें भाव में — पढ़ाई और योजनाओं में लगन ज़रूरी।",
    6: "शनि छठे भाव में — मेहनत से रुकावटें दूर होने का समय।",
    7: "शनि सातवें भाव में — रिश्तों में धैर्य और समझदारी रखें।",
    8: "शनि आठवें भाव में — शांत रहकर, धीरे-धीरे आगे बढ़ने का समय।",
    9: "शनि नौवें भाव में — मेहनत से भाग्य बनाने का समय।",
    10: "शनि दसवें भाव में — काम में मेहनत ज़्यादा, पर पहचान भी बनती है।",
    11: "शनि ग्यारहवें भाव में — लंबी मेहनत का फल मिलने वाला समय।",
    12: "शनि बारहवें भाव में — ख़र्च पर नज़र और मन की शांति पर ध्यान।",
}
DASHA_HI = {
    "Sun": "आत्मविश्वास, पहचान और बड़ों के साथ का समय",
    "Moon": "मन, भावनाओं और घर-परिवार का समय",
    "Mars": "हिम्मत, मेहनत और तेज़ी से आगे बढ़ने का समय",
    "Mercury": "पढ़ाई, बातचीत, व्यापार और बुद्धि का समय",
    "Jupiter": "ज्ञान, आशीर्वाद और बढ़ोतरी का समय",
    "Venus": "रिश्तों, सुख-सुविधा और कला का समय",
    "Saturn": "मेहनत, धैर्य और ज़िंदगी की पक्की नींव बनाने का समय",
    "Rahu": "नई चाहत, बदलाव और अनोखे मौक़ों का समय",
    "Ketu": "अंदर झाँकने, भक्ति और पुरानी चीज़ें छोड़ने का समय",
}
LUCKY = {   # by the Moon-sign lord: colour, number, day, mantra (free practices only)
    "Mars": ("लाल", 9, "मंगलवार", "ॐ अं अंगारकाय नमः", "मंगलवार को हनुमान जी को प्रणाम करें।"),
    "Venus": ("सफ़ेद", 6, "शुक्रवार", "ॐ शुं शुक्राय नमः", "शुक्रवार को माँ लक्ष्मी का स्मरण करें।"),
    "Mercury": ("हरा", 5, "बुधवार", "ॐ बुं बुधाय नमः", "बुधवार को गणेश जी को प्रणाम करें।"),
    "Moon": ("सफ़ेद और चाँदी जैसा", 2, "सोमवार", "ॐ सों सोमाय नमः", "सोमवार को शिव जी को जल चढ़ाएँ।"),
    "Sun": ("नारंगी", 1, "रविवार", "ॐ घृणि सूर्याय नमः", "रोज़ सुबह सूर्य को जल चढ़ाएँ।"),
    "Jupiter": ("पीला", 3, "गुरुवार", "ॐ बृं बृहस्पतये नमः", "गुरुवार को बड़ों का आशीर्वाद लें।"),
    "Saturn": ("नीला", 8, "शनिवार", "ॐ शं शनैश्चराय नमः", "शनिवार को किसी ज़रूरतमंद की मदद करें।"),
}
# Levels are by rank inside the person's own year: 3 golden, 4 good, 3 balanced, 2 patience months.
LEVEL_BY_RANK = ["great"] * 3 + ["good"] * 4 + ["mixed"] * 3 + ["slow"] * 2
LEVEL_HI = {"great": "सुनहरा महीना", "good": "अच्छा महीना", "mixed": "संतुलन का महीना", "slow": "धैर्य का महीना"}


@dataclass
class Month:
    index: int                     # 1..12
    name_hi: str
    score: float
    level: str                     # great | good | mixed | slow
    focus: str
    houses: dict                   # planet -> house from Moon (mid-month)
    good_dates: list[int] = field(default_factory=list)
    gentle_dates: list[int] = field(default_factory=list)
    text: str = ""


@dataclass
class YearFacts:
    year: int
    name: str
    dob: str
    birth_time: str | None
    place: str
    moon_rashi: str
    moon_rashi_index: int
    nakshatra: str
    nakshatra_index: int
    lagna: str | None
    sun_rashi: str
    moon_lord: str
    dashas: list[dict]             # periods running during the year
    main_dasha: str                # the mahadasha for most of the year (Hindi lord)
    main_dasha_theme: str
    jupiter: list[dict]            # [{"from": month, "house": n, "line": ...}]
    saturn: list[dict]
    months: list[Month]
    best_months: list[int]         # 3 month numbers
    gentle_months: list[int]       # 2 month numbers
    lucky: dict

    def to_dict(self) -> dict:
        return asdict(self)


def _house(lon: float, moon_index: int) -> int:
    return (int(lon // 30) - moon_index) % 12 + 1


def _at(day: date, hour: int = 12) -> dict:
    utc = datetime.combine(day, time(hour), tzinfo=IST).astimezone(timezone.utc)
    return _planet_longitudes(_julian_day(utc))


def month_facts(year: int, m: int, moon_index: int, nak_index: int) -> Month:
    mid = _at(date(year, m, 15))
    houses = {p: _house(mid[p][0], moon_index) for p in GOOD_FROM_MOON}
    score = sum(w if houses[p] in good else -w / 2 for p, (good, w) in GOOD_FROM_MOON.items())
    good, gentle = [], []
    d = date(year, m, 1)
    while d.month == m:
        lon = _at(d, 9)["Moon"][0]
        h = _house(lon, moon_index)
        tara = (int(lon // (360 / 27)) - nak_index) % 9 + 1
        if h in CHANDRA_GOOD and tara in TARA_GOOD:
            good.append(d.day)
        if h == 8:
            gentle.append(d.day)
        d += timedelta(days=1)
    return Month(index=m, name_hi=MONTHS_HI[m - 1], score=round(score, 2), level="",
                 focus=FOCUS[houses["Sun"]], houses=houses, good_dates=good, gentle_dates=gentle)


def _slow_planet_story(months: list[Month], planet: str, lines: dict) -> list[dict]:
    out = []
    for mo in months:
        h = mo.houses[planet]
        if not out or out[-1]["house"] != h:
            out.append({"from": mo.index, "from_hi": mo.name_hi, "house": h, "line": lines[h]})
    return out


def year_facts(name: str, dob: date, birth_time: time | None, lat: float, lon: float, tz: str, place: str,
               year: int = 2027, hide_lagna: bool = False) -> YearFacts:
    chart = compute_chart(dob, birth_time, lat, lon, tz)
    moon = chart.moon
    moon_index, nak_index = moon.rashi_index, moon.nakshatra_index
    months = [month_facts(year, m, moon_index, nak_index) for m in range(1, 13)]
    ranked = sorted(months, key=lambda mo: (-mo.score, mo.index))
    for rank, mo in enumerate(ranked):
        mo.level = LEVEL_BY_RANK[rank]
    best = sorted(mo.index for mo in ranked[:3])
    gentle = sorted(mo.index for mo in ranked[-2:])

    start = datetime(year, 1, 1, tzinfo=timezone.utc)
    end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    dashas, main, longest = [], "", timedelta(0)
    for md in mahadashas(moon.longitude, chart.birth_utc):
        if md.end <= start or md.start >= end:
            continue
        overlap = min(md.end, end) - max(md.start, start)
        if overlap > longest:
            main, longest = md.lord, overlap
        for ad in antardashas(md):
            if ad.end <= start or ad.start >= end:
                continue
            dashas.append({"md": PLANET_HINDI[md.lord], "ad": PLANET_HINDI[ad.lord],
                           "from": max(ad.start, start).date().isoformat(),
                           "to": (min(ad.end, end) - timedelta(seconds=1)).date().isoformat()})
    lord = RASHI_LORDS[moon_index]
    colour, number, day_hi, mantra, practice = LUCKY[lord]
    return YearFacts(
        year=year, name=name, dob=dob.isoformat(), birth_time=birth_time.strftime("%H:%M") if birth_time else None,
        place=place, moon_rashi=RASHIS[moon_index][1], moon_rashi_index=moon_index,
        nakshatra=NAKSHATRAS[nak_index][1],
        nakshatra_index=nak_index, lagna=chart.lagna.rashi_hi if chart.lagna and not hide_lagna else None,
        sun_rashi=chart.planets["Sun"].rashi_hi, moon_lord=PLANET_HINDI[lord],
        dashas=dashas, main_dasha=PLANET_HINDI.get(main, ""), main_dasha_theme=DASHA_HI.get(main, ""),
        jupiter=_slow_planet_story(months, "Jupiter", JUPITER_LINE),
        saturn=_slow_planet_story(months, "Saturn", SATURN_LINE),
        months=months, best_months=best, gentle_months=gentle,
        lucky={"colour": colour, "number": number, "day": day_hi, "mantra": mantra, "practice": practice},
    )


def preview(f: YearFacts) -> dict:
    """What anyone sees free, before paying: the basics + their 3 best months."""
    return {"name": f.name, "year": f.year, "moon_rashi": f.moon_rashi, "nakshatra": f.nakshatra, "lagna": f.lagna,
            "main_dasha": f.main_dasha, "main_dasha_theme": f.main_dasha_theme,
            "best_months": [MONTHS_HI[m - 1] for m in f.best_months]}


