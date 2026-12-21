"""
Daily promo reels, fully automatic: a safe Hindi ad script (hook → dream → true offer →
honest "today"), a voice, Pexels stock footage, captions, render, and posting only when allowed.
The owner can still swap in a video of their own from the panel.
"""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from app.brain.llm import LLMResult
from reels import promo, stock
from reels.rashifal import compute_day
from tests.test_stage3_store import store  # noqa: F401  (memory + Postgres fixture)

DAY = date(2026, 12, 9)
GOOD = {"hook": "आप सबके सामने मुस्कुराते हैं, पर मन की बात किसी से नहीं कहते?",
        "dream": "आपकी चंद्र राशि बताती है कि आपके मन को सच में किस चीज़ की तलाश है।",
        "now": "आज अमावस्या है, मन की बात समझने का अच्छा दिन।",
        "caption": "आपकी राशि आपके मन की बात जानती है ✨"}


class Router:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def chat(self, messages, **kw):
        self.calls.append((messages, kw))
        if not self.replies:
            raise RuntimeError("busy")
        return LLMResult(json.dumps(self.replies.pop(0), ensure_ascii=False), "gemini", "m")


def test_good_script_is_used_with_a_true_offer():
    s = promo.write_script(compute_day(DAY), "host", Router(GOOD))
    assert s["hook"] == GOOD["hook"] and s["source"] == "ai:gemini" and s["who"] == "host"
    assert s["offer"] in promo.OFFERS["host"] and "₹299" in s["offer"]
    assert promo.sentences(s) == [GOOD["hook"], GOOD["dream"], s["offer"], GOOD["now"]]
    assert promo.spoken(s).startswith(GOOD["hook"]) and promo.spoken(s).endswith("दिन।")
    assert "दो सौ निन्यानवे रुपये" in promo.spoken(s) and "₹" not in promo.spoken(s)   # said in words


@pytest.mark.parametrize("bad", [
    {**GOOD, "dream": "गुरुजी 100% सच बताएँगे, गारंटी के साथ।"},
    {**GOOD, "dream": "मेरी दोस्त ने गुरुजी से पूछा और उसकी शादी तुरंत हो गई।"},
    {**GOOD, "dream": "आपकी कुंडली में बड़ा संकट है, दुर्घटना का योग बन रहा है।"},
    {**GOOD, "now": "सिर्फ आज, आखिरी मौका, जल्दी करें वरना पछताएँगे।"},
    {**GOOD, "now": "लाखों लोग गुरुजी से बात कर चुके हैं।"},
    {**GOOD, "hook": "Kya aap bhi sabka khayal rakhte ho?"},
    {**GOOD, "hook": "यह बहुत लंबा हुक है जो स्क्रीन पर कभी भी पूरा नहीं आएगा दोस्तों सच में बिल्कुल नहीं आएगा"},
    {**GOOD, "dream": ""},
])
def test_unsafe_or_bad_scripts_are_replaced(bad):
    router = Router(bad, bad)
    s = promo.write_script(compute_day(DAY), "guruji", router)
    assert s["source"] == "fallback" and len(router.calls) == 2
    assert promo.problems(s) == []


def test_flirty_or_fear_caption_is_rejected():
    router = Router({**GOOD, "caption": "हॉट अंदाज़ में जानिए"}, GOOD)
    s = promo.write_script(compute_day(DAY), "host", router)
    assert s["source"] == "ai:gemini" and len(router.calls) == 2


def test_every_ready_made_script_is_safe():
    for month in (2, 12):
        d = compute_day(date(2026, month, 9))
        for key, _, example in promo.FORMATS:
            lines = dict(zip(("hook", "dream", "now"), (promo._fill(t, d) for t in example)))
            assert promo.problems(lines) == [], key
    for offers in promo.OFFERS.values():
        for o in offers:
            assert not promo.PROMO_BANNED.search(o)


def test_formats_vary_and_new_year_angles_only_around_new_year():
    seen = {promo.pick_format(date(2026, 12, d), "host")[0] for d in range(1, 13)}
    assert len(seen) >= 6
    for d in range(1, 30):
        day = date(2026, 12, d)
        assert promo.pick_format(day, "host") != promo.pick_format(day, "guruji")
    assert all(promo.pick_format(date(2027, 6, d), w)[0] not in promo.TURN_OF_YEAR_ONLY
               for d in range(1, 31) for w in ("host", "guruji"))
    assert promo.when(date(2026, 12, 21)) == "नया साल शुरू होने से पहले" and promo.when(date(2027, 3, 1)) == "आज ही"


def test_prompt_has_real_facts_and_rules():
    router = Router(GOOD)
    promo.write_script(compute_day(DAY), "host", router)
    msgs, kw = router.calls[0]
    assert "अमावस्या" in msgs[1]["content"] and "never tells a personal story" in msgs[1]["content"]
    assert "NEVER: fear" in msgs[0]["content"] and "fake scarcity" in msgs[0]["content"] and kw["json_mode"] is True


def test_captions_credit_pexels():
    s = promo.write_script(compute_day(DAY), "host", Router(GOOD))
    fb = promo.caption(s, "https://x.org", "facebook", "🎥 Videos: Asha / Pexels")
    ig = promo.caption(s, "https://x.org", "instagram")
    assert "https://x.org/2027/fb" in fb and fb.endswith("🎥 Videos: Asha / Pexels") and "₹299" in fb
    assert "http" not in ig and "लिंक प्रोफ़ाइल में" in ig


def _video(i, w=1080, h=1920, dur=12, author="Asha"):
    return {"id": i, "url": f"https://www.pexels.com/video/{i}/", "duration": dur, "user": {"name": author},
            "video_files": [{"file_type": "video/mp4", "width": 2160, "height": 3840, "link": f"https://v/{i}-4k.mp4"},
                            {"file_type": "video/mp4", "width": w, "height": h, "link": f"https://v/{i}-hd.mp4"},
                            {"file_type": "video/mp4", "width": 360, "height": 640, "link": f"https://v/{i}-sd.mp4"}]}


def test_stock_picks_portrait_hd_and_skips_used_clips():
    asked = []

    def handler(request):
        asked.append(dict(request.url.params))
        assert request.headers["Authorization"] == "KEY"
        n = int(asked.__len__())
        return httpx.Response(200, json={"videos": [_video(n * 100 + k, author=f"A{k}") for k in range(3)]
                                         + [_video(9, w=1920, h=1080), _video(8, dur=2)]})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    clips = stock.pick("host", 4, "KEY", seed=1, used={100, 101}, http=http)
    assert len(clips) == 4 and len({c.id for c in clips}) == 4
    assert all(c.url.endswith("-hd.mp4") for c in clips)           # never 4K, never landscape, never tiny
    assert clips[0].id == 102                                      # first search's unused clip
    assert asked[0]["orientation"] == "portrait" and asked[0]["query"] in stock.QUERIES["host"]["lead"]
    assert stock.credit(clips).startswith("🎥 Videos: ") and stock.credit(clips).endswith("/ Pexels")
    assert stock.credit([]) == ""


def test_stock_survives_pexels_errors():
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert stock.pick("guruji", 4, "KEY", seed=1, http=http) == []


def test_timeline_follows_the_voice():
    from reels import promo_video
    s = promo.write_script(compute_day(DAY), "guruji", Router(GOOD))
    tl = promo_video.timeline(s, 14.0, 3.5)
    assert tl["spans"][0][0] == promo_video.LEAD_IN and abs(tl["spans"][-1][1] - (promo_video.LEAD_IN + 14)) < 1e-6
    assert tl["end_start"] == pytest.approx(promo_video.LEAD_IN + 14 + promo_video.GAP)
    assert tl["total"] == pytest.approx(tl["end_start"] + 3.5 + promo_video.TAIL)
    quiet = promo_video.timeline(s, None, None)                    # no voice: still readable
    assert all(b - a >= 2.2 for a, b in quiet["spans"])


def test_render_a_real_promo(tmp_path):
    import shutil
    import subprocess
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg missing")
    from reels import promo_video
    from reels.render import duration
    s = promo.write_script(compute_day(DAY), "host", Router(GOOD))
    voice = tmp_path / "v.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=220:d=6", "-ar", "24000", str(voice)],
                   check=True)
    clip = tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=540x960:rate=25:duration=4",
                    "-c:v", "libx264", "-preset", "ultrafast", str(clip)], check=True)
    tl = promo_video.timeline(s, 6.0, None)
    base = promo_video.base_video([clip], tl["total"], tmp_path / "w", seed=1)
    out = promo_video.render_promo(s, "facebook", tmp_path / "p.mp4", tmp_path / "w", "x.onrender.com", base, tl,
                                   voice, None)
    assert abs(duration(out) - tl["total"]) < 0.3
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height", "-of", "csv=p=0", str(out)], capture_output=True, text=True,
                           check=True)
    assert probe.stdout.strip() == "1080,1920"
    assert promo_video.thumbnail(out, tmp_path / "t.jpg").stat().st_size > 1000


def test_promo_command_makes_both_and_keeps_existing(monkeypatch, tmp_path):
    from app.db.store import MemoryStore
    from reels import promo_video, render, run
    monkeypatch.setattr(render, "check_tools", lambda: None)          # the test computer may lack ffmpeg
    for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "PEXELS_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    s = MemoryStore()
    monkeypatch.setattr(run, "_store", lambda: s)
    made = []
    monkeypatch.setattr(promo_video, "base_video", lambda clips, total, work, seed: Path("base.mp4"))
    monkeypatch.setattr(promo_video, "render_promo",
                        lambda script, pl, out, *a: made.append((script["who"], pl)) or out.write_bytes(b"v"))
    monkeypatch.setattr(promo_video, "thumbnail", lambda v, out, at=1.2: out.write_bytes(b"j"))
    assert run.main(["promo", "--out", str(tmp_path), "--day", "2026-12-09"]) == 0
    assert made == [("host", "facebook"), ("host", "instagram"), ("guruji", "facebook"), ("guruji", "instagram")]
    data = json.loads((tmp_path / "promo-manifest.json").read_text())
    assert [(r["rashi"], r["file_fb"]) for r in data["reels"]] == [(12, "promo-host-facebook.mp4"),
                                                                    (13, "promo-guruji-facebook.mp4")]
    assert run.main(["record", "--manifest", str(tmp_path / "promo-manifest.json"),
                     "--base-url", "https://github.com/o/r/releases/download/reels-2026-12-09"]) == 0
    rows = s.reels_since(DAY)
    assert [(r["rashi"], r["status"]) for r in rows] == [(12, "ready"), (13, "ready")]
    assert rows[0]["post_at"].astimezone(run.IST).strftime("%H:%M") == "12:30"
    assert rows[1]["post_at"].astimezone(run.IST).strftime("%H:%M") == "19:30"
    assert "/fb" in rows[0]["caption_fb"] and rows[0]["text"].startswith(rows[0]["text"].split()[0])
    made.clear()
    assert run.main(["promo", "--out", str(tmp_path / "2"), "--day", "2026-12-09"]) == 0   # never replaces
    assert made == []


def test_ending_voices_cover_both_presenters():
    from reels import run
    files = run.ending_voices()
    assert files["voice-host-r27-facebook.wav"] == (promo.ENDINGS["facebook"], "Kore")
    assert files["voice-guruji-r27-instagram.wav"] == (promo.ENDINGS["instagram"], "Charon")
    assert files["voice-v2-instagram.wav"][1] == "Charon"                      # rashifal reels keep theirs
    assert run.ending_file(Path("v"), "guruji", "facebook").name == "voice-guruji-r27-facebook.wav"
    assert run.ending_file(Path("v"), "host", "instagram").name == "voice-host-r27-instagram.wav"


def test_upload_play_and_post_from_database(monkeypatch):
    from datetime import datetime, time

    from fastapi.testclient import TestClient

    from app.config import get_settings
    from reels.run import IST, post_due
    from tests.test_stage3_chat import make
    from tests.test_stage6_reels import FakeMeta
    monkeypatch.setenv("ADMIN_PASSWORD", "pw-123456")
    get_settings.cache_clear()
    from app.main import app
    video = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 100
    with TestClient(app) as c:
        svc, _ = make()
        app.state.chat = svc
        auth = ("admin", "pw-123456")
        today = datetime.now(IST).date()
        row = svc.store.reel_save({"day": today, "rashi": 12, "name_hi": "प्रोमो · होस्ट", "text": "x कमेंट में लिंक है।",
                                   "source": "ai", "colour": None, "number": None, "caption_fb": "fb", "caption_ig": "ig",
                                   "video_fb": None, "video_ig": None, "prompt": "Create a photorealistic…",
                                   "post_at": datetime.combine(today, time(12, 30), tzinfo=IST), "status": "needs_video"})
        page = c.get("/admin/reels", auth=auth).text
        assert "PROMO REELS" in page and "Veo" not in page and "Needs video" in page and "Upload video" in page
        assert c.put(f"/admin/reels/{row['id']}/video", auth=auth, content=b"not a video" * 2000).status_code == 400
        assert c.put(f"/admin/reels/{row['id']}/video", auth=auth, content=video).json()["ok"]
        assert c.put(f"/admin/reels/{row['id']}/video", content=video).status_code == 401
        r = c.get(f"/admin/reels/media/{row['id']}/fb", auth=auth, headers={"range": "bytes=0-15"})
        assert r.status_code == 206 and r.content == video[:16]
        assert c.get(f"/admin/reels/media/{row['id']}/fb", auth=auth).content == video
        assert "Replace my video" in c.get("/admin/reels", auth=auth).text
        # posting reads the video straight from the database
        s = svc.store
        s.set_setting("posting_enabled", True)
        s.set_setting("promo_enabled", True)
        got = []
        log = post_due(s, FakeMeta(), lambda u: got.append(u) or s.reel_video_get(int(u[3:])),
                       datetime.combine(today, time(13, 0), tzinfo=IST))
        assert log == ["प्रोमो · होस्ट: posted"] and got == [f"db:{row['id']}", f"db:{row['id']}"]
    get_settings.cache_clear()


def test_promo_without_video_is_never_posted():
    from datetime import datetime, time

    from app.db.store import MemoryStore
    from reels.run import IST, post_due
    from tests.test_stage6_reels import FakeMeta
    s = MemoryStore()
    s.set_setting("posting_enabled", True)
    s.set_setting("promo_enabled", True)
    s.reel_save({"day": DAY, "rashi": 13, "name_hi": "प्रोमो · गुरुजी", "text": "x", "source": "ai", "colour": None,
                 "number": None, "caption_fb": "c", "caption_ig": "c", "video_fb": None, "video_ig": None,
                 "post_at": datetime.combine(DAY, time(19, 30), tzinfo=IST), "status": "needs_video"})
    assert post_due(s, FakeMeta(), lambda u: b"v", datetime.combine(DAY, time(20, 0), tzinfo=IST)) == []


def test_promo_posting_waits_for_owner_switch():
    from datetime import datetime, time, timedelta

    from app.db.store import MemoryStore
    from reels.run import IST, post_due
    from tests.test_stage6_reels import FakeMeta
    s = MemoryStore()
    s.set_setting("posting_enabled", True)
    base = {"day": DAY, "text": "x", "source": "ai", "colour": None, "number": None, "caption_fb": "c",
            "caption_ig": "c", "video_fb": "https://x/a.mp4", "video_ig": "https://x/a.mp4"}
    s.reel_save({**base, "rashi": 12, "name_hi": "प्रोमो · होस्ट",
                 "post_at": datetime.combine(DAY, time(12, 30), tzinfo=IST)})
    s.reel_save({**base, "rashi": 6, "name_hi": "तुला", "post_at": datetime.combine(DAY, time(12, 0), tzinfo=IST)})
    at = datetime.combine(DAY, time(13, 5), tzinfo=IST)
    log = post_due(s, FakeMeta(), lambda u: b"v", at)
    assert log == ["तुला: posted", "प्रोमो · होस्ट: skipped (promo auto-posting is off)"]
    s.reel_save({**base, "rashi": 13, "name_hi": "प्रोमो · गुरुजी",
                 "post_at": datetime.combine(DAY, time(19, 30), tzinfo=IST)})
    s.set_setting("promo_enabled", True)
    assert post_due(s, FakeMeta(), lambda u: b"v", at + timedelta(hours=7)) == ["प्रोमो · गुरुजी: posted"]


def test_video_storage(store):  # noqa: F811 — memory + Postgres
    from datetime import datetime, time, timedelta

    from reels.run import IST
    row = store.reel_save({"day": DAY, "rashi": 12, "name_hi": "प्रोमो · होस्ट", "text": "x", "source": "ai",
                           "colour": None, "number": None, "caption_fb": "c", "caption_ig": "c", "video_fb": None,
                           "video_ig": None, "prompt": "P", "status": "needs_video",
                           "post_at": datetime.combine(DAY, time(12, 30), tzinfo=IST)})
    assert row["status"] == "needs_video" and row["prompt"] == "P" and store.reel_video_get(row["id"]) is None
    store.reel_video_put(row["id"], b"\x00ftypvideo" * 100)
    got = store.reel(row["id"])
    assert got["status"] == "ready" and got["video_fb"] == f"db:{row['id']}"
    assert store.reel_video_get(row["id"]) == b"\x00ftypvideo" * 100
    assert store.reel_videos_delete_before(DAY) == 0
    assert store.reel_videos_delete_before(DAY + timedelta(days=1)) == 1
    assert store.reel_video_get(row["id"]) is None and store.reel(row["id"])["video_fb"] is None
