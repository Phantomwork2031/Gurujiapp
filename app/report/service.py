"""
Selling the personal yearly report (₹299), start to finish.

  1. start()   the buyer fills name + birth details on /2027 → we work out their chart,
               show a FREE preview (Moon sign, nakshatra, their 3 best months) and a UPI
               payment for a unique amount (e.g. ₹299.37) so the owner can match it.
  2. claim()   they tap "मैंने पैसे भेज दिए" (and may add the 12-digit UTR).
  3. approve() the owner checks the bank app and taps Approve on /admin/payments.
  4. make()    the report is written in the background (maths by code, words by AI with
               safety checks and ready-made fallbacks) and appears on the buyer's secret
               link /r/<token> — no waiting for email, no app.
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
from datetime import date, datetime, time, timedelta

from app.db.store import hash_token, now
from app.kundli.geo import GeocoderUnavailable, Place, PlaceNotFound
from app.payments import upi
from app.report import writer
from app.report.year import LEVEL_HI, MONTHS_HI, preview, year_facts

log = logging.getLogger("guruji.report")
STUCK_AFTER = timedelta(minutes=10)
INDIA_MIDDLE = (21.1458, 79.0882)          # Nagpur — used when a birth place can't be found


class OrderError(ValueError):
    """A problem the buyer can fix (shown to them in Hindi)."""


def _clean_name(raw: str) -> str:
    name = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not 1 <= len(name) <= 60 or not re.search(r"[A-Za-z\u0900-\u097F]", name):
        raise OrderError("कृपया अपना नाम लिखिए।")
    return name


def _parse_dob(raw: str) -> date:
    try:
        d = date.fromisoformat(str(raw))
    except ValueError as exc:
        raise OrderError("कृपया जन्म तारीख चुनिए।") from exc
    if not date(1920, 1, 1) <= d <= date.today():
        raise OrderError("जन्म तारीख सही नहीं लग रही, एक बार देख लीजिए।")
    return d


def _parse_time(raw) -> time | None:
    if not raw:
        return None
    try:
        return time.fromisoformat(str(raw)[:5])
    except ValueError as exc:
        raise OrderError("जन्म का समय सही नहीं लगा। न पता हो तो 'समय नहीं पता' चुनिए।") from exc


class ReportService:
    def __init__(self, store, geocoder, router_factory=None, price: int = 299, year: int = 2027,
                 upi_id: str | None = None, payee: str = "Guruji", background: bool = True, notifier=None):
        self.store = store
        self.geocoder = geocoder                  # ChatService._cached_geocode (cached in the database)
        self.router_factory = router_factory
        self.price = price
        self.year = year
        self.upi_id = upi_id
        self.payee = payee
        self.background = background
        self.notifier = notifier
        self._busy: set[int] = set()
        self._lock = threading.Lock()

    # ------------------------------------------------------------ buyer
    def start(self, data: dict, source: str | None = None) -> tuple[str, dict]:
        name = _clean_name(data.get("name"))
        dob = _parse_dob(data.get("dob"))
        tob = None if data.get("time_unknown") else _parse_time(data.get("time"))
        place_q = re.sub(r"\s+", " ", str(data.get("place") or "")).strip()
        if not 2 <= len(place_q) <= 80:
            raise OrderError("कृपया जन्म का शहर या गाँव लिखिए।")
        approx = False
        try:
            place = self.geocoder(place_q)
        except (PlaceNotFound, GeocoderUnavailable):
            # Never stop a buyer over the map: use the middle of India. The yearly report is read from the
            # Moon, which hardly moves with place; only the ascendant (lagna) needs the exact place — hidden.
            place, approx = Place(place_q, place_q, *INDIA_MIDDLE, "Asia/Kolkata"), True
        facts = year_facts(name, dob, tob, place.latitude, place.longitude, place.tz_name,
                           place_q if approx else place.short_name, self.year, hide_lagna=approx)
        token = secrets.token_urlsafe(18)
        amount = upi.choose_amount(self.price, self.store.open_amounts_since(now() - timedelta(days=7)))
        order = self.store.order_create({
            "token_hash": hash_token(token), "product": f"year{self.year}", "name": name, "dob": dob,
            "birth_time": tob, "place": place.short_name, "lat": place.latitude, "lon": place.longitude,
            "tz": place.tz_name, "amount_paise": amount, "source": (source or None),
            "preview": {**preview(facts), "approx_place": approx}})
        return token, self.view(order)

    def find(self, token: str | None) -> dict | None:
        return self.store.order_by_token(hash_token(token)) if token else None

    def _notify(self, title: str, body: str = "", once: str | None = None) -> None:
        if self.notifier is not None:
            try:
                self.notifier.send(title, body, "/admin/payments", once=once)
            except Exception:  # noqa: BLE001 — an alert must never get in a buyer's way
                log.warning("Alert failed", exc_info=True)

    def tapped_pay(self, order: dict) -> None:
        """The buyer tapped the UPI button (their UPI app is opening). One alert per order."""
        if order["status"] == "pending":
            self._notify(f"👀 Someone tapped Pay: ₹{upi.rupees(order['amount_paise'])} (R{order['id']})",
                         "Their UPI app is opening for the 2027 report.", once=f"tap-{order['id']}")

    def claim(self, order: dict, utr: str | None = None) -> dict:
        utr = upi.find_utr(utr or "") or order.get("utr")
        if order["status"] == "pending":
            self.store.order_update(order["id"], status="claimed", claimed_at=now(), utr=utr)
            self._notify(f"💰 2027 report paid? ₹{upi.rupees(order['amount_paise'])} (R{order['id']})",
                         "They tapped “I have paid”" + (f" · UTR {utr}" if utr else "") + ". Check your bank, then Approve.")
        elif utr and order["status"] == "claimed":
            self.store.order_update(order["id"], utr=utr)
        return self.view(self.store.order(order["id"]))

    def view(self, order: dict) -> dict:
        """Everything the buyer's page needs, and nothing more."""
        out = {"status": order["status"], "preview": order["preview"], "price": self.price, "year": self.year,
               "name": order["name"]}
        if order["status"] in ("pending", "claimed"):
            out["pay"] = self.pay_info(order)
        if order["status"] == "approved":
            self.ensure(order)
            fresh = self.store.order(order["id"])
            out["report_status"] = fresh["report_status"]
            if fresh["report_status"] == "ready":
                out["report"] = fresh["report"]
        return out

    def pay_info(self, order: dict) -> dict:
        amount = upi.rupees(order["amount_paise"])
        info = {"amount": amount, "upi_id": self.upi_id, "payee": self.payee}
        if upi.valid_upi_id(self.upi_id):
            link = upi.upi_link(self.upi_id, self.payee, order["amount_paise"], f"Guruji R{order['id']}")
            info.update(link=link, qr=upi.qr_svg(link))
        return info

    # ------------------------------------------------------------ owner
    def approve(self, order_id: int) -> bool:
        o = self.store.order(order_id)
        if not o or o["status"] not in ("pending", "claimed"):
            return False
        self.store.order_update(order_id, status="approved", decided_at=now())
        self.ensure(self.store.order(order_id))
        return True

    def sell_directly(self, data: dict) -> tuple[str, dict]:
        """The owner was paid on WhatsApp: make the order already approved and start the report."""
        token, _ = self.start(data, "whatsapp")
        order = self.find(token)
        self.approve(order["id"])
        return token, self.store.order(order["id"])

    def new_link(self, order_id: int) -> str | None:
        """A fresh secret link for an order (the old one stops working) — for a buyer who lost theirs."""
        if not self.store.order(order_id):
            return None
        token = secrets.token_urlsafe(18)
        self.store.order_update(order_id, token_hash=hash_token(token))
        return token

    def reject(self, order_id: int) -> bool:
        o = self.store.order(order_id)
        if not o or o["status"] not in ("pending", "claimed"):
            return False
        self.store.order_update(order_id, status="rejected", decided_at=now())
        return True

    def remake(self, order_id: int) -> bool:
        o = self.store.order(order_id)
        if not o or o["status"] != "approved":
            return False
        self.store.order_update(order_id, report_status="none")
        self.ensure(self.store.order(order_id))
        return True

    # ------------------------------------------------------------ making the report
    def ensure(self, order: dict) -> None:
        """Start making the report if it's paid for and not made (or stuck)."""
        if order["status"] != "approved":
            return
        st = order.get("report_status") or "none"
        stuck = st == "making" and order.get("report_at") and now() - order["report_at"] > STUCK_AFTER
        if st in ("none", "failed") or stuck:
            with self._lock:
                if order["id"] in self._busy:
                    return
                self._busy.add(order["id"])
            self.store.order_update(order["id"], report_status="making", report_at=now())
            if self.background:
                threading.Thread(target=self.make, args=(order["id"],), daemon=True).start()
            else:
                self.make(order["id"])

    def make(self, order_id: int) -> None:
        try:
            o = self.store.order(order_id)
            dob = o["dob"] if isinstance(o["dob"], date) else date.fromisoformat(str(o["dob"]))
            tob = o["birth_time"]
            if tob is not None and not isinstance(tob, time):
                tob = time.fromisoformat(str(tob)[:5])
            facts = year_facts(o["name"], dob, tob, o["lat"], o["lon"], o["tz"] or "Asia/Kolkata", o["place"],
                               self.year, hide_lagna=bool((o.get("preview") or {}).get("approx_place")))
            router = None
            if self.router_factory is not None:
                try:
                    router = self.router_factory()
                except Exception:  # noqa: BLE001 — no AI keys: ready-made words
                    log.warning("No AI for the report — using ready-made words")
            words = writer.write(facts, router)
            report = {"facts": facts.to_dict(), "words": words, "months_hi": MONTHS_HI, "levels_hi": LEVEL_HI,
                      "made_at": datetime.now().isoformat(timespec="seconds")}
            self.store.order_update(order_id, report=report, report_status="ready", report_at=now())
            log.info("Report %s ready (%s)", order_id, words["source"])
        except Exception:  # noqa: BLE001
            log.exception("Report %s failed", order_id)
            self.store.order_update(order_id, report_status="failed", report_at=now())
        finally:
            with self._lock:
                self._busy.discard(order_id)
