"""
Google's Gemini voice (free tier):
  - the spoken ending of every reel, made ONCE and reused daily;
  - each day, the rashifal itself read aloud (12 short clips). If the free
    voice allowance runs out, that reel simply goes out with text + music.

  Facebook:  "गुरुजी से बात करने के लिए, कमेंट में लिंक पर क्लिक करें।"
  Instagram: "गुरुजी से बात करने के लिए, प्रोफ़ाइल में लिंक पर क्लिक करें।"
"""

from __future__ import annotations

import base64
import logging
import subprocess
import wave
from pathlib import Path

import httpx

from reels.render import ENDINGS

log = logging.getLogger("reels.voice")
API = "https://generativelanguage.googleapis.com/v1beta"
VOICE_NAME = "Charon"       # a calm, clear male voice
# No spoken-style instructions: the voice sometimes reads them out loud ("Say warmly, in clear Hindi…").
# It gets only the words to say; the voice itself (VOICE_NAME) already sounds calm and warm.
STYLE = ""
MAX_SECONDS = 7.5           # the line is ~4 s; longer means the model read extra words
MIN_SECONDS = 1.5


def tts_models(key: str, http: httpx.Client) -> list[str]:
    r = http.get(f"{API}/models", headers={"x-goog-api-key": key}, params={"pageSize": 1000})
    r.raise_for_status()
    names = [m["name"].split("/", 1)[1] for m in r.json().get("models", []) if "tts" in m["name"]]
    # cheapest/fastest first: flash-lite, flash, then anything else (pro last)
    rank = lambda n: (("pro" in n), ("lite" not in n), n)  # noqa: E731
    return sorted(names, key=rank)


def expected_seconds(text: str) -> tuple[float, float]:
    """Sensible length for Hindi speech (~2.5 words a second) — catches clips where extra words were read."""
    words = len(text.split())
    return max(1.5, words / 4.5), words / 1.6 + 2.5


def speak(text: str, key: str, out: Path, http: httpx.Client | None = None, tries: int = 3,
          limits: tuple[float, float] | None = None, voice: str = VOICE_NAME, style: str = STYLE) -> Path:
    http = http or httpx.Client(timeout=90)
    errors = []
    models = tts_models(key, http) or ["gemini-2.5-flash-preview-tts"]
    attempts = [m for m in models for _ in range(tries)][:4]     # free tier allows ~10 voice requests a day
    broken: set[str] = set()
    for model in attempts:
        if model in broken:
            continue
        body = {"contents": [{"parts": [{"text": style + text}]}],
                "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
        r = http.post(f"{API}/models/{model}:generateContent", json=body, headers={"x-goog-api-key": key})
        if r.status_code != 200:
            errors.append(f"{model}: {r.status_code} {r.text[:160]}")
            broken.add(model)            # e.g. today's free voice allowance used up → try the next model
            continue
        try:
            part = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
        except (KeyError, IndexError):
            errors.append(f"{model}: no audio in reply")
            continue
        pcm = base64.b64decode(part["data"])
        rate = 24000
        mime = part.get("mimeType", "")
        if "rate=" in mime:
            rate = int(mime.split("rate=")[1].split(";")[0])
        raw = out.with_suffix(".raw.wav")
        with wave.open(str(raw), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        # trim silence at both ends, even out loudness, 48 kHz for video
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af",
                        "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
                        "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
                        "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "1", str(out)], check=True)
        raw.unlink(missing_ok=True)
        seconds = _seconds(out)
        lo, hi = limits or (MIN_SECONDS, MAX_SECONDS)
        if not lo <= seconds <= hi:
            errors.append(f"{model}: clip was {seconds:.1f}s (expected {lo:.0f}–{hi:.0f}s)")
            log.warning("Voice clip %.1fs — trying again", seconds)
            continue
        log.info("Voice made with %s → %s (%.1fs)", model, out.name, seconds)
        return out
    raise RuntimeError("Could not make the voice: " + " | ".join(errors))


def _seconds(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def make_voices(key: str, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    return [speak(e["voice"], key, folder / f"voice-v2-{platform}.wav") for platform, e in ENDINGS.items()]
