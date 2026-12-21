"""
Turn a place name typed by a user ("Prayagraj", "वाराणसी", "Ballia UP") into
latitude, longitude and time zone.

First our own offline list of Indian towns (app/kundli/places.py — instant, never down),
then two free map services, then a looser offline match:
  1. Nominatim (OpenStreetMap)
  2. Photon (komoot, also OpenStreetMap data, typo-tolerant) — used when
     Nominatim refuses us (shared cloud servers sometimes get blocked) or
     finds nothing. Photon asks for "fair" use; we send one request per
     place a person types, and cache every result.

Nominatim's usage policy requires us to:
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
PHOTON_URL = "https://photon.komoot.io/api/"
INDIA_BBOX = "68.1,6.5,97.4,35.7"   # lon/lat box around India, for Photon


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
_photon_limiter = _RateLimiter(min_interval=1.0)
last_errors: dict[str, str] = {}   # shown on /admin/status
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


def _photon(client: httpx.Client, query: str, india_only: bool) -> list[dict]:
    params = {"q": query, "limit": 1, "lang": "en"}
    if india_only:
        params["bbox"] = INDIA_BBOX
    _photon_limiter.wait()
    r = client.get(PHOTON_URL, params=params)
    r.raise_for_status()
    data = r.json()
    features = data.get("features", []) if isinstance(data, dict) else []
    out = []
    for f in features[:1]:
        lon, lat = f["geometry"]["coordinates"][:2]
        props = f.get("properties", {})
        parts = [props.get("name"), props.get("county") or props.get("district") or props.get("city"),
                 props.get("state"), props.get("country")]
        seen, label = set(), []
        for part in parts:
            if part and part not in seen:
                seen.add(part)
                label.append(part)
        out.append({"lat": lat, "lon": lon, "display_name": ", ".join(label) or query})
    return out


def geocode(query: str, client: httpx.Client | None = None) -> Place:
    """Find a place: Nominatim (India, then world), then Photon (India, then world)."""
    key = _normalise(query)
    if not key:
        raise PlaceNotFound(query)
    if key in _cache:
        return _cache[key]
    from app.kundli import places
    hit = places.lookup(query, fuzzy=False)          # towns and cities: instant, no internet needed
    if hit:
        return _remember(key, Place(query, f"{hit['name']}, India", hit["lat"], hit["lon"], "Asia/Kolkata"))

    user_agent = get_settings().nominatim_user_agent or "AIGuruji/0.1"
    own_client = client is None
    client = client or httpx.Client(headers={"User-Agent": user_agent}, timeout=6)
    hits: list[dict] = []
    failures = 0
    try:
        for name, search in (("nominatim", _search), ("photon", _photon)):
            try:
                hits = search(client, query, True) or search(client, query, False)
                last_errors.pop(name, None)
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                failures += 1
                code = getattr(getattr(exc, "response", None), "status_code", None)
                last_errors[name] = f"HTTP {code}" if code else type(exc).__name__
                continue
            if hits:
                break
    finally:
        if own_client:
            client.close()

    if not hits:
        hit = places.lookup(query, fuzzy=True)       # spelled differently ("वाराणसी" style) or the maps are down
        if hit:
            return _remember(key, Place(query, f"{hit['name']}, India", hit["lat"], hit["lon"], "Asia/Kolkata"))
        if failures == 2:
            raise GeocoderUnavailable("both map services failed: " + ", ".join(f"{k} {v}" for k, v in last_errors.items()))
        raise PlaceNotFound(query)
    hit = hits[0]
    lat, lon = float(hit["lat"]), float(hit["lon"])
    return _remember(key, Place(query, hit.get("display_name", query), lat, lon, _timezone_for(lat, lon)))


def _remember(key: str, place: Place) -> Place:
    _cache[key] = place
    return place
