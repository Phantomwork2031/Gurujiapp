"""
The spoken ending of every reel, made ONCE with Google's Gemini voice
(free tier — only 2 short clips are ever needed) and then reused daily.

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
STYLE = ("Read this aloud in clear, natural Hindi, in a warm, calm and kind voice, like a respected "
         "Indian guru speaking to a family member — friendly, not salesy, at a steady medium pace:\n\n")


def tts_models(key: str, http: httpx.Client) -> list[str]:
    r = http.get(f"{API}/models", headers={"x-goog-api-key": key}, params={"pageSize": 1000})
    r.raise_for_status()
    names = [m["name"].split("/", 1)[1] for m in r.json().get("models", []) if "tts" in m["name"]]
    # cheapest/fastest first: flash-lite, flash, then anything else (pro last)
    rank = lambda n: (("pro" in n), ("lite" not in n), n)  # noqa: E731
    return sorted(names, key=rank)


def speak(text: str, key: str, out: Path, http: httpx.Client | None = None) -> Path:
    http = http or httpx.Client(timeout=90)
    errors = []
    for model in tts_models(key, http) or ["gemini-2.5-flash-preview-tts"]:
        body = {"contents": [{"parts": [{"text": STYLE + text}]}],
                "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE_NAME}}}}}
        r = http.post(f"{API}/models/{model}:generateContent", json=body, headers={"x-goog-api-key": key})
        if r.status_code != 200:
            errors.append(f"{model}: {r.status_code} {r.text[:160]}")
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
        log.info("Voice made with %s → %s", model, out.name)
        return out
    raise RuntimeError("Could not make the voice: " + " | ".join(errors))


def make_voices(key: str, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    return [speak(e["voice"], key, folder / f"voice-{platform}.wav") for platform, e in ENDINGS.items()]
