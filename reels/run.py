"""
The reel maker's commands (run by GitHub Actions, see .github/workflows/reels-*.yml):

  python -m reels.run voice  --out reels/voice           make the spoken ending (once)
  python -m reels.run make   --out out [--day 2026-12-09] write 12 rashifals + render 24 videos
  python -m reels.run record --manifest out/manifest.json --base-url URL   save them in the database
  python -m reels.run post                               post the next due reel (hourly)
  python -m reels.run promo  --out out                   write + voice + render today's 2 promo reels
  python -m reels.run record --manifest out/promo-manifest.json --base-url URL
  python -m reels.run cleanup --keep-days 7              forget old reels

Nothing here runs on the Render chat server, so making videos never slows Guruji down.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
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


def first_comment(day: date, store=None) -> str:
    """The first comment under every Facebook reel: the link (links work in FB comments)."""
    link = link_and_label()[0]
    info = shop_info(day, store)
    if not info["shop"]:
        return f"🙏 गुरुजी से बात करें 👉 {link}/fb"
    text = f"✨ अपना 2027 जानिए — निजी रिपोर्ट ₹299, 3 सुनहरे महीने मुफ़्त 👉 {link}/fb"
    if info["whatsapp"]:
        text += f"\n💬 WhatsApp पर ख़रीदें: wa.me/{info['whatsapp']}"
    return text


def shop_info(day: date, store=None) -> dict:
    """Is the 2027 shop the main link right now (owner's switch, until New Year)? And their WhatsApp number."""
    from app.web.service import SHOP_HOME_UNTIL, clean_whatsapp
    saved = {}
    store = store if store is not None else _store()
    if store is not None:
        try:
            saved = store.get_settings()
        except Exception:  # noqa: BLE001 — no database: defaults
            saved = {}
    shop_on = saved.get("shop_home", True) is not False
    wa = clean_whatsapp(saved.get("whatsapp_number") or "") or ""
    return {"shop": shop_on and day < SHOP_HOME_UNTIL, "whatsapp": wa}


def file_name(rashi_index: int, slug: str, platform: str) -> str:
    return f"{rashi_index + 1:02d}-{slug}-{platform}.mp4"


# ------------------------------------------------------------------ commands
def ending_voices() -> dict[str, tuple[str, str]]:
    """Spoken endings, made once and reused: file name → (words, Gemini voice)."""
    from reels.promo import ENDINGS as PROMO_ENDINGS
    from reels.promo import PRESENTERS
    from reels.render import ENDINGS
    from reels.voice import VOICE_NAME
    out = {f"voice-v2-{platform}.wav": (e["voice"], VOICE_NAME) for platform, e in ENDINGS.items()}
    out.update({f"voice-host-v1-{platform}.wav": (text, PRESENTERS["host"].voice)
                for platform, text in PROMO_ENDINGS.items()})
    for who, p in PRESENTERS.items():                    # the report promos' own endings
        out.update({f"voice-{who}-r27-{platform}.wav": (text, p.voice) for platform, text in PROMO_ENDINGS.items()})
    return out


def ending_file(folder: Path, who: str, platform: str) -> Path:
    """The promo's spoken ending, in that presenter's own voice ("…for your personal report, tap the link")."""
    return folder / f"voice-{who}-r27-{platform}.wav"


def cmd_voice(args) -> int:
    """Make any spoken ending that is missing or the wrong length. Prints the files it (re)made."""
    from reels.voice import MAX_SECONDS, MIN_SECONDS, _seconds, speak
    folder = Path(args.out)
    folder.mkdir(parents=True, exist_ok=True)
    key = os.environ.get("GEMINI_API_KEY")
    for name, (words, voice) in ending_voices().items():
        f = folder / name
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
            speak(words, key, f, voice=voice)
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
    shop = shop_info(day)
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
            voice = voice_dir / f"voice-v2-{platform}.wav"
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
                     "caption_fb": caption(d, r, f"{link}/fb", "facebook", **shop),
                     "caption_ig": caption(d, r, f"{link}/ig", "instagram", **shop),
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


# ------------------------------------------------------------------ promo reels (stock footage + voice)
STOCK_MEMORY = 300          # remember this many used Pexels clips, so footage doesn't repeat for weeks


def cmd_promo(args) -> int:
    """Write + voice + render today's 2 promo reels. Writes out/promo-manifest.json for `record`."""
    import httpx

    from app.brain.llm import LLMRouter
    from app.config import get_settings
    from reels import promo, promo_video, stock
    from reels.rashifal import compute_day
    from reels.render import check_tools
    from reels.voice import expected_seconds, speak

    check_tools()
    day = date.fromisoformat(args.day) if args.day else today_ist()
    out = Path(args.out)
    work = out / "_promo"
    work.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    router = LLMRouter.from_settings(settings) if (settings.gemini_api_key or settings.groq_api_key
                                                   or settings.openrouter_api_key) else None
    d = compute_day(day)
    link, label = link_and_label()
    shop = shop_info(day)
    voice_dir = Path(args.voice_dir)
    key = os.environ.get("GEMINI_API_KEY")
    pexels = os.environ.get("PEXELS_API_KEY", "").strip()
    if not pexels:
        log.warning("No PEXELS_API_KEY — promo reels use the mandala background instead of stock footage.")
    store = _store()
    existing = {r["rashi"]: r for r in store.reels_since(day) if r["day"] == day} if store is not None else {}
    used = set((store.get_settings().get("stock_used") or []) if store is not None else [])
    used_now: list[int] = []
    http = httpx.Client(timeout=httpx.Timeout(30, read=120), follow_redirects=True)
    rows = []
    for who, p in promo.PRESENTERS.items():
        if args.only and who != args.only:
            continue
        old = existing.get(p.slot)
        if old and old.get("video_fb") and not args.force:   # never replace a made/uploaded video
            print(f"--- {p.label}: already made for {day}, keeping it")
            continue
        script = promo.write_script(d, who, router)
        text = promo.spoken(script)
        body = None
        if key and not args.no_voice:
            try:
                body = speak(text, key, work / f"{who}-body.wav", tries=2, limits=expected_seconds(text),
                             voice=p.voice)
            except Exception as exc:  # noqa: BLE001 — no voice today: captions + music still work
                log.warning("No voice for the %s promo: %s", who, str(exc)[:200])
        clips = []
        if pexels:
            try:
                picked = stock.pick(who, 4, pexels, seed=day.toordinal() * 31 + p.slot, used=used, http=http)
                for c in picked:
                    try:
                        stock.download(c, work / "clips", http)
                        clips.append(c)
                    except httpx.HTTPError as exc:
                        log.warning("Couldn't download Pexels clip %s: %s", c.id, str(exc)[:150])
            except Exception as exc:  # noqa: BLE001 — Pexels down: the plain background still works
                log.warning("Stock footage failed for %s: %s", who, str(exc)[:200])
        used.update(c.id for c in clips)
        used_now += [c.id for c in clips]
        from reels.render import duration as seconds_of
        endings = {pl: ending_file(voice_dir, who, pl) for pl in PLATFORMS}
        tl = promo_video.timeline(script, seconds_of(body) if body else None,
                                  max((seconds_of(f) for f in endings.values() if f.exists()), default=None))
        base = promo_video.base_video([c.path for c in clips], tl["total"], work / who,
                                      seed=day.toordinal() + p.slot)
        files = {}
        for pl in PLATFORMS:
            name = f"promo-{who}-{pl}.mp4"
            promo_video.render_promo(script, pl, out / name, work / who, label + promo.PRODUCT_PATH, base, tl, body,
                                     endings[pl] if endings[pl].exists() else None)
            files[pl] = name
        promo_video.thumbnail(out / files["facebook"], out / f"promo-{who}.jpg")
        credit = stock.credit(clips)
        post_at = datetime.combine(day, time(int(p.post_hour), round(p.post_hour % 1 * 60)), tzinfo=IST)
        rows.append({"day": day.isoformat(), "rashi": p.slot, "name_hi": p.label, "text": text,
                     "source": script["source"] + ("+stock" if clips else ""), "colour": None, "number": None,
                     "caption_fb": promo.caption(script, link, "facebook", credit, shop["whatsapp"]),
                     "caption_ig": promo.caption(script, link, "instagram", credit, shop["whatsapp"]),
                     "file_fb": files["facebook"], "file_ig": files["instagram"],
                     "voice": bool(body), "clips": len(clips),
                     "post_at": post_at.astimezone(timezone.utc).isoformat()})
        print(f"--- {p.label} ({script['format']}, {script['source']}, {len(clips)} clips, "
              f"{'voice' if body else 'no voice'}, {tl['total']:.1f}s)\n{text}\n")
    if store is not None and used_now:
        old_used = [i for i in (store.get_settings().get("stock_used") or []) if i not in used_now]
        store.set_setting("stock_used", (old_used + used_now)[-STOCK_MEMORY:])
    (out / "promo-manifest.json").write_text(json.dumps({"day": day.isoformat(), "reels": rows},
                                                        ensure_ascii=False, indent=1))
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
    # Reels that failed today only because the Facebook connection was broken get another chance.
    for r in store.reels_since(day):
        if r["day"] == day and r["status"] == "failed" and re.search(r"access token|session|connection expired",
                                                                    r.get("error") or "", re.IGNORECASE):
            store.reel_update(r["id"], status="partial" if (r.get("fb_id") or r.get("ig_id")) else "ready")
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
        errors, fields, auth_broken = [], {}, False
        if not reel.get("fb_id"):
            try:
                fields["fb_id"] = meta.post_facebook(download(reel["video_fb"]), reel["caption_fb"],
                                                     comment=first_comment(day, store))
            except PublishError as exc:
                errors.append(str(exc))
                auth_broken = auth_broken or exc.auth
        if meta.ig_user_id and not reel.get("ig_id") and not auth_broken:
            try:
                fields["ig_id"] = meta.post_instagram(download(reel["video_ig"]), reel["caption_ig"])
            except PublishError as exc:
                errors.append(str(exc))
                auth_broken = auth_broken or exc.auth
        if auth_broken:
            # The Facebook connection is broken — not this reel's fault. Keep it waiting (it will be posted
            # once the key is fixed), tell the owner once, and stop for this hour.
            store.reel_update(reel["id"], error="Facebook connection expired — see ⚠️ Alerts", **fields)
            if not any(a["kind"] == "meta_token" for a in store.alerts()):
                store.add_alert(None, "meta_token", "; ".join(errors)[:300])
            done.append(f"{reel['name_hi']}: waiting — Facebook connection expired")
            break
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
        if url.startswith("db:"):                      # a promo video the owner uploaded in the panel
            data = store.reel_video_get(int(url[3:]))
            if not data:
                raise RuntimeError("uploaded video is missing")
            return data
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
    v = store.reel_videos_delete_before(today_ist() - timedelta(days=3))   # uploaded promo videos are big
    print(f"Removed {n} old reels and {v} uploaded promo videos from the database")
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
    pr = sub.add_parser("promo")
    pr.add_argument("--out", default="out")
    pr.add_argument("--day")
    pr.add_argument("--voice-dir", default="reels/voice")
    pr.add_argument("--only", choices=["host", "guruji"])
    pr.add_argument("--no-voice", action="store_true")
    pr.add_argument("--force", action="store_true", help="make new promos even if today's exist")
    c = sub.add_parser("cleanup")
    c.add_argument("--keep-days", type=int, default=7)
    args = p.parse_args(argv)
    return {"voice": cmd_voice, "make": cmd_make, "record": cmd_record, "post": cmd_post,
            "cleanup": cmd_cleanup, "promo": cmd_promo}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
