"""
Stage 4 — UPI payments: pay card, "maine bhej diya", owner approval,
membership, the waiting question answered, rejection, renewal reminders.
"""

import random
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.db.store import member_active, now
from app.payments import upi
from tests.test_stage3_chat import make, ready_user, texts

UPI = "guruji.astro@okaxis"


def make_paid(*replies, free=1):
    svc, router = make(*replies, free=free)
    svc.upi_id, svc.payee = UPI, "Guruji"
    return svc, router


def hit_paywall(svc, question="aur shaadi kab hogi?"):
    token, user = ready_user(svc)
    svc.send(user, "pehla sawaal")                       # free question
    r = svc.send(svc.store.user(user["id"]), question)     # -> pay card
    return token, svc.store.user(user["id"]), r


# ------------------------------------------------------------------ helpers
def test_unique_paise():
    taken = {29900 + p for p in range(1, 99)}              # only .99 left
    assert upi.choose_amount(299, taken, random.Random(0)) == 29999
    taken.add(29999)
    assert 30001 <= upi.choose_amount(299, taken, random.Random(0)) <= 30099


def test_upi_link_and_qr():
    link = upi.upi_link(UPI, "Guruji", 29937, "Guruji G5")
    assert link == "upi://pay?pa=guruji.astro@okaxis&pn=Guruji&am=299.37&cu=INR&tn=Guruji+G5"
    assert upi.qr_svg(link).lstrip().startswith("<?xml")


@pytest.mark.parametrize("text, utr", [("412345678901", "412345678901"), ("UTR 4123 4567 8901", "412345678901"),
                                       ("mera number 9876543210", None), ("2000", None)])
def test_find_utr(text, utr):
    assert upi.find_utr(text) == utr


# ------------------------------------------------------------------ flow
def test_paywall_shows_pay_card_and_keeps_question():
    svc, router = make_paid("free answer")
    _, user, r = hit_paywall(svc)
    card = r["messages"][-1]
    assert card["kind"] == "pay" and card["data"]["status"] == "pending"
    assert card["data"]["upi_id"] == UPI and card["data"]["link"].startswith("upi://pay?pa=guruji.astro@okaxis")
    assert card["data"]["amount"].startswith("299.")
    assert user["state"]["after_pay_question"] == "aur shaadi kab hogi?"
    # asking again re-shows the SAME amount (one open payment per person)
    r2 = svc.send(user, "bataiye na")
    assert r2["messages"][-1]["data"]["amount"] == card["data"]["amount"]


def test_two_people_get_different_amounts():
    svc, _ = make_paid("a", "b")
    amounts = {hit_paywall(svc)[2]["messages"][-1]["data"]["amount"] for _ in range(2)}
    assert len(amounts) == 2


def test_claim_approve_answers_waiting_question():
    svc, router = make_paid("free answer", "Shaadi ke yog agle saal ban rahe hain 🙏")
    _, user, r = hit_paywall(svc)
    pid = r["messages"][-1]["data"]["payment_id"]

    c = svc.claim_payment(user, pid)
    assert "dekha ja raha" in texts(c)[0] and c["waiting"]
    assert svc.store.payment(pid)["status"] == "claimed"
    assert svc.store.alerts(user["id"])[0]["kind"] == "payment"
    assert svc.claim_payment(user, pid)["messages"] == []          # tapping twice: no duplicate alert
    assert len(svc.store.alerts(user["id"])) == 1

    # while waiting: questions are held, UTR is kept
    w = svc.send(svc.store.user(user["id"]), "kab tak hoga?")
    assert "dekha ja raha" in texts(w)[-1]
    svc.send(svc.store.user(user["id"]), "UTR 412345678901")
    assert svc.store.payment(pid)["utr"] == "412345678901"

    assert svc.approve_payment(pid)
    u = svc.store.user(user["id"])
    assert member_active(u) and u["member_until"] > now() + timedelta(days=29)
    msgs = [m["text"] for m in svc.store.messages(user["id"])]
    assert any("sadasyata shuru" in t for t in msgs)
    assert msgs[-1] == "Shaadi ke yog agle saal ban rahe hain 🙏"      # the held question, answered
    assert router.calls[-1][-1]["content"].startswith("kab tak hoga?")
    assert svc.store.alerts(user["id"]) == [] and not svc.approve_payment(pid)

    r = svc.send(svc.store.user(user["id"]), "aur naukri?")             # member: chats freely
    assert r["messages"][-1]["kind"] == "text"


def test_reject_sends_new_card():
    svc, _ = make_paid("free answer")
    _, user, r = hit_paywall(svc)
    pid = r["messages"][-1]["data"]["payment_id"]
    svc.claim_payment(user, pid)
    assert svc.reject_payment(pid)
    msgs = svc.store.messages(user["id"])
    assert "nahi mila" in msgs[-2]["text"] and msgs[-1]["kind"] == "pay"
    assert msgs[-1]["data"]["payment_id"] != pid
    assert not member_active(svc.store.user(user["id"]))


def test_renewal_extends_from_current_end():
    svc, _ = make_paid("a", "b")
    _, user = ready_user(svc)
    svc.store.update_user(user["id"], member_until=now() + timedelta(days=2))
    r = svc.send(svc.store.user(user["id"]), "q")
    assert any("poori ho rahi" in m["text"] for m in r["messages"]) and r["messages"][-1]["kind"] == "pay"
    pid = r["messages"][-1]["data"]["payment_id"]
    r2 = svc.send(svc.store.user(user["id"]), "q2")                       # only once a day
    assert not any(m["kind"] == "pay" for m in r2["messages"])
    svc.claim_payment(svc.store.user(user["id"]), pid)
    svc.approve_payment(pid)
    assert svc.store.user(user["id"])["member_until"] > now() + timedelta(days=31)


def test_minor_never_sees_pay_card():
    svc, _ = make_paid("ok")
    _, user = ready_user(svc, birth="10/10/2012")
    svc.send(user, "q1")
    r = svc.send(svc.store.user(user["id"]), "q2")
    assert all(m["kind"] != "pay" for m in r["messages"])
    assert svc.store.payments(user_id=user["id"]) == []


def test_no_upi_id_means_no_card():
    svc, _ = make("free answer")
    _, user, r = hit_paywall(svc)
    assert all(m["kind"] != "pay" for m in r["messages"]) and "jald" in texts(r)[-1]


def test_cannot_claim_someone_elses_payment():
    svc, _ = make_paid("a", "b")
    _, a, ra = hit_paywall(svc)
    _, b = ready_user(svc)
    assert svc.claim_payment(b, ra["messages"][-1]["data"]["payment_id"]).get("error") == "not_found"


# ------------------------------------------------------------------ web + admin
@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "correct-horse-battery")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from app.config import get_settings
    get_settings.cache_clear()
    from app.main import app
    import app.web.chat as chat_mod
    chat_mod._new_chats.clear()
    with TestClient(app) as c:
        svc, router = make_paid("free answer", "held answer")
        app.state.chat = svc
        c.svc = svc
        yield c
    get_settings.cache_clear()


def _to_paywall(client):
    token = client.post("/api/open", json={}).json()["token"]
    h = {"X-Guruji-Token": token}
    for msg in ["Ramesh", "15/08/1960", "subah 6 baje", "Prayagraj", "haan", "q1"]:
        client.post("/api/send", json={"text": msg}, headers=h)
    r = client.post("/api/send", json={"text": "q2"}, headers=h).json()
    return h, r["messages"][-1]


def test_web_claim_qr_and_admin_approve(client):
    h, card = _to_paywall(client)
    pid = card["data"]["payment_id"]
    qr = client.get(f"/api/pay/qr/{pid}.svg")                            # cookie identifies the payer
    assert qr.status_code == 200 and qr.headers["content-type"].startswith("image/svg")
    assert client.get(f"/api/pay/qr/{pid}.svg", cookies={"guruji_t": "someone-else"}).status_code == 404

    assert client.post("/api/pay/claim", json={"payment_id": pid}, headers=h).json()["waiting"]
    assert client.post("/api/pay/claim", json={"payment_id": 99999}, headers=h).status_code == 404

    auth = ("admin", "correct-horse-battery")
    assert client.get("/admin/payments").status_code == 401
    page = client.get("/admin/payments", auth=auth).text
    assert f"₹{card['data']['amount']}" in page and "Approve" in page
    assert client.post(f"/admin/payments/{pid}/approve", auth=auth).json()["ok"]
    assert client.post(f"/admin/payments/{pid}/approve", auth=auth).status_code == 409
    polled = client.get("/api/poll?after=0", headers=h).json()["messages"]
    assert polled[-1]["text"] == "held answer"
    assert [m for m in polled if m["kind"] == "pay"][0]["data"]["status"] == "approved"


def test_chat_page_has_pay_card_ui(client):
    page = client.get("/chat").text
    assert "payCard" in page and "/api/pay/claim" in page and "मैंने भेज दिया" in page


def test_personal_vs_merchant_card():
    svc, _ = make_paid("a")
    assert hit_paywall(svc)[2]["messages"][-1]["data"]["merchant"] is False
    svc2, _ = make_paid("a")
    svc2.merchant = True
    assert hit_paywall(svc2)[2]["messages"][-1]["data"]["merchant"] is True


def test_qr_png_download(client):
    h, card = _to_paywall(client)
    r = client.get(f"/api/pay/qr/{card['data']['payment_id']}.png?download=1")
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert "attachment" in r.headers["content-disposition"] and card["data"]["amount"] in r.headers["content-disposition"]
    assert client.get(f"/api/pay/qr/{card['data']['payment_id']}.gif").status_code == 404
