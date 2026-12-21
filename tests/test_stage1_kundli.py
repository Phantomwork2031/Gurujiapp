"""
Stage 1 tests — the kundli engine. Run with:  pytest -q

REFERENCE CHART: Indira Gandhi, 19 Nov 1917, 23:11 IST, Allahabad
(81°50'E, 25°57'N, UTC+5:30), as published by AstroSage (Lahiri ayanamsa):
    Lagna   Cancer      27°29'48"  Ashlesha 4
    Sun     Scorpio     04°07'59"  Anuradha 1
    Moon    Capricorn   05°35'20"  Uttara Ashadha 3
    Mars    Leo         16°23'06"  Purva Phalguni 1
    Dasha   Sun balance 1y 11m 25d; Sun MD ends 14-11-1919,
            Moon MD to 14-11-1929, Mars MD to 14-11-1936
Different software differs by a few arc-seconds, so we allow 2 arc-minutes.
"""

from datetime import date, datetime, time, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.kundli import dasha, parse_date, parse_time
from app.kundli import geo
from app.kundli.chart import compute_chart
from app.kundli.constants import DASHA_YEARS

TOLERANCE_DEG = 2 / 60  # 2 arc-minutes

LAT, LON = 25 + 57 / 60, 81 + 50 / 60


@pytest.fixture(scope="module")
def indira():
    return compute_chart(date(1917, 11, 19), time(23, 11), LAT, LON, "Asia/Kolkata")


def dms(sign_index: int, d: int, m: int, s: int) -> float:
    return sign_index * 30 + d + m / 60 + s / 3600


@pytest.mark.parametrize("body, expected, nakshatra, pada", [
    ("lagna", dms(3, 27, 29, 48), "Ashlesha", 4),
    ("Sun", dms(7, 4, 7, 59), "Anuradha", 1),
    ("Moon", dms(9, 5, 35, 20), "Uttara Ashadha", 3),
    ("Mars", dms(4, 16, 23, 6), "Purva Phalguni", 1),
])
def test_reference_positions(indira, body, expected, nakshatra, pada):
    pos = indira.lagna if body == "lagna" else indira.planets[body]
    assert abs(pos.longitude - expected) < TOLERANCE_DEG, f"{body}: {pos.dms()}"
    assert pos.nakshatra == nakshatra
    assert pos.pada == pada


def test_reference_rashi_and_lagna(indira):
    assert indira.lagna.rashi == "Cancer"
    assert indira.moon.rashi == "Capricorn"
    assert indira.planets["Moon"].house == 7  # Capricorn is 7th from Cancer


def test_reference_dasha_dates(indira):
    mds = dasha.mahadashas(indira.moon.longitude, indira.birth_utc)
    expected = [("Sun", date(1919, 11, 14)), ("Moon", date(1929, 11, 14)), ("Mars", date(1936, 11, 14))]
    for md, (lord, end) in zip(mds, expected):
        assert md.lord == lord
        assert abs((md.end.date() - end).days) <= 2


def test_ketu_opposite_rahu(indira):
    diff = (indira.planets["Ketu"].longitude - indira.planets["Rahu"].longitude) % 360
    assert abs(diff - 180) < 1e-9


def test_lahiri_ayanamsa_sane(indira):
    # Lahiri ayanamsa was about 22.7° in 1917 (it grows ~50" per year).
    assert 22.6 < indira.ayanamsa < 22.8


def test_dasha_cycle_is_120_years(indira):
    mds = dasha.mahadashas(indira.moon.longitude, indira.birth_utc)
    assert len(mds) == 9
    total_days = (mds[-1].end - mds[0].start).days
    assert abs(total_days - 120 * 365.25) < 1


def test_antardashas_fill_mahadasha(indira):
    md = dasha.mahadashas(indira.moon.longitude, indira.birth_utc)[1]
    ads = dasha.antardashas(md)
    assert ads[0].lord == md.lord
    assert ads[0].start == md.start
    assert abs((ads[-1].end - md.end).total_seconds()) < 1
    assert sum(DASHA_YEARS[a.lord] for a in ads) == 120


def test_current_dasha_lookup(indira):
    d = indira.dasha_now(datetime(1925, 1, 1, tzinfo=timezone.utc))
    assert d["mahadasha"].lord == "Moon"


def test_unknown_birth_time_has_no_lagna():
    c = compute_chart(date(1990, 8, 15), None, 25.3176, 82.9739)
    assert c.lagna is None
    assert all(p.house is None for p in c.planets.values())
    assert c.warnings
    assert c.to_dict()["time_known"] is False


def test_war_time_clock_is_used():
    # India ran clocks at UTC+6:30 during 1942–45; zoneinfo knows this.
    c = compute_chart(date(1943, 6, 1), time(12, 0), 28.61, 77.21)
    assert c.birth_utc.hour == 5 and c.birth_utc.minute == 30


def test_bad_coordinates_rejected():
    with pytest.raises(ValueError):
        compute_chart(date(1990, 1, 1), time(10, 0), 95, 10)


@pytest.mark.parametrize("text", ["1990-08-15", "15-08-1990", "15/08/1990", "15.08.1990"])
def test_parse_date_formats(text):
    assert parse_date(text) == date(1990, 8, 15)


def test_parse_date_future_rejected():
    with pytest.raises(ValueError):
        parse_date("01-01-2999")


@pytest.mark.parametrize("text, expected", [
    ("06:30", time(6, 30)), ("6:30 PM", time(18, 30)), ("18.45", time(18, 45)),
    ("", None), ("pata nahi", None), ("पता नहीं", None),
])
def test_parse_time(text, expected):
    assert parse_time(text) == expected


# ---------------------------------------------------------------- geocoder
def _fake_nominatim(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if "nowhere" in request.url.params["q"]:
            return httpx.Response(200, json=[])
        return httpx.Response(200, json=[{"lat": "25.4358", "lon": "81.8463",
                                          "display_name": "Prayagraj, Uttar Pradesh, India"}])
    return handler


def test_geocode_uses_cache_and_india_first(monkeypatch):
    monkeypatch.setattr(geo._limiter, "min_interval", 0)
    geo._cache.clear()
    calls = []
    client = httpx.Client(transport=httpx.MockTransport(_fake_nominatim(calls)),
                          headers={"User-Agent": "test"})
    monkeypatch.setenv("NOMINATIM_USER_AGENT", "AIGuruji-test (test@example.org)")
    from app.config import get_settings
    get_settings.cache_clear()

    p1 = geo.geocode("Sarai Mirkhurd Tola", client=client)        # a village: not in the offline list
    p2 = geo.geocode("  sarai mirkhurd   tola ", client=client)
    assert p1 == p2
    assert p1.tz_name == "Asia/Kolkata"
    assert len(calls) == 1                         # second lookup came from the cache
    assert calls[0].url.params["countrycodes"] == "in"

    with pytest.raises(geo.PlaceNotFound):
        geo.geocode("nowhere land", client=client)
    get_settings.cache_clear()


# ---------------------------------------------------------------- admin page
def test_admin_kundli_page_requires_password(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "correct-horse-battery")
    from app.config import get_settings
    get_settings.cache_clear()
    from app.main import app

    fake = geo.Place("Prayagraj", "Prayagraj, India", LAT, LON, "Asia/Kolkata")
    monkeypatch.setattr("app.kundli.geocode", lambda q: fake)

    client = TestClient(app)
    url = "/admin/kundli?date=19-11-1917&time=23:11&place=Prayagraj"
    assert client.get(url).status_code == 401
    assert client.get(url, auth=("admin", "wrong")).status_code == 401
    r = client.get(url, auth=("admin", "correct-horse-battery"))
    assert r.status_code == 200
    assert "Cancer" in r.text and "Capricorn" in r.text      # lagna Cancer, rashi Capricorn
    get_settings.cache_clear()


def _geo_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), headers={"User-Agent": "test"})


def _fast(monkeypatch):
    monkeypatch.setattr(geo._limiter, "min_interval", 0)
    monkeypatch.setattr(geo._photon_limiter, "min_interval", 0)
    geo._cache.clear()


def test_photon_used_when_nominatim_blocks_us(monkeypatch):
    _fast(monkeypatch)

    def handler(req):
        if "nominatim" in req.url.host:
            return httpx.Response(403, text="Access blocked")
        return httpx.Response(200, json={"features": [{"geometry": {"coordinates": [76.13, 28.79]},
                              "properties": {"name": "Bhiwani", "county": "Bhiwani", "state": "Haryana", "country": "India"}}]})

    p = geo.geocode("Zyxqvil", client=_geo_client(handler))
    assert p.display_name == "Bhiwani, Haryana, India" and p.short_name == "Bhiwani, Haryana"
    assert geo.last_errors["nominatim"] == "HTTP 403"


def test_photon_used_when_nominatim_finds_nothing(monkeypatch):
    _fast(monkeypatch)

    def handler(req):
        if "nominatim" in req.url.host:
            return httpx.Response(200, json=[])
        assert req.url.params["bbox"] == geo.INDIA_BBOX
        return httpx.Response(200, json={"features": [{"geometry": {"coordinates": [77.0, 28.0]},
                              "properties": {"name": "Chhota Gaon", "state": "Haryana"}}]})

    assert geo.geocode("chhota gaon", client=_geo_client(handler)).latitude == 28.0


def test_both_services_down(monkeypatch):
    _fast(monkeypatch)
    with pytest.raises(geo.GeocoderUnavailable):
        geo.geocode("Chhota Gaon Khas", client=_geo_client(lambda req: httpx.Response(503)))


def test_towns_are_found_offline_without_internet(monkeypatch):
    _fast(monkeypatch)

    def no_network(req):
        raise AssertionError("should not go online for a known town")

    for q, name in (("Varanasi", "Varanasi"), ("वाराणसी", "Varanasi"), ("प्रयागराज", "Prayagraj"),
                    ("Ballia UP", "Ballia"), ("लखनऊ", "Lucknow"), ("नई दिल्ली", "Delhi")):
        p = geo.geocode(q, client=_geo_client(no_network))
        assert p.display_name.startswith(name) and p.tz_name == "Asia/Kolkata", q
    assert geo.geocode("Gorakhpur", client=_geo_client(no_network)).longitude > 83    # the UP city


def test_loose_offline_match_when_maps_are_down(monkeypatch):
    _fast(monkeypatch)
    p = geo.geocode("Muzaffarpurr", client=_geo_client(lambda req: httpx.Response(503)))
    assert p.display_name.startswith("Muzaffarpur")
