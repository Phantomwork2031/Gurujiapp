"""
Stage 6 — daily rashifal reels: the day's facts, the writing + safety checks,
the pictures/video, the database rows, and posting with Meta's API (faked).
"""

import base64
import json
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.brain.llm import LLMResult
from app.db.store import MemoryStore
from reels import rashifal as rf
from reels.publish import Meta, PublishError
from reels.run import IST, post_due
from tests.test_stage3_store import store  # noqa: F401  (memory + Postgres fixture)

DAY = date(2026, 12, 9)
GOOD = ("आज मन में नई ऊर्जा रहेगी और रुके हुए काम आगे बढ़ेंगे। परिवार के साथ बिताया समय सुकून देगा। "
        "शाम को हनुमान चालीसा का पाठ करें, दिन शुभ रहेगा।")


class Router:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def chat(self, messages, **kw):
        self.calls += 1
        if not self.replies:
            raise RuntimeError("busy")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMResult(item, "gemini", "m")


# ------------------------------------------------------------------ the day
def test_day_facts():
    d = rf.compute_day(DAY)
    assert d.weekday_hi == "बुधवार" and d.date_hi == "9 दिसंबर 2026"
    assert d.tithi_hi == "अमावस्या" and d.moon_rashi_hi == "वृश्चिक"      # new moon in sidereal Scorpio
    assert [r.name_hi for r in d.rashis][:3] == ["मेष", "वृषभ", "मिथुन"]
    scorpio = d.rashis[7]
    assert scorpio.moon_house == 1 and d.rashis[0].moon_house == 8
    assert all(1 <= r.number <= 9 and r.colour for r in d.rashis)


def test_writing_uses_ai_when_safe():
    d = rf.write_all(rf.compute_day(DAY), Router(*([GOOD] * 12)))
    assert all(r.source == "ai:gemini" and r.text == GOOD for r in d.rashis)


def test_unsafe_or_english_text_is_rewritten_then_replaced():
    scary = "आज दुर्घटना का योग है, बहुत सावधान रहें वरना बड़ा नुकसान होगा और बीमारी भी घेर सकती है आपको आज।"
    english = "Today is a great day for you, enjoy and be happy with your family and friends all day long."
    router = Router(scary, GOOD, english, english, RuntimeError("busy"))
    d = rf.write_all(rf.compute_day(DAY), router)
    assert d.rashis[0].text == GOOD                                   # rewritten on 2nd try
    assert d.rashis[1].source == "fallback"                           # English twice → ready-made line
    assert d.rashis[2].source == "fallback"                           # AI busy
    for r in d.rashis:
        assert rf.problems(r.text) == [], (r.name_hi, r.text)


def test_clean_strips_emoji_and_labels():
    assert rf.clean('"राशिफल: आज अच्छा दिन है 🙏✨"') == "आज अच्छा दिन है"


def test_captions():
    d = rf.write_all(rf.compute_day(DAY))
    fb = rf.caption(d, d.rashis[0], "https://x.onrender.com", "facebook")
    ig = rf.caption(d, d.rashis[0], "https://x.onrender.com", "instagram")
    assert "https://x.onrender.com" in fb and "मेष राशिफल" in fb and "#राशिफल" in fb
    assert "http" not in ig and "प्रोफ़ाइल" in ig


# ------------------------------------------------------------------ pictures + video
def test_cards_draw():
    from reels import render
    if not render.features.check("raqm"):
        pytest.skip("libraqm not available")
    d = rf.write_all(rf.compute_day(DAY))
    img = render.main_card(d, d.rashis[11])
    assert img.size == (1080, 1920) and img.getbbox() is not None
    assert render.end_card("instagram", "x.onrender.com").size == (1080, 1920)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_render_short_reel(tmp_path, monkeypatch):
    from reels import render
    if not render.features.check("raqm"):
        pytest.skip("libraqm not available")
    monkeypatch.setattr(render, "MAIN_SECONDS", 1.5)
    monkeypatch.setattr(render, "W", 1080)
    d = rf.write_all(rf.compute_day(DAY))
    voice = tmp_path / "v.wav"
    import subprocess
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=220:d=1", str(voice)], check=True)
    out = render.render_reel(d, d.rashis[0], "facebook", tmp_path / "r.mp4", tmp_path / "w", "x.com", voice)
    assert 4.0 < render.duration(out) < 5.5 and out.stat().st_size > 10_000


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_voice_from_gemini(tmp_path):
    from reels import voice
    pcm = (b"\x00\x10" * 24000 * 3)        # 3 s of audio
    calls = []

    def handler(request: httpx.Request):
        assert request.headers["x-goog-api-key"] == "k"
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"models": [{"name": "models/gemini-x-pro-tts"},
                                                        {"name": "models/gemini-x-flash-tts"},
                                                        {"name": "models/gemini-x-flash"}]})
        assert "gemini-x-flash-tts" in request.url.path                       # cheapest TTS first
        calls.append(1)
        audio = pcm * 6 if len(calls) == 1 else pcm                            # 1st try: 18 s → rejected
        body = json.loads(request.content)
        assert body["generationConfig"]["responseModalities"] == ["AUDIO"]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"inlineData": {
            "mimeType": "audio/L16;codec=pcm;rate=24000", "data": base64.b64encode(audio).decode()}}]}}]})

    out = voice.speak("नमस्ते", "k", tmp_path / "v.wav", httpx.Client(transport=httpx.MockTransport(handler)))
    assert out.exists() and len(calls) == 2 and 2.5 < voice._seconds(out) < 3.5


# ------------------------------------------------------------------ database
def _row(day, rashi, hour):
    return {"day": day, "rashi": rashi, "name_hi": rf.RASHIS[rashi][1], "text": GOOD, "source": "fallback",
            "colour": "लाल", "number": 3, "caption_fb": "fb", "caption_ig": "ig",
            "video_fb": f"https://x/{rashi}-fb.mp4", "video_ig": f"https://x/{rashi}-ig.mp4",
            "post_at": datetime(day.year, day.month, day.day, hour, 0, tzinfo=IST)}


def test_reel_rows(store):  # noqa: F811
    for i in range(3):
        store.reel_save(_row(DAY, i, 6 + i))
    at = datetime(2026, 12, 9, 7, 30, tzinfo=IST)
    due = store.reel_due(at, DAY)
    assert due["rashi"] == 0
    store.reel_update(due["id"], status="posted", fb_id="1", posted_at=at)
    assert store.reel_due(at, DAY)["rashi"] == 1
    store.reel_update(store.reel_due(at, DAY)["id"], status="failed", error="x")
    assert store.reel_due(at, DAY) is None                             # rashi 2 isn't due until 8 AM
    again = store.reel_save({**_row(DAY, 1, 7), "text": "नया"})          # re-making resets the row
    assert again["status"] == "ready" and again["error"] is None and again["text"] == "नया"
    assert len(store.reels_since(DAY)) == 3
    store.reel_save(_row(DAY + timedelta(days=1), 0, 6))
    assert store.reels_skip_before(DAY + timedelta(days=1)) == 2        # rashi 1 + 2 never got posted
    assert store.reels_delete_before(DAY + timedelta(days=1)) == 3
    assert [r["day"] for r in store.reels_since(DAY)] == [DAY + timedelta(days=1)]


# ------------------------------------------------------------------ posting
class FakeMeta:
    def __init__(self, ig=True, fb_fail=0):
        self.ig_user_id = "ig1" if ig else None
        self.fb_fail, self.posted = fb_fail, []

    def post_facebook(self, video, caption, comment=None):
        if self.fb_fail:
            self.fb_fail -= 1
            raise PublishError("Facebook publish: token expired")
        self.posted.append(("fb", caption, comment))
        return "fb123"

    def post_instagram(self, video, caption):
        self.posted.append(("ig", caption))
        return "ig456"


def _memory_with_reels():
    s = MemoryStore()
    for i in range(12):
        s.reel_save(_row(DAY, i, 6 + i))
    return s


def test_posting_needs_switch_and_keys():
    s = _memory_with_reels()
    at = datetime(2026, 12, 9, 9, 5, tzinfo=IST)
    assert "OFF" in post_due(s, FakeMeta(), lambda u: b"v", at)[-1]
    s.set_setting("posting_enabled", True)
    assert "not set" in post_due(s, None, lambda u: b"v", at)[-1]


def test_posting_catches_up_two_per_run_and_comments_link():
    s = _memory_with_reels()
    s.set_setting("posting_enabled", True)
    meta, got = FakeMeta(), []
    log = post_due(s, meta, lambda u: got.append(u) or b"video", datetime(2026, 12, 9, 9, 5, tzinfo=IST))
    assert len(log) == 2 and all("posted" in line for line in log)
    assert got == ["https://x/0-fb.mp4", "https://x/0-ig.mp4", "https://x/1-fb.mp4", "https://x/1-ig.mp4"]
    assert meta.posted[0][2].startswith("✨ अपना 2027 जानिए")            # until New Year the comment sells the report
    rows = s.reels_since(DAY)
    assert [r["status"] for r in rows[:3]] == ["posted", "posted", "ready"]
    assert rows[0]["fb_id"] == "fb123" and rows[0]["ig_id"] == "ig456"


def test_posting_retries_once_then_gives_up():
    s = _memory_with_reels()
    s.set_setting("posting_enabled", True)
    meta = FakeMeta(ig=False, fb_fail=2)
    at = datetime(2026, 12, 9, 6, 5, tzinfo=IST)
    assert "ready" in post_due(s, meta, lambda u: b"v", at)[0]
    assert "failed" in post_due(s, meta, lambda u: b"v", at)[0]
    assert "posted" in post_due(s, meta, lambda u: b"v", at + timedelta(hours=1))[0]
    assert s.reels_since(DAY)[0]["error"].startswith("Facebook publish")


def test_old_unposted_reels_are_skipped_next_day():
    s = _memory_with_reels()
    s.set_setting("posting_enabled", True)
    log = post_due(s, FakeMeta(), lambda u: b"v", datetime(2026, 12, 10, 6, 5, tzinfo=IST))
    assert log[0] == "skipped 12 old reels"


# ------------------------------------------------------------------ Meta API (faked HTTP)
def test_meta_facebook_and_instagram_flow():
    seen = []

    def handler(request: httpx.Request):
        path = request.url.path
        form = dict(httpx.QueryParams(request.content.decode())) if request.method == "POST" and \
            request.headers.get("content-type", "").startswith("application/x-www-form") else {}
        seen.append((request.method, request.url.host, path, form.get("upload_phase")))
        if path.endswith("/page1/video_reels") and form.get("upload_phase") == "start":
            return httpx.Response(200, json={"video_id": "v1", "upload_url": "https://rupload.facebook.com/video-upload/v26.0/v1"})
        if "rupload" in request.url.host:
            assert request.headers["file_size"] == "5" and request.headers["authorization"] == "OAuth TOKEN"
            return httpx.Response(200, json={"success": True})
        if path.endswith("/page1/video_reels"):
            assert form["video_state"] == "PUBLISHED" and form["description"] == "cap"
            return httpx.Response(200, json={"success": True, "post_id": "p1"})
        if path.endswith("/p1/comments"):
            return httpx.Response(200, json={"id": "c1"})
        if path.endswith("/ig1/media"):
            assert form["media_type"] == "REELS" and form["upload_type"] == "resumable"
            return httpx.Response(200, json={"id": "box1", "uri": "https://rupload.facebook.com/ig-api-upload/v26.0/box1"})
        if path.endswith("/box1"):
            return httpx.Response(200, json={"status_code": "FINISHED"})
        if path.endswith("/ig1/media_publish"):
            return httpx.Response(200, json={"id": "m9"})
        return httpx.Response(404, json={"error": {"message": f"unexpected {path}"}})

    meta = Meta("page1", "TOKEN", "ig1", client=httpx.Client(transport=httpx.MockTransport(handler)),
                sleep=lambda s: None)
    assert meta.post_facebook(b"video", "cap", comment="link") == "v1"
    assert meta.post_instagram(b"video", "cap") == "m9"
    assert any(h == "rupload.facebook.com" for _, h, _, _ in seen)


def test_meta_errors_hide_the_token():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "Invalid token TOKEN123 for page"}})
    meta = Meta("p", "TOKEN123", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(PublishError) as e:
        meta.post_facebook(b"v", "c")
    assert "TOKEN123" not in str(e.value) and "***" in str(e.value)


# ------------------------------------------------------------------ admin page
def test_admin_reels_page(monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from tests.test_stage3_chat import make
    monkeypatch.setenv("ADMIN_PASSWORD", "pw-123456")
    get_settings.cache_clear()
    from app.main import app
    with TestClient(app) as c:
        svc, _ = make()
        app.state.chat = svc
        auth = ("admin", "pw-123456")
        assert "No reels for" in c.get("/admin/reels", auth=auth).text
        today = datetime.now(IST).date()
        svc.store.reel_save(_row(today, 4, 10))
        page = c.get("/admin/reels", auth=auth).text
        assert "सिंह" in page and "Auto-posting is <b>OFF</b>" in page and "/admin/reels/media/" in page
        rid = svc.store.reels_since(today)[0]["id"]
        assert c.get(f"/admin/reels/media/{rid}/fb", auth=auth).status_code == 404    # only GitHub links are streamed
        assert c.get(f"/admin/reels/media/{rid}/exe", auth=auth).status_code == 404
        assert "Today's reels: 1 made" in c.get("/admin", auth=auth).text
        assert c.post("/admin/settings", auth=auth, json={"posting_enabled": True}).json()["ok"]
        assert "Auto-posting is <b>ON</b>" in c.get("/admin/reels", auth=auth).text
        assert 'id="post" checked' in c.get("/admin/settings", auth=auth).text
    get_settings.cache_clear()


def test_cli_make_without_ai(tmp_path, monkeypatch):
    """The whole 'make' command, end to end, for one rashi (no AI key → ready-made lines)."""
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    from reels import render, run
    if not render.features.check("raqm"):
        pytest.skip("libraqm not available")
    for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(render, "MAIN_SECONDS", 1.0)
    from app.config import get_settings
    get_settings.cache_clear()
    assert run.main(["make", "--out", str(tmp_path), "--day", "2026-12-09", "--only", "meen",
                     "--voice-dir", str(tmp_path / "none")]) == 0
    data = json.loads((tmp_path / "manifest.json").read_text())
    row = data["reels"][0]
    assert row["file_fb"] == "12-meen-facebook.mp4" and (tmp_path / row["file_ig"]).exists()
    assert row["post_at"] == datetime(2026, 12, 9, 17, 0, tzinfo=IST).astimezone(timezone.utc).isoformat()
    get_settings.cache_clear()
    assert Path(tmp_path / "12-meen-instagram.mp4").stat().st_size > 10_000


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_voice_command_remakes_only_bad_clips(tmp_path, monkeypatch, capsys):
    import subprocess

    from reels import run, voice
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=200:d=4", str(tmp_path / "voice-v2-instagram.wav")],
                   check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=200:d=18", str(tmp_path / "voice-v2-facebook.wav")],
                   check=True)
    made = []
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(voice, "speak", lambda text, key, out, voice="Charon": made.append((text, out.name, voice)) or out)
    assert run.main(["voice", "--out", str(tmp_path)]) == 0
    from reels.promo import ENDINGS as PROMO
    from reels.render import ENDINGS
    assert made == [(ENDINGS["facebook"]["voice"], "voice-v2-facebook.wav", "Charon"),          # too long: remade
                    (PROMO["facebook"], "voice-host-v1-facebook.wav", "Kore"),                  # missing: made
                    (PROMO["instagram"], "voice-host-v1-instagram.wav", "Kore"),
                    (PROMO["facebook"], "voice-host-r27-facebook.wav", "Kore"),
                    (PROMO["instagram"], "voice-host-r27-instagram.wav", "Kore"),
                    (PROMO["facebook"], "voice-guruji-r27-facebook.wav", "Charon"),
                    (PROMO["instagram"], "voice-guruji-r27-instagram.wav", "Charon")]
    assert capsys.readouterr().out.strip().splitlines()[0].endswith("voice-v2-facebook.wav")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_reel_with_rashifal_read_aloud(tmp_path):
    import subprocess

    from reels import render
    if not render.features.check("raqm"):
        pytest.skip("libraqm not available")
    d = rf.write_all(rf.compute_day(DAY))
    reading, ending = tmp_path / "read.wav", tmp_path / "end.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=300:d=12", str(reading)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=200:d=4", str(ending)], check=True)
    out = render.render_reel(d, d.rashis[3], "instagram", tmp_path / "r.mp4", tmp_path / "w", "x.com", ending,
                             reading)
    # text stays until the reading ends (0.7 + 12 + 0.9), then ending 0.5 + 4 + 1.3
    assert 19.0 < render.duration(out) < 19.8


def test_expected_voice_length():
    from reels.voice import expected_seconds
    lo, hi = expected_seconds(" ".join(["शब्द"] * 36))
    assert 7 < lo < 9 and 24 < hi < 26


# ------------------------------------------------------------------ link counter
def test_link_counter(store):  # noqa: F811
    today = datetime.now(IST).date()
    for src in ("fb", "fb", "ig", "wa"):
        store.count_click(today, src)
    u = store.create_user("h1")
    store.update_user(u["id"], source="fb")
    store.create_user("h2")
    pay = store.create_payment(u["id"], 29900)
    store.update_payment(pay["id"], status="approved", decided_at=datetime.now(timezone.utc))
    rows = store.link_stats(7)
    assert len(rows) == 7 and rows[0]["day"] == today
    assert rows[0]["clicks"] == {"fb": 2, "ig": 1, "wa": 1}
    assert rows[0]["chats"] == {"fb": 1, "direct": 1} and rows[0]["paid"] == {"fb": 1}
    assert rows[1]["clicks"] == {}


def test_counted_links_open_the_chat(monkeypatch):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from tests.test_stage3_chat import make
    monkeypatch.setenv("ADMIN_PASSWORD", "pw-123456")
    get_settings.cache_clear()
    from app.main import app
    import app.web.chat as chat_mod
    chat_mod._new_chats.clear()
    with TestClient(app) as c:
        svc, _ = make()
        app.state.chat = svc
        ua = {"user-agent": "Mozilla/5.0 (Linux; Android 14) Mobile"}
        r = c.get("/fb", headers=ua, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == "/?s=fb"
        c.get("/ig", headers=ua, follow_redirects=False)
        c.get("/go/YouTube", headers=ua, follow_redirects=False)
        c.get("/go/bad!!name", headers=ua, follow_redirects=False)
        c.get("/fb", headers={"user-agent": "facebookexternalhit/1.1"}, follow_redirects=False)   # preview bot
        today = datetime.now(IST).date()
        assert svc.store.link_stats(1)[0]["clicks"] == {"fb": 1, "ig": 1, "youtube": 1, "other": 1}
        d = c.post("/api/open", json={"src": "fb"}).json()
        user = svc.user_for(d["token"])
        assert user["source"] == "fb"
        c.post("/api/open", json={"src": "ig"})                    # same browser again: source unchanged
        assert svc.user_for(d["token"])["source"] == "fb"
        page = c.get("/admin", auth=("admin", "pw-123456")).text
        assert "LINK CLICKS" in page and f"{today.day}/{today.month}" in page
        assert "SRC" in c.get("/chat").text
    get_settings.cache_clear()


def test_meta_helper_turns_token_into_github_values(monkeypatch):
    from app.admin import meta_page

    def handler(request: httpx.Request):
        p = request.url.path
        q = dict(request.url.params)
        if p.endswith("/oauth/access_token"):
            assert q["grant_type"] == "fb_exchange_token" and q["client_id"] == "123456"
            return httpx.Response(200, json={"access_token": "LONGUSER"})
        if p.endswith("/me/accounts"):
            assert q["access_token"] == "LONGUSER"
            return httpx.Response(200, json={"data": [{"id": "999", "name": "Guruji", "access_token": "PAGETOKEN",
                                                       "instagram_business_account": {"id": "178", "username": "guruji"}}]})
        if p.endswith("/debug_token"):
            assert q["access_token"] == "123456|abcdefghijk"
            return httpx.Response(200, json={"data": {"expires_at": 0, "scopes": meta_page.NEEDED[:-1]}})
        return httpx.Response(404)

    body = meta_page.MetaIn(app_id="123456", app_secret="abcdefghijk", user_token="x" * 30)
    out = meta_page.exchange(body, httpx.Client(transport=httpx.MockTransport(handler)))
    p = out["pages"][0]
    assert (p["id"], p["token"], p["ig_id"], p["never_expires"]) == ("999", "PAGETOKEN", "178", True)
    assert p["missing"] == ["instagram_content_publish"]


def test_privacy_page_public():
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as c:
        page = c.get("/privacy").text
        assert "Privacy Policy" in page and 'id="delete"' in page and "मेरी जानकारी मिटाएँ" in page


def test_media_proxy_streams_and_seeks(monkeypatch):
    """Videos are streamed from GitHub so they play on phones; Range requests pass through for seeking."""
    from fastapi.testclient import TestClient

    from app.admin import reels_page
    from app.config import get_settings
    from tests.test_stage3_chat import make
    blob = bytes(range(256)) * 40
    real = httpx.AsyncClient

    def handler(request: httpx.Request):
        if request.url.host == "github.com":
            return httpx.Response(302, headers={"location": "https://objects.example/file"})
        rng = request.headers.get("range")
        if rng:
            a, b = rng.removeprefix("bytes=").split("-")
            part = blob[int(a):int(b) + 1]
            return httpx.Response(206, stream=httpx.ByteStream(part), headers={
                "content-range": f"bytes {a}-{b}/{len(blob)}", "content-length": str(len(part))})
        return httpx.Response(200, stream=httpx.ByteStream(blob), headers={"content-length": str(len(blob))})

    monkeypatch.setattr(reels_page.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setenv("ADMIN_PASSWORD", "pw-123456")
    get_settings.cache_clear()
    from app.main import app
    with TestClient(app) as c:
        svc, _ = make()
        app.state.chat = svc
        row = svc.store.reel_save({**_row(DAY, 0, 6), "video_fb": "https://github.com/o/r/releases/download/t/01-mesh-facebook.mp4"})
        auth = ("admin", "pw-123456")
        r = c.get(f"/admin/reels/media/{row['id']}/fb", auth=auth)
        assert r.status_code == 200 and r.content == blob and r.headers["content-type"] == "video/mp4"
        r = c.get(f"/admin/reels/media/{row['id']}/fb", auth=auth, headers={"range": "bytes=10-19"})
        assert r.status_code == 206 and r.content == blob[10:20] and r.headers["content-range"].startswith("bytes 10-19/")
        r = c.get(f"/admin/reels/media/{row['id']}/fb?dl=1", auth=auth)
        assert 'filename="01-mesh-facebook.mp4"' in r.headers["content-disposition"]
        r = c.get(f"/admin/reels/media/{row['id']}/jpg", auth=auth)
        assert r.headers["content-type"] == "image/jpeg"
        assert c.get(f"/admin/reels/media/{row['id']}/fb").status_code == 401             # needs login
    get_settings.cache_clear()


def test_dark_mode_theming():
    from app.admin.theme import themed, theme_page
    css = ".a { background: #fff; color: #fff; border-bottom: 1px solid #eee; } .b{color:#667781}"
    out = themed(css)
    assert "background: var(--card)" in out and "color: #fff" in out and "var(--line)" in out
    assert "color:var(--muted)" in out
    assert themed("background-color: #ffe1e1; color-scheme: dark") == "background-color: var(--red-bg); color-scheme: dark"
    html = theme_page("<html><head></head><body><header>x</header></body></html>")
    assert "prefers-color-scheme: dark" in html and "themebtn" in html


def test_meta_helper_finds_business_owned_page():
    from app.admin import meta_page

    def handler(request: httpx.Request):
        p, q = request.url.path, dict(request.url.params)
        if p.endswith("/oauth/access_token"):
            return httpx.Response(200, json={"access_token": "LONGUSER"})
        if p.endswith("/me/accounts"):
            return httpx.Response(200, json={"data": []})                      # business-owned: not listed here
        if p.endswith("/me"):
            return httpx.Response(200, json={"id": "1", "name": "Owner"})
        if p.endswith("/debug_token") and q["input_token"] == "LONGUSER":
            return httpx.Response(200, json={"data": {"scopes": meta_page.NEEDED, "granular_scopes": [
                {"scope": "pages_manage_posts", "target_ids": ["555"]}, {"scope": "pages_show_list", "target_ids": ["555"]}]}})
        if p.endswith("/debug_token"):
            return httpx.Response(200, json={"data": {"expires_at": 0, "scopes": meta_page.NEEDED}})
        if p.endswith("/555"):
            return httpx.Response(200, json={"id": "555", "name": "Guruji", "access_token": "PT"})
        return httpx.Response(404)

    body = meta_page.MetaIn(app_id="123456", app_secret="abcdefghijk", user_token="x" * 30)
    out = meta_page.exchange(body, httpx.Client(transport=httpx.MockTransport(handler)))
    assert [(p["id"], p["token"], p["missing"]) for p in out["pages"]] == [("555", "PT", [])]
    assert out["account"] == "Owner" and out["missing_on_user"] == []


def test_forced_test_post_ignores_switch():
    s = _memory_with_reels()
    log = post_due(s, FakeMeta(), lambda u: b"v", datetime(2026, 12, 9, 19, 0, tzinfo=IST), limit=1, force=True)
    assert log == ["मेष: posted"] and s.reels_since(DAY)[1]["status"] == "ready"



class ExpiredMeta(FakeMeta):
    def post_facebook(self, video, caption, comment=None):
        raise PublishError("Facebook start: Error validating access token: The session has been invalidated", auth=True)


def test_expired_facebook_key_keeps_reels_waiting_and_alerts_once():
    s = _memory_with_reels()
    s.set_setting("posting_enabled", True)
    at = datetime(2026, 12, 9, 9, 5, tzinfo=IST)
    log = post_due(s, ExpiredMeta(), lambda u: b"v", at)
    assert log == ["मेष: waiting — Facebook connection expired"]
    post_due(s, ExpiredMeta(), lambda u: b"v", at + timedelta(hours=1))
    assert [a["kind"] for a in s.alerts()] == ["meta_token"]                 # told once, not every hour
    assert all(r["status"] == "ready" for r in s.reels_since(DAY))            # nothing given up
    # an old-style failure from before this fix is retried once the key works again
    s.reel_update(s.reels_since(DAY)[1]["id"], status="failed", error="Facebook start: Error validating access token")
    log = post_due(s, FakeMeta(), lambda u: b"v", at + timedelta(hours=2))
    assert log == ["मेष: posted", "वृषभ: posted"]


def test_auth_errors_are_recognised():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "Error validating access token: session invalidated",
                                                   "code": 190}})
    meta = Meta("p", "T0KEN123", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(PublishError) as e:
        meta.post_facebook(b"v", "c")
    assert e.value.auth
