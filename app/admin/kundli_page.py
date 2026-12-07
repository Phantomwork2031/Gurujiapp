"""
Private page: /admin/kundli

Lets the owner type a birth date, time and place and see the computed kundli,
to check the Stage 1 engine without any coding. Password-protected.
"""

from datetime import datetime
from html import escape

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from app.admin.auth import require_admin
from app.kundli import GeocoderUnavailable, PlaceNotFound, make_kundli
from app.kundli.constants import PLANET_HINDI

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])

PAGE = """<!doctype html>
<html lang="hi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>कुंडली जाँच — AI Guruji</title>
<style>
 body {{ font-family: system-ui, "Noto Sans Devanagari", sans-serif; margin: 0; background: #f4efe6; color: #222; }}
 header {{ background: #075e54; color: #fff; padding: 14px 16px; font-size: 18px; }}
 main {{ max-width: 720px; margin: 0 auto; padding: 16px; }}
 form {{ background: #fff; padding: 16px; border-radius: 12px; display: grid; gap: 10px; }}
 label {{ font-size: 15px; }}
 input {{ width: 100%; padding: 10px; font-size: 17px; border: 1px solid #ccc; border-radius: 8px; box-sizing: border-box; }}
 button {{ background: #25d366; color: #fff; border: 0; padding: 12px; font-size: 18px; border-radius: 8px; }}
 table {{ width: 100%; border-collapse: collapse; background: #fff; margin-top: 14px; border-radius: 12px; overflow: hidden; }}
 th, td {{ padding: 8px; border-bottom: 1px solid #eee; text-align: left; font-size: 15px; }}
 th {{ background: #dcf8c6; }}
 .box {{ background: #fff; padding: 12px 16px; border-radius: 12px; margin-top: 14px; line-height: 1.6; }}
 .err {{ background: #ffe1e1; }}
 small {{ color: #666; }}
</style></head><body>
<header><a href="/admin" style="color:inherit;text-decoration:none;margin-right:10px">←</a>🔮 कुंडली जाँच (सिर्फ़ आपके लिए)</header>
<main>
<form method="get">
 <label>जन्म तिथि <small>(जैसे 15-08-1990)</small><input name="date" value="{date}" required></label>
 <label>जन्म समय <small>(जैसे 06:30 या 6:30 PM — पता न हो तो खाली छोड़ें)</small><input name="time" value="{time}"></label>
 <label>जन्म स्थान <small>(जैसे Varanasi)</small><input name="place" value="{place}" required></label>
 <button type="submit">कुंडली बनाओ</button>
</form>
{result}
</main></body></html>"""


def _render_result(date_text: str, time_text: str, place_text: str) -> str:
    try:
        chart, place = make_kundli(date_text, time_text or None, place_text)
    except PlaceNotFound:
        return '<div class="box err">यह जगह नहीं मिली। ज़िले या शहर का नाम लिखकर देखें।</div>'
    except GeocoderUnavailable as exc:
        return f'<div class="box err">जगह खोजने वाली सेवा अभी उपलब्ध नहीं: {escape(str(exc))}</div>'
    except ValueError as exc:
        return f'<div class="box err">{escape(str(exc))}</div>'

    f = chart.to_dict(on=datetime.now(chart.birth_utc.tzinfo))
    cd = f["current_dasha"]
    lagna = f["lagna"]
    rows = "".join(
        f"<tr><td>{PLANET_HINDI[p['name']]}</td><td>{p['rashi_hi']}</td><td>{p['degree']}</td>"
        f"<td>{p['nakshatra_hi']} ({p['pada']})</td><td>{p['house'] or '—'}</td>"
        f"<td>{'वक्री' if p['retrograde'] else ''}</td></tr>"
        for p in f["planets"]
    )
    warnings = "".join(f"<div>⚠️ {escape(w)}</div>" for w in f["warnings"])
    return f"""
<div class="box">
 <b>स्थान:</b> {escape(place.display_name)}<br>
 <small>{place.latitude:.4f}, {place.longitude:.4f} · {escape(place.tz_name)} · अयनांश (लाहिड़ी) {f['ayanamsa_lahiri']}°</small><br>
 <b>लग्न:</b> {(lagna['rashi_hi'] + ' ' + lagna['degree']) if lagna else 'समय के बिना नहीं'}<br>
 <b>राशि:</b> {f['moon_rashi_hi']} &nbsp; <b>नक्षत्र:</b> {f['nakshatra_hi']} (चरण {f['nakshatra_pada']})<br>
 <b>अभी की दशा:</b> {PLANET_HINDI[cd['mahadasha']]} महादशा ({cd['md_start']} से {cd['md_end']}),
 {PLANET_HINDI[cd['antardasha']]} अंतर्दशा ({cd['ad_start']} से {cd['ad_end']})
 {warnings}
</div>
<table><tr><th>ग्रह</th><th>राशि</th><th>अंश</th><th>नक्षत्र (चरण)</th><th>भाव</th><th></th></tr>{rows}</table>"""


@router.get("/kundli", response_class=HTMLResponse)
def kundli_page(date: str = "", time: str = "", place: str = "") -> str:
    result = _render_result(date, time, place) if date and place else ""
    return PAGE.format(date=escape(date), time=escape(time), place=escape(place), result=result)
