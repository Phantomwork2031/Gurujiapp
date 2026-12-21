"""
Free stock footage for the promo reels, from Pexels' official API
(https://www.pexels.com/api — free key, 200 searches an hour; their licence allows
commercial use and editing). Every reel's caption credits Pexels and the creators.

Only vertical (portrait) clips are used. Clips used in the last few weeks are
skipped so the reels don't keep showing the same footage.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from pathlib import Path

import httpx

log = logging.getLogger("reels.stock")
API = "https://api.pexels.com/v1/videos/search"

# What each promo shows. The host reel opens on a woman in Indian dress; Guruji's reel
# uses devotional scenes (no stranger's face presented as "Guruji").
QUERIES = {
    "host": {
        "lead": ["indian woman saree", "indian woman praying", "woman lighting diya",
                 "indian woman traditional", "woman in saree", "indian woman smiling"],
        "more": ["diya lamp", "night sky stars", "sparklers night", "woman looking at sky", "sunrise sky",
                 "indian woman happy", "lanterns night", "golden hour woman", "fireworks night", "moon night",
                 "candles prayer", "marigold flowers"],
    },
    "guruji": {
        "lead": ["diya flame", "hindu temple aarti", "varanasi ganga aarti", "temple bells", "aarti"],
        "more": ["night sky stars", "milky way", "moon night", "sunrise sky", "fireworks night", "lanterns night",
                 "incense smoke", "prayer beads", "lotus flower", "varanasi ghat", "candles prayer", "hindu temple"],
    },
}


@dataclass
class Clip:
    id: int
    url: str            # download link of the chosen file
    page: str           # the clip's Pexels page (for credit)
    author: str
    width: int
    height: int
    duration: float
    path: Path | None = None


def best_file(video: dict) -> dict | None:
    """The portrait mp4 closest to 1080×1920 (never 4K — too big to download; never blurry tiny ones)."""
    files = [f for f in video.get("video_files", [])
             if f.get("file_type") == "video/mp4" and f.get("width") and f.get("height")
             and f["height"] >= f["width"] and 960 <= f["height"] <= 2200]
    if not files:
        return None
    return min(files, key=lambda f: (f["height"] < 1280, abs(f["height"] - 1920)))


def search(query: str, key: str, http: httpx.Client, per_page: int = 40) -> list[Clip]:
    r = http.get(API, params={"query": query, "orientation": "portrait", "size": "medium",
                              "per_page": per_page}, headers={"Authorization": key})
    r.raise_for_status()
    out = []
    for v in r.json().get("videos", []):
        f = best_file(v)
        if f is None or (v.get("duration") or 0) < 4:
            continue
        out.append(Clip(id=int(v["id"]), url=f["link"], page=v.get("url", ""),
                        author=(v.get("user") or {}).get("name", ""),
                        width=int(f["width"]), height=int(f["height"]), duration=float(v["duration"])))
    return out


def pick(who: str, count: int, key: str, seed: int, used: set[int] | None = None,
         http: httpx.Client | None = None) -> list[Clip]:
    """`count` different clips: the first from the 'lead' searches, the rest mixed."""
    http = http or httpx.Client(timeout=30)
    used = set(used or ())
    rng = random.Random(seed)
    q = QUERIES[who]
    plan = [rng.sample(q["lead"], len(q["lead"]))] + [rng.sample(q["more"], len(q["more"]))] * (count - 1)
    chosen: list[Clip] = []
    cache: dict[str, list[Clip]] = {}
    for i, queries in enumerate(plan):
        for query in queries if i == 0 else rng.sample(queries, len(queries)):
            if query not in cache:
                try:
                    cache[query] = search(query, key, http)
                except httpx.HTTPError as exc:
                    log.warning("Pexels search %r failed: %s", query, str(exc)[:150])
                    cache[query] = []
            options = [c for c in cache[query] if c.id not in used]
            if options:
                c = rng.choice(options[:15])          # the top results are the most relevant
                chosen.append(c)
                used.add(c.id)
                break
    return chosen


def download(clip: Clip, folder: Path, http: httpx.Client | None = None) -> Path:
    http = http or httpx.Client(timeout=120, follow_redirects=True)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"pexels-{clip.id}.mp4"
    if not path.exists():
        with http.stream("GET", clip.url, follow_redirects=True) as r:
            r.raise_for_status()
            with open(path, "wb") as f:
                f.writelines(r.iter_bytes(1 << 20))
    clip.path = path
    return path


def credit(clips: list[Clip]) -> str:
    names = []
    for c in clips:
        if c.author and c.author not in names:
            names.append(c.author)
    return ("🎥 Videos: " + ", ".join(names) + " / Pexels") if names else ""
