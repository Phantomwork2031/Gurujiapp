# Accounts, keys and setup

> **Not a coder? You don't need sections 1, 2 or the checker.** The code is already on
> GitHub and is tested automatically there. You only create accounts and type a few
> settings into Render. Do the sections in the order your current stage needs:
>
> | Stage | Do these sections |
> |---|---|
> | 1 | 3 Facebook Page, 8 Render |
> | 2 (now) | 4 AI keys |
> | 3 | 5 Supabase |
> | 4 | 6 UPI ID |
>
> **Never paste keys or passwords into chat, GitHub, or anywhere except Render's
> Environment page.** The GitHub repo is public.

Developers: after each section, paste the values into your `.env` and run
`python -m scripts.check_setup` — that service's line should turn `[ OK ]`.

> **Cost rule:** every step below is free. Each section has a **⚠ Money trap** line —
> the one click that would start costing money. Don't click it.

> **No business registration needed.** Chat runs on our own website and payments go to
> your personal UPI ID, so there is no Razorpay KYC and no Meta Business Verification.

---

## 1. Your computer

Install:
- **Python 3.12**. On Pop!_OS / Ubuntu also run
  `sudo apt install -y build-essential python3.12-dev` (Swiss Ephemeris compiles a little C code).
- **Git** (git-scm.com) and **VS Code**.
- FFmpeg is NOT needed until Stage 6.

Then, in the project folder:

```bash
# Mac / Linux
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

```powershell
# Windows (PowerShell)
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

A **virtual environment** (`.venv`) is a private copy of Python just for this project,
so its packages never clash with other projects. Activate it every time you open a new terminal.

Generate a random secret:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Put it in `SESSION_SECRET` (used in Stage 3–5 to sign login cookies).

---

## 2. GitHub

1. Create an account, then a new repository `ai-guruji` (public or private: see the
   **licence decision** in README.md).
2. Push this folder:
   ```bash
   git init
   git add .
   git status          # CHECK: .env must NOT appear in the list
   git commit -m "Stage 0: project skeleton"
   git branch -M main
   git remote add origin https://github.com/<you>/ai-guruji.git
   git push -u origin main
   ```

⚠ Money trap: none (GitHub Free).

---

## 3. Facebook Page

1. Create a Facebook Page named e.g. "AI Guruji" (category: Entertainment website / Digital creator).
2. Bio must say it's an AI. Suggested:
   *"AI Guruji 🙏 — ek AI Vedic astrologer (insaan nahi). Rozana rashifal. Readings sirf guidance aur entertainment ke liye."*
3. After Stage 3 gives you a website URL: put it in the Page's **website** field and set an
   automatic Messenger reply (Meta Business Suite → Inbox → Automations → Instant reply)
   that says hi and sends the link. No code, no developer app, no App Review.

**Developer app — OPTIONAL, skip for now.** Only needed if, in Stage 6, you want reels
posted automatically instead of uploading them yourself. We'll decide then.

⚠ Money trap: "Boost post" or any ads. Never needed.

---

## 4. AI keys (all free tiers)

Get each key, then put it in **Render → ai-guruji → Environment → Add Environment
Variable**, and click **Save Changes** (Render restarts Guruji by itself, ~3 min).
Add **Groq first**: Google's Gemini refuses requests from Render's Singapore region
("User location is not supported"), so on a Singapore service Gemini is switched off
automatically. Gemini works if the Render service is in Oregon. OpenRouter is the last backup.

| Provider | Steps | Render variable name |
|---|---|---|
| Google Gemini | aistudio.google.com → sign in with Google → **Get API key** → **Create API key** → copy | `GEMINI_API_KEY` |
| Groq | console.groq.com → sign in with Google → **API Keys** → **Create API Key** (name: Guruji) → copy (shown only once) | `GROQ_API_KEY` |
| OpenRouter | openrouter.ai → **Sign in** → your profile picture → **Keys** → **Create Key** → copy | `OPENROUTER_API_KEY` |

Then open `https://<your-service>.onrender.com/admin/guruji`, fill in a name, birth date and
place, and chat. The small grey line under each reply shows which AI answered.

⚠ Money traps:
- **Gemini:** never click "Set up billing" / "Upgrade". That moves you to the paid tier.
- **OpenRouter:** never add credits.
- **Groq:** never upgrade to the Developer tier.

Privacy note: free tiers may use prompts to improve their models. Our privacy policy
(Stage 7) will say so, and paid members move to a paid tier later (the `LLM_PAID_MODE` switch).

---

## 5. Supabase (database)

1. supabase.com → sign in with GitHub → **New project**.
2. Region: **Mumbai (ap-south-1)** — closest to your users.
3. Set a strong DB password (save it in a password manager).
4. Click **Connect** → copy the **Session pooler** connection string
   (works over IPv4, which Render needs). Replace `[YOUR-PASSWORD]`.
5. Paste into `DATABASE_URL`.

Free projects pause after ~7 days without database activity. While developing, open
the dashboard at least weekly; once the bot is live, its own traffic keeps it awake.

⚠ Money trap: "Upgrade to Pro", compute add-ons, IPv4 add-on.

---

## 6. UPI ID (payments)

1. Best practice: open (or reuse) a **separate savings account** just for Guruji income,
   so payments are easy to check and to show in your income-tax return.
2. Link it in GPay / PhonePe / Paytm / BHIM and note its **UPI ID** (looks like `name@okaxis`).
3. In Render → ai-guruji-us → Environment add `UPI_ID` = your UPI ID, then Save Changes.
   Optional: `MEMBERSHIP_PRICE` (default 299) and `FREE_QUESTIONS` (default 1).

Personal or business UPI ID?
- **Personal UPI ID** (from normal GPay/PhonePe): UPI apps block "pay" links to personal IDs
  ("You can't send money to this person using this method" — an anti-fraud rule). The pay card
  then shows a QR to save and scan from the gallery, plus your UPI ID. Works, but takes 3 steps.
- **Business UPI ID** (free: PhonePe Business / Paytm for Business app, KYC with PAN + Aadhaar +
  bank): the one-tap "UPI से भरें" button works and payers see your shop name. After you get it,
  set `UPI_ID` to the business ID and add `UPI_MERCHANT` = `true` in Render.

Know this:
- With a personal ID, the payer's app shows your **bank-registered name**, not "Guruji". That's fine
  (it's honest); the website will say "Payment goes to <your name>, who runs AI Guruji".
- A personal UPI ID sends **no automatic confirmation** to our server. The person taps
  "मैंने भेज दिया"; you open `/admin/payments`, find that EXACT amount (paise included) in your
  bank app, and tap Approve. Never approve from a screenshot alone.

⚠ Money trap: none. Personal UPI has no fees.

### Control panel (Stage 5)

Open `https://<your-service>.onrender.com/admin` on your phone. Username `admin`, password =
your `ADMIN_PASSWORD`. You stay logged in for 30 days. Price, membership days, free questions
and the Guruji on/off switch are changed on the ⚙️ tab — no Render needed. (`MEMBERSHIP_PRICE`
and `FREE_QUESTIONS` on Render are only the starting values; the ⚙️ tab wins.)

---

## 7. Nominatim (geocoding — no account)

Set `NOMINATIM_USER_AGENT=AIGuruji/0.1 (youremail@gmail.com)` with your real email.
Their policy: max 1 request/second, identify yourself, cache results. Stage 1 code will obey this.

---

## 8. Render (hosting)

1. render.com → **Get Started** → sign up **with GitHub** (no card needed).
   Allow Render to see the `Gurujiapp` repository.
2. **New → Web Service** → pick `Gurujiapp`.
3. Fill in:
   - Name: `ai-guruji` (this becomes `ai-guruji.onrender.com`, or similar if taken)
   - Region: **Oregon (US West)** (Gemini refuses Singapore; the extra distance adds well under a second)
   - Branch: `main` · Runtime: **Python 3**
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Instance type: **Free**
4. Under **Environment Variables** add these (Name → Value):
   - `PYTHON_VERSION` → `3.12.8`
   - `APP_ENV` → `production`
   - `ADMIN_PASSWORD` → a long password only you know (12+ characters)
   - `NOMINATIM_USER_AGENT` → `AIGuruji/0.1 (youremail@gmail.com)` with your real email
5. **Create Web Service**. The first build takes ~3–5 minutes.
6. Test: open `https://<your-service>.onrender.com/health` → `{"status":"ok"}`.
7. Test Stage 1: open `https://<your-service>.onrender.com/admin/kundli`, log in with
   `admin` + your password, and make a kundli.

Every time code is pushed to GitHub, Render redeploys automatically.
The free instance sleeps after 15 min idle and takes about a minute to wake — the first
page after a break is slow. In Stage 3 we add a free keep-warm ping.

⚠ Money trap: choosing any instance type other than **Free**; adding a card for "Starter".

---

## Developer checklist (local)

- [ ] `pytest -q` → all passed
- [ ] `uvicorn app.main:app --reload` → http://localhost:8000/health shows `{"status":"ok"}`
- [ ] `python -m scripts.check_setup` → all `[ OK ]` (the optional `meta` line may say SKIP — that's fine)
- [ ] Your Render URL `/health` shows `{"status":"ok"}`
- [ ] `git status` never shows `.env`

---

## Rashifal reels (Stage 6)

Made every morning at ~4:45 AM India time by **GitHub Actions** (free for public repos) — not on
Render, so Guruji's chat never slows down. 12 rashis × 2 versions (Facebook ending / Instagram
ending), ~18 s each, stored as a GitHub release `reels-YYYY-MM-DD` for 7 days. See them in the
admin panel → 🎬 Reels.

### GitHub secrets (once)
GitHub → your repo → **Settings → Secrets and variables → Actions → New repository secret**.
Copy the values from Render → Environment:

| Name | What |
|---|---|
| `GEMINI_API_KEY` | writes the rashifal + makes the spoken ending (once) |
| `DATABASE_URL`, `DATABASE_PASSWORD`, `SUPABASE_PROJECT_REF` | so reels show in the admin panel and can be auto-posted |
| `GROQ_API_KEY` (optional) | backup AI |

Secrets stay hidden even though the code is public.

### Auto-posting (optional)
Needs `META_PAGE_ID`, `META_PAGE_ACCESS_TOKEN` (long-lived Page token) and, for Instagram,
`META_IG_USER_ID` as GitHub secrets, then ⚙️ Settings → **Auto-post rashifal reels** ON.
One reel per hour, 6 AM–5 PM. Uses Meta's official Graph API only.

To change the spoken ending: delete the GitHub release `reels-voice`; the next run makes a new one.

### Promo reels (automatic: stock footage + voice)
Every morning (~4:10 AM, before the rashifal job so they get the free voice allowance first)
`promo-daily` makes 2 promo reels, ~18–25 s each:
- a Hindi ad script: hook → dream → a true offer (free first reading, no sign-up, any time) →
  honest "today" urgency, from the day's real astrology facts (12 rotating angles, strict checks:
  no fear, fake scarcity, fake numbers, fake reviews, guarantees or flirting);
- a Gemini voice (a woman's voice for the host reel, Guruji's voice for his);
- free stock footage from Pexels' official API (needs the free `PEXELS_API_KEY` GitHub secret,
  from https://www.pexels.com/api — without it the reels use the gold mandala background);
- big hook text, captions, and the same ending card as the rashifal reels.
They post at 12:30 PM (host) and 7:30 PM (Guruji) when ⚙️ Settings → "Auto-post promo reels" is ON.
Each caption credits Pexels and the video creators. In 🎬 Reels you can still swap in your own video.

## Your own domain (gurujiastro.org)
The reels, captions and privacy page use `https://gurujiastro.org` (set as `PUBLIC_LINK` in the
reels workflows; a GitHub Actions variable `PUBLIC_LINK` overrides it). The old
`ai-guruji-us.onrender.com` address keeps working too.
To connect the domain: Render → the service → Settings → Custom Domains → add `gurujiastro.org`
(Render adds `www` too), then at the domain seller set the DNS records Render shows and click Verify.

## The ₹299 yearly report shop (gurujiastro.org/2027)
- Buyers fill name + birth details → see their 3 golden months free → pay the exact UPI amount
  (e.g. ₹299.37) → tap "मैंने पैसे भेज दिए".
- You: admin → Payments → "📜 2027 reports" → check that exact amount reached your bank → Approve.
- The report is written straight away (maths by code, words by AI with safety checks and ready-made
  fallbacks) and opens on the buyer's own secret link /r/… — they can save it as PDF.
- Price and year: `REPORT_PRICE` / `REPORT_YEAR` on Render (defaults 299 / 2027).
- The 2 daily promo reels now sell this report (links: …/2027/fb, Instagram bio).

## Payment alerts on your phone (free)
Admin → Settings → "🔔 Payment alerts on your phone". Either:
- Telegram: make a bot with @BotFather, put its token in Render as `TELEGRAM_BOT_TOKEN`, tap START in the bot,
  then "Connect Telegram" on that page. The bot only writes to you.
- ntfy app: subscribe to a long secret topic name and put it in Render as `NTFY_TOPIC`.
Alerts: someone taps Pay / "I have paid" (2027 report or membership), and crisis alerts. Amount + order number only.
