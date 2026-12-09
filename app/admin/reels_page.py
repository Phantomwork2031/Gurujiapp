"""
/admin/reels   today's 12 rashifal reels: play them right here, download one
               or all, copy captions, and see if each was posted.
(The reels themselves are made by GitHub Actions — see reels/. The videos are
stored in a GitHub release; this page streams them through so they play on
phones instead of downloading as files.)
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.admin.auth import require_admin
from app.admin.layout import page
from app.config import get_settings

router = APIRouter(prefix="/admin/reels", dependencies=[Depends(require_admin)])
IST = ZoneInfo("Asia/Kolkata")

STATUS = {
    "needs_video": ("🎥 Needs video", "b-amber"),
    "ready": ("🕓 Waiting", "b-grey"), "posted": ("✅ Posted", "b-green"), "partial": ("⚠️ Half posted", "b-amber"),
    "failed": ("❌ Failed", "b-red"), "skipped": ("⏭ Not posted", "b-grey"),
}
_zip_cache: dict[str, tuple[float, bool]] = {}

EXTRA = """<style>
 .note { background: #fff; margin: 10px; border-radius: 12px; padding: 13px 14px; font-size: 14.5px; line-height: 1.6; }
 .daypick { display: flex; gap: 6px; overflow-x: auto; margin: 10px; scrollbar-width: none; }
 .daypick a { flex: none; padding: 7px 13px; border-radius: 16px; background: #fff; color: #3b4a54; text-decoration: none;
   font-size: 13.5px; font-weight: 600; } .daypick a.on { background: #00a884; color: #fff; }
 .all { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 0 10px 4px; }
 .all a { text-align: center; padding: 11px 6px; border-radius: 12px; background: #fff; color: #075e54; font-weight: 700;
   text-decoration: none; font-size: 14px; }
 .reel { display: flex; gap: 12px; background: #fff; margin: 8px 10px; border-radius: 14px; padding: 10px; }
 .thumb { position: relative; flex: none; width: 96px; height: 170px; border-radius: 10px; overflow: hidden; background: #e9edef;
   border: 0; padding: 0; cursor: pointer; }
 .thumb img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; display: block; }
 .thumb .nm { position: absolute; left: 0; right: 0; top: 22px; text-align: center; font-size: 19px;
   font-weight: 700; color: #54656f; }
 .thumb .pl { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); width: 42px; height: 42px;
   border-radius: 50%; background: rgba(0,0,0,.55); color: #fff; display: flex; align-items: center; justify-content: center;
   font-size: 17px; padding-left: 3px; box-sizing: border-box; margin-top: 12px; }
 .info { flex: 1; min-width: 0; display: flex; flex-direction: column; }
 .info .t { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-weight: 700; font-size: 17px; }
 .info .t .badge { margin: 0; }
 .info .when { font-size: 12.5px; color: #667781; margin-top: 2px; }
 .info .txt { margin-top: 6px; font-size: 14px; line-height: 1.5; color: #3b4a54; display: -webkit-box; -webkit-line-clamp: 4;
   -webkit-box-orient: vertical; overflow: hidden; }
 .info .err { margin-top: 6px; font-size: 12.5px; color: #b71c1c; background: #ffe1e1; border-radius: 8px; padding: 5px 8px; }
 .acts { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: auto; padding-top: 8px; }
 .acts a, .acts button { text-align: center; padding: 8px 4px; border-radius: 9px; font: inherit; font-size: 12.5px;
   font-weight: 600; border: 0; text-decoration: none; background: #e7f6f2; color: #075e54; cursor: pointer; }
 .acts button { background: #f5f6f6; color: #3b4a54; }
 .player { position: fixed; inset: 0; z-index: 20; background: rgba(0,0,0,.92); display: none; flex-direction: column;
   align-items: center; justify-content: center; gap: 12px; }
 .player.show { display: flex; }
 .player video { max-width: 100vw; max-height: calc(100vh - 130px); border-radius: 10px; background: #000; }
 .player .tabs2 { display: flex; gap: 8px; }
 .player .tabs2 button, .player .x { border: 0; border-radius: 18px; padding: 8px 14px; font: inherit; font-size: 14px;
   font-weight: 700; background: rgba(255,255,255,.15); color: #fff; cursor: pointer; }
 .player .tabs2 button.on { background: #00a884; }
 .player .x { position: absolute; top: 14px; right: 14px; }
 .toast { position: fixed; left: 50%; bottom: 86px; transform: translateX(-50%); background: #111b21; color: #fff;
   padding: 10px 16px; border-radius: 20px; font-size: 14.5px; opacity: 0; transition: .25s; pointer-events: none; z-index: 30; }
 .toast.show { opacity: .95; }
 .promo { background: #fff; margin: 8px 10px; border-radius: 14px; padding: 12px 14px; border-left: 5px solid #f5b400; }
 .promo .t { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-weight: 700; font-size: 17px; }
 .promo .say { margin-top: 8px; background: #f5f6f6; border-radius: 10px; padding: 9px 11px; font-size: 15px; line-height: 1.5; }
 .promo .steps { margin: 8px 0 0; padding-left: 20px; font-size: 13.5px; color: #54656f; line-height: 1.6; }
 .promo .pbtns { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 10px; }
 .promo .pbtns button { padding: 11px 6px; border-radius: 10px; border: 0; font: inherit; font-size: 14px; font-weight: 700;
   cursor: pointer; background: #e7f6f2; color: #075e54; }
 .promo .pbtns button.up { background: #00a884; color: #fff; }
 .promo .when { font-size: 12.5px; color: #667781; margin-top: 3px; font-weight: 400; }
 .sec2 { margin: 16px 12px 4px; font-size: 13px; font-weight: 700; color: #54656f; letter-spacing: .3px; }
</style>"""

SCRIPT = """<div class="player" id="player">
 <button class="x" onclick="closePlayer()">✕ Close</button>
 <video id="vid" controls playsinline preload="metadata"></video>
 <div class="tabs2"><button id="pfb" onclick="playWhich('fb')">Facebook version</button>
  <button id="pig" onclick="playWhich('ig')">Instagram version</button></div>
</div>
<div class="toast" id="toast"></div>
<script>
let current = null;
function play(id) { current = id; document.getElementById('player').classList.add('show'); playWhich('fb'); }
function playWhich(k) {
  const v = document.getElementById('vid');
  v.src = '/admin/reels/media/' + current + '/' + k; v.play().catch(() => {});
  document.getElementById('pfb').classList.toggle('on', k === 'fb');
  document.getElementById('pig').classList.toggle('on', k === 'ig');
}
function closePlayer() { const v = document.getElementById('vid'); v.pause(); v.removeAttribute('src'); v.load();
  document.getElementById('player').classList.remove('show'); }
document.addEventListener('keydown', e => { if (e.key === 'Escape') closePlayer(); });
async function copyText(text, msg) {
  try { await navigator.clipboard.writeText(text); }
  catch (_) { const t = document.createElement('textarea'); t.value = text; document.body.appendChild(t); t.select();
              document.execCommand('copy'); t.remove(); }
  const el = document.getElementById('toast'); el.textContent = msg; el.classList.add('show');
  setTimeout(() => el.classList.remove('show'), 2200);
}
function copyPrompt(btn) { copyText(JSON.parse(btn.dataset.prompt), '✅ Prompt copied — paste it in Gemini'); }
function pickVideo(id) { document.getElementById('file' + id).click(); }
async function upload(id, input) {
  const f = input.files[0]; if (!f) return;
  if (f.size > 80 * 1024 * 1024) { alert('This video is too big (max 80 MB).'); return; }
  const btn = document.getElementById('up' + id); btn.disabled = true; btn.textContent = 'Uploading… 0%';
  const xhr = new XMLHttpRequest();
  xhr.open('PUT', '/admin/reels/' + id + '/video');
  xhr.setRequestHeader('Content-Type', f.type || 'video/mp4');
  xhr.upload.onprogress = e => { if (e.lengthComputable) btn.textContent = 'Uploading… ' + Math.round(100 * e.loaded / e.total) + '%'; };
  xhr.onload = () => { if (xhr.status === 200) location.reload();
    else { btn.disabled = false; btn.textContent = '⬆️ Upload video';
           let m = 'Upload failed'; try { m = JSON.parse(xhr.responseText).detail || m; } catch (_) {} alert(m); } };
  xhr.onerror = () => { btn.disabled = false; btn.textContent = '⬆️ Upload video'; alert('Check your internet and try again'); };
  xhr.send(f);
}
async function copyCap(btn) {
  const text = JSON.parse(btn.dataset.cap);
  try { await navigator.clipboard.writeText(text); }
  catch (_) { const t = document.createElement('textarea'); t.value = text; document.body.appendChild(t); t.select();
              document.execCommand('copy'); t.remove(); }
  const el = document.getElementById('toast'); el.textContent = '✅ Caption copied'; el.classList.add('show');
  setTimeout(() => el.classList.remove('show'), 1800);
}
</script>"""


def _svc(request: Request):
    svc = getattr(request.app.state, "chat", None)
    if svc is None:
        raise HTTPException(503, "Not ready")
    return svc


def _time(dt) -> str:
    if not dt:
        return ""
    return dt.astimezone(IST).strftime("%I:%M %p").lstrip("0")


def thumb_url(video_fb: str) -> str:
    return video_fb.replace("-facebook.mp4", ".jpg")


def zip_urls(video_fb: str, day) -> tuple[str, str]:
    base = video_fb.rsplit("/", 1)[0]
    return f"{base}/reels-{day.isoformat()}-facebook.zip", f"{base}/reels-{day.isoformat()}-instagram.zip"


def _exists(url: str) -> bool:
    if not url.startswith("https://github.com/"):
        return False
    hit = _zip_cache.get(url)
    if hit and time.monotonic() - hit[0] < 600:
        return hit[1]
    try:
        ok = httpx.head(url, follow_redirects=True, timeout=4).status_code == 200
    except httpx.HTTPError:
        ok = False
    _zip_cache[url] = (time.monotonic(), ok)
    return ok


def _card(r: dict) -> str:
    label, cls = STATUS.get(r["status"], (r["status"], "b-grey"))
    when = f"Posted {_time(r['posted_at'])}" if r.get("posted_at") else f"Posts at {_time(r['post_at'])}"
    where = " · ".join(x for x in ("Facebook ✓" if r.get("fb_id") else "", "Instagram ✓" if r.get("ig_id") else "") if x)
    err = f'<div class="err">{escape(r["error"])}</div>' if r.get("error") else ""
    cap_fb = escape(json.dumps(r.get("caption_fb") or ""), quote=True)
    cap_ig = escape(json.dumps(r.get("caption_ig") or ""), quote=True)
    rid = r["id"]
    return f"""<div class="reel">
 <button class="thumb" onclick="play({rid})" aria-label="Play {escape(r["name_hi"])}">
  <span class="nm">{escape(r["name_hi"])}</span>
  <img src="/admin/reels/media/{rid}/jpg" alt="" loading="lazy" onerror="this.remove()"><span class="pl">▶</span></button>
 <div class="info">
  <div class="t">{escape(r["name_hi"])} <span class="badge {cls}">{label}</span></div>
  <div class="when">{when}{' · ' + where if where else ''}</div>
  <div class="txt">{escape(r["text"])}</div>{err}
  <div class="acts">
   <a href="/admin/reels/media/{rid}/fb?dl=1">⬇️ Facebook</a><a href="/admin/reels/media/{rid}/ig?dl=1">⬇️ Instagram</a>
   <button data-cap="{cap_fb}" onclick="copyCap(this)">📋 FB caption</button>
   <button data-cap="{cap_ig}" onclick="copyCap(this)">📋 IG caption</button>
  </div>
 </div></div>"""


def _promo_card(r: dict) -> str:
    rid = r["id"]
    label, cls = STATUS.get(r["status"], (r["status"], "b-grey"))
    prompt = escape(json.dumps(r.get("prompt") or ""), quote=True)
    when = f"Posted {_time(r['posted_at'])}" if r.get("posted_at") else f"Posts at {_time(r['post_at'])}"
    who = "her" if r["rashi"] == 12 else "Guruji's"
    has_video = bool(r.get("video_fb"))
    play = (f'<button onclick="play({rid})">▶️ Watch</button>' if has_video else "")
    return f"""<div class="promo"><div class="t">{escape(r["name_hi"])} <span class="badge {cls}">{label}</span></div>
 <div class="when">{when}</div>
 <div class="say">🗣️ {escape(r["text"])}</div>
 {"" if has_video else f'<ol class="steps"><li>Tap <b>Copy Veo prompt</b></li><li>Gemini app → <b>Video</b> → attach {who} photo → paste → send</li><li>Download the video, then tap <b>Upload video</b></li></ol>'}
 {f'<div class="err" style="margin-top:6px;font-size:12.5px;color:#b71c1c">{escape(r["error"])}</div>' if r.get("error") else ""}
 <div class="pbtns">
  <button data-prompt="{prompt}" onclick="copyPrompt(this)">📋 Copy Veo prompt</button>
  <button class="up" id="up{rid}" onclick="pickVideo({rid})">{"🔁 Replace video" if has_video else "⬆️ Upload video"}</button>
  {play}
  {f'<a class="dl" href="/admin/reels/media/{rid}/fb?dl=1" style="text-align:center;padding:11px 6px;border-radius:10px;background:#f5f6f6;color:#3b4a54;font-weight:700;text-decoration:none;font-size:14px">⬇️ Download</a>' if has_video else ""}
 </div>
 <input type="file" id="file{rid}" accept="video/mp4,video/quicktime,video/*" style="display:none" onchange="upload({rid}, this)">
</div>"""


def build_reels(svc, day_str: str | None, check_zip=_exists) -> str:
    store = svc.store
    today = datetime.now(IST).date()
    rows = store.reels_since(today - timedelta(days=6)) if hasattr(store, "reels_since") else []
    days = sorted({r["day"] for r in rows}, reverse=True)
    try:
        chosen = datetime.strptime(day_str, "%Y-%m-%d").date() if day_str else (days[0] if days else today)
    except ValueError:
        chosen = days[0] if days else today
    auto = svc.settings().get("posting_enabled", False)
    repo = get_settings().reels_repo
    note = ("🟢 Auto-posting is <b>ON</b> — one reel every hour from 6 AM." if auto else
            "⚪ Auto-posting is <b>OFF</b>. Tap a reel to watch it; download and post it yourself, "
            "or switch auto-posting on in ⚙️ Settings.")
    parts = [f'<div class="note">{note}</div>']
    if days:
        parts.append('<div class="daypick">' + "".join(
            f'<a class="{"on" if d == chosen else ""}" href="/admin/reels?day={d.isoformat()}">'
            f'{"Today" if d == today else d.strftime("%a %d %b")}</a>' for d in days) + "</div>")
    todays = [r for r in rows if r["day"] == chosen]
    promos = [r for r in todays if r["rashi"] >= 12]
    todays = [r for r in todays if r["rashi"] < 12]
    if promos:
        promo_on = svc.settings().get("promo_enabled", False)
        parts.append('<div class="sec2">📣 PROMO REELS · MADE IN GEMINI'
                     + ("" if promo_on else " · auto-post OFF") + '</div>')
        parts.append("".join(_promo_card(r) for r in promos))
        if todays:
            parts.append('<div class="sec2">🔮 RASHIFAL</div>')
    if todays:
        first = todays[0].get("video_fb") or ""
        if first:
            zfb, zig = zip_urls(first, chosen)
            if check_zip(zfb):
                parts.append(f'<div class="all"><a href="{escape(zfb)}">⬇️ All 12 · Facebook</a>'
                             f'<a href="{escape(zig)}">⬇️ All 12 · Instagram</a></div>')
        parts.append("".join(_card(r) for r in todays))
    elif not promos:
        parts.append(f"""<div class="note">No reels for {chosen.strftime("%d %b")} yet.<br><br>
They're made every morning at about <b>4:45 AM</b> by GitHub (free), and appear here.
To make some right now: open <a href="https://github.com/{escape(repo)}/actions/workflows/reels-daily.yml" target="_blank">
GitHub → Actions → reels-daily</a> → <b>Run workflow</b>.</div>""")
    parts.append(SCRIPT)
    return page("Reels", "<b>🎬 Reels</b>", "".join(parts), "reels", store, EXTRA)


@router.get("", response_class=HTMLResponse)
async def reels_page(request: Request, day: str | None = None) -> str:
    return await run_in_threadpool(build_reels, _svc(request), day)


MAX_UPLOAD = 80 * 1024 * 1024


@router.put("/{reel_id}/video")
async def upload_video(reel_id: int, request: Request) -> dict:
    """The owner uploads the promo video they made in the Gemini app."""
    store = _svc(request).store
    row = await run_in_threadpool(store.reel, reel_id)
    if not row or row["rashi"] < 12:
        raise HTTPException(404, "Not a promo reel")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "This video is too big (max 80 MB)")
    if len(data) < 10_000 or data[4:8] != b"ftyp":
        raise HTTPException(400, "That doesn't look like an MP4 video — download it from Gemini again and retry")
    await run_in_threadpool(store.reel_video_put, reel_id, bytes(data))
    return {"ok": True, "size": len(data)}


def _ranged(data: bytes, range_header: str | None, media_type: str, filename: str | None):
    from fastapi.responses import Response
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600"}
    if filename:
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    size = len(data)
    if range_header and range_header.startswith("bytes="):
        start_s, _, end_s = range_header[6:].split(",")[0].partition("-")
        try:
            start = int(start_s) if start_s else max(0, size - int(end_s))
            end = min(int(end_s), size - 1) if (end_s and start_s) else size - 1
        except ValueError:
            start, end = 0, size - 1
        if start >= size or start > end:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return Response(data[start:end + 1], status_code=206, media_type=media_type, headers=headers)
    return Response(data, media_type=media_type, headers=headers)


@router.get("/media/{reel_id}/{kind}")
async def media(reel_id: int, kind: str, request: Request, dl: int = 0):
    """Stream a reel video (fb/ig) or its thumbnail (jpg) from GitHub or the database, with seeking support."""
    if kind not in ("fb", "ig", "jpg"):
        raise HTTPException(404)
    row = await run_in_threadpool(_svc(request).store.reel, reel_id)
    if not row:
        raise HTTPException(404)
    if (row.get("video_fb") or "").startswith("db:"):
        if kind == "jpg":
            raise HTTPException(404)
        data = await run_in_threadpool(_svc(request).store.reel_video_get, reel_id)
        if not data:
            raise HTTPException(404)
        name = f"promo-{row['day']}-{'host' if row['rashi'] == 12 else 'guruji'}.mp4" if dl else None
        return _ranged(data, request.headers.get("range"), "video/mp4", name)
    url = thumb_url(row["video_fb"] or "") if kind == "jpg" else row["video_fb" if kind == "fb" else "video_ig"]
    if not url or not url.startswith("https://github.com/"):
        raise HTTPException(404)
    client = httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(30, read=60))
    headers = {"Range": request.headers["range"]} if "range" in request.headers else {}
    upstream = await client.send(client.build_request("GET", url, headers=headers), stream=True)
    if upstream.status_code not in (200, 206):
        await upstream.aclose()
        await client.aclose()
        raise HTTPException(404, "Not found")
    out = {k: upstream.headers[k] for k in ("content-length", "content-range") if k in upstream.headers}
    out["Accept-Ranges"] = "bytes"
    out["Cache-Control"] = "private, max-age=86400"
    if dl:
        out["Content-Disposition"] = f'attachment; filename="{url.rsplit("/", 1)[-1]}"'

    async def close():
        await upstream.aclose()
        await client.aclose()
    return StreamingResponse(upstream.aiter_raw(), status_code=upstream.status_code,
                             media_type="image/jpeg" if kind == "jpg" else "video/mp4", headers=out,
                             background=BackgroundTask(close))
