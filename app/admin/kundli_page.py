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
from app.admin.theme import theme_page
from app.kundli import GeocoderUnavailable, PlaceNotFound, make_kundli

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kundli check — AI Guruji</title>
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
<header><a href="/admin" style="color:inherit;text-decoration:none;margin-right:10px">←</a>🔮 Kundli check (owner only)</header>
<main>
<form method="get">
 <label>Birth date <small>(e.g. 15-08-1990)</small><input name="date" value="{date}" required></label>
 <label>Birth time <small>(e.g. 06:30 or 6:30 PM — leave empty if unknown)</small><input name="time" value="{time}"></label>
 <label>Birth place <small>(e.g. Varanasi)</small><input name="place" value="{place}" required></label>
 <button type="submit">Make kundli</button>
</form>
{result}
</main></body></html>"""


def _render_result(date_text: str, time_text: str, place_text: str) -> str:
    try:
        chart, place = make_kundli(date_text, time_text or None, place_text)
    except PlaceNotFound:
        return '<div class="box err">Place not found. Try the district or city name.</div>'
    except GeocoderUnavailable as exc:
        return f'<div class="box err">The place-search service is not available right now: {escape(str(exc))}</div>'
    except ValueError as exc:
        return f'<div class="box err">{escape(str(exc))}</div>'

    f = chart.to_dict(on=datetime.now(chart.birth_utc.tzinfo))
    cd = f["current_dasha"]
    lagna = f["lagna"]
    rows = "".join(
        f"<tr><td>{p['name']}</td><td>{p['rashi']}</td><td>{p['degree']}</td>"
        f"<td>{p['nakshatra']} ({p['pada']})</td><td>{p['house'] or '—'}</td>"
        f"<td>{'retrograde' if p['retrograde'] else ''}</td></tr>"
        for p in f["planets"]
    )
    warnings = "".join(f"<div>⚠️ {escape(w)}</div>" for w in f["warnings"])
    return f"""
<div class="box">
 <b>Place:</b> {escape(place.display_name)}<br>
 <small>{place.latitude:.4f}, {place.longitude:.4f} · {escape(place.tz_name)} · Ayanamsa (Lahiri) {f['ayanamsa_lahiri']}°</small><br>
 <b>Ascendant (Lagna):</b> {(lagna['rashi'] + ' ' + lagna['degree']) if lagna else 'needs birth time'}<br>
 <b>Moon sign (Rashi):</b> {f['moon_rashi']} &nbsp; <b>Nakshatra:</b> {f['nakshatra']} (pada {f['nakshatra_pada']})<br>
 <b>Current dasha:</b> {cd['mahadasha']} mahadasha ({cd['md_start']} to {cd['md_end']}),
 {cd['antardasha']} antardasha ({cd['ad_start']} to {cd['ad_end']})
 {warnings}
</div>
<table><tr><th>Planet</th><th>Sign</th><th>Degree</th><th>Nakshatra (pada)</th><th>House</th><th></th></tr>{rows}</table>"""


@router.get("/kundli", response_class=HTMLResponse)
def kundli_page(date: str = "", time: str = "", place: str = "") -> str:
    result = _render_result(date, time, place) if date and place else ""
    return theme_page(PAGE.format(date=escape(date), time=escape(time), place=escape(place), result=result))
