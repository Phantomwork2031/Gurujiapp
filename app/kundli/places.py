"""
Offline list of Indian places (towns and villages with 1,000+ people), so finding a birth
place never depends on an online map service being up.

Data: GeoNames (https://www.geonames.org), licensed CC BY 4.0, via the geonamescache
package's cities1000 file — India only, compacted to app/kundli/data/places_in.json.gz.

Matching, in order:
  exact name (English spellings, other spellings, or the Hindi name GeoNames knows), then a
  "sound skeleton" that lets "वाराणसी" find Varanasi and "प्रयागराज" find Prayagraj.
Data fixes: Ballia (UP) added by hand; a Haryana "Gorakhpur" given the UP city's population corrected.
A state written alongside ("Ballia UP", "गोरखपुर उत्तर प्रदेश") must match. The biggest place wins.
"""

from __future__ import annotations

import gzip
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data" / "places_in.json.gz"

STATES = {   # GeoNames admin1 code -> words people write
    "02": ["andhra pradesh", "andhra", "आंध्र प्रदेश", "आंध्र"], "03": ["assam", "असम"],
    "05": ["chandigarh", "चंडीगढ़"], "07": ["delhi", "new delhi", "दिल्ली"], "09": ["gujarat", "गुजरात"],
    "10": ["haryana", "हरियाणा"], "11": ["himachal pradesh", "himachal", "हिमाचल प्रदेश", "हिमाचल"],
    "12": ["jammu and kashmir", "jammu", "kashmir", "j&k", "जम्मू", "कश्मीर"], "13": ["kerala", "केरल"],
    "16": ["maharashtra", "महाराष्ट्र"], "19": ["karnataka", "कर्नाटक"], "21": ["odisha", "orissa", "ओडिशा", "उड़ीसा"],
    "23": ["punjab", "पंजाब"], "24": ["rajasthan", "राजस्थान"], "25": ["tamil nadu", "तमिलनाडु"],
    "28": ["west bengal", "bengal", "wb", "पश्चिम बंगाल", "बंगाल"], "33": ["goa", "गोवा"], "34": ["bihar", "बिहार"],
    "35": ["madhya pradesh", "mp", "m.p.", "मध्य प्रदेश", "एमपी"],
    "36": ["uttar pradesh", "up", "u.p.", "उत्तर प्रदेश", "यूपी", "यू.पी."],
    "37": ["chhattisgarh", "chattisgarh", "cg", "छत्तीसगढ़"], "38": ["jharkhand", "झारखंड", "झारखण्ड"],
    "39": ["uttarakhand", "uttaranchal", "उत्तराखंड", "उत्तराखण्ड"], "40": ["telangana", "तेलंगाना"],
}
FILLER = {"gaon", "gaanv", "gram", "village", "vill", "city", "shahar", "zila", "jila", "zilla", "district", "dist",
          "tehsil", "tahsil", "post", "near", "ke", "paas", "pass", "india", "bharat", "hindustan",
          "गाँव", "गांव", "ग्राम", "शहर", "ज़िला", "जिला", "ज़िले", "जिले", "तहसील", "पोस्ट", "पास", "के", "भारत", "इंडिया"}

_DEVA = {
    "क": "k", "ख": "k", "ग": "g", "घ": "g", "ङ": "n", "च": "c", "छ": "c", "ज": "j", "झ": "j", "ञ": "n",
    "ट": "t", "ठ": "t", "ड": "d", "ढ": "d", "ण": "n", "त": "t", "थ": "t", "द": "d", "ध": "d", "न": "n",
    "प": "p", "फ": "p", "ब": "b", "भ": "b", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "s",
    "ष": "s", "स": "s", "ह": "", "ळ": "l", "क़": "k", "ख़": "k", "ग़": "g", "ज़": "j", "ड़": "r", "ढ़": "r", "फ़": "p",
    "अ": "", "आ": "", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ए": "e", "ऐ": "e", "ओ": "o", "औ": "o", "ऋ": "ri",
    "ा": "", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "ri", "े": "e", "ै": "e", "ो": "o", "ौ": "o",
    "ं": "n", "ँ": "n", "ः": "", "्": "", "़": "",
}
_WORD = re.compile(r"[a-z\u0900-\u097f&.]+")


def plain(text: str) -> str:
    """Lowercase, no accents (Prayāgrāj -> prayagraj); Devanagari kept as it is."""
    out = []
    for ch in unicodedata.normalize("NFC", str(text).lower()):
        if "\u0900" <= ch <= "\u097f":
            out.append(ch)
        else:
            out.append(unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode())
    return " ".join("".join(out).replace(",", " ").split())


def skeleton(text: str) -> str:
    """A rough 'sound skeleton' shared by Hindi and English spellings of the same name."""
    s = unicodedata.normalize("NFC", plain(text))
    s = "".join(_DEVA.get(ch, ch) for ch in s)
    s = s.replace("ai", "e").replace("au", "o").replace("ee", "i").replace("oo", "u")
    s = s.replace("w", "v").replace("z", "j").replace("q", "k").replace("f", "p").replace("x", "ks")
    s = re.sub(r"[^a-z]", "", s).replace("h", "").replace("a", "").replace("iy", "i")
    return re.sub(r"(.)\1+", r"\1", s)


@lru_cache(maxsize=1)
def _index():
    rows = json.loads(gzip.open(DATA).read())
    exact: dict[str, list[int]] = {}
    sk: dict[str, list[int]] = {}
    for i, (name, names, *_rest) in enumerate(rows):
        for n in {plain(name), *names}:
            exact.setdefault(n, []).append(i)
            k = skeleton(n)
            if len(k) >= 4:                  # shorter skeletons match too many different places
                sk.setdefault(k, []).append(i)
    return rows, exact, sk


def _state(words: list[str]) -> tuple[str | None, list[str]]:
    text = " " + " ".join(words) + " "
    for code, names in STATES.items():
        for n in sorted(names, key=len, reverse=True):
            if f" {n} " in text:
                rest = text.replace(f" {n} ", " ").split()
                return code, rest
    return None, words


def lookup(query: str, fuzzy: bool = True) -> dict | None:
    """{"name", "lat", "lon", "population", "state"} for the best match, or None.
    fuzzy=False is the careful first pass (used before asking the online maps)."""
    rows, exact, sk = _index()
    words = [w.strip(".") for w in _WORD.findall(plain(query))]
    words = [w for w in words if w]
    state, rest = _state(words)
    rest = [w for w in rest if w not in FILLER]
    if not rest:                         # "Delhi", "Goa", "Chandigarh": the state name is the place
        state, rest = None, [w for w in words if w not in FILLER]
    def parts_of(ws: list[str]) -> list[str]:
        return [" ".join(ws)] + [" ".join(ws[i:i + 2]) for i in range(len(ws) - 1)] + ws

    tries = [(parts_of(rest), state)]
    if state:                            # "नई दिल्ली": the state word is part of the place's own name
        ws = [w for w in words if w not in FILLER]
        state_words = {n for names in STATES.values() for n in names}
        tries.append(([p for p in parts_of(ws) if " " in p or p in state_words], None))
    for table, key in ((exact, plain), (sk, skeleton)):
        for parts, st_code in tries:
            if table is sk and not fuzzy:    # quick pass: only the whole name, and only a long skeleton
                parts = [p for p in parts[:1] if len(skeleton(p)) >= 5]
            for part in parts:
                hits = table.get(key(part), [])
                if st_code:
                    hits = [i for i in hits if rows[i][5] == st_code]
                if hits:
                    best = max(hits, key=lambda i: rows[i][4])
                    name, _, lat, lon, pop, st = rows[best]
                    return {"name": name, "lat": lat, "lon": lon, "population": pop, "state": st}
    return None
