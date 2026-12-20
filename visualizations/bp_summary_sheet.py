"""
GBO -- BP session summary sheet (Dec 10 2026, Ryker). Renders
analytics/bp_report.session_summary(): coaches get a team page (focus board,
team numbers vs normal, fade check, top performers, flags) plus one page per
hitter; a player gets only his own page (no teammates, no flags). White
paper, prints like the scouting sheets. Plain HTML/SVG -- render with ui.HTML().
"""
import math
from datetime import date
from html import escape

from analytics import bp_score as bp
from analytics.bp_situations import SITUATIONS
from strike_zone import ZONE_HALF_WIDTH, ZONE_BOTTOM, ZONE_TOP
from visualizations.opponent_pitcher_sheet import CSS as _CSS

CSS = _CSS.replace("<style>", "<style>\n.gbo-opr .read{font-weight:700;padding:5px 8px;border-left:4px solid #7a1f2b;background:#f3f5f7;margin:4px 0 8px}"
                   "\n.gbo-opr .flag{color:#9b1c1c;font-weight:600}.gbo-opr .up{color:#1f7a3a;font-weight:700}.gbo-opr .down{color:#9b1c1c;font-weight:700}"
                   "\n.gbo-opr .big{font-size:30px;font-weight:800;line-height:1}")
INK, MUTED, LINE = "#1b1f24", "#5d6670", "#d6dbe0"


def _e(s):
    return escape(str(s)) if s is not None else ""


def _v(v, unit):
    if v is None:
        return "—"
    return f"{v:.0f}%" if unit == "%" else f"{v:.1f}"


def _ev_color(ev):
    if ev is None:
        return "#9aa3ad"
    t = max(0.0, min(1.0, (ev - 70) / 35))
    r, g, b = int(47 + t * (191 - 47)), int(111 - t * (111 - 30)), int(214 - t * (214 - 45))
    return f"rgb({r},{g},{b})"


def _session_title(ss):
    t = bp.BP_TYPES.get(ss["type"], ss["type"])
    if ss.get("machine"):
        t += f" · {ss['machine']}"
    return (f"{ss['date']:%a %b %d, %Y} · {t}" + (f" · {_e(ss['pregame'])}" if ss.get("pregame") else "")
            + (f" · Matchup BP vs {_e(ss['matchup_vs'])}" if ss.get("matchup_vs") else "")
            + (f" · {_e(ss['label'])}" if ss.get("label") else ""))


def spray_svg(pts, w=230):
    """Balls in play on a field fan (direction + = right field), colored by exit velo.
    Balls with no distance are placed by exit velo and drawn hollow."""
    H = int(w * 0.78)
    cx, cy, R = w / 2, H - 8, H - 18
    scale = R / 400.0
    o = [f'<svg viewBox="0 0 {w} {H}" width="100%" style="display:block;max-width:{w + 40}px" role="img" aria-label="Spray chart">']
    a1, a2 = math.radians(-45), math.radians(45)
    pt = lambda ang, r: (cx + r * math.sin(ang), cy - r * math.cos(ang))
    x1, y1 = pt(a1, R)
    x2, y2 = pt(a2, R)
    o.append(f'<path d="M{cx},{cy} L{x1:.1f},{y1:.1f} A{R},{R} 0 0 1 {x2:.1f},{y2:.1f} Z" fill="#f3f7f2" stroke="{LINE}"/>')
    ix1, iy1 = pt(a1, 95 * scale)
    ix2, iy2 = pt(a2, 95 * scale)
    o.append(f'<path d="M{ix1:.1f},{iy1:.1f} A{95 * scale:.1f},{95 * scale:.1f} 0 0 1 {ix2:.1f},{iy2:.1f}" fill="none" stroke="{LINE}"/>')
    for d in (-15, 15):
        lx, ly = pt(math.radians(d), R)
        o.append(f'<line x1="{cx}" y1="{cy}" x2="{lx:.1f}" y2="{ly:.1f}" stroke="{LINE}" stroke-dasharray="3 3"/>')
    for direction, dist, ev in pts:
        if direction is None or abs(direction) > 50:
            continue
        r = (dist if dist else (ev or 0) * 3.0) * scale
        x, y = pt(math.radians(direction), min(r, R + 6))
        col = _ev_color(ev)
        fill = col if dist else "none"
        o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.4" fill="{fill}" stroke="{col}" stroke-width="1.2"/>')
    o.append(f'<text x="4" y="12" font-size="8" fill="{MUTED}">LF</text><text x="{w - 14}" y="12" font-size="8" fill="{MUTED}">RF</text></svg>')
    return "".join(o)


def loc_svg(pts, w=150):
    """Pitch locations (catcher's view) colored by exit velo; gray = no batted ball."""
    ppf = w / 4.2
    H = int(5.0 * ppf)
    fx = lambda x: (x + 2.1) * ppf
    fz = lambda z: (4.6 - z) * ppf
    o = [f'<svg viewBox="0 0 {w} {H}" width="100%" style="display:block;max-width:{w + 30}px" role="img" aria-label="Pitch locations">',
         f'<rect width="{w}" height="{H}" fill="#fff"/>']
    zx0, zx1, zt, zb = fx(-ZONE_HALF_WIDTH), fx(ZONE_HALF_WIDTH), fz(ZONE_TOP), fz(ZONE_BOTTOM)
    o.append(f'<rect x="{zx0:.1f}" y="{zt:.1f}" width="{zx1 - zx0:.1f}" height="{zb - zt:.1f}" fill="none" stroke="{INK}" stroke-width="1.3"/>')
    for i in (1, 2):
        x = zx0 + (zx1 - zx0) * i / 3
        z = zt + (zb - zt) * i / 3
        o.append(f'<line x1="{x:.1f}" y1="{zt:.1f}" x2="{x:.1f}" y2="{zb:.1f}" stroke="{LINE}"/>'
                 f'<line x1="{zx0:.1f}" y1="{z:.1f}" x2="{zx1:.1f}" y2="{z:.1f}" stroke="{LINE}"/>')
    for x, z, ev in pts:
        if -2.1 <= x <= 2.1 and 0 <= z <= 4.6:
            o.append(f'<circle cx="{fx(x):.1f}" cy="{fz(z):.1f}" r="3.2" fill="{_ev_color(ev)}" fill-opacity=".85"/>')
    o.append("</svg>")
    return "".join(o)


def _ev_legend():
    stops = "".join(f'<span><i class="sw" style="background:{_ev_color(v)}"></i>{v}</span>' for v in (70, 80, 90, 100))
    return f'<div class="legend">Exit velo (mph): {stops}</div>'


def _delta(today, normal, unit, higher_better=True):
    if today is None or normal is None:
        return ""
    d = today - normal
    if abs(d) < (2 if unit == "%" else 0.5):
        return '<span class="muted">even</span>'
    good = (d > 0) == higher_better
    sign = "+" if d > 0 else "-"
    txt = f"{sign}{abs(d):.0f}" if unit == "%" else f"{sign}{abs(d):.1f}"
    return f'<span class="{"up" if good else "down"}">{txt}</span>'


ALL_ROWS = ["hard_hit_pct", "ev90", "avg_ev", "barrel_pct", "sweet_spot_pct", "gb_pct", "la_sd",
            "oppo_pct", "center_pct", "pull_air_pct", "ev_sd"]


def tonight_block(h, ss):
    """Pregame sheet only: how he did in that day's game, next to his BP."""
    g = h.get("game")
    opp = (ss.get("pregame") or "").replace("Pregame vs ", "").split(",")[0] or "the game"
    if not g:
        return f'<h2>Tonight vs {_e(opp)}</h2><p class="muted">Game not charted yet -- this fills in once it is.</p>'
    def pct(k):
        return "—" if g.get(k) is None else f"{g[k]:.0f}%"
    w = g.get("wOBA")
    ev = "—" if g.get("Avg EV") is None else f"{g['Avg EV']:.1f}"
    w = None if w is None else (f"{w:.3f}"[1:] if w < 1 else f"{w:.3f}")
    return (f'<h2>Tonight vs {_e(opp)}</h2><div class="tiles">'
            f'<div class="tile"><b>{_e(g["box"])}</b><span>Box line ({g.get("PA") or 0} PA)</span></div>'
            f'<div class="tile"><b>{g.get("QAB") if g.get("QAB") is not None else "—"}</b><span>Quality ABs</span></div>'
            f'<div class="tile"><b>{w or "—"}</b><span>wOBA</span></div>'
            f'<div class="tile"><b>{pct("Hard-hit %")}</b><span>Hard-hit % ({g.get("EV balls") or 0} tracked)</span></div>'
            f'<div class="tile"><b>{ev}</b><span>Avg exit velo</span></div>'
            f'<div class="tile"><b>{pct("Chase %")} / {pct("Whiff %")}</b><span>Chase / whiff</span></div></div>')


def _hitter_extras(h):
    out = ""
    if h.get("matchup") and h["matchup"].get("score") is not None:
        out += f'<h2 style="margin-top:10px">Matchup BP</h2><p>Matchup score <span class="score">{h["matchup"]["score"]}</span> <span class="muted small">(50 = his normal)</span></p>'
    if h.get("situations"):
        rows = "".join(f'<tr><td class="l">{_e(SITUATIONS.get(k, k))}</td><td>{_sit_cell(v)}</td></tr>' for k, v in h["situations"].items())
        out += (f'<h2 style="margin-top:10px">Situational rounds</h2><table class="mini"><thead><tr><th class="l">Situation</th>'
                f'<th>Job done</th></tr></thead><tbody>{rows}</tbody></table>')
    return out


def hitter_page(h, ss, coach=True):
    sc = "—" if h["score"] is None else h["score"]
    focus_rows = "".join(
        f'<tr><td>{_e(m["label"])}</td><td>{_v(m["value"], m["unit"])}</td><td>{_v(m["base"], m["unit"])}</td>'
        f'<td>{_delta(m["value"], m["base"], m["unit"], m["higher_better"])}</td><td>{"—" if m["score"] is None else m["score"]}</td></tr>'
        for m in h.get("metrics") or [])
    focus_tbl = (f'<table><thead><tr><th class="l">Focus number</th><th>Today</th><th>Normal</th><th>+/-</th><th>Score</th></tr></thead>'
                 f'<tbody>{focus_rows}</tbody></table>') if focus_rows else f'<p class="muted">{_e(h.get("reason") or "No focus set for this day.")}</p>'
    n = h.get("normal_all") or {}
    all_rows = "".join(
        f'<tr><td>{_e(bp.METRICS[k][0])}</td><td>{_v(h["all"].get(k), bp.METRICS[k][1])}</td><td>{_v(n.get(k), bp.METRICS[k][1])}</td>'
        f'<td>{_delta(h["all"].get(k), n.get(k), bp.METRICS[k][1], bp.METRICS[k][2])}</td></tr>'
        for k in ALL_ROWS if h["all"].get(k) is not None)
    rounds = " · ".join(f"R{r}: {ev:.1f}" for r, ev, _ in h.get("rounds") or [])
    trend = " → ".join(f"{s}" for _, s in h.get("trend") or [])
    bs = ""
    if h.get("bat_speed") is not None:
        bs = f'<div class="tile"><b>{h["bat_speed"]:.1f}</b><span>Bat speed ({"Blast" if h.get("bat_measured") else "est."})</span></div>'
    # Dec 18 2026 (Ryker): xwOBA on contact, staff only (coach sheet).
    if coach and h.get("xwobacon") is not None:
        xn = h.get("xwobacon_normal")
        bs += (f'<div class="tile"><b>{_r3(h["xwobacon"])}</b><span>xwOBAcon'
               + (f' (normal {_r3(xn)})' if xn is not None else "") + '</span></div>')
    flags = ""
    if coach and h.get("flags"):
        flags = '<h2 style="margin-top:10px">Flags</h2><ul>' + "".join(f'<li class="flag">{_e(f)}</li>' for f in h["flags"]) + "</ul>"
    note = f'<div class="notes">{_e(h["note"])}</div>' if h.get("note") else ""
    base = h.get("baseline")
    return f"""
<div class="pg">
 <div class="top"><div><div class="kicker">{"Pregame" if ss.get("is_pregame") else "Practice"} BP summary</div><h1>{_e(h["name"])}</h1>
  <div class="sub">{_session_title(ss)}{(" · " + _e(h["group"])) if h.get("group") else ""} · {h["balls"]} batted balls of {h["swings"]} swings</div></div>
  <div class="sub">Printed {date.today():%m/%d/%y}</div></div>
 <div class="cols">
  <div style="flex:1.2"><h2>Today's focus: {_e(h["focus"] or "none")}</h2>{note}
   {f'''<div style="display:flex;gap:14px;align-items:center;margin:4px 0"><div class="big">{sc}</div>
    <div class="small muted">Focus score, 50 = his normal BP{f" (vs {_e(base)})" if base else ""}.<br>
    {("Last scores on this focus: " + trend) if trend else ""}</div></div>''' if h["score"] is not None else ""}
   {f'<div class="read">{_e(h["read"])}</div>' if h.get("read") else ""}
   {focus_tbl}{_hitter_extras(h)}{flags}</div>
  <div><h2>Damage</h2><div class="tiles">
    <div class="tile"><b>{_v(h["all"].get("hard_hit_pct"), "%")}</b><span>Hard-hit %</span></div>
    <div class="tile"><b>{_v(h["all"].get("ev90"), "mph")}</b><span>EV 90th pct</span></div>
    <div class="tile"><b>{" / ".join(f"{x:.0f}" for x in h.get("top_ev") or []) or "—"}</b><span>Top 3 EV</span></div>
    <div class="tile"><b>{h.get("longest") or "—"}</b><span>Longest (ft)</span></div>
    <div class="tile"><b>{_v(h["all"].get("sweet_spot_pct"), "%")}</b><span>Sweet spot %</span></div>
    {bs}
    <div class="tile"><b>{(h.get("workload") or {}).get("today", "—")} / {(h.get("workload") or {}).get("last7", "—")}</b><span>Swings today / 7 days</span></div></div>
   <h2 style="margin-top:10px">Every number vs his normal</h2>
   <table class="mini"><thead><tr><th class="l">Metric</th><th>Today</th><th>Normal</th><th>+/-</th></tr></thead><tbody>{all_rows}</tbody></table></div>
 </div>
 {f'<div style="margin-top:8px">{tonight_block(h, ss)}</div>' if ss.get("is_pregame") else ""}
 <div class="cols" style="margin-top:8px">
  <div><h2>Spray chart</h2>{spray_svg(h.get("spray") or [])}</div>
  <div><h2>Pitch locations</h2>{loc_svg(h.get("locs") or []) if h.get("locs") else '<p class="muted small">No pitch locations in this file (SmartPark may not read BP pitches).</p>'}</div>
  <div><h2>Exit velo by round</h2><p>{rounds or '<span class="muted">No rounds in this file.</span>'}</p>{_ev_legend()}</div>
 </div>
 <div class="foot">Normal = his average on earlier {"pregame" if ss.get("pregame") else "practice"} {_e(bp.BP_TYPES.get(ss["type"], ss["type"]).lower())} BP days{" with the same machine setting" if h.get("same_setting") else ""}.
 Hard-hit = 95+ mph. Sweet spot = 8-32 deg launch angle. Spray: pull / center / oppo split at 15 deg off straightaway. Hollow dots = no distance in the file.</div>
</div>"""


def _r3(v):
    s_ = f"{float(v):.3f}"
    return s_[1:] if s_.startswith("0.") else s_


def _score_chip(v):
    return "—" if v is None else f'<span class="score">{v}</span>'


def _sit_cell(x):
    if not x or not x.get("n"):
        return "—"
    return f'{x["done"]}/{x["n"]} <span class="muted">({x["pct"]}%)</span>'


def situations_team(s):
    if not s.get("situations"):
        return ""
    sits = [k for k in SITUATIONS if k in s["situations"]]
    rounds = ", ".join(f"R{r}: {SITUATIONS.get(t, t)}" for r, t in sorted(s["tags"].items()))
    head = "".join(f"<th>{_e(SITUATIONS[k])}</th>" for k in sits)
    body = "".join(f'<tr><td class="l"><b>{_e(h["name"])}</b></td>' + "".join(f"<td>{_sit_cell(h['situations'].get(k))}</td>" for k in sits) + "</tr>"
                   for h in s["hitters"] if h.get("situations"))
    tot = "".join(f"<td><b>{_sit_cell(s['situations'][k])}</b></td>" for k in sits)
    return (f'<h2 style="margin-top:10px">Situational rounds <span class="muted small" style="text-transform:none;letter-spacing:0">{_e(rounds)}</span></h2>'
            f'<table class="mini"><thead><tr><th class="l">Hitter</th>{head}</tr></thead><tbody>{body}'
            f'<tr><td class="l"><b>Team</b></td>{tot}</tr></tbody></table>')


def matchup_team(s):
    if not s.get("matchup"):
        return ""
    hs = sorted([h for h in s["hitters"] if h.get("matchup")], key=lambda h: (h["matchup"]["score"] is None, -(h["matchup"]["score"] or 0)))
    body = "".join(f'<tr><td class="l"><b>{_e(h["name"])}</b></td><td>{_score_chip(h["matchup"]["score"])}</td>'
                   f'<td>{_v(h["all"].get("hard_hit_pct"), "%")}</td><td>{_v(h["all"].get("ev90"), "mph")}</td>'
                   f'<td>{_v(h["all"].get("sweet_spot_pct"), "%")}</td></tr>' for h in hs)
    return (f'<h2 style="margin-top:10px">Matchup BP: who handled {_e(s["matchup"]["name"])}?</h2>'
            f'<p class="small">{_e(s["matchup_text"])}</p>'
            f'<table class="mini"><thead><tr><th class="l">Hitter</th><th>Matchup score</th><th>Hard-hit %</th><th>EV 90th</th>'
            f'<th>Sweet spot %</th></tr></thead><tbody>{body}</tbody></table>'
            '<p class="muted small">Matchup score = hard-hit %, top-end exit velo and sweet spot % vs his own normal on this BP type (50 = normal).</p>')


def team_page(s):
    ss = s["session"]
    board = "".join(
        f'<tr><td class="l">{_e(h.get("group") or "—")}</td><td class="l"><b>{_e(h["name"])}</b></td><td class="l">{_e(h["focus"] or "—")}</td>'
        f'<td>{_score_chip(h["score"])}</td>'
        f'<td class="l wrap">{_e(h.get("read") or h.get("reason") or "")}</td><td>{h["swings"]}</td><td>{(h.get("workload") or {}).get("last7", "—")}</td>'
        + (f'<td class="l">{_e((h.get("game") or {}).get("box") or "—")}</td>' if ss.get("is_pregame") else "") + '</tr>' for h in s["hitters"])
    t, n = s["team"], s["team_normal"]
    team_rows = "".join(
        f'<tr><td>{_e(bp.METRICS[k][0])}</td><td>{_v(t.get(k), bp.METRICS[k][1])}</td><td>{_v(n.get(k), bp.METRICS[k][1])}</td>'
        f'<td>{_delta(t.get(k), n.get(k), bp.METRICS[k][1], bp.METRICS[k][2])}</td></tr>'
        for k in ("hard_hit_pct", "ev90", "avg_ev", "sweet_spot_pct", "gb_pct", "barrel_pct") if t.get(k) is not None)
    sp = s["spray_split"]
    tot = sum(sp.values()) or 1
    split = " · ".join(f"{k.title()} {100 * v / tot:.0f}%" for k, v in sp.items())
    rounds = "".join(f"<tr><td>Round {r}</td><td>{ev:.1f}</td><td>{c}</td></tr>" for r, ev, c in s["rounds"])
    tops = "".join(f"<li><b>{_e(n_)}</b> · {_e(f)}: {sc}</li>" for n_, f, sc in s["top_scores"]) or "<li class='muted'>No scored hitters.</li>"
    evs = "".join(f"<li>{e:.1f} mph · {_e(n_)}</li>" for e, n_ in s["best_ev"]) or "<li class='muted'>—</li>"
    longs = "".join(f"<li>{d} ft · {_e(n_)}</li>" for d, n_ in s["long_balls"]) or "<li class='muted'>No distances in file.</li>"
    flags = "".join(f'<li><b>{_e(h["name"])}</b>: <span class="flag">{_e("; ".join(h["flags"]))}</span></li>' for h in s["hitters"] if h["flags"])
    return f"""
<div class="pg">
 <div class="top"><div><div class="kicker">{"Pregame" if ss.get("is_pregame") else "Practice"} BP summary · team</div><h1>{_session_title(ss)}</h1>
  <div class="sub">{len(s["hitters"])} hitter{"" if len(s["hitters"]) == 1 else "s"} · {s["swings"]} swings · {s["batted"]} batted balls</div></div>
  <div class="sub">Printed {date.today():%m/%d/%y}</div></div>
 <h2>Focus board</h2><table><thead><tr><th class="l">Group</th><th class="l">Hitter</th><th class="l">Focus</th><th>Score</th><th class="l">Read</th><th>Swings</th><th>7-day swings</th>{'<th class="l">Tonight</th>' if ss.get("is_pregame") else ""}</tr></thead>
  <tbody>{board}</tbody></table>
 <div class="cols" style="margin-top:10px">
  <div><h2>Team vs normal</h2><table class="mini"><thead><tr><th class="l">Metric</th><th>Today</th><th>Normal</th><th>+/-</th></tr></thead>
   <tbody>{team_rows}</tbody></table><p class="small">{split}</p>
   {f'<p class="small">Team xwOBAcon: <b>{_r3(s["team_xwobacon"])}</b> <span class="muted">(staff only; expected wOBA on contact from EV, launch angle and direction)</span></p>' if s.get("team_xwobacon") is not None else ""}</div>
  <div><h2>Team spray chart</h2>{spray_svg([pt for h in s["hitters"] for pt in (h.get("spray") or [])])}{_ev_legend()}</div>
  <div><h2>Fade check</h2>{f'<table class="mini"><thead><tr><th class="l">Round</th><th>Avg EV</th><th>Balls</th></tr></thead><tbody>{rounds}</tbody></table>' if rounds else '<p class="muted">No rounds in this file.</p>'}</div>
  <div><h2>Top focus scores</h2><ul>{tops}</ul><h2 style="margin-top:8px">Hardest hit</h2><ul>{evs}</ul>
   <h2 style="margin-top:8px">Longest</h2><ul>{longs}</ul></div>
 </div>
 {matchup_team(s)}{situations_team(s)}
 <h2 style="margin-top:10px">Flags for coaches</h2>{f"<ul>{flags}</ul>" if flags else '<p class="muted">Nothing flagged.</p>'}
 <div class="foot">Score = 0-100 on each hitter's focus, 50 = his normal on this BP type. Team normal = the team's earlier {"pregame" if ss.get("is_pregame") else "practice"} BP days of this type{" -- Tonight fills in once the game is charted" if ss.get("is_pregame") else ""}.</div>
</div>"""


def render_coach(s):
    return f'<div class="gbo-opr">{CSS}{team_page(s)}{"".join(hitter_page(h, s["session"]) for h in s["hitters"])}</div>'


def render_player(s):
    return f'<div class="gbo-opr">{CSS}{"".join(hitter_page(h, s["session"], coach=False) for h in s["hitters"])}</div>'


def plane_svg(pl, w=330):
    """BP swing plane: his BP balls + BP line (solid), his game line (crimson dashed), park game line (gray dashed)."""
    from visualizations.hitter_scouting_sheet import la_svg
    svg = la_svg({"points": pl["bp_points"], "line": pl["bp_line"], "park_line": pl["park_line"]}, w=w)
    if pl.get("game_line"):
        H, L, R, T, B = 210, 38, 10, 10, 30
        X0, X1, Y0, Y1 = 0.5, 4.5, -40, 60
        sx = lambda v: L + (v - X0) / (X1 - X0) * (w - L - R)
        sy = lambda v: H - B - (max(Y0, min(Y1, v)) - Y0) / (Y1 - Y0) * (H - T - B)
        a, b = pl["game_line"]
        svg = svg.replace("</svg>", f'<line x1="{sx(X0):.1f}" y1="{sy(a + b * X0):.1f}" x2="{sx(X1):.1f}" y2="{sy(a + b * X1):.1f}" '
                                    f'stroke="#c0392b" stroke-width="2" stroke-dasharray="7 3"/></svg>')
    return svg


def plane_legend():
    return ('<div class="legend"><span><i class="sw" style="background:#7a1f2b"></i>BP balls</span>'
            '<span>solid = BP swing plane</span><span style="color:#c0392b">dashed red = his games</span>'
            '<span>dashed gray = park game average</span></div>')
