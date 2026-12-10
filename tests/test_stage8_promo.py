"""
Daily promo reels made in the Gemini app (Veo): safe, varied hook scripts,
ready-to-paste Veo prompts, upload in the panel, and posting only when allowed.
"""

import json
from datetime import date

import pytest

from app.brain.llm import LLMResult
from reels import promo
from reels.rashifal import compute_day
from tests.test_stage3_store import store  # noqa: F401  (memory + Postgres fixture)

DAY = date(2026, 12, 9)
GOOD = {"hook": "Aap kya chhupate ho?",
        "spoken": "Aapki Chandra rashi batati hai ki aap dil ki kaunsi baat kisi se nahi kehte…",
        "caption": "Aapki rashi aapka raaz jaanti hai ✨"}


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
    {**GOOD, "spoken": "Aapki rashi ka sach… 100% sach, guarantee ke saath bataenge."},
    {**GOOD, "spoken": "Meri dost ne Guruji se poocha aur uski shaadi turant ho gayi…"},
    {**GOOD, "spoken": "Aapki kundli mein bada sankat hai, accident ka yog ban raha hai…"},
    {**GOOD, "spoken": "Aapki Chandra rashi batati hai ki aap dil ki kaunsi baat kisi se nahi kehte, sabka khayal "
                       "rakhte ho, par apni baat mann mein rakh lete ho hamesha."},
    {**GOOD, "spoken": "आपकी चंद्र राशि बताती है कि आप दिल की कौन-सी बात किसी से नहीं कहते…"},
    {**GOOD, "hook": "Yeh bahut lamba hook hai jo screen par kabhi bhi poora nahi aayega doston"},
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
    assert "https://x.onrender.com/fb" in fb and "http" not in ig and "link profile mein" in ig


def test_veo_prompt_keeps_person_and_exact_dialogue():
    p = promo.veo_prompt({**GOOD, "who": "host"})
    assert "photo" not in p and "plum-purple saree" in p and "9:16" in p and "8 seconds" in p and "Hinglish" in p
    assert f"\"{GOOD['spoken']} Comment mein link hai.\"" in p and "No subtitles" in p
    g = promo.veo_prompt({**GOOD, "who": "guruji"})
    assert "rudraksha" in g and "late sixties" in g and "photo" not in g


def test_promo_prompts_command_saves_for_the_panel(monkeypatch):
    from app.db.store import MemoryStore
    from reels import run
    for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    s = MemoryStore()
    monkeypatch.setattr(run, "_store", lambda: s)
    assert run.main(["promo-prompts", "--day", "2026-12-09"]) == 0
    rows = s.reels_since(DAY)
    assert [(r["rashi"], r["status"]) for r in rows] == [(12, "needs_video"), (13, "needs_video")]
    assert rows[0]["text"].endswith("Comment mein link hai.") and "plum-purple saree" in rows[0]["prompt"]
    assert "/fb" in rows[0]["caption_fb"] and rows[0]["post_at"].astimezone(run.IST).strftime("%H:%M") == "12:30"
    assert rows[1]["post_at"].astimezone(run.IST).strftime("%H:%M") == "19:30"
    s.reel_video_put(rows[0]["id"], b"\x00ftyp" * 10)
    assert run.main(["promo-prompts", "--day", "2026-12-09"]) == 0          # a second run keeps everything
    assert s.reel(rows[0]["id"])["status"] == "ready" and s.reel_video_get(rows[0]["id"])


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
        assert "PROMO REELS" in page and "Copy Veo prompt" in page and "Needs video" in page and "Upload video" in page
        assert c.put(f"/admin/reels/{row['id']}/video", auth=auth, content=b"not a video" * 2000).status_code == 400
        assert c.put(f"/admin/reels/{row['id']}/video", auth=auth, content=video).json()["ok"]
        assert c.put(f"/admin/reels/{row['id']}/video", content=video).status_code == 401
        r = c.get(f"/admin/reels/media/{row['id']}/fb", auth=auth, headers={"range": "bytes=0-15"})
        assert r.status_code == 206 and r.content == video[:16]
        assert c.get(f"/admin/reels/media/{row['id']}/fb", auth=auth).content == video
        assert "Replace video" in c.get("/admin/reels", auth=auth).text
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
