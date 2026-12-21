"""
Shared look for the owner's control panel: the bottom tab bar (like an app)
and a few small helpers used by every admin page.
"""

from __future__ import annotations

from html import escape

from app.admin.chats_page import STYLE
from app.admin.theme import theme_page

TABS = [
    ("home", "/admin", "🏠", "Home"),
    ("chats", "/admin/chats", "💬", "Chats"),
    ("payments", "/admin/payments", "💰", "Payments"),
    ("reels", "/admin/reels", "🎬", "Reels"),
    ("alerts", "/admin/alerts", "⚠️", "Alerts"),
    ("settings", "/admin/settings", "⚙️", "Settings"),
]

NAV_STYLE = """<style>
 body.tabs { padding-bottom: 74px; }
 nav.tabbar { position: fixed; bottom: 0; left: 0; right: 0; z-index: 5; display: flex; background: #fff;
   border-top: 1px solid #dde1e3; padding-bottom: env(safe-area-inset-bottom); }
 nav.tabbar a { flex: 1; min-width: 0; text-align: center; padding: 7px 0 8px; color: #54656f; text-decoration: none;
   font-size: 11.5px; font-weight: 600; position: relative; }
 nav.tabbar a .i { display: block; font-size: 21px; line-height: 1.25; }
 nav.tabbar a.on { color: #075e54; }
 nav.tabbar a.on::before { content: ""; position: absolute; top: 0; left: 22%; right: 22%; height: 3px;
   background: #00a884; border-radius: 0 0 3px 3px; }
 nav.tabbar .dot { position: absolute; top: 3px; left: 54%; background: #e53935; color: #fff; font-size: 10.5px;
   min-width: 17px; height: 17px; line-height: 17px; border-radius: 9px; padding: 0 4px; box-sizing: border-box; }
 .sec { margin: 16px 12px 6px; font-size: 13px; font-weight: 700; color: #54656f; letter-spacing: .3px; }
 .tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 0 10px; }
 .tile { background: #fff; border-radius: 12px; padding: 11px 10px; }
 .tile .n { font-size: 22px; font-weight: 700; color: #111b21; }
 .tile .l { font-size: 12.5px; color: #667781; margin-top: 2px; }
 .todo { display: flex; align-items: center; gap: 10px; background: #fff; margin: 6px 10px; padding: 13px 14px;
   border-radius: 12px; color: inherit; text-decoration: none; font-size: 15.5px; }
 .todo b { margin-left: auto; font-size: 17px; }
 .todo.hot { background: #fff4e5; } .todo.red { background: #ffe1e1; color: #8e0000; }
 .allgood { background: #d9fdd3; color: #0b6b3a; margin: 6px 10px; padding: 13px 14px; border-radius: 12px; font-size: 15px; }
 .off { background: #b71c1c; color: #fff; margin: 10px; padding: 13px 14px; border-radius: 12px; font-size: 15.5px;
   display: block; text-decoration: none; }
 table.days { width: calc(100% - 20px); margin: 0 10px; border-collapse: collapse; background: #fff; border-radius: 12px;
   overflow: hidden; font-size: 13.5px; }
 table.days td, table.days th { padding: 7px 8px; text-align: left; border-bottom: 1px solid #f0f2f5; }
 table.days th { color: #667781; font-weight: 600; font-size: 12px; }
 .bar-bg { background: #e9edef; height: 8px; border-radius: 4px; min-width: 40px; }
 .bar-fg { background: #00a884; height: 8px; border-radius: 4px; }
 .links { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 0 10px 14px; }
 .links a { background: #fff; border-radius: 12px; padding: 12px; color: #075e54; text-decoration: none; font-weight: 600;
   font-size: 14.5px; text-align: center; }
 header .out { font-size: 13.5px; background: rgba(255,255,255,.18); padding: 6px 10px; border-radius: 8px; }
</style>"""


def nav(active: str, counts: dict | None = None) -> str:
    counts = counts or {}
    items = []
    for key, href, icon, label in TABS:
        n = counts.get(key) or 0
        dot = f'<span class="dot">{n if n < 100 else "99+"}</span>' if n else ""
        items.append(f'<a href="{href}" class="{"on" if key == active else ""}"><span class="i">{icon}</span>'
                     f'{label}{dot}</a>')
    return f'<nav class="tabbar">{"".join(items)}</nav>'


def badge_counts(store) -> dict:
    """Little red numbers on the tab bar: payments to check and open alerts."""
    try:
        claimed = len(store.payments(statuses=("claimed",)))
        try:
            claimed += len(store.orders(("claimed",)))
        except Exception:  # noqa: BLE001
            pass
        alerts = sum(1 for a in store.alerts() if a["kind"] != "payment")
    except Exception:  # noqa: BLE001 — never break a page over a badge
        return {}
    return {"payments": claimed, "alerts": alerts}


def page(title: str, header: str, body: str, active: str, store=None, extra_head: str = "") -> str:
    counts = badge_counts(store) if store is not None else {}
    return theme_page(f'<!doctype html><html lang="en"><head>{STYLE}{NAV_STYLE}{extra_head}<title>{escape(title)}</title>'
                      f'</head><body class="tabs"><header>{header}</header><main class="page">{body}</main>'
                      f'{nav(active, counts)}</body></html>')


def rupees_text(paise: int) -> str:
    r = paise / 100
    return f"₹{r:,.0f}" if r == int(r) else f"₹{r:,.2f}"
