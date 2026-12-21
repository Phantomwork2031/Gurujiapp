"""
The ₹299 personal yearly report: maths, safe words, ordering, UPI, approval, the buyer's
page, and the admin side.
"""

import json
from datetime import date, time

import pytest
from fastapi.testclient import TestClient

from app.brain.llm import LLMResult
from app.db.store import MemoryStore
from app.kundli.geo import Place, PlaceNotFound
from app.report import writer
from app.report.service import OrderError, ReportService
from app.report.year import year_facts
from tests.test_stage3_store import store  # noqa: F401  (memory + Postgres fixture)
from tests.test_stage5_panel import PW

UPI = "guruji.astro@okaxis"


def geo(q):
    if "nowhere" in q:
        raise PlaceNotFound(q)
    return Place(q, "Varanasi, Uttar Pradesh, India", 25.3176, 82.9739, "Asia/Kolkata")


class Router:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def chat(self, messages, **kw):
        self.calls += 1
        if not self.replies:
            raise RuntimeError("busy")
        return LLMResult(json.dumps(self.replies.pop(0), ensure_ascii=False), "gemini", "m")


FACTS = year_facts("सुनीता", date(1990, 8, 15), time(6, 30), 25.31, 82.97, "Asia/Kolkata", "वाराणसी")
GOOD_TEXT = "सुनीता जी, यह महीना आपके लिए नई ऊर्जा लेकर आ सकता है। काम में मन लगाएँ, अपनों से खुलकर बात करें " \
            "और हर सुबह कुछ पल शांति से बैठें। छोटे क़दम भी आपको आगे ले जाएँगे।"


def test_year_maths():
    f = FACTS
    assert len(f.months) == 12 and [m.index for m in f.months] == list(range(1, 13))
    levels = [m.level for m in f.months]
    assert levels.count("great") == 3 and levels.count("good") == 4 and levels.count("mixed") == 3
    assert levels.count("slow") == 2
    assert sorted(m.index for m in f.months if m.level == "great") == f.best_months
    assert sorted(m.index for m in f.months if m.level == "slow") == f.gentle_months
    for m in f.months:
        assert m.good_dates and all(1 <= d <= 31 for d in m.good_dates)
        assert not set(m.good_dates) & set(m.gentle_dates)
    assert f.moon_rashi and f.nakshatra and f.lagna and f.dashas and f.main_dasha
    assert f.dashas[0]["from"] == "2027-01-01" and f.dashas[-1]["to"] == "2027-12-31"
    assert f.lucky["mantra"].startswith("ॐ") and f.jupiter and f.saturn
    no_time = year_facts("R", date(1990, 8, 15), None, 25.31, 82.97, "Asia/Kolkata", "V")
    assert no_time.lagna is None


def test_writer_uses_safe_ai_text_and_replaces_unsafe():
    a = {"swabhav": GOOD_TEXT * 2, "year": "AI कहता है " + GOOD_TEXT,          # mentions AI: replaced
         "areas": {"kaam": GOOD_TEXT, "paisa": "शेयर बाज़ार में पैसा लगाइए, 100% फ़ायदा पक्का होगा। " + GOOD_TEXT,
                   "rishte": GOOD_TEXT, "man": GOOD_TEXT},
         "advice": ["रोज़ सुबह सूर्य को जल चढ़ाएँ।", "गुरुवार को बड़ों का आशीर्वाद लें।", "रोज़ टहलें।",
                    "अपनों से बात करें।", "दीया जलाएँ।"]}
    months = [GOOD_TEXT] * 11 + ["इस महीने आपको बीमारी होगी और अस्पताल जाना पड़ेगा। " + GOOD_TEXT]
    w = writer.write(FACTS, Router(a, {"months": months}))
    assert w["swabhav"] == (GOOD_TEXT * 2).strip() and w["areas"]["kaam"] == GOOD_TEXT
    assert "AI" not in w["year"] and "शेयर" not in w["areas"]["paisa"]
    assert w["months"][0] == GOOD_TEXT and "अस्पताल" not in w["months"][11]
    assert w["advice"][0] == "रोज़ सुबह सूर्य को जल चढ़ाएँ।" and w["source"].startswith("ai:")


def test_writer_without_ai_is_complete_and_safe():
    w = writer.write(FACTS, Router())                         # AI busy
    assert w["source"] == "fallback" and len(w["months"]) == 12 and len(w["advice"]) >= 4
    for text in [w["swabhav"], w["year"], *w["areas"].values(), *w["months"]]:
        assert writer.safe(text, 10, 200), text


def svc(store_=None):
    return ReportService(store_ or MemoryStore(), geo, lambda: Router(), price=299, upi_id=UPI, background=False)


def form(**kw):
    d = {"name": "सुनीता शर्मा", "dob": "1990-08-15", "time": "06:30", "place": "Varanasi"}
    d.update(kw)
    return d


def test_order_flow(store):  # noqa: F811
    s = svc(store)
    token, v = s.start(form(), "fb27")
    assert v["status"] == "pending" and len(v["preview"]["best_months"]) == 3 and v["preview"]["lagna"]
    assert v["pay"]["amount"].startswith("299.") and v["pay"]["link"].startswith("upi://pay?pa=guruji.astro@okaxis")
    assert "<svg" in v["pay"]["qr"] and "report" not in v
    o = s.find(token)
    assert o["name"] == "सुनीता शर्मा" and o["source"] == "fb27" and s.find("wrong-token-xyz") is None

    v = s.claim(o, "UTR 412345678901")
    assert v["status"] == "claimed" and s.find(token)["utr"] == "412345678901"
    assert s.store.orders_summary()["waiting"] == 1

    assert s.approve(o["id"]) and not s.approve(o["id"])
    v = s.view(s.find(token))
    assert v["status"] == "approved" and v["report_status"] == "ready" and "pay" not in v
    r = v["report"]
    assert r["facts"]["name"] == "सुनीता शर्मा" and len(r["words"]["months"]) == 12 and r["words"]["source"] == "fallback"
    assert s.store.orders_summary() == {"sold": 1, "revenue_paise": o["amount_paise"], "waiting": 0}


def test_unique_amounts_and_reject(store):  # noqa: F811
    s = svc(store)
    u = store.create_user("x")
    store.create_payment(u["id"], 29901, days=30)
    amounts = {s.find(s.start(form())[0])["amount_paise"] for _ in range(5)}
    assert len(amounts) == 5 and 29901 not in amounts
    t, _ = s.start(form())
    o = s.find(t)
    assert s.reject(o["id"]) and s.view(s.find(t))["status"] == "rejected" and not s.approve(o["id"])


@pytest.mark.parametrize("bad, msg", [
    ({"name": ""}, "नाम"), ({"dob": "2999-01-01"}, "तारीख"), ({"dob": "kal"}, "तारीख"),
    ({"place": ""}, "शहर"), ({"place": "nowhere land"}, "नहीं मिली"), ({"time": "25:99"}, "समय"),
])
def test_bad_details(bad, msg):
    with pytest.raises(OrderError, match=msg):
        svc().start(form(**bad))


def test_unknown_time_is_fine():
    t, v = svc().start(form(time="", time_unknown=True))
    assert v["preview"]["lagna"] is None


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", PW)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from app.config import get_settings
    get_settings.cache_clear()
    from app.main import app
    import app.web.report_routes as rr
    rr._starts.clear()
    with TestClient(app) as c:
        app.state.reports = svc(app.state.chat.store)
        c.reports = app.state.reports
        yield c
    get_settings.cache_clear()


def test_shop_pages_and_api(client):
    page = client.get("/2027").text
    assert "आपका 2027" in page and "₹299" in page and "__PRICE__" not in page
    r = client.get("/2027/fb", follow_redirects=False, headers={"user-agent": "Mozilla/5.0"})
    assert r.status_code == 302 and r.headers["location"] == "/2027?s=fb27"
    r = client.post("/api/report/start", json={**form(), "s": "fb27"})
    assert r.status_code == 200
    token = r.json()["token"]
    assert client.get(f"/r/{token}").status_code == 200 and client.get("/r/<script>").status_code == 404
    assert client.get(f"/api/report/view?t={token}").json()["view"]["status"] == "pending"
    assert client.get("/api/report/view?t=nottherightone").status_code == 404
    v = client.post("/api/report/claim", json={"t": token, "utr": "412345678901"}).json()["view"]
    assert v["status"] == "claimed"
    bad = client.post("/api/report/start", json=form(name=""))
    assert bad.status_code == 400 and "नाम" in bad.json()["error"]

    # owner approves from the panel → the buyer's page shows the report
    auth = ("admin", PW)
    pay_page = client.get("/admin/payments", auth=auth).text
    assert "2027 report" in pay_page and "सुनीता शर्मा" in pay_page
    oid = client.reports.find(token)["id"]
    assert client.post(f"/admin/payments/orders/{oid}/approve", auth=auth).json() == {"ok": True}
    assert client.post(f"/admin/payments/orders/{oid}/approve", auth=auth).status_code == 409
    v = client.get(f"/api/report/view?t={token}").json()["view"]
    assert v["report_status"] == "ready" and v["report"]["facts"]["moon_rashi"]
    home = client.get("/admin", auth=auth).text
    assert "Reports sold" in home


def test_start_is_rate_limited(client):
    import app.web.report_routes as rr
    rr.STARTS_PER_IP_PER_HOUR, old = 2, rr.STARTS_PER_IP_PER_HOUR
    try:
        codes = [client.post("/api/report/start", json=form()).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
    finally:
        rr.STARTS_PER_IP_PER_HOUR = old


def test_chat_has_the_report_banner(client):
    assert 'href="/2027?s=chat"' in client.get("/").text


def test_kundli_is_the_same_in_any_thread():
    """Regression: the ephemeris keeps its ayanamsa per thread; worker threads must still use Lahiri."""
    import threading

    from app.kundli.chart import compute_chart
    got = {}

    def calc(tag):
        got[tag] = compute_chart(date(1990, 8, 15), time(6, 30), 25.3176, 82.9739, "Asia/Kolkata").moon.longitude

    calc("main")
    t = threading.Thread(target=calc, args=("thread",))
    t.start()
    t.join()
    assert got["main"] == pytest.approx(got["thread"], abs=1e-9)
    assert got["main"] == pytest.approx(46.5529, abs=1e-3)
