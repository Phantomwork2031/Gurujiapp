"""
Daily promo reels with a talking presenter — the host (a woman in a saree)
and Guruji — each saying a scroll-stopping hook, then "कमेंट में लिंक है".

  1. Hook script   Gemini writes it from today's real astrology facts, in one of
                   12 rotating hook formats (so no two days feel the same).
                   Strict checks: no fear, no guarantees, no fake reviews, no flirting.
  2. Voice         Gemini voice (free tier): a warm female voice for the host,
                   Guruji's usual voice for him. The ending line is made once.
  3. Talking face  SadTalker (open source, Apache-2.0) animates the presenter's
                   photo to the voice — runs on GitHub's free computers.
  4. Reel          FFmpeg: blurred background, the talking video, the hook on top,
                   big Hindi subtitles (most people watch on mute), a small
                   "AI" tag (Meta asks for realistic AI video to be labelled),
                   and the "कमेंट में लिंक है 👇" ending.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from reels.rashifal import RASHIS, Day, compute_day, problems as base_problems
from reels.render import FPS, GOLD, H, W, body_font, duration, tanpura, title_font

log = logging.getLogger("reels.promo")
PRESENTERS_DIR = Path(__file__).parent / "assets" / "presenters"
ENDING_TEXT = "कमेंट में लिंक है।"


@dataclass(frozen=True)
class Presenter:
    key: str
    label: str            # shown in the admin panel
    slot: int             # position in the day's list (after the 12 rashis)
    post_hour: float      # India time
    voice: str
    style: str
    persona: str


PRESENTERS = {
    "host": Presenter(
        key="host", label="प्रोमो · होस्ट", slot=12, post_hour=12.5, voice="Sulafat",
        style="Say this in Hindi like a warm, confident young Indian woman sharing a secret with a close friend "
              "— intriguing, soft and natural, never salesy: ",
        persona="a warm, graceful young Indian woman who introduces Guruji. She speaks like a close friend "
                "sharing something intriguing — curious, confident, a little mysterious. Never flirty, never about "
                "her own looks or romance with the viewer."),
    "guruji": Presenter(
        key="guruji", label="प्रोमो · गुरुजी", slot=13, post_hour=19.5, voice="Charon",
        style="Say this in Hindi like a kind, wise elderly Indian guru speaking gently to a family member: ",
        persona="Guruji himself — a kind, wise elderly Vedic astrologer, calm and fatherly, speaking directly "
                "to the viewer."),
}

# Hook formats that stop the scroll. Each day each presenter gets a different one.
FORMATS = [
    ("secret", "What their Moon sign says they hide from others",
     "आपकी चंद्र राशि बताती है कि आप दिल की कौन-सी बात किसी से नहीं कहते…"),
    ("question", "A relatable emotional question the viewer instantly says yes to",
     "क्या आप भी सबका ख़याल रखते हैं… पर आपका ख़याल कोई नहीं रखता?"),
    ("three_rashis", "Name 3 rashis for which today's/this week's Moon is supportive (use the facts given)",
     "इस हफ़्ते इन तीन राशियों के लिए चंद्रमा साथ दे रहा है…"),
    ("myth", "Bust a common astrology fear with a calm, positive truth",
     "लोग कहते हैं साढ़ेसाती हमेशा बुरी होती है… पर सच कुछ और है।"),
    ("rashi_spotlight", "Spotlight the 'rashi of the day' — its biggest strength",
     "अगर आपकी राशि कर्क है, तो यह आपके लिए है…"),
    ("nakshatra", "Spotlight today's nakshatra and the nature of people born in it",
     "आज ज्येष्ठा नक्षत्र है — इस नक्षत्र में जन्मे लोग अपना दर्द छुपा लेते हैं…"),
    ("free_reading", "Invite them to get their first kundli reading free (the first reading IS free)",
     "सिर्फ़ अपनी जन्म तारीख़ बताइए — गुरुजी आपका स्वभाव बता देंगे, बिल्कुल मुफ़्त।"),
    ("day", "Today's weekday and its deity/planet, with one free simple remedy",
     "आज बुधवार है — गणेश जी का दिन। एक छोटा-सा काम आपका दिन बदल सकता है…"),
    ("mulank", "Numerology mulank (sum of birth date digits) — the nature of one mulank",
     "अगर आपका जन्म 1, 10, 19 या 28 तारीख़ को हुआ है…"),
    ("people_ask", "A question many people ask astrologers (shaadi, naukri) and how a kundli looks at it — "
                   "general, no promises, no individual stories",
     "बहुत लोग पूछते हैं — मेरी शादी में देरी क्यों हो रही है? कुंडली में यह बात देखी जाती है…"),
    ("tithi", "Today's tithi and what it is traditionally good for",
     "आज अमावस्या है — इस दिन किया गया एक छोटा-सा काम मन को हल्का करता है…"),
    ("pov", "'If you are like this, your Moon is probably…' — trait first, sign reveal second",
     "अगर आप अकेले में बहुत सोचते हैं, पर किसी को बताते नहीं… तो आपकी राशि शायद यह है…"),
]

# Ready-made safe scripts, used when the AI is busy — the reel still goes out.
FALLBACK = {
    "host": [
        ("आपकी राशि बताती है आप क्या छुपाते हैं",
         "आपकी चंद्र राशि बताती है कि आप दिल की कौन-सी बात किसी से नहीं कहते। गुरुजी आपकी जन्म तारीख़ से "
         "आपका पूरा स्वभाव बता देते हैं — और पहली रीडिंग बिल्कुल मुफ़्त है।"),
        ("सबका ख़याल… पर आपका?",
         "क्या आप भी सबका ख़याल रखते हैं, पर अपनी बात मन में रख लेते हैं? आपकी कुंडली में इसकी वजह छुपी है। "
         "गुरुजी से एक बार बात कीजिए।"),
    ],
    "guruji": [
        ("आपकी कुंडली क्या कहती है?",
         "बेटा, हर किसी की कुंडली में उसकी ताक़त छुपी होती है। अपनी जन्म तारीख़ बताइए, मैं आपका स्वभाव और "
         "आने वाला समय प्यार से समझाऊँगा। पहली रीडिंग मुफ़्त है।"),
        ("डरिए मत, समझिए",
         "ग्रहों से डरने की ज़रूरत नहीं, उन्हें समझने की ज़रूरत है। हर समय कुछ सिखाता है। आइए, आपकी कुंडली "
         "साथ में देखते हैं।"),
    ],
}

PROMO_BANNED = re.compile(
    r"100\s*%|सौ\s*प्रतिशत|गारंटी|guarantee|पक्का\s*(होगा|मिलेगा)|ज़रूर\s*होगा|चमत्कार|मेरी\s*(दोस्त|सहेली|मौसी|बहन)|"
    r"एक\s*(आंटी|अंकल|लड़की|लड़के|महिला|आदमी)\s*ने|ग्राहक|रिव्यू|सेक्सी|हॉट|ख़ूबसूरत\s*लड़की|मुझसे\s*बात|डेट|"
    r"सीमित\s*समय|जल्दी\s*करें|आख़िरी\s*मौका|अभी\s*नहीं\s*तो\s*कभी\s*नहीं",
    re.IGNORECASE)


def problems(hook: str, spoken: str) -> list[str]:
    out = [p for p in base_problems(spoken) if p != "length"]
    words = len(spoken.split())
    if words < 18 or words > 55:
        out.append("length")
    if not hook or len(hook.split()) > 9:
        out.append("hook_length")
    if PROMO_BANNED.search(hook + " " + spoken):
        out.append("banned_claim")
    letters = [c for c in hook if c.isalpha()]
    if any(not ("\u0900" <= c <= "\u097f") for c in letters):
        out.append("hook_not_hindi")
    return out


def facts_for(d: Day) -> str:
    good = [r.name_hi for r in d.rashis if r.tone == "good"][:4]
    spot = d.rashis[d.day.toordinal() % 12]
    return (f"आज: {d.weekday_hi}, {d.date_hi}; तिथि {d.tithi_hi} ({d.paksha_hi}); चंद्रमा {d.moon_rashi_hi} राशि में, "
            f"{d.nakshatra_hi} नक्षत्र। आज चंद्रमा इन राशियों के लिए अच्छा: {', '.join(good)}। "
            f"आज की ख़ास राशि: {spot.name_hi}। आज का मुफ़्त उपाय: {d.remedy}।")


SYSTEM = """You write scripts for short Instagram/Facebook reels (8–15 seconds of speech) for "Guruji", a Vedic
astrology chat service in India. The goal: STOP THE SCROLL in the first 2 seconds, keep them watching, and make
them want to talk to Guruji.

Rules:
- Spoken script: simple everyday Hindi in Devanagari, 22–45 words, short sentences, natural pauses (…).
- The FIRST sentence is the hook — curiosity, a relatable feeling, or a surprising truth. No greetings like
  "नमस्ते दोस्तों".
- End by inviting them to talk to Guruji (e.g. "गुरुजी से अपनी कुंडली पर बात कीजिए।"). Do NOT say where the link
  is — that line is added separately.
- Use only the astrology facts given. Positive and hopeful. NEVER: fear (bad times coming, dosh, curse), death,
  illness, accidents, court cases, pregnancy, money guarantees, "100%", "guaranteed", miracles, fake reviews or
  stories about real customers, urgency ("last chance", "limited time"), anything flirty or about looks.
- Never mention AI. No hashtags, links or emojis in the spoken script.
- "hook": the on-screen headline, 3–7 Hindi words, the most intriguing part.
- "caption": 1–2 short Hindi lines for the post caption (no link, no hashtags).
Return ONLY JSON: {"hook": "...", "spoken": "...", "caption": "..."}"""


def pick_format(day: date, who: str) -> tuple[str, str, str]:
    i = (day.toordinal() * 2 + (0 if who == "host" else 5)) % len(FORMATS)
    return FORMATS[i]


def write_script(d: Day, who: str, router=None, attempts: int = 2) -> dict:
    p = PRESENTERS[who]
    fmt_key, fmt_how, fmt_example = pick_format(d.day, who)
    if router is not None:
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": (
            f"Speaker: {p.persona}\nHook format: {fmt_how}\nExample of the style (don't copy): {fmt_example}\n"
            f"Today's astrology facts: {facts_for(d)}\nWrite today's reel.")}]
        for _ in range(attempts):
            try:
                res = router.chat(messages, max_tokens=400, temperature=0.9, json_mode=True)
                data = json.loads(res.text)
                hook = str(data.get("hook", "")).strip().strip("\"'")
                spoken = re.sub(r"\s+", " ", str(data.get("spoken", ""))).strip()
                caption = str(data.get("caption", "")).strip()
            except Exception as exc:  # noqa: BLE001 — busy or bad JSON: try again / fall back
                log.warning("Promo script for %s failed: %s", who, str(exc)[:150])
                continue
            bad = problems(hook, spoken)
            if not bad:
                return {"who": who, "format": fmt_key, "hook": hook, "spoken": spoken,
                        "caption": caption or hook, "source": f"ai:{res.provider}"}
            log.info("Rewrite promo %s (%s)", who, ",".join(bad))
            messages = messages + [{"role": "assistant", "content": res.text},
                                   {"role": "user", "content": f"That broke the rules ({', '.join(bad)}). Rewrite."}]
    hook, spoken = FALLBACK[who][d.day.toordinal() % len(FALLBACK[who])]
    return {"who": who, "format": "fallback", "hook": hook, "spoken": spoken, "caption": hook, "source": "fallback"}


def caption(script: dict, d: Day, link: str, platform: str) -> str:
    lines = [script["caption"], ""]
    lines.append(f"🙏 गुरुजी से अपनी कुंडली पर बात करें 👉 {link}" if platform == "facebook"
                 else "🙏 गुरुजी से अपनी कुंडली पर बात करें — लिंक प्रोफ़ाइल में ☝️")
    lines += ["", "#ज्योतिष #कुंडली #राशिफल #astrology #jyotish #kundli #horoscope #guruji"]
    return "\n".join(lines)


# ------------------------------------------------------------------ pictures
def presenter_photo(who: str) -> Path:
    return PRESENTERS_DIR / f"{who}.png"


def background(who: str) -> Image.Image:
    """The presenter's own photo, blurred and darkened, filling the 9:16 frame."""
    src = Image.open(presenter_photo(who)).convert("RGB")
    scale = max(W / src.width, H / src.height)
    big = src.resize((int(src.width * scale) + 1, int(src.height * scale) + 1), Image.LANCZOS)
    left, top = (big.width - W) // 2, (big.height - H) // 2
    bg = big.crop((left, top, left + W, top + H)).filter(ImageFilter.GaussianBlur(28))
    dark = Image.new("RGB", (W, H), (10, 4, 2))
    return Image.blend(bg, dark, 0.45)


def wrap(text: str, f, max_w: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and f.getlength(trial) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])


def overlay(hook: str) -> Image.Image:
    """Hook headline on top + small AI tag."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for size in range(96, 58, -4):
        f = title_font(size)
        lines = wrap(hook, f, 960)
        if len(lines) <= 2:
            break
    y = 250 - (len(lines) - 1) * size * 0.6
    for line in lines:
        for dx, dy in ((0, 5), (3, 3), (-3, 3)):
            d.text((W / 2 + dx, y + dy), line, font=f, fill=(0, 0, 0, 170), anchor="mm")
        d.text((W / 2, y), line, font=f, fill=GOLD + (255,), anchor="mm")
        y += size * 1.2
    tag = body_font(30, "Medium")
    label = "AI वीडियो"
    w = tag.getlength(label) + 34
    d.rounded_rectangle((W - w - 34, 34, W - 34, 84), radius=25, fill=(0, 0, 0, 110))
    d.text((W - 34 - w / 2, 59), label, font=tag, fill=(255, 255, 255, 200), anchor="mm")
    return img


def subtitle(text: str) -> Image.Image:
    img = Image.new("RGBA", (W, 260), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f = body_font(64, "Bold")
    lines = wrap(text, f, 940)[:2]
    y = 130 - (len(lines) - 1) * 42
    for line in lines:
        d.text((W / 2, y), line, font=f, fill=(255, 255, 255, 255), anchor="mm", stroke_width=7,
               stroke_fill=(0, 0, 0, 235))
        y += 84
    return img


def ending_card() -> Image.Image:
    img = Image.new("RGBA", (W, 300), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((90, 20, W - 90, 280), radius=40, fill=(255, 196, 70, 245))
    d.text((W / 2, 110), "कमेंट में लिंक है", font=title_font(92), fill=(60, 20, 5, 255), anchor="mm")
    ax, ay = W / 2, 215
    d.polygon([(ax - 46, ay - 26), (ax + 46, ay - 26), (ax, ay + 34)], fill=(60, 20, 5, 255))
    return img


def chunks(spoken: str, n_words: int = 4) -> list[str]:
    words = spoken.replace("…", "… ").split()
    out, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= n_words or w.endswith(("।", "?", "…", ",")):
            out.append(" ".join(cur))
            cur = []
    return out + ([" ".join(cur)] if cur else [])


def compose(script: dict, talking: Path, speech_seconds: float, out: Path, work: Path) -> Path:
    """Put the talking video into a finished 9:16 reel."""
    work.mkdir(parents=True, exist_ok=True)
    who = script["who"]
    bg = work / f"bg-{who}.png"
    background(who).save(bg)
    ov = work / f"ov-{who}.png"
    overlay(script["hook"]).save(ov)
    end = work / "ending.png"
    ending_card().save(end)
    music = tanpura(work / "tanpura.wav")
    total = duration(talking)
    parts = chunks(script["spoken"])
    weights = [max(len(c), 6) for c in parts]
    t, subs = 0.0, []
    for i, (c, wgt) in enumerate(zip(parts, weights)):
        span = speech_seconds * wgt / sum(weights)
        path = work / f"sub-{who}-{i}.png"
        subtitle(c).save(path)
        subs.append((path, t, t + span))
        t += span
    cmd = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(FPS), "-t", f"{total:.2f}", "-i", str(bg),
           "-i", str(talking), "-loop", "1", "-framerate", str(FPS), "-t", f"{total:.2f}", "-i", str(ov),
           "-loop", "1", "-framerate", str(FPS), "-t", f"{total:.2f}", "-i", str(end), "-i", str(music)]
    for path, _, _ in subs:
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total:.2f}", "-i", str(path)]
    graph = ["[1:v]scale=1000:1000:flags=lanczos,setsar=1[tv]",
             "[0:v][tv]overlay=x=40:y=430:shortest=1[a0]", "[a0][2:v]overlay=0:0[a1]"]
    last = "a1"
    for i, (_, a, b) in enumerate(subs):
        graph.append(f"[{last}][{5 + i}:v]overlay=0:1370:enable='between(t,{a:.2f},{b:.2f})'[s{i}]")
        last = f"s{i}"
    end_at = speech_seconds + 0.15
    graph.append(f"[3:v]format=rgba,fade=t=in:st={end_at:.2f}:d=0.25:alpha=1[e]")
    graph.append(f"[{last}][e]overlay=0:1360,format=yuv420p[v]")
    graph.append(f"[4:a]atrim=0:{total:.2f},asetpts=N/SR/TB,volume=0.35[m]")
    graph.append(f"[1:a]aresample=48000,volume=1.6[sp];[sp][m]amix=inputs=2:duration=first:normalize=0,"
                 f"afade=t=out:st={total - 0.5:.2f}:d=0.5,alimiter=limit=0.95[a]")
    cmd += ["-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]", "-t", f"{total:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(FPS), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    return out


def join_audio(speech: Path, ending: Path, out: Path, gap: float = 0.35) -> float:
    """speech + short pause + ending line → one file for the talking face. Returns where the ending starts."""
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(speech), "-i", str(ending), "-filter_complex",
                    f"[0:a]aresample=16000,apad=pad_dur={gap}[a];[1:a]aresample=16000[b];[a][b]concat=n=2:v=0:a=1",
                    "-ac", "1", "-ar", "16000", str(out)], check=True)
    return duration(speech) + gap


def today_day(day: date) -> Day:
    return compute_day(day)


__all__ = ["PRESENTERS", "FORMATS", "write_script", "compose", "join_audio", "caption", "problems", "RASHIS"]
