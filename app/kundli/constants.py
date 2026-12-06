"""
Fixed tables of Vedic astrology: signs, nakshatras, planets, dasha years.

Nothing here is calculated — these are the "dictionary" the engine uses to turn
raw degrees (from Swiss Ephemeris) into names a person understands.
Each name has an English key (used in code) and a Hindi label (shown to users).
"""

import swisseph as swe

# 12 rashis, each exactly 30° of the sidereal zodiac, starting at Mesh (Aries) = 0°.
RASHIS = [
    ("Aries", "मेष"), ("Taurus", "वृषभ"), ("Gemini", "मिथुन"), ("Cancer", "कर्क"),
    ("Leo", "सिंह"), ("Virgo", "कन्या"), ("Libra", "तुला"), ("Scorpio", "वृश्चिक"),
    ("Sagittarius", "धनु"), ("Capricorn", "मकर"), ("Aquarius", "कुंभ"), ("Pisces", "मीन"),
]

# Lord (owner) of each rashi, same order as RASHIS.
RASHI_LORDS = [
    "Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury",
    "Venus", "Mars", "Jupiter", "Saturn", "Saturn", "Jupiter",
]

# 27 nakshatras, each 13°20' (= 360/27). Each has 4 padas of 3°20'.
NAKSHATRAS = [
    ("Ashwini", "अश्विनी"), ("Bharani", "भरणी"), ("Krittika", "कृत्तिका"),
    ("Rohini", "रोहिणी"), ("Mrigashira", "मृगशिरा"), ("Ardra", "आर्द्रा"),
    ("Punarvasu", "पुनर्वसु"), ("Pushya", "पुष्य"), ("Ashlesha", "आश्लेषा"),
    ("Magha", "मघा"), ("Purva Phalguni", "पूर्वा फाल्गुनी"), ("Uttara Phalguni", "उत्तरा फाल्गुनी"),
    ("Hasta", "हस्त"), ("Chitra", "चित्रा"), ("Swati", "स्वाति"),
    ("Vishakha", "विशाखा"), ("Anuradha", "अनुराधा"), ("Jyeshtha", "ज्येष्ठा"),
    ("Mula", "मूल"), ("Purva Ashadha", "पूर्वाषाढ़ा"), ("Uttara Ashadha", "उत्तराषाढ़ा"),
    ("Shravana", "श्रवण"), ("Dhanishta", "धनिष्ठा"), ("Shatabhisha", "शतभिषा"),
    ("Purva Bhadrapada", "पूर्वा भाद्रपद"), ("Uttara Bhadrapada", "उत्तरा भाद्रपद"), ("Revati", "रेवती"),
]

NAKSHATRA_SPAN = 360.0 / 27  # 13.333...°
PADA_SPAN = NAKSHATRA_SPAN / 4  # 3.333...°

# Planets we compute. Ketu is not computed directly: it is always exactly
# opposite Rahu (Rahu + 180°).
PLANETS = {
    "Sun": swe.SUN,
    "Moon": swe.MOON,
    "Mars": swe.MARS,
    "Mercury": swe.MERCURY,
    "Jupiter": swe.JUPITER,
    "Venus": swe.VENUS,
    "Saturn": swe.SATURN,
    "Rahu": swe.MEAN_NODE,  # most Indian panchangs use the mean node
}

PLANET_HINDI = {
    "Sun": "सूर्य", "Moon": "चंद्र", "Mars": "मंगल", "Mercury": "बुध",
    "Jupiter": "गुरु", "Venus": "शुक्र", "Saturn": "शनि", "Rahu": "राहु", "Ketu": "केतु",
    "Ascendant": "लग्न",
}

# Vimshottari dasha: the 9 lords in fixed order and their years (total = 120).
# Nakshatra #1 (Ashwini) is ruled by Ketu, #2 by Venus, ... and the cycle repeats.
DASHA_ORDER = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury"]
DASHA_YEARS = {
    "Ketu": 7, "Venus": 20, "Sun": 6, "Moon": 10, "Mars": 7,
    "Rahu": 18, "Jupiter": 16, "Saturn": 19, "Mercury": 17,
}
DASHA_TOTAL_YEARS = 120
DAYS_PER_YEAR = 365.25  # the common convention in Indian software
