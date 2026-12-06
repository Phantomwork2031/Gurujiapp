"""
Stage 1 — Kundli engine.

    from app.kundli import make_kundli
    chart, place = make_kundli("1990-08-15", "06:30", "Varanasi")
    facts = chart.to_dict()   # this dict is what the AI will receive in Stage 2

Swiss Ephemeris (via pyswisseph) is used under the AGPL-3.0; see LICENSE.
"""

from __future__ import annotations

from datetime import date, datetime, time

from app.kundli.chart import Chart, compute_chart
from app.kundli.geo import GeocoderUnavailable, Place, PlaceNotFound, geocode

__all__ = ["make_kundli", "parse_date", "parse_time", "Chart", "Place",
           "PlaceNotFound", "GeocoderUnavailable", "compute_chart", "geocode"]


def parse_date(text: str) -> date:
    """Accepts 2001-08-15, 15-08-2001, 15/08/2001, 15.08.2001."""
    text = text.strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            d = datetime.strptime(text, fmt).date()
        except ValueError:
            continue
        if d > date.today():
            raise ValueError("Birth date is in the future")
        return d
    raise ValueError(f"Could not read date: {text!r}")


def parse_time(text: str | None) -> time | None:
    """Accepts 06:30, 6:30, 18:45, 6:30 PM. Empty / 'pata nahi' -> None (unknown)."""
    if text is None:
        return None
    t = text.strip().upper().replace(".", ":")
    if t in {"", "UNKNOWN", "PATA NAHI", "NAHI PATA", "पता नहीं"}:
        return None
    for fmt in ("%H:%M", "%I:%M %p", "%I:%M%p", "%H:%M:%S"):
        try:
            return datetime.strptime(t, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"Could not read time: {text!r}")


def make_kundli(date_text: str, time_text: str | None, place_text: str) -> tuple[Chart, Place]:
    place = geocode(place_text)
    chart = compute_chart(parse_date(date_text), parse_time(time_text),
                          place.latitude, place.longitude, place.tz_name)
    return chart, place
