"""
GBO -- Bullpen Report sheet (Jan 2027). services/bullpen_report.build() -> one
self-contained letter-size HTML sheet, same paper look as the Pitcher Report.
Pure string building, no Shiny or database.
"""

from html import escape

from pitch_type_config import get_pitch_color
from services.bullpen_log import MIN_RATE, call_text, side_labels
from visualizations.meeting_report_sheet import SHEET_CSS

SHEET_ID = "gbo-bullpen-sheet"
TINT_MIN = 3   # pitches to one spot before its box is shaded
CSS = SHEET_CSS + """
#gbo-bullpen-sheet{min-height:0;font-size:12px}
#gbo-bullpen-sheet table{font-size:12px}
#gbo-bullpen-sheet th{font-size:9.5px}
#gbo-bullpen-sheet td{padding:4px}
#gbo-bullpen-sheet .small{font-size:10px}
#gbo-bullpen-sheet .sec{margin-bottom:12px}
.gbo-sheet .calls{display:grid;grid-template-columns:34px repeat(5,1fr);gap:3px}
.gbo-sheet .calls i{font-style:normal;font-size:9.5px;color:var(--muted);text-align:center;line-height:1.15}
.gbo-sheet .calls .lv{align-self:center}
.gbo-sheet .calls div{border:1px solid var(--line);border-radius:3px;text-align:center;padding:4px 2px;min-height:46px;color:var(--ink)}
.gbo-sheet .calls .in{border:1.5px solid #6b747d}
.gbo-sheet .calls b{display:block;font-size:15px}
.gbo-sheet .calls span{font-size:9.5px;color:var(--muted)}
.gbo-sheet .ends{padding-left:37px;display:flex;justify-content:space-between;color:var(--muted);font-size:8.5px;margin-top:2px}
.gbo-sheet .plist{column-count:3;column-gap:14px;font-size:10.5px}
.gbo-sheet .plist div{break-inside:avoid;border-bottom:1px solid var(--line);padding:2px 0;color:var(--ink)}
@media screen and (max-width:700px){.gbo-sheet .plist{column-count:1;font-size:12px}}
"""


def _e(s):
    return escape(str(s)) if s is not None else ""


def _v(v, unit="", dp=0):
    return "—" if v is None else f"{v:.{dp}f}{unit}"


def _tiles(r):
    row = r["row"]
    cells = [(row["pitches"], "Pitches")]
    if row["scored"]:
        cells += [(f"{row['points']}/{row['possible']}", "Points"), (_v(row["exec_score"], "%"), "Execution"), (_v(row["hit"], "%"), "Hit spot")]
    if row["fb_max"] is not None:
        cells.append((_v(row["fb_max"], "", 1), "Top FB"))
    return '<div class="line">' + "".join(f"<div><b>{_e(v)}</b><span>{k}</span></div>" for v, k in cells) + "</div>"


def _types(r):
    ts, row = r["types"], r["row"]
    if not ts:
        return '<div class="small">No pitches charted.</div>'
    scored, velo = row["scored"], any(t["velo_n"] for t in ts)
    before, miss = any(t["before"] is not None for t in ts), any(t["miss_dir"] for t in ts)
    head = ["Pitch", "#"] + (["Execution"] if scored else []) + (["Before"] if scored and before else []) \
        + (["Hit spot", "2 / 1 / 0"] if scored else []) + (["Avg velo", "Top"] if velo else []) + (["Usual miss"] if miss else [])
    body = []
    for t in ts:
        cells = [f'<span class="sw" style="background:{get_pitch_color(t["name"])}"></span>{_e(t["name"])}', t["n"]]
        if scored:
            cells.append(f'<b>{_v(t["exec_score"], "%")}</b> <span class="small">({t["points"]}/{t["possible"]})</span>' if t["scored"] else "—")
            if before:
                cells.append(_v(t["before"], "%"))
            cells += [_v(t["hit"], "%"), f'{t["hits"]} / {t["close"]} / {t["off"]}' if t["scored"] else "—"]
        if velo:
            cells += [_v(t["velo"], "", 1), _v(t["velo_max"], "", 1)]
        if miss:
            cells.append(_e(t["miss_dir"]) or "—")
        body.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    note = "Before = his execution score on that pitch in earlier bullpens like this one." if scored and before else ""
    return f'<table><tr>{"".join(f"<th>{h}</th>" for h in head)}</tr>{"".join(body)}</table><div class="small">{note}</div>'


def _grid(r):
    if not r["grid"]:
        return '<div class="small">Shows up once pitches have a call and a 0, 1 or 2.</div>'
    out = ['<i></i>'] + [f"<i>{zone}</i>" for zone in (5, 4, 3, 2, 1)]   # from the mound
    for level, said in ((4, "Up"), (3, "Middle"), (2, "Knees"), (1, "Dirt")):
        out.append(f'<i class="lv">{level}<br>{said}</i>')
        for zone in (5, 4, 3, 2, 1):
            c = r["grid"].get((level, zone))
            inside = ' class="in"' if level > 1 and 1 < zone < 5 else ""
            tip = f'{level}{zone}: {_e(call_text(level, zone, r["throws"]))}'
            if c is None:
                out.append(f'<div{inside} title="{tip}"></div>')
                continue
            share = c["points"] / c["possible"]
            tint = f' style="background:rgba(30,138,76,{0.04 + 0.66 * share ** 1.5:.2f})"' if c["n"] >= TINT_MIN else ""
            out.append(f'<div{inside}{tint} title="{tip}"><b>{c["points"]} of {c["possible"]}</b><span>{c["n"]} pitch{"es" if c["n"] != 1 else ""}</span></div>')
    b, a = side_labels(r["throws"])
    return (f'<div class="calls">{"".join(out)}</div><div class="ends"><span>{a}</span><span>pitcher\'s view</span><span>{b}</span></div>'
            f'<div class="small">Big number = points earned out of the most possible (2 per pitch). Under it = how many pitches were called there. '
            f'Left number is the level, top number is the zone. Darker green = better, shaded at {TINT_MIN}+ pitches.</div>')


def _compare(r):
    if not r["compare"]:
        return '<div class="small">Fills in once he has an earlier bullpen with the same numbers.</div>'
    body = []
    for label, unit, dp, now, last, day, avg, n in r["compare"]:
        diff = round(now, dp) - round(last, dp)
        said = "same" if abs(diff) < 10 ** -dp / 2 else f"{diff:+.{dp}f}"
        body.append(f'<tr><td>{label}</td><td class="you">{_v(now, unit, dp)}</td><td>{_v(last, unit, dp)} <span class="small">({day.strftime("%b %-d")}, {said})</span></td>'
                    f'<td>{_v(avg, unit, dp)} <span class="small">({n})</span></td></tr>')
    return ('<table><tr><th></th><th>Today</th><th>Last</th><th>Average before</th></tr>' + "".join(body)
            + '</table><div class="small">( ) under average = how many earlier bullpens.</div>')


def _notes(text):
    return f'<div class="notes">{_e(text)}</div>' if text else '<div class="notes" style="padding-top:0">' + '<div class="ruled"></div>' * 3 + "</div>"


def _pitch_list(r):
    if not r["pitches"]:
        return ""
    rows = []
    for p in r["pitches"]:
        bits = " · ".join(x for x in (p["call"], _v(p["velo"], "", 1) if p["velo"] is not None else None, _e(p["result"]) if p["result"] else None) if x)
        rows.append(f'<div><b>{p["n"]}</b> {_e(p["type"])}{" · " + bits if bits else ""}</div>')
    return f'<div class="sec"><h2>Every pitch</h2><div class="plist">{"".join(rows)}</div></div>'


def render_sheet(r, team_name="Pitt State Baseball"):
    hand = {"R": "RHP", "L": "LHP"}.get(r["throws"], "P")
    focus = f' · Focus: {_e(r["focus"])}' if r["focus"] else ""
    return f"""
<div class="gbo-sheet" id="{SHEET_ID}"><style>{CSS}</style>
  <div class="top">
    <div><div class="kicker">{_e(team_name)} · Bullpen report</div>
      <h1>{_e(r["name"])} <span style="font-size:13px;color:#5d6670;font-weight:400">{hand}</span></h1>
      <div class="sub">{r["date"].strftime("%A, %b %-d, %Y")} · {_e(r["type"])}{focus}</div></div>
    {_tiles(r)}
  </div>
  <div class="sec"><h2>By pitch</h2>{_types(r)}</div>
  <div class="row sec">
    <div><h2>Execution by call</h2>{_grid(r)}</div>
    <div><h2>Compared to past bullpens</h2>{_compare(r)}</div>
  </div>
  <div class="row sec">
    <div class="went"><h2 style="color:#1e8a4c;border-color:#1e8a4c">What was good</h2>{_notes(r["went_well"])}</div>
    <div class="work"><h2>Next focus</h2>{_notes(r["next_focus"])}</div>
  </div>
  {_pitch_list(r)}
  <div class="foot">Execution score: 2 points for hitting the spot, 1 for close, 0 for not close, out of 2 per scored pitch.
    Hit spot = share of scored pitches given a 2. Percentages need {MIN_RATE} scored pitches.</div>
</div>"""
