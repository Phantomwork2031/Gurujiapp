"""
Light / dark mode for the owner's control panel.

Every admin page's colours are rewritten to CSS variables by `themed()`
(background colours, text colours and borders are mapped separately, so white
text on a green button stays white). The variables have a light and a dark
set. Choice: follows the phone's setting ("Auto"), or the 🌓 button in the
header cycles Auto → Dark → Light (remembered on that device).
"""

from __future__ import annotations

import re

LIGHT = {
    "bg": "#f0f2f5", "card": "#ffffff", "soft": "#f5f6f6", "chip": "#e9edef", "text": "#111b21",
    "muted": "#667781", "muted2": "#54656f", "line": "#e2e6e9", "header": "#075e54", "link": "#075e54",
    "red": "#b71c1c", "red-bg": "#ffe1e1", "amber": "#8a5a00", "amber-bg": "#fff4e0", "green": "#0b6b3a",
    "green-bg": "#d9fdd3", "blue": "#0d47a1", "blue-bg": "#e3f2fd", "teal-bg": "#e7f6f2", "toggle-off": "#c4cdd2",
    "user-msg": "#d9fdd3",
}
DARK = {
    "bg": "#0b141a", "card": "#1b262d", "soft": "#233138", "chip": "#2a3942", "text": "#e9edef",
    "muted": "#8696a0", "muted2": "#aebac1", "line": "#2a3942", "header": "#1b262d", "link": "#4fd1b0",
    "red": "#ff8a80", "red-bg": "#43201f", "amber": "#ffd27a", "amber-bg": "#3a3015", "green": "#7ee2a8",
    "green-bg": "#12392a", "blue": "#90caf9", "blue-bg": "#122f47", "teal-bg": "#163a35", "toggle-off": "#3b4a54",
    "user-msg": "#005c4b",
}

BG = {"#fff": "card", "#ffffff": "card", "#f0f2f5": "bg", "#f5f6f6": "soft", "#eef0f2": "soft", "#e9edef": "chip",
      "#ffe1e1": "red-bg", "#fff1c2": "amber-bg", "#fff4e5": "amber-bg", "#fff5c4": "amber-bg", "#fffbea": "amber-bg",
      "#d9fdd3": "green-bg", "#e3f2fd": "blue-bg", "#e7f6f2": "teal-bg", "#075e54": "header", "#c4cdd2": "toggle-off",
      "#efeae2": "bg", "#f7f7f7": "soft", "#fafafa": "soft"}
FG = {"#111b21": "text", "#667781": "muted", "#8696a0": "muted", "#54656f": "muted2", "#3b4a54": "muted2",
      "#075e54": "link", "#b71c1c": "red", "#8e0000": "red", "#8a5a00": "amber", "#0b6b3a": "green", "#0d47a1": "blue",
      "#555": "muted", "#333": "text", "#444": "muted2", "#666": "muted"}
LINE = {"#e9edef": "line", "#dde1e3": "line", "#eee": "line", "#ddd": "line", "#f0f2f5": "line", "#d1d7db": "line",
        "#ccc": "line", "#c4cdd2": "line"}

_DECL = re.compile(r"(?<![\w-])(background-color|background|color|border(?:-top|-bottom|-left|-right)?|outline)"
                   r"(\s*:\s*)([^;}\"']+)")
_HEX = re.compile(r"#[0-9a-fA-F]{3,6}\b")


def _swap(prop: str, value: str) -> str:
    table = BG if prop.startswith("background") else FG if prop == "color" else LINE
    return _HEX.sub(lambda m: f"var(--{table[m.group(0).lower()]})" if m.group(0).lower() in table else m.group(0),
                    value)


def themed(html: str) -> str:
    """Rewrite fixed colours in styles (and inline style="...") to theme variables."""
    return _DECL.sub(lambda m: m.group(1) + m.group(2) + _swap(m.group(1), m.group(3)), html)


def _vars(d: dict) -> str:
    return ";".join(f"--{k}:{v}" for k, v in d.items())


HEAD = f"""<meta name="color-scheme" content="light dark">
<script>(function(){{try{{var t=localStorage.getItem('adminTheme')||'auto';
if(t!=='auto')document.documentElement.setAttribute('data-theme',t);}}catch(e){{}}}})();</script>
<style>
 :root {{ {_vars(LIGHT)}; color-scheme: light; }}
 :root[data-theme=dark] {{ {_vars(DARK)}; color-scheme: dark; }}
 @media (prefers-color-scheme: dark) {{ :root:not([data-theme=light]) {{ {_vars(DARK)}; color-scheme: dark; }} }}
 body {{ background: var(--bg) !important; color: var(--text); }}
 input, textarea, select {{ background: var(--card); color: var(--text); }}
 a {{ color: var(--link); }}
 .themebtn {{ border: 0; background: rgba(255,255,255,.16); color: #fff; font-size: 16px; border-radius: 9px;
   padding: 6px 9px; cursor: pointer; line-height: 1; }}
 @media (min-width: 760px) {{ body > header, body > main.page {{ max-width: 760px; margin-left: auto; margin-right: auto; }}
   body > header {{ border-radius: 0 0 14px 14px; }} }}
</style>"""

BUTTON = """<button class="themebtn" type="button" title="Light / dark" onclick="(function(b){
var o=['auto','dark','light'],c;try{c=localStorage.getItem('adminTheme')||'auto';}catch(e){c='auto';}
var n=o[(o.indexOf(c)+1)%3];try{localStorage.setItem('adminTheme',n);}catch(e){}
if(n==='auto')document.documentElement.removeAttribute('data-theme');else document.documentElement.setAttribute('data-theme',n);
b.textContent=n==='dark'?'🌙':n==='light'?'☀️':'🌓';})(this)">🌓</button>
<script>(function(){try{var t=localStorage.getItem('adminTheme')||'auto';var b=document.currentScript.previousElementSibling;
b.textContent=t==='dark'?'🌙':t==='light'?'☀️':'🌓';}catch(e){}})();</script>"""


def theme_page(html: str, button: bool = True) -> str:
    """Apply light/dark theming to a whole admin page."""
    html = themed(html)
    html = html.replace("<head>", "<head>" + HEAD, 1)
    if button and "</header>" in html:
        html = html.replace("</header>", BUTTON + "</header>", 1)
    return html
