"""
UPI payment helpers — no payment company in between, money goes straight to
the owner's UPI ID.

How we know who paid (without any payment API):
  every open payment gets its own paise, e.g. ₹299.37 for Ramesh and ₹299.12
  for Sita. When ₹299.37 shows up in the owner's bank app, it was Ramesh.

Two ways to pay, depending on the owner's UPI ID:
  - BUSINESS (merchant) UPI ID: a "pay" button (upi://pay?... link) opens
    GPay / PhonePe / Paytm with everything filled in.
  - PERSONAL UPI ID: UPI apps block those links ("You can't send money to
    this person using this method" — an NPCI anti-fraud rule), so the card
    shows a QR picture to save and scan from the gallery, plus the UPI ID.
"""

from __future__ import annotations

import random
import re
from urllib.parse import urlencode

UPI_ID_RX = re.compile(r"^[A-Za-z0-9.\-_]{2,256}@[A-Za-z]{2,64}$")
UTR_RX = re.compile(r"(?<!\d)(\d{12})(?!\d)")


def valid_upi_id(value: str | None) -> bool:
    return bool(value and UPI_ID_RX.match(value.strip()))


def choose_amount(price_rupees: int, taken: set[int], rng: random.Random | None = None) -> int:
    """A total in paise (e.g. 29937) whose paise no other open payment is using."""
    rng = rng or random.Random()
    base = price_rupees * 100
    free = [p for p in range(1, 100) if base + p not in taken]
    if free:
        return base + rng.choice(free)
    # 99 people paying at once: move to the next rupee
    return choose_amount(price_rupees + 1, taken, rng)


def rupees(amount_paise: int) -> str:
    return f"{amount_paise // 100}.{amount_paise % 100:02d}"


def upi_link(upi_id: str, payee: str, amount_paise: int, note: str) -> str:
    params = {"pa": upi_id.strip(), "pn": payee, "am": rupees(amount_paise), "cu": "INR", "tn": note[:40]}
    return "upi://pay?" + urlencode(params, safe="@")


def qr_svg(text: str) -> str:
    """QR code as an SVG picture (for people paying from a laptop with their phone)."""
    import io

    import segno

    buf = io.BytesIO()
    segno.make(text, error="m").save(buf, kind="svg", scale=6, border=2, dark="#111b21", light="#ffffff")
    return buf.getvalue().decode()


def qr_png(text: str) -> bytes:
    """QR code as a PNG photo — UPI apps can scan it from the phone's gallery."""
    import io

    import segno

    buf = io.BytesIO()
    segno.make(text, error="m").save(buf, kind="png", scale=10, border=3)
    return buf.getvalue()


def find_utr(text: str) -> str | None:
    """A 12-digit UPI reference number inside a message, if any."""
    m = UTR_RX.search(text.replace(" ", ""))
    return m.group(1) if m else None
