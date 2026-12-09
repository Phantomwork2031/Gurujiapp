"""
Daily promo reels with a talking presenter: hook scripts (safe, varied),
voices, and the finished 9:16 reel around the talking face.
"""

import json
import shutil
import subprocess
from datetime import date

import pytest

from app.brain.llm import LLMResult
from reels import promo
from reels.rashifal import compute_day

DAY = date(2026, 12, 9)
GOOD = {"hook": "आप क्या छुपाते हैं?",
        "spoken": "आपकी चंद्र राशि बताती है कि आप दिल की कौन-सी बात किसी से नहीं कहते… सबका ख़याल रखते हैं, पर "
                  "अपनी बात मन में रख लेते हैं। गुरुजी से अपनी कुंडली पर बात कीजिए।",
        "caption": "आपकी राशि आपका राज़ जानती है ✨"}


class Router:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def chat(self, messages, **kw):
        self.calls.append((messages, kw))
        if not self.replies:
            raise RuntimeError("busy")
        return LLMResult(json.dumps(self.replies.pop(0), ensure_ascii=False), "gemini", "m")


def test_good_script_is_used():
    s = promo.write_script(compute_day(DAY), "host", Router(GOOD))
    assert s["hook"] == GOOD["hook"] and s["source"] == "ai:gemini" and s["who"] == "host"


@pytest.mark.parametrize("bad", [
    {**GOOD, "spoken": GOOD["spoken"] + " 100% सच, गारंटी के साथ।"},
    {**GOOD, "spoken": "मेरी दोस्त ने गुरुजी से पूछा और उसकी शादी तुरंत हो गई… आप भी अपनी कुंडली दिखाइए, गुरुजी से बात कीजिए आज ही।"},
    {**GOOD, "spoken": "आपकी कुंडली में बड़ा संकट है, दुर्घटना का योग बन रहा है… अभी गुरुजी से बात कीजिए वरना देर हो जाएगी।"},
    {**GOOD, "hook": "Your secret revealed"},
    {**GOOD, "hook": "यह बहुत लंबा हुक है जो स्क्रीन पर कभी भी पूरा नहीं आएगा दोस्तों"},
])
def test_unsafe_or_bad_scripts_are_replaced(bad):
    router = Router(bad, bad)
    s = promo.write_script(compute_day(DAY), "guruji", router)
    assert s["source"] == "fallback" and len(router.calls) == 2
    assert promo.problems(s["hook"], s["spoken"]) == []


def test_fallbacks_are_safe():
    for who, items in promo.FALLBACK.items():
        for hook, spoken in items:
            assert promo.problems(hook, spoken) == [], (who, hook)


def test_formats_vary_by_day_and_presenter():
    seen = {promo.pick_format(date(2026, 12, d), "host")[0] for d in range(1, 13)}
    assert len(seen) >= 6
    for d in range(1, 30):
        day = date(2026, 12, d)
        assert promo.pick_format(day, "host") != promo.pick_format(day, "guruji")


def test_prompt_has_real_facts_and_rules():
    router = Router(GOOD)
    promo.write_script(compute_day(DAY), "host", router)
    msgs, kw = router.calls[0]
    assert "अमावस्या" in msgs[1]["content"] and "Never flirty" in msgs[1]["content"]
    assert "NEVER: fear" in msgs[0]["content"] and kw["json_mode"] is True


def test_captions():
    d = compute_day(DAY)
    fb = promo.caption(GOOD, d, "https://x.onrender.com/fb", "facebook")
    ig = promo.caption(GOOD, d, "https://x.onrender.com/ig", "instagram")
    assert "https://x.onrender.com/fb" in fb and "http" not in ig and "प्रोफ़ाइल" in ig


def test_subtitle_chunks():
    parts = promo.chunks("आपकी चंद्र राशि बताती है कि आप… किसी से नहीं कहते। गुरुजी से बात कीजिए।")
    assert parts[0] == "आपकी चंद्र राशि बताती" and all(len(p.split()) <= 4 for p in parts)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_compose_and_cli(tmp_path, monkeypatch):
    from reels import render, run
    if not render.features.check("raqm"):
        pytest.skip("libraqm not available")
    talking = tmp_path / "talk.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=500x500:rate=25:d=3",
                    "-f", "lavfi", "-i", "sine=f=300:d=3", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(talking)], check=True)
    work = tmp_path / "work"
    work.mkdir()
    meta = {**GOOD, "who": "host", "day": "2026-12-09", "speech_seconds": 2.0, "slot": 12, "label": "प्रोमो · होस्ट",
            "source": "ai:gemini", "caption_fb": "fb", "caption_ig": "ig", "post_at": "2026-12-09T07:00:00+00:00"}
    (work / "promo.json").write_text(json.dumps(meta, ensure_ascii=False))
    out = tmp_path / "out"
    assert run.main(["promo-compose", "--dir", str(work), "--talking", str(talking), "--out", str(out)]) == 0
    video = out / "13-promo-host-facebook.mp4"
    assert 2.8 < render.duration(video) < 3.3 and (out / "13-promo-host.jpg").exists()
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height",
                            "-of", "csv=p=0", str(video)], capture_output=True, text=True).stdout.strip()
    assert probe == "1080,1920"
    row = json.loads((out / "manifest-promo-host.json").read_text())["reels"][0]
    assert row["rashi"] == 12 and row["file_fb"] == row["file_ig"] == video.name and row["name_hi"] == "प्रोमो · होस्ट"


def test_prep_without_key_skips(tmp_path, monkeypatch):
    from reels import run
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert run.main(["promo-prep", "--who", "guruji", "--out", str(tmp_path)]) == 0
    assert (tmp_path / "SKIP").exists()


def test_presenter_photos_exist():
    for who in promo.PRESENTERS:
        assert promo.presenter_photo(who).exists()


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
