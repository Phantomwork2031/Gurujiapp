"""
Turns one rashi's text into a vertical reel (1080×1920, ~18 s).

  Pillow  → draws the pictures (background, slowly turning mandala, the text
            card, the "Guruji se baat karein" ending). Hindi is shaped with
            libraqm so matras and joined letters come out right.
  numpy   → makes a soft tanpura-style drone (our own sound, no copyright).
  FFmpeg  → animates the pictures, adds the sound + the AI voice ending and
            encodes an MP4 that Instagram and Facebook accept.

All art is drawn by code — no stock images, no copyrighted music.
"""

from __future__ import annotations

import math
import shutil
import subprocess
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, features

from reels.rashifal import Day, RashiDay

W, H, FPS = 1080, 1920, 30
ASSETS = Path(__file__).parent / "assets"
FONTS = ASSETS / "fonts"
MAIN_SECONDS = 13.0          # rashifal on screen
END_PAD = 1.3                # after the voice finishes

GOLD = (246, 204, 110)
CREAM = (255, 246, 228)
PALETTE = {   # top colour, bottom colour
    "fire": ((92, 18, 14), (214, 98, 22)),
    "earth": ((24, 52, 30), (150, 112, 30)),
    "air": ((30, 26, 88), (112, 62, 160)),
    "water": ((8, 48, 78), (16, 128, 134)),
}
ENDINGS = {
    "facebook": {"line": "लिंक कमेंट में", "arrow": "down",
                 "voice": "गुरुजी से बात करने के लिए, कमेंट में लिंक पर क्लिक करें।"},
    "instagram": {"line": "लिंक प्रोफ़ाइल में", "arrow": "up",
                  "voice": "गुरुजी से बात करने के लिए, प्रोफ़ाइल में लिंक पर क्लिक करें।"},
}


def check_tools() -> None:
    if not features.check("raqm"):
        raise RuntimeError("Pillow can't shape Hindi text (libraqm missing). Install libraqm0 / libfribidi0.")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is not installed")


@lru_cache(maxsize=None)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size, layout_engine=ImageFont.Layout.RAQM)


def title_font(size: int):
    return font("YatraOne-Regular.ttf", size)


def body_font(size: int, weight: str = "SemiBold"):
    return font(f"Hind-{weight}.ttf", size)


# ------------------------------------------------------------------ pictures
def background(element: str) -> Image.Image:
    top, bottom = PALETTE[element]
    y = np.linspace(0, 1, H)[:, None]
    grad = np.zeros((H, W, 3), dtype=np.float32)
    for c in range(3):
        grad[..., c] = top[c] + (bottom[c] - top[c]) * (y ** 1.2)
    # soft glow behind the emblem + darker corners
    yy, xx = np.mgrid[0:H, 0:W]
    glow = np.exp(-(((xx - W / 2) / 520) ** 2 + ((yy - 560) / 520) ** 2))
    vign = 1 - 0.45 * np.clip(((xx - W / 2) / (W * 0.75)) ** 2 + ((yy - H / 2) / (H * 0.7)) ** 2, 0, 1)
    grad = grad * vign[..., None] + np.array(GOLD) * 0.22 * glow[..., None]
    return Image.fromarray(np.clip(grad, 0, 255).astype(np.uint8), "RGB")


def mandala(size: int = 1300) -> Image.Image:
    s = size * 2                                   # draw big, shrink = smooth lines
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = s / 2
    gold = GOLD + (70,)
    for r, wdt in ((0.49, 5), (0.47, 2), (0.36, 4), (0.345, 2), (0.20, 3)):
        R = s * r
        d.ellipse((c - R, c - R, c + R, c + R), outline=gold, width=wdt)
    for k, (count, r_in, r_out, wide) in enumerate(((32, 0.36, 0.47, 0.055), (16, 0.20, 0.345, 0.075))):
        for i in range(count):
            a = 2 * math.pi * i / count + (math.pi / count if k else 0)
            pts = []
            for t in np.linspace(0, math.pi, 24):        # petal outline
                rr = s * (r_in + (r_out - r_in) * math.sin(t / 2) ** 0.9 * (1 if t < math.pi else 1))
                ww = s * wide * math.sin(t) * (1 - t / (2 * math.pi))
                pts.append((c + rr * math.cos(a) - ww * math.sin(a), c + rr * math.sin(a) + ww * math.cos(a)))
            for t in np.linspace(math.pi, 0, 24):
                rr = s * (r_in + (r_out - r_in) * math.sin(t / 2) ** 0.9)
                ww = -s * wide * math.sin(t) * (1 - t / (2 * math.pi))
                pts.append((c + rr * math.cos(a) - ww * math.sin(a), c + rr * math.sin(a) + ww * math.cos(a)))
            d.line(pts + [pts[0]], fill=gold, width=3)
    for i in range(64):                               # ring of dots
        a = 2 * math.pi * i / 64
        x, y = c + s * 0.48 * math.cos(a), c + s * 0.48 * math.sin(a)
        d.ellipse((x - 6, y - 6, x + 6, y + 6), fill=GOLD + (90,))
    return img.resize((size, size), Image.LANCZOS)


def wrap(text: str, f, max_w: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and f.getlength(trial) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def centered(d: ImageDraw.ImageDraw, y: float, text: str, f, fill, shadow: bool = True, anchor: str = "mm"):
    if shadow:
        d.text((W / 2 + 3, y + 4), text, font=f, fill=(0, 0, 0, 120), anchor=anchor)
    d.text((W / 2, y), text, font=f, fill=fill, anchor=anchor)


def main_card(day: Day, r: RashiDay) -> Image.Image:
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    centered(d, 250, "आज का राशिफल", title_font(84), GOLD)
    # emblem
    cx, cy, R = W / 2, 560, 190
    d.ellipse((cx - R, cy - R, cx + R, cy + R), fill=(0, 0, 0, 70), outline=GOLD + (255,), width=6)
    d.ellipse((cx - R + 16, cy - R + 16, cx + R - 16, cy + R - 16), outline=GOLD + (150,), width=2)
    size = 132 if len(r.name_hi) <= 4 else 108
    centered(d, cy - 8, r.name_hi, title_font(size), CREAM)
    centered(d, 820, f"{day.weekday_hi} · {day.date_hi}", body_font(48, "Medium"), CREAM)

    # text panel — biggest font that fits
    max_w, top, bottom = 880, 900, 1500
    for size in range(62, 40, -2):
        f = body_font(size)
        lines = wrap(r.text, f, max_w)
        line_h = size * 1.55
        if len(lines) * line_h + 120 <= bottom - top:
            break
    block = len(lines) * line_h + 120
    y0 = top + (bottom - top - block) / 2
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shade).rounded_rectangle((70, y0 - 40, W - 70, y0 + block + 10), radius=42, fill=(0, 0, 0, 120))
    img = Image.alpha_composite(img, shade)
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        d.text((W / 2, y0 + line_h * (i + 0.5)), line, font=f, fill=(255, 255, 255, 255), anchor="mm")
    centered(d, y0 + len(lines) * line_h + 55, f"शुभ रंग: {r.colour}   •   शुभ अंक: {r.number}",
             body_font(44, "Bold"), GOLD, shadow=False)
    centered(d, 1600, "— गुरुजी", title_font(56), GOLD)
    return img


def end_card(platform: str, link_text: str,
             words: tuple[str, str, str] = ("गुरुजी से", "बात करें", "अपनी कुंडली पर निजी बातचीत")) -> Image.Image:
    e = ENDINGS[platform]
    img = Image.new("RGBA", (W, H), (12, 6, 4, 215))
    d = ImageDraw.Draw(img)
    centered(d, 560, words[0], title_font(120), GOLD)
    centered(d, 720, words[1], title_font(120), GOLD)
    centered(d, 880, words[2], body_font(54), CREAM)
    # arrow
    ax, ay = W / 2, 1090
    if e["arrow"] == "down":
        d.polygon([(ax - 70, ay - 40), (ax + 70, ay - 40), (ax, ay + 60)], fill=GOLD + (255,))
        d.rectangle((ax - 22, ay - 130, ax + 22, ay - 40), fill=GOLD + (255,))
    else:
        d.polygon([(ax - 70, ay + 20), (ax + 70, ay + 20), (ax, ay - 80)], fill=GOLD + (255,))
        d.rectangle((ax - 22, ay + 20, ax + 22, ay + 110), fill=GOLD + (255,))
    centered(d, 1250, e["line"], title_font(92), (255, 255, 255, 255))
    pill_w = body_font(44, "Medium").getlength(link_text) + 80
    d.rounded_rectangle((W / 2 - pill_w / 2, 1360, W / 2 + pill_w / 2, 1450), radius=45, fill=(255, 255, 255, 235))
    centered(d, 1405, link_text, body_font(44, "Medium"), (60, 30, 10, 255), shadow=False)
    return img


# ------------------------------------------------------------------ sound
def tanpura(path: Path, seconds: float = 30.0, sr: int = 48000) -> Path:
    """A gentle tanpura-like drone made with Karplus–Strong plucked strings."""
    if path.exists():
        return path
    rng = np.random.default_rng(7)
    sa = 130.81
    pattern = [sa * 0.75, sa * 2, sa * 2, sa]          # Pa, Sa, Sa, low Sa
    step = 0.85                                        # seconds between plucks
    out = np.zeros(int(sr * (seconds + 4)))
    for k in range(int(seconds / step) + 1):
        f0 = pattern[k % 4]
        period = int(sr / f0)
        n = int(sr * 4.5)
        buf = rng.uniform(-1, 1, period)
        blocks = []
        for _ in range(n // period + 1):               # pluck: averaging = natural decay
            blocks.append(buf)
            buf = 0.4985 * (buf + np.roll(buf, -1))
        sig = np.concatenate(blocks)[:n]
        sig *= 0.6 if k % 4 == 0 else 0.5
        start = int(k * step * sr)
        out[start:start + n] += sig[: len(out) - start]
    # a little room echo
    for delay, gain in ((0.031, 0.35), (0.047, 0.25), (0.083, 0.18)):
        dly = int(delay * sr)
        out[dly:] += gain * out[:-dly]
    out = out[: int(sr * seconds)]
    out = out / (np.abs(out).max() + 1e-9) * 0.30
    pcm = (out * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


# ------------------------------------------------------------------ video
def render_reel(day: Day, r: RashiDay, platform: str, out: Path, work: Path, link_text: str,
                voice: Path | None, reading: Path | None = None) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    element = ["fire", "earth", "air", "water"][r.index % 4]
    bg = work / f"bg-{element}.png"
    if not bg.exists():
        background(element).save(bg)
    md = work / "mandala.png"
    if not md.exists():
        mandala().save(md)
    card = work / f"card-{r.slug}.png"
    main_card(day, r).save(card)
    end = work / f"end-{platform}.png"
    if not end.exists():
        end_card(platform, link_text).save(end)
    music = tanpura(work / "tanpura.wav")

    has_voice = voice is not None and voice.exists()
    has_reading = reading is not None and reading.exists()
    voice_len = duration(voice) if has_voice else 3.0
    read_start = 0.7
    # with a reading, the text stays until Guruji has finished speaking
    t1 = max(8.0, read_start + duration(reading) + 0.9) if has_reading else MAIN_SECONDS
    total = t1 + 0.5 + voice_len + END_PAD
    still = ["-loop", "1", "-framerate", str(FPS), "-t", f"{total:.2f}", "-i"]
    cmd = ["ffmpeg", "-y", "-v", "error",
           *still, str(bg), *still, str(md), *still, str(card), *still, str(end),
           "-i", str(music)]
    next_input = 5
    if has_reading:
        cmd += ["-i", str(reading)]
        read_idx, next_input = next_input, next_input + 1
    if has_voice:
        cmd += ["-i", str(voice)]
        voice_idx = next_input
    delay = int((t1 + 0.5) * 1000)
    rdelay = int(read_start * 1000)
    music_vol = 0.45 if has_reading else 0.9
    graph = (
        "[1:v]format=rgba,rotate=a=t*0.05:c=none:ow=iw:oh=ih[m];"
        "[0:v][m]overlay=x=(W-w)/2:y=560-h/2:shortest=1[b1];"
        f"[2:v]format=rgba,fade=t=in:st=0.15:d=0.8:alpha=1,fade=t=out:st={t1 - 0.4:.2f}:d=0.4:alpha=1[c];"
        "[b1][c]overlay=0:0[b2];"
        f"[3:v]format=rgba,fade=t=in:st={t1 - 0.2:.2f}:d=0.6:alpha=1[e];"
        "[b2][e]overlay=0:0,format=yuv420p[v];"
        f"[4:a]atrim=0:{total:.2f},asetpts=N/SR/TB,volume={music_vol},afade=t=in:st=0:d=1.2,"
        f"afade=t=out:st={total - 1.3:.2f}:d=1.3[mus]"
    )
    mix = ["[mus]"]
    if has_reading:
        graph += f";[{read_idx}:a]aresample=48000,adelay={rdelay}|{rdelay},volume=1.8,apad[rd]"
        mix.append("[rd]")
    if has_voice:
        graph += f";[{voice_idx}:a]aresample=48000,adelay={delay}|{delay},volume=1.8,apad[voc]"
        mix.append("[voc]")
    if len(mix) > 1:
        graph += f";{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,alimiter=limit=0.95[a]"
    else:
        graph += ";[mus]anull[a]"
    cmd += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-t", f"{total:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-r", str(FPS), "-pix_fmt", "yuv420p",
            "-profile:v", "high", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    return out
