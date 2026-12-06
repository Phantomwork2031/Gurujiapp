"""
Vimshottari dasha — the 120-year planetary period system.

HOW IT WORKS (the whole algorithm is ~30 lines):
1. Find which nakshatra the Moon was in at birth. That nakshatra's lord is the
   first mahadasha (MD).
2. Find how far the Moon had already travelled through that nakshatra
   (e.g. 40%). That fraction of the first MD was "used up" before birth;
   the rest is the "balance of dasha".
3. After that, MDs follow the fixed order (Ketu, Venus, Sun, ...) with their
   fixed lengths.
4. Inside each MD there are 9 antardashas (AD), starting with the MD lord
   itself, each lasting MD_years x AD_years / 120.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.kundli.constants import (
    DASHA_ORDER, DASHA_TOTAL_YEARS, DASHA_YEARS, DAYS_PER_YEAR, NAKSHATRA_SPAN,
)


@dataclass(frozen=True)
class Period:
    lord: str
    start: datetime
    end: datetime

    def contains(self, moment: datetime) -> bool:
        return self.start <= moment < self.end


def _years(n: float) -> timedelta:
    return timedelta(days=n * DAYS_PER_YEAR)


def _lords_from(first: str) -> list[str]:
    i = DASHA_ORDER.index(first)
    return DASHA_ORDER[i:] + DASHA_ORDER[:i]


def mahadashas(moon_longitude: float, birth: datetime) -> list[Period]:
    """All mahadashas covering 120 years from (just before) birth."""
    nak_index = int(moon_longitude // NAKSHATRA_SPAN)
    first_lord = DASHA_ORDER[nak_index % 9]
    fraction_done = (moon_longitude % NAKSHATRA_SPAN) / NAKSHATRA_SPAN

    # The first MD actually "started" before birth.
    start = birth - _years(fraction_done * DASHA_YEARS[first_lord])
    periods = []
    for lord in _lords_from(first_lord):
        end = start + _years(DASHA_YEARS[lord])
        periods.append(Period(lord, start, end))
        start = end
    return periods


def antardashas(md: Period) -> list[Period]:
    md_years = DASHA_YEARS[md.lord]
    start = md.start
    periods = []
    for lord in _lords_from(md.lord):
        end = start + _years(md_years * DASHA_YEARS[lord] / DASHA_TOTAL_YEARS)
        periods.append(Period(lord, start, end))
        start = end
    return periods


def current_dasha(moon_longitude: float, birth: datetime, on: datetime) -> dict:
    """Mahadasha + antardasha running at the moment `on`."""
    for md in mahadashas(moon_longitude, birth):
        if md.contains(on):
            ad = next(a for a in antardashas(md) if a.contains(on))
            return {"mahadasha": md, "antardasha": ad}
    raise ValueError("Date is outside the 120-year dasha cycle")


def dasha_balance_at_birth(moon_longitude: float, birth: datetime) -> tuple[str, timedelta]:
    first = mahadashas(moon_longitude, birth)[0]
    return first.lord, first.end - birth
