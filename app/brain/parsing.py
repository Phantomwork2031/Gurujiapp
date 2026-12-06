"""
Understand birth details the way real people type them.

Dates:  19/01/2000, 01/19/2000, 19-1-2000, 2000-01-19, 19012000, 19/1/00,
        19 jan 2000, January 19 2000, 19 जनवरी 2000, १९/०१/२०००, 19 janvari 2000
Times:  6:30, 6.30, 18:30, 6:30 pm, subah 6 baje, शाम 7 बजे, raat 11,
        साढ़े 6, sawa 7, paune 8, dhai baje, pata nahi / पता नहीं
Names:  "Ramesh", "mera naam Ramesh hai", "मेरा नाम सीता है", "I am Anshika"

When a date like 05/06/2000 could be 5 June or 6 May, we assume the Indian
way (day first) and the conversation asks the user to confirm.
When a time like 6:30 has no subah/shaam, we ask which one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, time

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def normalise(text: str) -> str:
    return " ".join(text.translate(_DEVANAGARI_DIGITS).strip().split())


# ================================================================== dates
_MONTHS = {
    1: ["january", "jan", "janvari", "janwari", "janauri", "जनवरी"],
    2: ["february", "feb", "farvari", "farwari", "febuary", "फ़रवरी", "फरवरी"],
    3: ["march", "mar", "मार्च"],
    4: ["april", "apr", "aprail", "अप्रैल", "अप्रेल"],
    5: ["may", "मई"],
    6: ["june", "jun", "जून"],
    7: ["july", "jul", "julai", "जुलाई"],
    8: ["august", "aug", "agast", "agust", "अगस्त"],
    9: ["september", "sept", "sep", "sitambar", "sitamber", "सितंबर", "सितम्बर"],
    10: ["october", "oct", "aktubar", "aktoobar", "अक्टूबर", "अक्तूबर"],
    11: ["november", "nov", "navambar", "navamber", "नवंबर", "नवम्बर"],
    12: ["december", "dec", "disambar", "disamber", "दिसंबर", "दिसम्बर"],
}
_MONTH_LOOKUP = {name: num for num, names in _MONTHS.items() for name in names}
_MONTH_RX = "|".join(sorted(map(re.escape, _MONTH_LOOKUP), key=len, reverse=True))
_SEP = r"[\/\-\.\s,]+"


@dataclass
class ParsedDate:
    value: date
    ambiguous: bool = False       # e.g. 05/06/2000: day-first assumed, please confirm
    alternative: date | None = None
    span: tuple[int, int] = (0, 0)  # where the date was found in the (normalised) text


def _year(y: str, today: date) -> int:
    n = int(y)
    if len(y) == 2:
        n += 2000 if n <= today.year % 100 else 1900
    return n


def _make(y: int, m: int, d: int, today: date) -> date | None:
    try:
        value = date(y, m, d)
    except ValueError:
        return None
    if value > today or value.year < 1900:
        return None
    return value


def parse_date(text: str, today: date | None = None) -> ParsedDate | None:
    today = today or date.today()
    t = normalise(text).lower()

    # 1) Month written as a word: "19 jan 2000", "January 19, 2000", "19 जनवरी 2000"
    m = re.search(rf"(\d{{1,2}})(?:st|nd|rd|th)?{_SEP}({_MONTH_RX}){_SEP}(\d{{4}}|\d{{2}})\b", t)
    if m:
        v = _make(_year(m.group(3), today), _MONTH_LOOKUP[m.group(2)], int(m.group(1)), today)
        if v:
            return ParsedDate(v, span=m.span())
    m = re.search(rf"({_MONTH_RX}){_SEP}(\d{{1,2}})(?:st|nd|rd|th)?{_SEP}(\d{{4}}|\d{{2}})\b", t)
    if m:
        v = _make(_year(m.group(3), today), _MONTH_LOOKUP[m.group(1)], int(m.group(2)), today)
        if v:
            return ParsedDate(v, span=m.span())

    # 2) Year first: 2000-01-19
    m = re.search(r"\b(\d{4})[\/\-\.](\d{1,2})[\/\-\.](\d{1,2})\b", t)
    if m:
        v = _make(int(m.group(1)), int(m.group(2)), int(m.group(3)), today)
        if v:
            return ParsedDate(v, span=m.span())

    # 3) All numbers: 19/01/2000, 01/19/2000, 19-1-00, 19 1 2000
    m = re.search(r"\b(\d{1,2})[\/\-\.\s](\d{1,2})[\/\-\.\s](\d{4}|\d{2})\b", t)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), _year(m.group(3), today)
        sp = m.span()
        if a > 12:
            v = _make(y, b, a, today)
            return ParsedDate(v, span=sp) if v else None
        if b > 12:                      # American month-first: 01/19/2000
            v = _make(y, a, b, today)
            return ParsedDate(v, span=sp) if v else None
        day_first = _make(y, b, a, today)
        month_first = _make(y, a, b, today)
        if day_first and month_first and day_first != month_first:
            return ParsedDate(day_first, ambiguous=True, alternative=month_first, span=sp)
        v = day_first or month_first
        return ParsedDate(v, span=sp) if v else None

    # 4) Compact 8 digits: 19012000
    m = re.search(r"\b(\d{2})(\d{2})(\d{4})\b", t)
    if m:
        v = _make(int(m.group(3)), int(m.group(2)), int(m.group(1)), today)
        if v:
            return ParsedDate(v, span=m.span())
    return None


def text_without_date(text: str, parsed: ParsedDate) -> str:
    t = normalise(text)
    return (t[:parsed.span[0]] + " " + t[parsed.span[1]:]).strip()


HINDI_MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त",
                "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
ROMAN_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
                "September", "October", "November", "December"]


def say_date(d: date, devanagari: bool) -> str:
    months = HINDI_MONTHS if devanagari else ROMAN_MONTHS
    return f"{d.day} {months[d.month - 1]} {d.year}"


# ================================================================== times
_UNKNOWN = re.compile(
    r"pata\s*nahi|nahi\s*pata|pta\s*nhi|malum\s*nahi|maloom\s*nahi|nahi\s*maloom|yaad\s*nahi|yad\s*nahi|"
    r"पता\s*नहीं|नहीं\s*पता|याद\s*नहीं|मालूम\s*नहीं|नहीं\s*मालूम|"
    r"don'?t\s*know|dont\s*know|not\s*sure|unknown|no\s*idea|\bnahi\b|\bnhi\b|^नहीं$|^no$|^na$", re.IGNORECASE)

_MORNING = r"subah|subha|sube|सुबह|सवेरे|savere|prat|प्रातः|morning|\bam\b|a\.m\."
_AFTERNOON = r"dopahar|dopehar|dopaher|दोपहर|afternoon|noon"
_EVENING = r"shaam|sham|शाम|evening|sandhya|संध्या"
_NIGHT = r"raat|rat\b|रात|night"
_PM = r"\bpm\b|p\.m\."

_FRACTION = [  # Hindi time words: साढ़े 6 = 6:30, सवा 6 = 6:15, पौने 7 = 6:45
    (r"(sadhe|saadhe|saade|sade|साढ़े|साढे)\s*(\d{1,2})", lambda h: (h, 30)),
    (r"(sawa|sava|savaa|सवा)\s*(\d{1,2})", lambda h: (h, 15)),
    (r"(paune|pone|paunay|पौने)\s*(\d{1,2})", lambda h: ((h - 1) % 12 or 12, 45)),
]
_DEDH_DHAI = [(r"\b(dedh|derh|डेढ़|डेढ)\b", (1, 30)), (r"\b(dhai|dhaai|ढाई)\b", (2, 30))]


@dataclass
class ParsedTime:
    value: time | None = None
    unknown: bool = False         # user doesn't know their birth time
    needs_period: bool = False    # e.g. "6:30" — subah or shaam? (value holds the AM guess)


def _apply_period(h: int, t: str) -> tuple[int, bool]:
    """Returns (24h hour, period_known)."""
    if re.search(_MORNING, t):
        return (0 if h == 12 else h), True
    if re.search(_PM, t):
        return (h if h == 12 else h + 12), True
    if re.search(_AFTERNOON, t):
        return (h if h == 12 else (h + 12 if h <= 6 else h)), True
    if re.search(_EVENING, t):
        return (h if h >= 12 else h + 12), True
    if re.search(_NIGHT, t):
        if h == 12:
            return 0, True
        return (h + 12 if 6 <= h <= 11 else h), True   # raat 2 baje = 02:00, raat 9 = 21:00
    return h, False


def parse_time(text: str) -> ParsedTime | None:
    t = normalise(text).lower()
    if not t:
        return None

    hour = minute = None
    for rx, fn in _FRACTION:
        m = re.search(rx, t)
        if m:
            hour, minute = fn(int(m.group(2)))
            break
    if hour is None:
        for rx, (h, mi) in _DEDH_DHAI:
            if re.search(rx, t):
                hour, minute = h, mi
                break
    if hour is None:
        m = re.search(r"\b(\d{1,2})\s*[:\.]\s*(\d{2})\b", t)
        if m:
            hour, minute = int(m.group(1)), int(m.group(2))
    if hour is None:
        m = re.search(r"\b(\d{1,2})\s*(baje|bje|बजे|o'?clock|hrs|hours|ghante|am|pm|a\.m|p\.m)", t)
        if m:
            hour, minute = int(m.group(1)), 0
            mm = re.search(r"(\d{1,2})\s*(minute|min|मिनट)", t)
            if mm:
                minute = int(mm.group(1))
    if hour is None:
        m = re.fullmatch(r"(?:.*\D)?(\d{1,2})(?:\D.*)?", t)
        if m and re.search(f"{_MORNING}|{_AFTERNOON}|{_EVENING}|{_NIGHT}|{_PM}", t):
            hour, minute = int(m.group(1)), 0

    if hour is None and re.fullmatch(r"\d{1,2}", t):   # just "7"
        hour, minute = int(t), 0

    if hour is None:
        return ParsedTime(unknown=True) if _UNKNOWN.search(t) else None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    if hour > 12 or hour == 0:
        return ParsedTime(time(hour, minute))
    h24, known = _apply_period(hour, t)
    if not known:
        return ParsedTime(time(hour % 12, minute), needs_period=True)
    return ParsedTime(time(h24 % 24, minute))


def apply_period_answer(guess: time, text: str) -> time | None:
    """User answered 'subah' / 'shaam' / 'raat' to our AM/PM question."""
    t = normalise(text).lower()
    hour12 = guess.hour % 12 or 12
    h24, known = _apply_period(hour12, t)
    return time(h24 % 24, guess.minute) if known else None


def say_time(t: time, devanagari: bool) -> str:
    h, m = t.hour, t.minute
    if devanagari:
        part = "सुबह" if 4 <= h < 12 else "दोपहर" if 12 <= h < 16 else "शाम" if 16 <= h < 20 else "रात"
        return f"{part} {h % 12 or 12}:{m:02d} बजे"
    part = "subah" if 4 <= h < 12 else "dopahar" if 12 <= h < 16 else "shaam" if 16 <= h < 20 else "raat"
    return f"{part} {h % 12 or 12}:{m:02d} baje"


# ================================================================== yes / no
_YES = re.compile(r"^(haan|han|ha|haa|hn|hanji|haanji|ji|ji\s*haan|yes|y|yeah|ok|okay|sahi|sahi\s*hai|theek|thik|"
                  r"bilkul|correct|right|हाँ|हां|हा|जी|जी\s*हाँ|सही|सही\s*है|ठीक|ठीक\s*है|बिल्कुल)(?=$|[\s,.!🙏])", re.IGNORECASE)
_NO = re.compile(r"^(nahi|nahin|nhi|na|naa|no|nope|galat|wrong|नहीं|नही|ना|गलत|ग़लत)(?=$|[\s,.!🙏])", re.IGNORECASE)


def yes_no(text: str) -> bool | None:
    t = normalise(text).strip(" .!?🙏").lower()
    if _NO.search(t):
        return False
    if _YES.search(t):
        return True
    return None


# ================================================================== names / greetings
_GREETING = re.compile(
    r"^(hi+|hello+|hey|helo|namaste|namaskar|namaskaar|pranam|parnam|radhe\s*radhe|jai\s*shri\s*\w+|jai\s*shree\s*\w+|"
    r"ram\s*ram|sat\s*sri\s*akal|good\s*(morning|evening|afternoon)|guruji|guru\s*ji|"
    r"नमस्ते|नमस्कार|प्रणाम|राधे\s*राधे|जय\s*श्री\s*\S+|राम\s*राम|गुरुजी|गुरु\s*जी|हेलो|हाय)"
    r"(?:[\s,]+(?:guruji|guru\s*ji|गुरुजी|गुरु\s*जी|ji|जी|sir))?[\s!.🙏,]*$",
    re.IGNORECASE)
_NAME_PATTERNS = [
    r"(?:mera|meri|my)\s*(?:naam|nam|name)\s*(?:is|hai|h)?\s*(.+?)(?:\s+(?:hai|h|he|है))?$",
    r"(?:मेरा|मेरी)\s*नाम\s*(.+?)(?:\s*है)?$",
    r"(?:main|mai|mein|i\s*am|i'm|im)\s+(.+?)(?:\s+(?:hoon|hun|hu|हूँ|हूं))?$",
    r"(?:मैं)\s+(.+?)(?:\s*(?:हूँ|हूं|हु))?$",
    r"(?:naam|name|नाम)\s*[:\-]?\s*(.+)$",
]


def is_greeting(text: str) -> bool:
    return bool(_GREETING.match(normalise(text)))


def looks_like_question(text: str) -> bool:
    t = normalise(text).lower()
    return "?" in t or bool(re.search(
        r"\b(kab|kya|kaisa|kaise|kaisi|kyun|kyon|kitna|kitni|hoga|hogi|batao|bataiye|bataye|when|will|what|how)\b|"
        r"कब|क्या|कैसा|कैसी|कैसे|क्यों|कितना|होगा|होगी|बताइए|बताओ|बताएं", t))


_NOT_NAMES = {
    "haan", "han", "ha", "haa", "hanji", "haanji", "hnji", "ji", "jee", "ok", "okay", "k", "theek", "thik", "thik hai",
    "theek hai", "accha", "achha", "acha", "achcha", "hello", "hi", "hey", "yes", "no", "nahi", "nahin", "hmm", "hm",
    "kya", "bataiye", "batao", "bolo", "boliye", "sir", "madam", "guruji", "guru", "pandit", "pandit ji", "sun",
    "suno", "haan ji", "han ji", "ji haan", "ji han", "thanks", "thank you", "dhanyavaad", "shukriya", "test",
    "हाँ", "हां", "जी", "हाँ जी", "जी हाँ", "ठीक", "ठीक है", "अच्छा", "हेलो", "नहीं", "क्या", "बताइए", "गुरुजी", "धन्यवाद",
}


def extract_name(text: str) -> str | None:
    t = normalise(text).strip(" .!?,🙏")
    if not t or is_greeting(t) or yes_no(t) is not None or t.lower() in _NOT_NAMES:
        return None
    candidate = t
    for rx in _NAME_PATTERNS:
        m = re.search(rx, t, re.IGNORECASE)
        if m:
            candidate = m.group(1).strip(" .!?,🙏")
            break
    candidate = re.sub(r"\s*(ji|जी)$", "", candidate, flags=re.IGNORECASE).strip()
    if candidate.lower() in _NOT_NAMES:
        return None
    words = candidate.split()
    if not words or len(words) > 3 or len(candidate) > 30 or re.search(r"\d|[?@#/]", candidate):
        return None
    if looks_like_question(candidate):
        return None
    return " ".join(w.capitalize() if w.isascii() else w for w in words)


# ================================================================== places
_PLACE_FILLER = re.compile(
    r"\b(?:zila|jila|zilla|jilla|district|distt|dist|pata\s*nahi|nahi\s*pata|maloom\s*nahi|yaad\s*nahi|"
    r"mera|meri|mere|janm|janam|birth|born|hua|hui|tha|thi|hai|mein|me|main|gaon|gaanv|gav|village|"
    r"shehar|shahar|sheher|city|town|ke\s*paas|ke\s*pas|near|ka|ki|ke|se|wala|wali|in|at|the|of|"
    r"state|pradesh\s*ke|my|was|is|ek|kisi|chhota|chota|small|a|an)\b", re.IGNORECASE)
_PLACE_FILLER_HI = re.compile(
    r"(?:ज़िला|जिला|पता\s*नहीं|मालूम\s*नहीं|याद\s*नहीं|मेरा|मेरी|मेरे|जन्म|हुआ|हुई|था|थी|है|में|गाँव|गांव|शहर|"
    r"के\s*पास|का|की|के|से|वाला|वाली|एक|किसी|छोटे|छोटा)(?=$|[\s,.।])")


def place_candidates(text: str) -> list[str]:
    """
    Turn 'varanasi zila pata nahi' or 'mera janm Ballia ke paas ek gaon mein hua'
    into search terms, best first: ['varanasi'] / ['Ballia ek', 'Ballia'].
    """
    t = normalise(text).strip(" .!?,।🙏")
    cleaned = _PLACE_FILLER_HI.sub(" ", _PLACE_FILLER.sub(" ", t))
    cleaned = " ".join(re.sub(r"[^\w\s,\-\u0900-\u097F]", " ", cleaned).split()).strip(" ,")
    words = [w for w in re.split(r"[\s,]+", cleaned) if len(w) > 2]
    out: list[str] = []
    for c in [cleaned, " ".join(words), " ".join(words[:2]), words[0] if words else "", t]:
        if c and c not in out:
            out.append(c)
    return out[:4]
