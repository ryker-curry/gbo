"""
GBO -- Opponent hitter breakdown sheet (Dec 2026, Ryker). Renders
analytics/hitter_scouting.build() (+ catcher pop times) for Advance
Scouting's "Hitter breakdown" view: page 1 = their catchers + team-wide
setups, then one page per hitter. White paper, prints like the other
scouting sheets. Plain HTML/SVG -- render with ui.HTML().
"""

from datetime import date
from html import escape

from pitch_type_config import get_pitch_color
from strike_zone import ZONE_HALF_WIDTH, ZONE_BOTTOM, ZONE_TOP
from analytics.catcher_pop import QUICK_POP, SLOW_POP
from analytics.hitter_scouting import MIN_FOULS, LEAN_PCT
from visualizations.opponent_pitcher_sheet import CSS as _OPR_CSS, heat_svg
from analytics.hitter_scouting import COUNT_STATES, MIN_LA_FIT

CSS = _OPR_CSS.replace("<style>", "<style>\n.gbo-opr .verdict{font-weight:700;padding:5px 8px;border-left:4px solid #7a1f2b;background:#f3f5f7;margin:4px 0 6px}"
                       "\n.gbo-opr .plan{font-size:12px;font-weight:600;margin-bottom:4px}"
                       "\n.gbo-opr .mini td,.gbo-opr .mini th{padding:2px 4px}")
LINE, MUTED, INK = "#d6dbe0", "#5d6670", "#1b1f24"


def _e(s):
    return escape(str(s)) if s is not None else ""


def _p(v):
    return "—" if v is None else f"{v}%"


def _n(v, fmt="{:.2f}"):
    return "—" if v is None else fmt.format(v)


# ------------------------------------------------------------------ zone plot
def _marker(x, y, color, outcome, ab):
    if outcome == "Swing and Miss":
        return (f'<path d="M{x-4:.1f},{y-4:.1f}L{x+4:.1f},{y+4:.1f}M{x-4:.1f},{y+4:.1f}L{x+4:.1f},{y-4:.1f}" '
                f'stroke="{color}" stroke-width="2.2"/>')
    if outcome == "Foul":
        return f'<path d="M{x:.1f},{y-5:.1f}L{x+4.5:.1f},{y+3.5:.1f}L{x-4.5:.1f},{y+3.5:.1f}Z" fill="{color}"/>'
    if outcome == "In Play":
        hit = ab in ("1B", "2B", "3B", "HR")
        return (f'<rect x="{x-4:.1f}" y="{y-4:.1f}" width="8" height="8" fill="{color}" '
                f'stroke="{"#c0392b" if hit else "#fff"}" stroke-width="{2 if hit else 1}"/>')
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#fff" stroke="{color}" stroke-width="1.8"/>'


def zone_svg(points, side):
    """Catcher's view. points: (x, z, type, outcome, ab_outcome)."""
    W, H = 260, 280
    X0, X1, Z0, Z1 = -2.0, 2.0, 0.5, 4.5
    sx = lambda v: 10 + (v - X0) / (X1 - X0) * (W - 20)
    sz = lambda v: H - 24 - (v - Z0) / (Z1 - Z0) * (H - 34)
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" style="display:block;max-width:300px" role="img" aria-label="Where we pitched him">',
         f'<rect width="{W}" height="{H}" fill="#fff"/>']
    if side in ("R", "L"):
        bx = (sx(-2.0), sx(-1.25)) if side == "R" else (sx(1.25), sx(2.0))
        o.append(f'<rect x="{bx[0]:.1f}" y="10" width="{bx[1]-bx[0]:.1f}" height="{H-34}" fill="#f3f5f7"/>')
        o.append(f'<text x="{(bx[0]+bx[1])/2:.1f}" y="24" font-size="9" fill="{MUTED}" text-anchor="middle">{side}HH</text>')
    zx0, zx1 = sx(-ZONE_HALF_WIDTH), sx(ZONE_HALF_WIDTH)
    zt, zb = sz(ZONE_TOP), sz(ZONE_BOTTOM)
    o.append(f'<rect x="{zx0:.1f}" y="{zt:.1f}" width="{zx1-zx0:.1f}" height="{zb-zt:.1f}" fill="none" stroke="{INK}" stroke-width="1.5"/>')
    for k in (1, 2):
        x = zx0 + (zx1 - zx0) * k / 3
        y = zt + (zb - zt) * k / 3
        o.append(f'<line x1="{x:.1f}" y1="{zt:.1f}" x2="{x:.1f}" y2="{zb:.1f}" stroke="{LINE}"/>')
        o.append(f'<line x1="{zx0:.1f}" y1="{y:.1f}" x2="{zx1:.1f}" y2="{y:.1f}" stroke="{LINE}"/>')
    py = H - 14
    o.append(f'<path d="M{sx(-0.708):.1f},{py-6}L{sx(0.708):.1f},{py-6}L{sx(0.708):.1f},{py-2}L{sx(0):.1f},{py+3}L{sx(-0.708):.1f},{py-2}Z" fill="#fff" stroke="#aab2ba"/>')
    o.append(f'<text x="{W/2}" y="{H-1}" font-size="8.5" fill="{MUTED}" text-anchor="middle">catcher\'s view</text>')
    for x, z, t, outcome, ab in points:
        cx = min(max(sx(x), 6), W - 6)
        cy = min(max(sz(z), 6), H - 26)
        o.append(_marker(cx, cy, get_pitch_color(t), outcome, ab))
    o.append("</svg>")
    return "".join(o)


def _legend(types):
    sw = "".join(f'<span><span class="sw" style="background:{get_pitch_color(t)}"></span>{_e(t)}</span>' for t in types)
    shapes = ('<span>&#9675; take</span><span>&#10005; whiff</span><span>&#9650; foul</span>'
              '<span>&#9632; in play (red edge = hit)</span>')
    return f'<div class="legend">{sw}{shapes}</div>'


# ------------------------------------------------------------------ tables
def timing_table(rows):
    if not rows:
        return '<p class="muted">No fouls yet.</p>'
    body = "".join(
        f'<tr><td><span class="sw" style="background:{get_pitch_color(r["type"])}"></span>{_e(r["type"])}</td>'
        f'<td>{r["fouls"]}</td><td>{r["early"]}</td><td>{r["on_time"]}</td><td>{r["late"]}</td>'
        f'<td class="muted">{r["unknown"] or ""}</td><td class="l"><b>{_e(r["read"] or "—")}</b></td></tr>' for r in rows)
    return ('<table class="mini"><thead><tr><th>Pitch</th><th>Fouls</th><th>Early</th><th>On time</th><th>Late</th>'
            f'<th>No dir.</th><th class="l">Read</th></tr></thead><tbody>{body}</tbody></table>')


def decisions_table(rows):
    if not rows:
        return '<p class="muted">No pitches yet.</p>'
    body = []
    for r in rows:
        hits = " ({} H)".format(r["hits"]) if r["hits"] else ""
        body.append(f'<tr><td><span class="sw" style="background:{get_pitch_color(r["type"])}"></span>{_e(r["type"])}</td>'
                    f'<td>{r["n"]}</td><td>{_p(r["z_swing"])}</td><td>{_p(r["chase"])}</td><td>{_p(r["whiff"])}</td>'
                    f'<td>{_p(r["foul"])}</td><td>{r["in_play"]}{hits}</td><td>{_n(r["ev"], "{:.0f}")}</td></tr>')
    body = "".join(body)
    return ('<table class="mini"><thead><tr><th>Pitch</th><th>Seen</th><th>Z-Swing</th><th>Chase</th><th>Whiff</th>'
            f'<th>Foul</th><th>In play</th><th>EV</th></tr></thead><tbody>{body}</tbody></table>')


def setups_table(rows, limit=6, empty="Not enough back-to-back pitches yet."):
    rows = rows[:limit]
    if not rows:
        return f'<p class="muted">{empty}</p>'
    body = "".join(f'<tr><td class="l">{_e(r["after"])}</td><td class="l">{_e(r["then"])}</td>'
                   f'<td><b>{r["chased"]} of {r["n"]}</b></td><td>{_p(r["pct"])}</td></tr>' for r in rows)
    return ('<table class="mini"><thead><tr><th class="l">After</th><th class="l">Then (out of zone)</th>'
            f'<th>Chased</th><th>%</th></tr></thead><tbody>{body}</tbody></table>')


def plan_block(pl):
    if not pl or not pl.get("line"):
        return '<p class="muted">No plan yet -- write his one-line plan on the Advance Scouting report.</p>'
    out = f'<div class="plan">{_e(pl["line"])}</div><div class="verdict">{_e(pl["verdict"])}</div>'
    a, b = pl.get("after"), pl.get("before")
    if a and b:
        def row(lbl, s):
            return (f'<tr><td>{lbl}</td><td>{s["pa"]}</td><td>{s["ended_with"]}</td><td>{s["outs"]}</td>'
                    f'<td>{s["hits"]}</td><td>{s["k"]}</td><td>{_p(s["whiff"])}</td></tr>')
        out += ('<table class="mini"><thead><tr><th></th><th>PA</th><th>Ended w/ plan</th><th>Outs</th><th>Hits</th>'
                f'<th>K</th><th>Whiff</th></tr></thead><tbody>{row("Since " + pl["since"].strftime("%m/%d"), a)}'
                f'{row("Before", b)}</tbody></table>')
    return out


def seeing_block(s):
    if not s:
        return '<p class="muted">No pitches yet.</p>'
    lines = "".join(f"<li>{_e(x)}</li>" for x in s["lines"])
    a, b = s["recent"], s["before"]

    def row(lbl, d):
        return (f'<tr><td>{lbl}</td><td>{d["n"]}</td><td>{_p(d["z_swing"])}</td><td>{_p(d["chase"])}</td>'
                f'<td>{_p(d["whiff"])}</td><td>{_p(d["hard"])}</td></tr>')
    tbl = ('<table class="mini"><thead><tr><th></th><th>Pitches</th><th>Z-Swing</th><th>Chase</th><th>Whiff</th>'
           f'<th>95+ EV</th></tr></thead><tbody>{row("Last series", a)}{row("Before", b) if b else ""}</tbody></table>')
    return f"<ul>{lines}</ul>{tbl}"


def put_aways_block(rows):
    if not rows:
        return '<p class="muted">No outs recorded yet.</p>'
    return "<ul>" + "".join(f'<li>{_e(r["seq"])} &rarr; <b>{_e(r["result"])}</b>'
                            f'{" <span class=muted>(" + r["date"].strftime("%m/%d") + ")</span>" if r["date"] else ""}</li>'
                            for r in rows[-5:][::-1]) + "</ul>"


def catchers_table(cs, pitcher_ttp=None):
    if not cs:
        return ('<p class="muted">No pop times on their catchers yet. Time their throws (steal attempts and between-inning '
                'throwdowns) from AWRE video and import them with scripts/import_catcher_throws.py.</p>')
    body = []
    for c in cs:
        s = c["s"]
        by_model = f' <span class="muted small">{s["exch_model"]} by the model</span>' if s.get("exch_model") else ""
        body.append(f'<tr><td><b>{_e(c["name"])}</b></td><td><b>{_n(s["pop"])}</b> <span class="muted small">{_e(s["pop_from"])}</span></td>'
                    f'<td>{_n(s["best"])}</td><td>{_n(s["transfer"])}{by_model}</td><td>{_n(s["throw"])}</td>'
                    f'<td>{s["game_throws"]} / {s["throwdowns"]}</td><td>{s["caught"]} of {s["attempts"]}</td>'
                    f'<td class="l">{_e(s["read"] or "—")}</td></tr>')
    return ('<table class="mini"><thead><tr><th>Catcher</th><th>Pop to 2B</th><th>Best</th><th>Transfer</th><th>Throw</th>'
            '<th>Game / throwdowns</th><th>CS</th><th class="l">Read</th></tr></thead><tbody>' + "".join(body) + '</tbody></table>'
            f'<p class="muted small">Seconds. Pop = transfer (mitt to release) + throw (release to the bag), hand-timed throws only. Uses game throws when he has 2+, '
            f'otherwise throwdowns too. Read: {QUICK_POP:.2f} or quicker = strong, {SLOW_POP:.2f}+ = slow (rough guide). '
            'Add the pitcher\'s time to plate (Opponent Pitchers) -- about 3.3 s total is the line for an average runner.</p>')


def expected_block(h, psu=False):
    """Dec 18 2026 (Ryker): expected stats, staff only (h["expected"] is only set for staff)."""
    x = h.get("expected")
    if not x or not x.get("enough"):
        return ""
    r3 = lambda v: "—" if v is None else (f"{v:.3f}"[1:] if 0 <= v < 1 else f"{v:.3f}")
    rows = "".join(f'<tr><td class="l">{a}</td><td><b>{r3(x[k])}</b></td><td>{r3(x[k2])}</td></tr>'
                   for a, k, k2 in (("wOBA", "xwoba", "woba"), ("wOBA on contact", "xwobacon", "wobacon"),
                                    ("AVG", "xba", "avg"), ("SLG", "xslg", "slg")))
    return (f'<h2 style="margin-top:10px">Contact quality <span class="muted small" style="text-transform:none;letter-spacing:0">staff only</span></h2>'
            f'<table class="mini"><thead><tr><th class="l"></th><th>Expected</th><th>Actual</th></tr></thead><tbody>{rows}</tbody></table>'
            f'<p class="muted small">{x["games"]} SmartPark game{"s" if x["games"] != 1 else ""}{"" if psu else " vs us"}, '
            f'{x["measured_bip"]} tracked balls in play. Expected = what his exit velo, launch angle and direction usually produce.</p>')


# ------------------------------------------------------------------ pages
def _hitter_page(h, psu=False):
    b = h["b"]
    bats = {"R": "R", "L": "L", "S": "S"}.get(h.get("bats"), "?")
    order = f'#{h["order"]} in the order · ' if h.get("order") else ""
    types = [d["type"] for d in b["decisions"]]
    notes = f'<h2 style="margin-top:8px">Coach notes</h2><div class="notes">{_e(h["notes"])}</div>' if h.get("notes") else ""
    small = " · small sample" if b["pa"] < 8 else ""
    return f"""
<div class="pg">
 <div class="top"><div><div class="kicker">{"Pitt State hitter breakdown" if psu else "Opponent hitter breakdown"}</div><h1>{_e(h["name"])} <span class="sub">bats {bats}</span></h1>
  <div class="sub">{order}{b["pa"]} PA{"" if psu else " vs us"} · {b["hits"]}-for-{b["ab"]}, {b["k"]} K, {b["bb"]} BB/HBP · {b["pitches"]} pitches · {b["games"]} game{"s" if b["games"] != 1 else ""}{small}</div></div>
  <div class="sub">Printed {date.today().strftime("%m/%d/%y")}</div></div>
 <div class="cols">
  <div style="flex:.9"><h2>{"Where he's been pitched" if psu else "Where we've pitched him"}</h2>{zone_svg(b["points"], b["side"] or h.get("bats"))}{_legend(types)}</div>
  <div>{"" if psu else "<h2>Plan of attack</h2>" + plan_block(b["plan"])}<h2 style="margin-top:{0 if psu else 10}px">Seeing the ball?</h2>{seeing_block(b["seeing"])}</div>
  <div><h2>On time? (fouls)</h2>{timing_table(b["timing"])}
   <h2 style="margin-top:10px">How we got him out</h2>{put_aways_block(b["put_aways"])}{expected_block(h, psu)}{notes}</div>
 </div>
 <div class="cols" style="margin-top:8px">
  <div><h2>Swing decisions by pitch</h2>{decisions_table(b["decisions"])}</div>
  <div><h2>Chase after the pitch before</h2>{setups_table(b["setups"])}</div>
 </div>
 <div class="foot">{"Every game charted, fall games and intrasquads." if psu else "Every game we've charted vs him, home and away."} Fouls: pulled = early, opposite field = late, straight back = on time
 (SmartPark direction, home games; fouls with no direction left out). A pitch type needs {MIN_FOULS}+ fouls and {LEAN_PCT}% on one side for a read.
 Chase = swings at pitches out of the zone. Plan check compares PAs from the report's series date on vs before it.</div>
</div>"""



# ------------------------------------------------------------------ page 2: approach, swing maps, swing plane
FAM_LABEL = {"Fastball": "Fastballs", "Breaking": "Breaking balls", "Offspeed": "Changeups / splits"}


def _overlay(svg, pts, kind, w=150):
    """Add whiff (x) / hard-hit (red dot) marks to a heat_svg string (same scale as heat_svg)."""
    ppf = w / 4.2
    fx = lambda x: (x + 2.1) * ppf
    fz = lambda z: (4.6 - z) * ppf
    marks = []
    for x, z in pts:
        X, Z = fx(max(-2, min(2, x))), fz(max(-.3, min(4.5, z)))
        if kind == "whiff":
            marks.append(f'<path d="M{X-3.5:.1f},{Z-3.5:.1f}l7,7M{X+3.5:.1f},{Z-3.5:.1f}l-7,7" stroke="{INK}" stroke-width="1.8"/>')
        else:
            marks.append(f'<circle cx="{X:.1f}" cy="{Z:.1f}" r="3.6" fill="#c0392b" stroke="#fff" stroke-width="1"/>')
    return svg.replace("</svg>", "".join(marks) + "</svg>")


def swing_map_rows(maps):
    out = []
    for h, lbl in (("R", "vs RHP"), ("L", "vs LHP")):
        cells = []
        for fam in ("Fastball", "Breaking", "Offspeed"):
            m = maps.get((h, fam)) or {"seen": 0, "swings": [], "whiffs": [], "hard": []}
            if len(m["swings"]) >= 3:
                body = _overlay(_overlay(heat_svg(m["swings"], "#7a1f2b"), m["whiffs"], "whiff"), m["hard"], "hard")
            else:
                body = (f'<div class="muted small" style="padding:40px 4px;text-align:center">'
                        f'{"None seen" if not m["seen"] else "Not enough swings"}</div>')
            n = len(m["swings"])
            cells.append(f'<div class="hcell"><div class="hcap"><b>{FAM_LABEL[fam]}</b> '
                         f'<span class="muted">{n} swing{"" if n == 1 else "s"} / {m["seen"]} seen</span></div>{body}</div>')
        out.append(f'<h2 style="margin-top:6px">Where he swings {lbl} <span class="muted small" style="text-transform:none;'
                   f'letter-spacing:0">hitter\'s view · heat = his swings · &#10005; whiff · red dot = hard-hit</span></h2>'
                   f'<div class="hrow h3">{"".join(cells)}</div>')
    return "".join(out)


# Dec 13 2026, Ryker: ahead / behind from the side of whoever the report is for. The
# approach data is keyed hitter-side (analytics/hitter_scouting.COUNT_STATES); an
# opponent hitter's breakdown is for our pitchers, so there the columns flip to the
# pitcher's count. Our own hitters' breakdown stays on the hitter's side.
_PITCHER_VIEW = {"Ahead": "Behind", "Behind": "Ahead"}


def _approach_columns(pitcher_view):
    """[(data_key, header)] in the reader's order."""
    if not pitcher_view:
        return [(st, st) for st in COUNT_STATES]
    return [(_PITCHER_VIEW.get(st, st), st) for st in COUNT_STATES]


def approach_table(a, pitcher_view=False):
    cols = _approach_columns(pitcher_view)

    def cell(v):
        if v is None:
            return "<td>—</td>"
        return f'<td style="background:rgba(122,31,43,{.05 + .5*min(1, v/70):.2f})">{v}%</td>'
    rows = "".join(f'<tr><td>{lbl}</td>{"".join(cell(a[st][k]) for st, _h in cols)}</tr>'
                   for k, lbl in (("swing", "Swing"), ("chase", "Chase"), ("whiff", "Whiff")))
    rows += '<tr class="nrow"><td class="muted">Pitches</td>' + "".join(f'<td class="muted">{a[st]["n"]}</td>' for st, _h in cols) + "</tr>"
    head = "".join(f"<th>{h}</th>" for _st, h in cols)
    return f'<table class="mini"><thead><tr><th></th>{head}</tr></thead><tbody>{rows}</tbody></table>'


def la_svg(sp, w=330):
    """Launch angle (deg) vs pitch height (ft): his balls in play, his trend line, the park's line."""
    H, L, R, T, B = 210, 38, 10, 10, 30
    X0, X1, Y0, Y1 = 0.5, 4.5, -40, 60
    sx = lambda v: L + (v - X0) / (X1 - X0) * (w - L - R)
    sy = lambda v: H - B - (v - Y0) / (Y1 - Y0) * (H - T - B)
    o = [f'<svg viewBox="0 0 {w} {H}" width="100%" style="display:block;max-width:420px" role="img" aria-label="Launch angle by pitch height">',
         f'<rect width="{w}" height="{H}" fill="#fff"/>',
         f'<rect x="{sx(ZONE_BOTTOM):.1f}" y="{T}" width="{sx(ZONE_TOP)-sx(ZONE_BOTTOM):.1f}" height="{H-T-B}" fill="#7a1f2b" fill-opacity=".05"/>']
    for a in (-30, 0, 10, 25, 50):
        dash = 'stroke-dasharray="3 3"' if a in (10, 25) else ""
        o.append(f'<line x1="{L}" y1="{sy(a):.1f}" x2="{w-R}" y2="{sy(a):.1f}" stroke="{LINE}" {dash}/>'
                 f'<text x="{L-5}" y="{sy(a)+3:.1f}" font-size="8.5" fill="{MUTED}" text-anchor="end">{a}°</text>')
    for lbl, a in (("ground balls", -12), ("line drives", 17), ("fly balls", 38)):
        o.append(f'<text x="{w-R-3}" y="{sy(a)+3:.1f}" font-size="8" fill="#aab2ba" text-anchor="end">{lbl}</text>')
    for z in (1, 2, 3, 4):
        o.append(f'<text x="{sx(z):.1f}" y="{H-B+12}" font-size="8.5" fill="{MUTED}" text-anchor="middle">{z} ft</text>')
    o.append(f'<text x="{(L+w-R)/2:.1f}" y="{H-4}" font-size="8.5" fill="{MUTED}" text-anchor="middle">pitch height (shaded = zone)</text>')

    def line(ab, dash, color):
        a, b = ab
        y0, y1 = a + b * X0, a + b * X1
        return (f'<line x1="{sx(X0):.1f}" y1="{sy(max(Y0, min(Y1, y0))):.1f}" x2="{sx(X1):.1f}" y2="{sy(max(Y0, min(Y1, y1))):.1f}" '
                f'stroke="{color}" stroke-width="1.6" {dash}/>')
    if sp["park_line"]:
        o.append(line(sp["park_line"], 'stroke-dasharray="6 4"', MUTED))
    for z, a in sp["points"]:
        o.append(f'<circle cx="{sx(max(X0, min(X1, z))):.1f}" cy="{sy(max(Y0, min(Y1, a))):.1f}" r="3.4" fill="#7a1f2b" fill-opacity=".75"/>')
    if sp["line"]:
        o.append(line(sp["line"], "", INK))
    if not sp["points"]:
        o.append(f'<text x="{(L+w-R)/2:.1f}" y="{sy(48):.1f}" font-size="10" font-weight="700" fill="{MUTED}" text-anchor="middle">'
                 'Launch angle comes from SmartPark (home games)</text>')
    o.append("</svg>")
    return "".join(o)


def bands_table(sp):
    body = "".join(f'<tr><td>{b["band"]}</td><td>{b["seen"]}</td><td>{b["swings"]}</td><td>{b["whiffs"]}</td><td>{b["bip"]}</td>'
                   f'<td>{b["hard"]}</td><td>{"—" if b["la"] is None else str(b["la"]) + "°"}</td></tr>' for b in sp["bands"])
    return ('<table class="mini"><thead><tr><th>Pitch height</th><th>Seen</th><th>Swings</th><th>Whiffs</th><th>In play</th>'
            f'<th>Hard</th><th>Avg LA</th></tr></thead><tbody>{body}</tbody></table>')


def bat_speed_block(bs):
    """Estimated bat speed (analytics/bat_speed.py): staff-only sheets."""
    if not bs:
        return ""
    if bs["est"] is None:
        body = (f'<p class="small muted">Needs {bs["min_balls"]}+ SmartPark balls in play with exit velo and pitch speed '
                f'(has {bs["n_bip"]}).</p>')
    else:
        meas = f' · SmartPark measured: <b>{bs["measured"]:.1f} mph</b>' if bs.get("measured") is not None else ""
        body = (f'<p style="margin:2px 0"><span style="font-size:20px;font-weight:700">{bs["est"]:.1f} mph</span>'
                f' <span class="small muted">from his hardest {bs["n_used"]} of {bs["n_bip"]} balls in play '
                f'(avg {bs["top_ev"]:.1f} mph EV){meas}</span></p>')
    return (f'<h2 style="margin-top:10px">Estimated bat speed</h2>{body}'
            f'<p class="muted small">Estimate from exit velo and pitch speed (q = {bs["q"]}), not a bat sensor.</p>')


def _hitter_page2(h, kicker, psu=False):
    b = h["b"]
    sp = b["swing_plane"]
    read = sp["read"] or (f"Needs {MIN_LA_FIT}+ balls in play with a launch angle for a read." if len(sp["points"]) < MIN_LA_FIT
                          else "Park line not ready yet (30 SmartPark balls in play).")
    return f"""
<div class="pg">
 <div class="top"><div><div class="kicker">{_e(kicker)} · approach &amp; swing</div><h1>{_e(h["name"])}</h1></div>
  <div class="sub">Printed {date.today().strftime("%m/%d/%y")}</div></div>
 {swing_map_rows(b["swing_maps"])}
 <div class="cols" style="margin-top:8px">
  <div><h2>Swing plane: launch angle by pitch height</h2>{la_svg(sp)}
   <p class="small"><b>{_e(read)}</b></p>
   <p class="muted small">Dots = his balls in play; solid line = his trend; dashed = everyone at our park. Above the park line = uphill
   swing (does damage down, beatable up); below = flatter (handles the high fastball, beats low pitches into the ground).
   This is a read from batted balls, not bat-tracking attack angle.</p></div>
  <div><h2>By pitch height</h2>{bands_table(sp)}
   <h2 style="margin-top:10px">Approach by count <span class="muted small" style="text-transform:none;letter-spacing:0">{"hitter's count" if psu else "pitcher's count"}</span></h2>
   {approach_table(b["approach"], pitcher_view=not psu)}
   {bat_speed_block(b.get("bat_speed"))}</div>
 </div>
 <div class="foot">Swing maps need 3+ swings at a pitch family from that side. Hard-hit = 95+ mph exit velo (SmartPark) or charted solid / squared up.
 {"Ahead / behind are from the hitter's side (ahead = more balls than strikes)." if psu else
   "Ahead / behind are from the pitcher's side (ahead = more strikes than balls)."}</div>
</div>"""


def _team_page(data, catchers, team_name, xbt_html=""):
    lineup = "".join(
        f'<tr><td>{h["order"] or ""}</td><td class="l"><b>{_e(h["name"])}</b></td><td>{_e(h.get("bats") or "")}</td>'
        f'<td>{h["b"]["pa"]}</td><td class="l">{_e(next((t["type"] + ": " + t["read"] for t in h["b"]["timing"] if t["read"]), "—"))}</td>'
        f'<td class="l">{_e((h["b"]["plan"] or {}).get("verdict") or "—")}</td></tr>' for h in data["hitters"])
    return f"""
<div class="pg">
 <div class="top"><div><div class="kicker">Opponent hitters &amp; catchers</div><h1>{_e(team_name)}</h1>
  <div class="sub">{len(data["hitters"])} hitter{"s" if len(data["hitters"]) != 1 else ""} we've faced</div></div><div class="sub">Printed {date.today().strftime("%m/%d/%y")}</div></div>
 <h2>Their catchers -- pop time</h2>{catchers_table(catchers)}{xbt_html}
 <div class="cols" style="margin-top:10px">
  <div style="flex:1.4"><h2>Lineup at a glance</h2><table class="mini"><thead><tr><th>#</th><th class="l">Hitter</th><th>B</th><th>PA</th>
   <th class="l">Timing read</th><th class="l">Plan check</th></tr></thead><tbody>{lineup}</tbody></table></div>
  <div><h2>Team: chase after the pitch before</h2>{setups_table(data["team_setups"], limit=10, empty="Not enough pitches yet.")}</div>
 </div>
</div>"""


def render(data, catchers, team_name="", xbt_html=""):
    """xbt_html: their runners' extra bases taken (xbt_display.scouting_block, Dec 20 2026)."""
    pages = _team_page(data, catchers, team_name, xbt_html) + "".join(_hitter_page(h) + _hitter_page2(h, "Opponent hitter")
                                                            for h in data["hitters"])
    return f'<div class="gbo-opr">{CSS}{pages}</div>'


def render_psu(data):
    """Our hitters in the same layout (January intrasquads): two pages per hitter, no plan / team page."""
    pages = "".join(_hitter_page(h, psu=True) + _hitter_page2(h, "Pitt State hitter", psu=True) for h in data["hitters"])
    return f'<div class="gbo-opr">{CSS}{pages}</div>'
