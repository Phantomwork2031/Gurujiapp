"""
Turn a place name typed by a user ("Prayagraj", "वाराणसी", "Ballia UP") into
latitude, longitude and time zone.

Geocoder: Nominatim (OpenStreetMap), free. Its usage policy requires us to:
  1. send at most 1 request per second       -> _RateLimiter below
  2. identify the app with a real User-Agent -> NOMINATIM_USER_AGENT setting
  3. cache results, not repeat lookups        -> _cache below (Stage 3 adds a DB cache)
  4. not do bulk/systematic geocoding         -> we only geocode what a user types

Time zone: `timezonefinder` (offline, MIT licence) maps lat/lon -> "Asia/Kolkata".
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import httpx
from timezonefinder import TimezoneFinder

from app.config import get_settings

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"


@dataclass(frozen=True)
class Place:
    query: str
    display_name: str
    latitude: float
    longitude: float
    tz_name: str

    @property
    def short_name(self) -> str:
        """'Prayagraj, Uttar Pradesh' from Nominatim's long display name."""
        parts = [p.strip() for p in self.display_name.split(",")]
        parts = [p for p in parts if p and not p.replace(" ", "").isdigit() and p.lower() != "india"]
        if len(parts) <= 1:
            return parts[0] if parts else self.query
        return f"{parts[0]}, {parts[-1]}"


class PlaceNotFound(Exception):
    pass


class GeocoderUnavailable(Exception):
    pass


class _RateLimiter:
    def __init__(self, min_interval: float):
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            delay = self._last + self.min_interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()


_limiter = _RateLimiter(min_interval=1.1)
_cache: dict[str, Place] = {}
_tf: TimezoneFinder | None = None


def _timezone_for(lat: float, lon: float) -> str:
    global _tf
    if _tf is None:
        _tf = TimezoneFinder()
    return _tf.timezone_at(lat=lat, lng=lon) or "Asia/Kolkata"


def _normalise(query: str) -> str:
    return " ".join(query.lower().split())


def _search(client: httpx.Client, query: str, india_only: bool) -> list[dict]:
    params = {"q": query, "format": "jsonv2", "limit": 1, "accept-language": "en"}
    if india_only:
        params["countrycodes"] = "in"
    _limiter.wait()
    r = client.get(NOMINATIM_URL, params=params)
    r.raise_for_status()
    return r.json()


def geocode(query: str, client: httpx.Client | None = None) -> Place:
    """Find a place. Tries India first (most users), then the whole world."""
    key = _normalise(query)
    if not key:
        raise PlaceNotFound(query)
    if key in _cache:
        return _cache[key]

    user_agent = get_settings().nominatim_user_agent
    if not user_agent:
        raise GeocoderUnavailable("NOMINATIM_USER_AGENT is not set")

    own_client = client is None
    client = client or httpx.Client(headers={"User-Agent": user_agent}, timeout=15)
    try:
        hits = _search(client, query, india_only=True) or _search(client, query, india_only=False)
    except httpx.HTTPError as exc:
        raise GeocoderUnavailable(str(exc)) from exc
    finally:
        if own_client:
            client.close()

    if not hits:
        raise PlaceNotFound(query)
    hit = hits[0]
    lat, lon = float(hit["lat"]), float(hit["lon"])
    place = Place(query, hit.get("display_name", query), lat, lon, _timezone_for(lat, lon))
    _cache[key] = place
    return place
