"""
The chart calculator. This is where the astronomy happens — and ONLY here.
The AI never calculates anything; it only receives the result of `compute_chart`.

Settings used (the standard for North Indian Vedic astrology):
  - Sidereal zodiac with Lahiri (Chitrapaksha) ayanamsa
  - Whole-sign houses (lagna's rashi = house 1, next rashi = house 2, ...)
  - Mean node for Rahu; Ketu = Rahu + 180°
  - Moshier ephemeris built into Swiss Ephemeris (no data files needed;
    accurate to well under an arc-second for these dates)

Times: callers pass the LOCAL birth time plus an IANA time zone name
(e.g. "Asia/Kolkata"). We convert to UTC with Python's zoneinfo, which knows
India's history, including the 1942–45 war-time clock (+6:30).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import swisseph as swe

from app.kundli import dasha
from app.kundli.constants import (
    NAKSHATRA_SPAN, NAKSHATRAS, PADA_SPAN, PLANETS, RASHI_LORDS, RASHIS,
)

FLAGS = swe.FLG_MOSEPH | swe.FLG_SIDEREAL | swe.FLG_SPEED
swe.set_sid_mode(swe.SIDM_LAHIRI)


def _lahiri() -> None:
    """The Swiss Ephemeris keeps its settings per thread. The website calculates in worker threads,
    where the ayanamsa would silently fall back to Fagan-Bradley (~0.9° off) — so set it every time."""
    swe.set_sid_mode(swe.SIDM_LAHIRI)

NOON = time(12, 0)


@dataclass
class Position:
    name: str
    longitude: float          # 0–360 sidereal degrees
    retrograde: bool = False
    house: int | None = None  # 1–12, None when birth time unknown

    @property
    def rashi_index(self) -> int:
        return int(self.longitude // 30)

    @property
    def rashi(self) -> str:
        return RASHIS[self.rashi_index][0]

    @property
    def rashi_hi(self) -> str:
        return RASHIS[self.rashi_index][1]

    @property
    def degree_in_rashi(self) -> float:
        return self.longitude % 30

    @property
    def nakshatra_index(self) -> int:
        return int(self.longitude // NAKSHATRA_SPAN)

    @property
    def nakshatra(self) -> str:
        return NAKSHATRAS[self.nakshatra_index][0]

    @property
    def nakshatra_hi(self) -> str:
        return NAKSHATRAS[self.nakshatra_index][1]

    @property
    def pada(self) -> int:
        return int((self.longitude % NAKSHATRA_SPAN) // PADA_SPAN) + 1

    def dms(self) -> str:
        """Degree inside the rashi as 05°35'20\"."""
        d = self.degree_in_rashi
        deg, rem = int(d), (d - int(d)) * 60
        mins, secs = int(rem), round((rem - int(rem)) * 60)
        if secs == 60:
            mins, secs = mins + 1, 0
        if mins == 60:
            deg, mins = deg + 1, 0
        return f"{deg:02d}°{mins:02d}'{secs:02d}\""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "longitude": round(self.longitude, 4),
            "rashi": self.rashi,
            "rashi_hi": self.rashi_hi,
            "degree": self.dms(),
            "nakshatra": self.nakshatra,
            "nakshatra_hi": self.nakshatra_hi,
            "pada": self.pada,
            "retrograde": self.retrograde,
            "house": self.house,
        }


@dataclass
class Chart:
    birth_local: datetime
    birth_utc: datetime
    latitude: float
    longitude: float
    time_known: bool
    ayanamsa: float
    planets: dict[str, Position]
    lagna: Position | None
    moon_nakshatra_uncertain: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def moon(self) -> Position:
        return self.planets["Moon"]

    def dasha_now(self, on: datetime | None = None) -> dict:
        on = on or datetime.now(timezone.utc)
        return dasha.current_dasha(self.moon.longitude, self.birth_utc, on)

    def to_dict(self, on: datetime | None = None) -> dict:
        """Plain data that later stages hand to the AI as facts."""
        d = self.dasha_now(on)
        md, ad = d["mahadasha"], d["antardasha"]
        bal_lord, bal = dasha.dasha_balance_at_birth(self.moon.longitude, self.birth_utc)
        return {
            "birth_local": self.birth_local.isoformat(),
            "birth_utc": self.birth_utc.isoformat(),
            "time_known": self.time_known,
            "ayanamsa_lahiri": round(self.ayanamsa, 4),
            "lagna": self.lagna.to_dict() if self.lagna else None,
            "lagna_lord": RASHI_LORDS[self.lagna.rashi_index] if self.lagna else None,
            "moon_rashi": self.moon.rashi,
            "moon_rashi_hi": self.moon.rashi_hi,
            "nakshatra": self.moon.nakshatra,
            "nakshatra_hi": self.moon.nakshatra_hi,
            "nakshatra_pada": self.moon.pada,
            "moon_nakshatra_uncertain": self.moon_nakshatra_uncertain,
            "planets": [p.to_dict() for p in self.planets.values()],
            "dasha_balance_at_birth": {"lord": bal_lord, "days": bal.days},
            "current_dasha": {
                "mahadasha": md.lord, "md_start": md.start.date().isoformat(), "md_end": md.end.date().isoformat(),
                "antardasha": ad.lord, "ad_start": ad.start.date().isoformat(), "ad_end": ad.end.date().isoformat(),
            },
            "warnings": self.warnings,
        }


def _julian_day(utc: datetime) -> float:
    _lahiri()
    hours = utc.hour + utc.minute / 60 + utc.second / 3600
    return swe.julday(utc.year, utc.month, utc.day, hours, swe.GREG_CAL)


def _planet_longitudes(jd: float) -> dict[str, tuple[float, float]]:
    """{name: (sidereal longitude, speed)} for the 9 grahas."""
    _lahiri()
    out = {}
    for name, pid in PLANETS.items():
        xx, _ = swe.calc_ut(jd, pid, FLAGS)
        out[name] = (xx[0] % 360, xx[3])
    rahu_lon, rahu_speed = out["Rahu"]
    out["Ketu"] = ((rahu_lon + 180) % 360, rahu_speed)
    return out


def _ascendant(jd: float, lat: float, lon: float) -> float:
    _lahiri()
    _, ascmc = swe.houses_ex(jd, lat, lon, b"W", FLAGS)
    return ascmc[0] % 360


def transits(moon_rashi_index: int, on: datetime | None = None) -> list[dict]:
    """Where the planets are today (gochar), counted as houses from the birth Moon."""
    on = on or datetime.now(timezone.utc)
    out = []
    for name, (lon, speed) in _planet_longitudes(_julian_day(on.astimezone(timezone.utc))).items():
        p = Position(name, lon, retrograde=speed < 0)
        out.append({"name": name, "rashi": p.rashi, "rashi_hi": p.rashi_hi,
                    "house_from_moon": (p.rashi_index - moon_rashi_index) % 12 + 1,
                    "retrograde": p.retrograde})
    return out


def to_utc(birth_date: date, birth_time: time, tz_name: str) -> tuple[datetime, datetime]:
    local = datetime.combine(birth_date, birth_time).replace(tzinfo=ZoneInfo(tz_name))
    return local, local.astimezone(timezone.utc)


def compute_chart(
    birth_date: date,
    birth_time: time | None,
    latitude: float,
    longitude: float,
    tz_name: str = "Asia/Kolkata",
) -> Chart:
    """Compute a sidereal (Lahiri) birth chart.

    birth_time=None means "time not known": we use 12:00 noon, skip lagna and
    houses, and warn if the Moon changed nakshatra during that day.
    """
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("Latitude/longitude out of range")

    time_known = birth_time is not None
    local, utc = to_utc(birth_date, birth_time or NOON, tz_name)
    jd = _julian_day(utc)
    warnings: list[str] = []

    lagna = None
    if time_known:
        lagna = Position("Ascendant", _ascendant(jd, latitude, longitude), house=1)
    else:
        warnings.append("Birth time unknown: lagna and houses not calculated; positions are for 12:00 noon.")

    planets = {}
    for name, (lon, speed) in _planet_longitudes(jd).items():
        p = Position(name, lon, retrograde=speed < 0)
        if lagna:
            p.house = (p.rashi_index - lagna.rashi_index) % 12 + 1
        planets[name] = p

    uncertain = False
    if not time_known:
        start_moon = _planet_longitudes(_julian_day(to_utc(birth_date, time(0, 0), tz_name)[1]))["Moon"][0]
        end_moon = _planet_longitudes(_julian_day(to_utc(birth_date, time(23, 59), tz_name)[1]))["Moon"][0]
        if int(start_moon // NAKSHATRA_SPAN) != int(end_moon // NAKSHATRA_SPAN):
            uncertain = True
            warnings.append("Moon changed nakshatra on this date; nakshatra and dasha need the birth time to be sure.")

    return Chart(
        birth_local=local,
        birth_utc=utc,
        latitude=latitude,
        longitude=longitude,
        time_known=time_known,
        ayanamsa=swe.get_ayanamsa_ut(jd),
        planets=planets,
        lagna=lagna,
        moon_nakshatra_uncertain=uncertain,
        warnings=warnings,
    )
