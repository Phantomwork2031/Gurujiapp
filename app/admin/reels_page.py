"""
/admin/reels   today's 12 rashifal reels: watch, download, copy caption,
               and whether each one was posted to Facebook / Instagram.
(The reels themselves are made by GitHub Actions — see reels/.)
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from app.admin.auth import require_admin
from app.admin.layout import page
from app.config import get_settings

router = APIRouter(prefix="/admin/reels", dependencies=[Depends(require_admin)])
IST = ZoneInfo("Asia/Kolkata")

STATUS = {
    "ready": ("🕓 Waiting", "b-grey"), "posted": ("✅ Posted", "b-green"), "partial": ("⚠️ Half posted", "b-amber"),
    "failed": ("❌ Failed", "b-red"), "skipped": ("⏭ Not posted", "b-grey"),
}

EXTRA = """<style>
 .reel { background: #fff; margin: 8px 10px; border-radius: 12px; padding: 12px 14px; }
 .reel .t { display: flex; align-items: center; gap: 8px; font-weight: 700; font-size: 16.5px; }
 .reel .t .when { margin-left: auto; font-weight: 400; font-size: 13px; color: #667781; }
 .reel .txt { margin-top: 7px; font-size: 15px; line-height: 1.55; color: #3b4a54; }
 .reel .meta { margin-top: 6px; font-size: 12.5px; color: #667781; }
 .reel .err { margin-top: 6px; font-size: 13px; color: #b71c1c; background: #ffe1e1; border-radius: 8px; padding: 6px 9px; }
 .reel .acts { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; margin-top: 10px; }
 .reel .acts a, .reel .acts button { text-align: center; padding: 9px 6px; border-radius: 10px; font: inherit; font-size: 13.5px;
   font-weight: 600; border: 0; text-decoration: none; background: #e7f6f2; color: #075e54; }
 .reel .acts button { background: #eef0f2; color: #3b4a54; }
 .note { background: #fff; margin: 10px; border-radius: 12px; padding: 13px 14px; font-size: 14.5px; line-height: 1.6; }
 .daypick { display: flex; gap: 6px; overflow-x: auto; margin: 10px; }
 .daypick a { flex: none; padding: 7px 12px; border-radius: 16px; background: #fff; color: #3b4a54; text-decoration: none;
   font-size: 13.5px; font-weight: 600; } .daypick a.on { background: #00a884; color: #fff; }
 .toast { position: fixed; left: 50%; bottom: 86px; transform: translateX(-50%); background: #111b21; color: #fff;
   padding: 10px 16px; border-radius: 20px; font-size: 14.5px; opacity: 0; transition: .25s; pointer-events: none; z-index: 9; }
 .toast.show { opacity: .93; }
</style>
<script>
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


def _card(r: dict) -> str:
    label, cls = STATUS.get(r["status"], (r["status"], "b-grey"))
    when = f"posted {_time(r['posted_at'])}" if r.get("posted_at") else f"posts at {_time(r['post_at'])}"
    where = " · ".join(x for x in ("Facebook ✓" if r.get("fb_id") else "", "Instagram ✓" if r.get("ig_id") else "") if x)
    err = f'<div class="err">{escape(r["error"])}</div>' if r.get("error") else ""
    src = "written by AI" if (r.get("source") or "").startswith("ai") else "ready-made line (AI was busy)"
    cap_fb = escape(json.dumps(r.get("caption_fb") or ""), quote=True)
    cap_ig = escape(json.dumps(r.get("caption_ig") or ""), quote=True)
    return f"""<div class="reel"><div class="t">{escape(r["name_hi"])} <span class="badge {cls}">{label}</span>
 <span class="when">{when}</span></div>
 <div class="txt">{escape(r["text"])}</div>
 <div class="meta">Lucky colour {escape(r.get("colour") or "")} · number {r.get("number") or ""} · {src}{' · ' + where if where else ''}</div>{err}
 <div class="acts">
  <a href="{escape(r["video_fb"] or "#")}" target="_blank">▶️ Facebook video</a>
  <a href="{escape(r["video_ig"] or "#")}" target="_blank">▶️ Instagram video</a>
  <button data-cap="{cap_fb}" onclick="copyCap(this)">📋 Facebook caption</button>
  <button data-cap="{cap_ig}" onclick="copyCap(this)">📋 Instagram caption</button>
 </div></div>"""


def build_reels(svc, day_str: str | None) -> str:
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
    parts = []
    parts.append(f'<div class="note">{"🟢 Auto-posting is <b>ON</b> — one reel every hour from 6 AM." if auto else "⚪ Auto-posting is <b>OFF</b>. Watch/download the videos below and post them yourself, or switch it on in ⚙️ Settings."}'
                 '</div>')
    if days:
        parts.append('<div class="daypick">' + "".join(
            f'<a class="{"on" if d == chosen else ""}" href="/admin/reels?day={d.isoformat()}">'
            f'{"Today" if d == today else d.strftime("%a %d %b")}</a>' for d in days) + "</div>")
    todays = [r for r in rows if r["day"] == chosen]
    if todays:
        parts.append("".join(_card(r) for r in todays))
    else:
        parts.append(f"""<div class="note">No reels for {chosen.strftime("%d %b")} yet.<br><br>
They're made every morning at about <b>4:45 AM</b> by GitHub (free), and appear here.
To make some right now: open <a href="https://github.com/{escape(repo)}/actions/workflows/reels-daily.yml" target="_blank">
GitHub → Actions → reels-daily</a> → <b>Run workflow</b>.</div>""")
    parts.append('<div class="toast" id="toast"></div>')
    return page("Reels", "<b>🎬 Rashifal reels</b>", "".join(parts), "reels", store, EXTRA)


@router.get("", response_class=HTMLResponse)
async def reels_page(request: Request, day: str | None = None) -> str:
    return await run_in_threadpool(build_reels, _svc(request), day)
