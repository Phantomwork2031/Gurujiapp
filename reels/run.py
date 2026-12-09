"""
The reel maker's commands (run by GitHub Actions, see .github/workflows/reels-*.yml):

  python -m reels.run voice  --out reels/voice           make the spoken ending (once)
  python -m reels.run make   --out out [--day 2026-12-09] write 12 rashifals + render 24 videos
  python -m reels.run record --manifest out/manifest.json --base-url URL   save them in the database
  python -m reels.run post                               post the next due reel (hourly)
  python -m reels.run cleanup --keep-days 7              forget old reels

Nothing here runs on the Render chat server, so making videos never slows Guruji down.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("reels")
IST = ZoneInfo("Asia/Kolkata")
FIRST_POST_HOUR = 6          # 6 AM India time, then one reel every hour
PLATFORMS = ("facebook", "instagram")


def today_ist() -> date:
    return datetime.now(IST).date()


def link_and_label() -> tuple[str, str]:
    from app.config import get_settings
    s = get_settings()
    link = (s.public_link or s.app_base_url).rstrip("/")
    label = link.split("://", 1)[-1]
    return link, label


def file_name(rashi_index: int, slug: str, platform: str) -> str:
    return f"{rashi_index + 1:02d}-{slug}-{platform}.mp4"


# ------------------------------------------------------------------ commands
def cmd_voice(args) -> int:
    """Make any spoken ending that is missing or the wrong length. Prints the files it (re)made."""
    from reels.render import ENDINGS
    from reels.voice import MAX_SECONDS, MIN_SECONDS, _seconds, speak
    folder = Path(args.out)
    folder.mkdir(parents=True, exist_ok=True)
    key = os.environ.get("GEMINI_API_KEY")
    for platform, ending in ENDINGS.items():
        f = folder / f"voice-{platform}.wav"
        if f.exists():
            try:
                if MIN_SECONDS <= _seconds(f) <= MAX_SECONDS:
                    continue
            except Exception:  # noqa: BLE001 — unreadable file: make it again
                pass
            log.warning("%s is the wrong length — making it again", f.name)
            f.unlink()
        if not key:
            log.error("GEMINI_API_KEY is not set — can't make %s", f.name)
            continue
        try:
            speak(ending["voice"], key, f)
            print(f)
        except RuntimeError as exc:
            log.error("%s", exc)
    return 0


def cmd_make(args) -> int:
    from app.brain.llm import LLMRouter
    from app.config import get_settings
    from reels.rashifal import caption, compute_day, write_all
    from reels.render import check_tools, render_reel

    check_tools()
    day = date.fromisoformat(args.day) if args.day else today_ist()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    router = LLMRouter.from_settings(settings) if (settings.gemini_api_key or settings.groq_api_key
                                                   or settings.openrouter_api_key) else None
    if router is None:
        log.warning("No AI key — using the ready-made lines built from today's planets.")
    d = write_all(compute_day(day), router)
    link, label = link_and_label()
    voice_dir = Path(args.voice_dir)
    key = os.environ.get("GEMINI_API_KEY")
    rows = []
    only = set(args.only.split(",")) if args.only else None
    for r in d.rashis:
        if only and r.slug not in only:
            continue
        reading = read_aloud(r, key, out / "_work") if (key and not args.no_reading) else None
        files = {}
        for platform in PLATFORMS:
            name = file_name(r.index, r.slug, platform)
            voice = voice_dir / f"voice-{platform}.wav"
            render_reel(d, r, platform, out / name, out / "_work", label, voice if voice.exists() else None,
                        reading)
            files[platform] = name
            log.info("Made %s (%s%s)", name, r.source, ", read aloud" if reading else "")
        thumb = f"{r.index + 1:02d}-{r.slug}.jpg"            # small picture for the admin panel
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "4", "-i", str(out / files["facebook"]), "-frames:v", "1",
                        "-vf", "scale=360:-2", "-q:v", "5", str(out / thumb)], check=False)
        post_at = datetime.combine(day, time(FIRST_POST_HOUR), tzinfo=IST) + timedelta(hours=r.index)
        rows.append({"day": day.isoformat(), "rashi": r.index, "name_hi": r.name_hi, "text": r.text,
                     "source": r.source, "colour": r.colour, "number": r.number,
                     "caption_fb": caption(d, r, f"{link}/fb", "facebook"),
                     "caption_ig": caption(d, r, f"{link}/ig", "instagram"),
                     "read_aloud": bool(reading),
                     "file_fb": files["facebook"], "file_ig": files["instagram"],
                     "post_at": post_at.astimezone(timezone.utc).isoformat()})
    (out / "manifest.json").write_text(json.dumps({"day": day.isoformat(), "reels": rows}, ensure_ascii=False,
                                                  indent=1))
    print(json.dumps({"day": day.isoformat(), "made": len(rows),
                      "ai": sum(1 for r in rows if r["source"].startswith("ai")),
                      "read_aloud": sum(1 for r in rows if r["read_aloud"])}))
    return 0


def read_aloud(r, key: str, work: Path) -> Path | None:
    """Guruji's voice reading this rashi's rashifal. None if the free voice isn't available today."""
    from reels.voice import expected_seconds, speak
    work.mkdir(parents=True, exist_ok=True)
    text = f"{r.name_hi} राशि। {r.text}"
    try:
        return speak(text, key, work / f"read-{r.slug}.wav", tries=2, limits=expected_seconds(text))
    except Exception as exc:  # noqa: BLE001 — no voice today: the reel still works with text + music
        log.warning("No reading for %s: %s", r.slug, str(exc)[:200])
        return None


# ------------------------------------------------------------------ promo reels (talking presenter)
def cmd_promo_prep(args) -> int:
    """Script + voice for one presenter. Writes <out>/promo.json, speech.wav, audio16k.wav, face.png."""
    import shutil

    from app.brain.llm import LLMRouter
    from app.config import get_settings
    from reels import promo
    from reels.voice import expected_seconds, speak

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    day = date.fromisoformat(args.day) if args.day else today_ist()
    p = promo.PRESENTERS[args.who]
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        log.error("GEMINI_API_KEY is not set — promo reels need the voice. Skipping.")
        (out / "SKIP").write_text("no key")
        return 0
    settings = get_settings()
    router = LLMRouter.from_settings(settings)
    from reels.rashifal import compute_day
    d = compute_day(day)
    script = promo.write_script(d, args.who, router)
    voice_dir = Path(args.voice_dir)
    voice_dir.mkdir(parents=True, exist_ok=True)
    ending = voice_dir / f"voice-{args.who}-ending.wav"
    try:
        if not ending.exists():
            # Short line: no style instructions, or the voice may read them out loud.
            speak(promo.ENDING_TEXT, key, ending, voice=p.voice, style="", limits=(0.6, 3.5))
            print(f"NEW_VOICE={ending}")
        speak(script["spoken"], key, out / "speech.wav", voice=p.voice, style=p.style, tries=2,
              limits=expected_seconds(script["spoken"]))
    except Exception as exc:  # noqa: BLE001 — no voice today → no promo today (rashifal reels are unaffected)
        log.error("No voice for the %s promo today: %s", args.who, str(exc)[:200])
        (out / "SKIP").write_text("no voice")
        return 0
    speech_seconds = promo.join_audio(out / "speech.wav", ending, out / "audio16k.wav")
    shutil.copy(promo.presenter_photo(args.who), out / "face.png")
    link = link_and_label()[0]
    post_at = datetime.combine(day, time(int(p.post_hour), int(p.post_hour % 1 * 60)), tzinfo=IST)
    (out / "promo.json").write_text(json.dumps({
        **script, "day": day.isoformat(), "speech_seconds": speech_seconds, "slot": p.slot, "label": p.label,
        "caption_fb": promo.caption(script, d, f"{link}/fb", "facebook"),
        "caption_ig": promo.caption(script, d, f"{link}/ig", "instagram"),
        "post_at": post_at.astimezone(timezone.utc).isoformat()}, ensure_ascii=False, indent=1))
    print(json.dumps({"who": args.who, "format": script["format"], "source": script["source"],
                      "hook": script["hook"]}, ensure_ascii=False))
    return 0


def cmd_promo_compose(args) -> int:
    """Talking video → finished reel + thumbnail + manifest (same format as the rashifal manifest)."""
    from reels import promo
    work = Path(args.dir)
    meta = json.loads((work / "promo.json").read_text())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    name = f"{meta['slot'] + 1:02d}-promo-{meta['who']}-facebook.mp4"
    promo.compose(meta, Path(args.talking), meta["speech_seconds"], out / name, work / "_compose")
    thumb = name.replace("-facebook.mp4", ".jpg")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1.5", "-i", str(out / name), "-frames:v", "1",
                    "-vf", "scale=360:-2", "-q:v", "5", str(out / thumb)], check=False)
    row = {"day": meta["day"], "rashi": meta["slot"], "name_hi": meta["label"], "text": meta["spoken"],
           "source": meta["source"], "colour": None, "number": None, "caption_fb": meta["caption_fb"],
           "caption_ig": meta["caption_ig"], "file_fb": name, "file_ig": name, "post_at": meta["post_at"]}
    (out / f"manifest-promo-{meta['who']}.json").write_text(
        json.dumps({"day": meta["day"], "reels": [row]}, ensure_ascii=False, indent=1))
    print(out / name)
    return 0


def _store():
    from app.config import get_settings
    from app.db.store import PgStore, make_store
    dsn = get_settings().database_dsn()
    if not dsn:
        return None
    store = make_store(dsn)
    if not isinstance(store, PgStore):
        return None
    store.init()
    return store


def cmd_record(args) -> int:
    store = _store()
    if store is None:
        log.warning("No database settings — reels are only in the GitHub release.")
        return 0
    data = json.loads(Path(args.manifest).read_text())
    base = args.base_url.rstrip("/")
    for row in data["reels"]:
        store.reel_save({**{k: row[k] for k in ("rashi", "name_hi", "text", "source", "colour", "number",
                                               "caption_fb", "caption_ig")},
                         "day": date.fromisoformat(row["day"]),
                         "post_at": datetime.fromisoformat(row["post_at"]),
                         "video_fb": f"{base}/{row['file_fb']}", "video_ig": f"{base}/{row['file_ig']}"})
    print(f"Saved {len(data['reels'])} reels for {data['day']}")
    return 0


def meta_from_env():
    from app.config import get_settings
    from reels.publish import Meta
    s = get_settings()
    if not (s.meta_page_id and s.meta_page_access_token):
        return None
    return Meta(s.meta_page_id, s.meta_page_access_token.get_secret_value(), s.meta_ig_user_id,
                s.graph_api_version)


def post_due(store, meta, download, at: datetime | None = None, limit: int = 2, force: bool = False) -> list[str]:
    """Post up to `limit` reels whose time has come. Returns what happened (for the log)."""
    from reels.publish import PublishError

    at = at or datetime.now(timezone.utc)
    day = at.astimezone(IST).date()
    skipped = store.reels_skip_before(day)
    done = [f"skipped {skipped} old reels"] if skipped else []
    if not force and not store.get_settings().get("posting_enabled", False):
        return done + ["auto-posting is OFF in the admin settings"]
    if meta is None:
        return done + ["Meta keys are not set"]
    promos_on = force or store.get_settings().get("promo_enabled", False)
    posted = 0
    while posted < limit:
        reel = store.reel_due(at, day)
        if reel is None:
            break
        if reel["rashi"] >= 12 and not promos_on:          # promo reels wait for the owner's OK
            store.reel_update(reel["id"], status="skipped", error="Promo auto-posting is OFF in Settings")
            done.append(f"{reel['name_hi']}: skipped (promo auto-posting is off)")
            continue
        posted += 1
        errors, fields = [], {}
        if not reel.get("fb_id"):
            try:
                fields["fb_id"] = meta.post_facebook(download(reel["video_fb"]), reel["caption_fb"],
                                                     comment=f"🙏 गुरुजी से बात करें 👉 {link_and_label()[0]}/fb")
            except PublishError as exc:
                errors.append(str(exc))
        if meta.ig_user_id and not reel.get("ig_id"):
            try:
                fields["ig_id"] = meta.post_instagram(download(reel["video_ig"]), reel["caption_ig"])
            except PublishError as exc:
                errors.append(str(exc))
        fb_ok = bool(fields.get("fb_id") or reel.get("fb_id"))
        ig_posted = bool(fields.get("ig_id") or reel.get("ig_id"))
        if fb_ok and (ig_posted or not meta.ig_user_id):
            status = "posted"
        elif reel.get("error"):           # second failure → give up on this one
            status = "failed"
        else:
            status = "partial" if (fb_ok or ig_posted) else "ready"   # try once more next hour
        store.reel_update(reel["id"], status=status, error="; ".join(errors)[:500] or None,
                          posted_at=datetime.now(timezone.utc) if status == "posted" else None, **fields)
        done.append(f"{reel['name_hi']}: {status}" + (f" ({'; '.join(errors)})" if errors else ""))
        if status in ("ready", "partial"):
            break                          # don't hammer Meta after an error
    return done


def cmd_post(args) -> int:
    import httpx
    store = _store()
    if store is None:
        log.warning("No database settings — nothing to post.")
        return 0
    http = httpx.Client(timeout=120, follow_redirects=True)

    def download(url: str) -> bytes:
        r = http.get(url)
        r.raise_for_status()
        return r.content

    lines = post_due(store, meta_from_env(), download, limit=args.limit, force=args.force)
    for line in lines:
        print(line)
    return 1 if args.force and not any(": posted" in x for x in lines) else 0


def cmd_cleanup(args) -> int:
    store = _store()
    if store is None:
        return 0
    n = store.reels_delete_before(today_ist() - timedelta(days=args.keep_days))
    print(f"Removed {n} old reels from the database")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="reels")
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("voice")
    v.add_argument("--out", default="reels/voice")
    m = sub.add_parser("make")
    m.add_argument("--out", default="out")
    m.add_argument("--day")
    m.add_argument("--voice-dir", default="reels/voice")
    m.add_argument("--only", help="comma-separated slugs, e.g. mesh,singh (for testing)")
    m.add_argument("--no-reading", action="store_true", help="don't read the rashifal aloud")
    r = sub.add_parser("record")
    r.add_argument("--manifest", default="out/manifest.json")
    r.add_argument("--base-url", required=True)
    po = sub.add_parser("post")
    po.add_argument("--force", action="store_true", help="post even if auto-posting is OFF (one-off test)")
    po.add_argument("--limit", type=int, default=2)
    pp = sub.add_parser("promo-prep")
    pp.add_argument("--who", choices=["host", "guruji"], required=True)
    pp.add_argument("--out", required=True)
    pp.add_argument("--day")
    pp.add_argument("--voice-dir", default="reels/voice")
    pc = sub.add_parser("promo-compose")
    pc.add_argument("--dir", required=True)
    pc.add_argument("--talking", required=True)
    pc.add_argument("--out", default="out")
    c = sub.add_parser("cleanup")
    c.add_argument("--keep-days", type=int, default=7)
    args = p.parse_args(argv)
    return {"voice": cmd_voice, "make": cmd_make, "record": cmd_record, "post": cmd_post,
            "cleanup": cmd_cleanup, "promo-prep": cmd_promo_prep, "promo-compose": cmd_promo_compose}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
