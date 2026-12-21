"""
Renders one promo reel (1080×1920, ~18–25 s) from:
  - 3–6 stock clips (Pexels), cut to the rhythm of the voice,
  - the spoken script (one Gemini voice clip) + the spoken "link in comments/profile" ending,
  - big hook text, a caption for each line, and the same ending card as the rashifal reels,
  - the soft tanpura drone underneath.

Without footage (no PEXELS_API_KEY, or Pexels is down) it uses the rashifal-style
gold mandala background instead, so the reel still goes out.
"""

from __future__ import annotations

import math
import random
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from reels import promo
from reels.render import (
    FPS,
    GOLD,
    H,
    W,
    background,
    body_font,
    duration,
    end_card,
    mandala,
    tanpura,
    title_font,
    wrap,
)

LEAD_IN = 0.35          # silence before the voice starts
GAP = 0.35              # between the script and the spoken ending
TAIL = 1.1              # after the ending
WORDS_PER_SECOND = 2.4  # only used when there's no voice


# ------------------------------------------------------------------ pictures
def balanced(text: str, f, max_w: int) -> list[str]:
    """Wrap into as few lines as fit, with the lines about equally long (no lonely last word)."""
    lines = wrap(text, f, max_w)
    lo, hi = 200, max_w
    while hi - lo > 8:
        mid = (lo + hi) // 2
        if len(wrap(text, f, mid)) <= len(lines):
            hi = mid
        else:
            lo = mid
    return wrap(text, f, hi)


def shade() -> Image.Image:
    """Darkens the top and bottom so white text is readable on any footage."""
    img = Image.new("L", (1, H))
    for y in range(H):
        top = max(0.0, 1 - y / 700) ** 1.6 * 150
        bottom = max(0.0, (y - 950) / 970) ** 1.3 * 190
        img.putpixel((0, y), int(min(220, 45 + top + bottom)))
    alpha = img.resize((W, H))
    black = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    black.putalpha(alpha)
    return black


def brand() -> Image.Image:
    f = body_font(40, "Bold")
    text = "गुरुजी · वैदिक ज्योतिष"
    w = int(f.getlength(text)) + 70
    img = Image.new("RGBA", (W, 96), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((W / 2 - w / 2, 8, W / 2 + w / 2, 88), radius=40, fill=(20, 10, 4, 170),
                        outline=GOLD + (220,), width=3)
    d.text((W / 2, 48), text, font=f, fill=GOLD + (255,), anchor="mm")
    return img


def hook_card(text: str) -> Image.Image:
    """The big scroll-stopping headline."""
    for size in range(104, 60, -4):
        f = title_font(size)
        lines = balanced(text, f, 940)
        if len(lines) <= 4:
            break
    line_h = int(size * 1.32)
    h = line_h * len(lines) + 40
    img = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        y = 20 + line_h * (i + 0.5)
        for dx, dy in ((0, 5), (3, 3), (-3, 3), (0, 0)):
            if (dx, dy) != (0, 0):
                d.text((W / 2 + dx, y + dy), line, font=f, fill=(0, 0, 0, 190), anchor="mm")
        d.text((W / 2, y), line, font=f, fill=(255, 255, 255, 255) if i else GOLD + (255,), anchor="mm",
               stroke_width=2, stroke_fill=(40, 20, 0, 255))
    return img


def caption_card(text: str, accent: bool = False) -> Image.Image:
    for size in range(64, 42, -2):
        f = body_font(size, "Bold")
        lines = balanced(text, f, 900)
        if len(lines) <= 4:
            break
    line_h = int(size * 1.5)
    h = line_h * len(lines) + 60
    img = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    widest = max(f.getlength(line) for line in lines)
    d.rounded_rectangle((W / 2 - widest / 2 - 40, 4, W / 2 + widest / 2 + 40, h - 4), radius=34,
                        fill=(110, 60, 0, 215) if accent else (0, 0, 0, 165))
    for i, line in enumerate(lines):
        d.text((W / 2, 30 + line_h * (i + 0.5)), line, font=f, fill=(255, 255, 255, 255), anchor="mm")
    return img


def plain_background(work: Path) -> Path:
    """No footage: gold mandala on a deep colour (still), used as the base video's only picture."""
    path = work / "promo-plain.png"
    if not path.exists():
        bg = background("air").convert("RGBA")
        md = mandala(1150)
        bg.alpha_composite(md, ((W - md.width) // 2, 760 - md.height // 2))
        bg.convert("RGB").save(path)
    return path


# ------------------------------------------------------------------ timing
def timeline(script: dict, body_seconds: float | None, ending_seconds: float | None) -> dict:
    lines = promo.sentences(script)
    if body_seconds is None:
        weights = [max(2.2, len(s.split()) / WORDS_PER_SECOND) for s in lines]
        body_seconds = sum(weights)
    else:
        weights = [len(s.replace(" ", "")) + 6 for s in lines]      # + a pause per sentence
    total_w = sum(weights)
    t, spans = LEAD_IN, []
    for w in weights:
        dt = body_seconds * w / total_w
        spans.append((t, t + dt))
        t += dt
    end_start = LEAD_IN + body_seconds + GAP
    total = end_start + (ending_seconds or 3.0) + TAIL
    return {"spans": spans, "end_start": end_start, "total": total, "body": body_seconds}


# ------------------------------------------------------------------ video
def _cut(src: Path, start: float, seconds: float, out: Path) -> None:
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1,"
          "eq=saturation=1.08:contrast=1.03,format=yuv420p")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-ss", f"{start:.2f}", "-i", str(src),
                    "-t", f"{seconds:.3f}", "-vf", vf, "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
                    str(out)], check=True)


def base_video(clips: list[Path], total: float, work: Path, seed: int) -> Path:
    """Cut the footage into 3–6 shots that fill the whole reel."""
    work.mkdir(parents=True, exist_ok=True)
    out = work / "promo-base.mp4"
    if not clips:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(FPS), "-t", f"{total:.2f}",
                        "-i", str(plain_background(work)), "-vf", "format=yuv420p", "-c:v", "libx264",
                        "-preset", "ultrafast", "-crf", "18", str(out)], check=True)
        return out
    rng = random.Random(seed)
    shots = max(3, min(6, math.ceil(total / 3.8)))
    shot = total / shots
    parts = []
    for i in range(shots):
        src = clips[i % len(clips)]
        length = duration(src)
        start = rng.uniform(0.2, max(0.3, length - shot - 0.2)) if length > shot + 0.6 else 0.0
        part = work / f"shot-{i}.mp4"
        _cut(src, start, shot + (0.05 if i == shots - 1 else 0), part)
        parts.append(part)
    listing = work / "shots.txt"
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy",
                    str(out)], check=True)
    return out


def render_promo(script: dict, platform: str, out: Path, work: Path, link_text: str, base: Path, tl: dict,
                 body: Path | None, ending: Path | None) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    who = script["who"]
    layers: list[tuple[Path, int, float, float]] = []        # (png, y, show from, hide at)

    def add(img: Image.Image, name: str, y: int, a: float, b: float) -> None:
        path = work / f"{who}-{name}.png"
        img.save(path)
        layers.append((path, y, a, b))

    total, end_start = tl["total"], tl["end_start"]
    spans = tl["spans"]
    add(shade(), "shade", 0, 0, total)
    add(brand(), "brand", 70, 0, end_start)
    hook = hook_card(script["hook"])
    add(hook, "hook", 520 - hook.height // 2, 0.05, spans[0][1] + 0.25)
    for i, (text, (a, b)) in enumerate(zip(promo.sentences(script)[1:], spans[1:]), start=1):
        cap = caption_card(text, accent=(i == 2))               # the offer stands out
        add(cap, f"cap{i}", 1270 - cap.height // 2, a, b + (0.15 if i < 3 else 0.3))
    add(end_card(platform, link_text, promo.END_CARD), f"end-{platform}", 0, end_start - 0.15, total + 1)

    music = tanpura(work / "tanpura.wav", seconds=max(30.0, total + 2))
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(base)]
    for path, *_ in layers:
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total:.2f}", "-i", str(path)]
    music_idx = len(layers) + 1
    cmd += ["-i", str(music)]
    graph, last = [], "0:v"
    for i, (_, y, a, b) in enumerate(layers, start=1):
        fade = f"fade=t=in:st={a:.2f}:d=0.25:alpha=1"
        if b < total:
            fade += f",fade=t=out:st={b - 0.2:.2f}:d=0.2:alpha=1"
        graph.append(f"[{i}:v]format=rgba,{fade}[l{i}]")
        graph.append(f"[{last}][l{i}]overlay=0:{y}[v{i}]")
        last = f"v{i}"
    graph.append(f"[{last}]format=yuv420p[v]")
    graph.append(f"[{music_idx}:a]atrim=0:{total:.2f},asetpts=N/SR/TB,volume=0.35,afade=t=in:st=0:d=1,"
                 f"afade=t=out:st={total - 1.2:.2f}:d=1.2[mus]")
    mix, nxt = ["[mus]"], music_idx + 1
    for clip, at in ((body, LEAD_IN), (ending, end_start)):
        if clip is not None and clip.exists():
            cmd += ["-i", str(clip)]
            ms = int(at * 1000)
            graph.append(f"[{nxt}:a]aresample=48000,adelay={ms}|{ms},volume=1.8,apad[a{nxt}]")
            mix.append(f"[a{nxt}]")
            nxt += 1
    graph.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,alimiter=limit=0.95[a]"
                 if len(mix) > 1 else "[mus]anull[a]")
    cmd += ["-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]", "-t", f"{total:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-r", str(FPS), "-pix_fmt", "yuv420p",
            "-profile:v", "high", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)
    return out


def thumbnail(video: Path, out: Path, at: float = 1.2) -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{at:.2f}", "-i", str(video), "-frames:v", "1",
                    "-vf", "scale=540:-2", "-q:v", "4", str(out)], check=True)
    return out

