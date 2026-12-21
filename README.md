# AI Guruji

An AI Vedic astrologer (Hindi/Hinglish). Reels on a Facebook Page bring people to a simple
website where they chat with Guruji. Guruji is **clearly an AI**,
and readings are for **guidance and entertainment** only.

Golden rule of this codebase: **code does the astrology math** (Swiss Ephemeris, sidereal,
Lahiri ayanamsa); **the LLM only interprets** the computed chart into words.

## Stack (all free tiers)

| Piece | Choice | Why |
|---|---|---|
| Language / API | Python 3.12 + FastAPI | pyswisseph is a Python binding; FastAPI is async (good for webhooks), auto-validates input, and is easy to learn |
| Hosting | Render free web service | Python-native, deploy from GitHub, free HTTPS URL for the chat website |
| Database | Supabase Postgres (free) | Render's free disk is wiped on every restart, so SQLite there would lose data; Supabase is real Postgres that persists |
| Scheduled jobs | GitHub Actions cron | Free; runs the daily rashifal + reel pipeline (Stage 6) and keep-warm pings |
| LLMs | Gemini Flash-Lite → Groq → OpenRouter free | Router with automatic fallback (Stage 2) |
| Payments | Your personal UPI ID (link + QR) | Zero fees; you confirm each payment by hand in the admin panel |
| Geocoding | Nominatim (OpenStreetMap) | Free; we respect its 1 req/sec + caching policy |

## Project layout

```
ai-guruji/
├── app/
│   ├── main.py          # FastAPI app — routes get plugged in here
│   ├── config.py        # all settings come from environment variables
│   ├── kundli/          # Stage 1: ephemeris, lagna, nakshatra, dasha
│   ├── brain/           # Stage 2: system prompt, LLM router, guardrails
│   ├── web/             # Stage 3: chat page, its API, and the chat rules (service.py)
│   ├── db/              # Stage 3: database schema + store (Postgres / memory)
│   ├── payments/        # Stage 4: UPI pay link/QR + UTR submission
│   ├── admin/           # Stage 5: control panel
│   └── content/         # Stage 6: daily rashifal + reels
├── scripts/
│   └── check_setup.py   # verifies every key/service (Stage 0 test)
├── tests/               # pytest tests, one file per stage
├── docs/                # notes, diagrams
├── .env.example         # template of every variable (no real values)
├── requirements.txt
└── SETUP.md             # step-by-step account setup
```

## Run locally

```bash
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pytest -q                        # offline tests
uvicorn app.main:app --reload    # then open http://localhost:8000/health
python -m scripts.check_setup    # checks every service you've configured
```

## Progress

- [x] Stage 0 — project skeleton, settings, setup checker
- [x] Stage 1 — kundli engine (planets, lagna, rashi, nakshatra, Vimshottari dasha), tested
      against a published reference chart; private test page at `/admin/kundli`
- [x] Stage 2 — Guruji's brain: Hindi WhatsApp-style prompt, LLM router with automatic
      fallback (Gemini → Groq → OpenRouter), safety checks in code; Guruji chats naturally (the AI talks, code checks every detail it picks up) and understands
      any format (01/19/2000, 19 जनवरी 2000, subah 6 baje, साढ़े 6, pata nahi); private test chat at `/admin/guruji`
- [x] Stage 3 — WhatsApp-style chat website at `/` (Hindi, no sign-in, phone-first, mic input),
      Supabase storage, free first question, crisis pause + alerts, owner takeover at `/admin/chats`,
      automatic retry when the AI is busy, "delete my data"
- [x] Stage 4 — UPI membership: pay card in chat (UPI link + copy ID + QR on laptops), unique paise
      per payer, "maine bhej diya", owner approves at `/admin/payments`, membership +30 days, the
      waiting question is answered automatically, renewal reminder in the last 3 days
- [x] Stage 5 — control panel at `/admin`: phone login (30 days), home numbers + to-do list,
      alerts (crisis, refund requests, late payments), settings (price, days, free questions,
      Guruji on/off for everyone), bottom tab bar
- [ ] Stage 6 — daily rashifal + reels
- [ ] Stage 7 — hardening, privacy & terms pages

## Licence

This project is licensed under the **GNU AGPL-3.0** (see `LICENSE`), because it uses the
Swiss Ephemeris library under that licence. Anyone using the service can get the full
source code here. **What is NOT in this repository:** API keys, passwords, the database,
user conversations and membership records. Those live only in the hosting provider's
private settings and the private database.

Place names and coordinates for the offline town list (`app/kundli/data/places_in.json.gz`) come from
[GeoNames](https://www.geonames.org), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
(India, places with 1,000+ people; Ballia added by hand).
