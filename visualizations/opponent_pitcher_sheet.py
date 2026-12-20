"""
GBO -- Opponent Pitcher Report sheet (Dec 2026, Ryker). Renders
analytics/opponent_pitcher_report.report() as one printable page per
pitcher (white paper, same look as the Advance Scouting sheet so both
print the same way for the dugout).

    render_pitcher(rep)           -- one pitcher, one page
    render_staff(reps, team)      -- several pitchers, a page each

Plain HTML/SVG strings -- render with ui.HTML(). Original drawings (grid,
mound, markers); nothing copied from Pearl's artwork.
"""

from datetime import date
from html import escape

from visualizations.pitcher_figure import figure as pitcher_figure, team_colors, fmt_height
from pitch_type_config import get_pitch_color
from analytics.opponent_pitcher_report import K_COMPS, MIN_COMPS, SMALL_SAMPLE

INK, MUTED, LINE, SOFT, BRAND, GOLD = "#1b1f24", "#5d6670", "#d6dbe0", "#f3f5f7", "#7a1f2b", "#b7860b"
FONT = '"Helvetica Neue", Arial, sans-serif'

CSS = """
<style>
.gbo-opr{background:#fff;color:#1b1f24;max-width:11in;margin:0 auto;padding:.3in .4in;font-family:"Helvetica Neue",Arial,sans-serif;
  font-size:10.5px;line-height:1.35;box-shadow:0 2px 14px rgba(0,0,0,.35);-webkit-print-color-adjust:exact;print-color-adjust:exact}
.gbo-opr *{box-sizing:border-box}
.gbo-opr .pg+.pg{break-before:page;page-break-before:always;margin-top:26px;padding-top:14px;border-top:3px solid #1b1f24}
.gbo-opr .top{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:3px solid #1b1f24;padding-bottom:6px;margin-bottom:10px}
.gbo-opr .kicker{font-size:9px;letter-spacing:2px;text-transform:uppercase;color:#7a1f2b;font-weight:700}
.gbo-opr h1{font-size:21px;margin:2px 0 0;color:#1b1f24}.gbo-opr .sub{color:#5d6670;font-size:11px}
.gbo-opr h2{font-size:11px;text-transform:uppercase;letter-spacing:1px;color:#7a1f2b;margin:0 0 6px;border-bottom:2px solid #7a1f2b;padding-bottom:2px}
.gbo-opr .cols{display:flex;gap:16px;align-items:flex-start}.gbo-opr .cols>*{min-width:0;flex:1}
.gbo-opr table{width:100%;border-collapse:collapse;font-size:10.5px;color:#1b1f24}
.gbo-opr th{font-size:8.5px;text-transform:uppercase;letter-spacing:.5px;color:#5d6670;text-align:right;font-weight:600;padding:3px 5px;border-bottom:1px solid #d6dbe0}
.gbo-opr td{padding:4px 5px;border-bottom:1px solid #d6dbe0;text-align:right}
.gbo-opr th:first-child,.gbo-opr td:first-child,.gbo-opr td.l,.gbo-opr th.l{text-align:left}
.gbo-opr .sw{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px;vertical-align:middle}
.gbo-opr .sm{color:#5d6670;font-style:italic}
.gbo-opr .muted{color:#5d6670}.gbo-opr .small{font-size:9px}
.gbo-opr .legend{display:flex;flex-wrap:wrap;gap:12px;font-size:9.5px;color:#5d6670;margin:4px 0 8px}
.gbo-opr .legend span{display:flex;align-items:center;gap:5px}
.gbo-opr .tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:6px}
.gbo-opr .tile{border:1px solid #d6dbe0;border-radius:5px;padding:5px 6px}
.gbo-opr .tile b{display:block;font-size:15px}.gbo-opr .tile span{font-size:8.5px;color:#5d6670;text-transform:uppercase;letter-spacing:.4px}
.gbo-opr ul{margin:4px 0;padding-left:16px}.gbo-opr li{margin-bottom:3px}
.gbo-opr .notes{background:#f3f5f7;border-radius:4px;padding:6px 8px;white-space:pre-wrap;margin-top:4px}
.gbo-opr .foot{margin-top:10px;color:#5d6670;font-size:8.5px;border-top:1px solid #d6dbe0;padding-top:4px}
.gbo-opr .tell{color:#b7860b;font-weight:700}
.gbo-opr .hrow{display:grid;grid-template-columns:repeat(auto-fill,minmax(118px,1fr));gap:6px}
.gbo-opr .hcell{border:1px solid #d6dbe0;border-radius:4px;padding:3px}
.gbo-opr .hcap{font-size:9.5px;display:flex;align-items:center;gap:3px;flex-wrap:wrap}
.gbo-opr .score{display:inline-block;background:#7a1f2b;color:#fff;border-radius:3px;padding:0 5px;font-weight:700}
.gbo-opr td.wrap{white-space:normal}.gbo-opr .nrow td{font-size:9px}
@media screen and (max-width:700px){.gbo-opr{padding:14px 12px}.gbo-opr .cols{flex-direction:column}
  .gbo-opr table{display:block;overflow-x:auto;white-space:nowrap}.gbo-opr .tiles{grid-template-columns:1fr 1fr}}
@media print{.gbo-opr{box-shadow:none;padding:0;max-width:none}}
</style>
"""

SHORT = {"4-Seam Fastball": "FB", "Fastball": "FB", "2-Seam Fastball": "2S", "Sinker": "SI", "Cutter": "CT",
         "Slider": "SL", "Curveball": "CB", "Changeup": "CH", "Splitter": "SP", "Unclassified": "?"}


def _e(s):
    return escape(str(s)) if s is not None else ""


def _n(v, fmt="{:.1f}"):
    return "—" if v is None else fmt.format(v)


def _txt(x, y, s, size=9, color=MUTED, anchor="middle", weight=400):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" text-anchor="{anchor}" '
            f'font-weight="{weight}" font-family=\'{FONT}\'>{s}</text>')


# ------------------------------------------------------------------ release window
def _main_release(rep):
    """(side_cv, height) of his most-thrown pitch -- where the figure's throwing hand goes."""
    ts = [t for t in rep["types"] if t["side_cv"] is not None and t["height"] is not None]
    if not ts:
        return None
    t = max(ts, key=lambda t: t["n"])
    return t["side_cv"], t["height"]


def release_svg(rep):
    """Catcher's view, feet (same scale both ways). Average release per pitch type, every pitch faint,
    park average fastball release as a dashed ring, over an illustrated pitcher whose throwing arm
    points at his most-thrown pitch's release (visualizations/pitcher_figure.py)."""
    W, L, R, T, B = 320, 34, 12, 14, 34
    X0, X1, Y0, Y1 = -4.0, 4.0, 0.0, 8.0
    ppf = (W - L - R) / (X1 - X0)
    H = int(T + B + ppf * (Y1 - Y0))
    sx = lambda v: L + (v - X0) * ppf
    sy = lambda v: H - B - (v - Y0) * ppf
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" style="display:block;max-width:360px" role="img" '
         f'aria-label="Release window, catcher\'s view">', f'<rect width="{W}" height="{H}" fill="#fff"/>']
    for v in range(-4, 5, 2):
        o.append(f'<line x1="{sx(v):.1f}" y1="{T}" x2="{sx(v):.1f}" y2="{H-B}" stroke="{LINE if v else "#aab2ba"}"/>')
        o.append(_txt(sx(v), H - B + 12, v))
    for v in range(0, 9, 2):
        o.append(f'<line x1="{L}" y1="{sy(v):.1f}" x2="{W-R}" y2="{sy(v):.1f}" stroke="{LINE}"/>')
        o.append(_txt(L - 6, sy(v) + 3, v, anchor="end"))
    # mound + rubber (illustration)
    o.append(f'<path d="M{sx(-4):.1f},{sy(0):.1f} Q{sx(0):.1f},{sy(1.3):.1f} {sx(4):.1f},{sy(0):.1f} Z" fill="#eadfc9"/>')
    o.append(f'<rect x="{sx(-0.5):.1f}" y="{sy(0.62):.1f}" width="{sx(0.5)-sx(-0.5):.1f}" height="4" fill="#fff" stroke="#aab2ba"/>')
    o.append(_txt(L + 4, T + 10, "&#8592; 3B", anchor="start"))
    o.append(_txt(W - R - 4, T + 10, "1B &#8594;", anchor="end"))
    o.append(_txt((L + W - R) / 2, H - 6, "Release side (ft) · catcher's view · height (ft)"))
    mr = _main_release(rep)
    if mr:
        fc = rep.get("fig_colors")
        colors = team_colors(fc[0], fc[1]) if fc and fc[0] else None
        o.append(pitcher_figure(sx, sy, ppf, mr[0], mr[1], rep.get("throws") or "R", colors, rep.get("height_in")))
    for x, y, t in rep["release_points"]:
        o.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="2.2" fill="{get_pitch_color(t)}" opacity=".28"/>')
    pr = rep.get("park_release")
    if pr:
        o.append(f'<circle cx="{sx(pr["side_cv"]):.1f}" cy="{sy(pr["height"]):.1f}" r="11" fill="none" '
                 f'stroke="{GOLD}" stroke-width="1.8" stroke-dasharray="3 2"/>')
    for t in sorted(rep["types"], key=lambda t: t["n"]):
        if t["side_cv"] is None or t["height"] is None:
            continue
        o.append(f'<circle cx="{sx(t["side_cv"]):.1f}" cy="{sy(t["height"]):.1f}" r="6.5" fill="{get_pitch_color(t["type"])}" '
                 f'stroke="#fff" stroke-width="1.5"/>')
    o.append("</svg>")
    return "".join(o)


# ------------------------------------------------------------------ movement
def _view(v, hand):
    """Arm-side HB -> pitcher's view (from behind the mound): + = toward 3B, so a righty's fastball
    runs right and his slider breaks left; a lefty's mirror. Ryker, Dec 9 2026: no arm-side flip."""
    if v is None:
        return None
    return v if hand != "L" else -v


def movement_svg(rep):
    """IVB vs HB (in), pitcher's view (see _view). Solid = his average, dashed hollow = pitchers
    at our park with his release, faint = every pitch."""
    hand = rep.get("throws") or "R"
    vals = [abs(v) for p in rep["points"] for v in p[:2]] + [abs(v) for t in rep["types"]
                                                             for v in (t["ivb"], t["hb"], t["exp_ivb"], t["exp_hb"]) if v is not None]
    lim = 25 if not vals or max(vals) <= 23 else 10 * (int(max(vals) + 2) // 10 + 1)
    W, H, L, R, T, B = 320, 300, 34, 12, 14, 34
    sx = lambda v: L + (v + lim) / (2 * lim) * (W - L - R)
    sy = lambda v: H - B - (v + lim) / (2 * lim) * (H - T - B)
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" style="display:block;max-width:360px" role="img" '
         f'aria-label="Movement profile">', f'<rect width="{W}" height="{H}" fill="#fff"/>']
    for v in range(-lim, lim + 1, 10):
        o.append(f'<line x1="{sx(v):.1f}" y1="{T}" x2="{sx(v):.1f}" y2="{H-B}" stroke="{LINE}"/>')
        o.append(f'<line x1="{L}" y1="{sy(v):.1f}" x2="{W-R}" y2="{sy(v):.1f}" stroke="{LINE}"/>')
        o.append(_txt(sx(v), H - B + 12, v))
        o.append(_txt(L - 6, sy(v) + 3, v, anchor="end"))
    o.append(f'<line x1="{sx(0):.1f}" y1="{T}" x2="{sx(0):.1f}" y2="{H-B}" stroke="#8a939c" stroke-dasharray="4 3"/>')
    o.append(f'<line x1="{L}" y1="{sy(0):.1f}" x2="{W-R}" y2="{sy(0):.1f}" stroke="#8a939c" stroke-dasharray="4 3"/>')
    arm_right = hand != "L"
    o.append(_txt(W - R - 4, T + 10, "arm side &#8594;" if arm_right else "glove side &#8594;", anchor="end"))
    o.append(_txt(L + 4, T + 10, "&#8592; glove side" if arm_right else "&#8592; arm side", anchor="start"))
    o.append(_txt((L + W - R) / 2, H - 6, "Horizontal break (in, pitcher's view) · induced vertical break (in)"))
    for hb, ivb, t in rep["points"]:
        o.append(f'<circle cx="{sx(_view(hb, hand)):.1f}" cy="{sy(ivb):.1f}" r="2.2" fill="{get_pitch_color(t)}" opacity=".28"/>')
    for t in rep["types"]:
        c = get_pitch_color(t["type"])
        if None not in (t["exp_ivb"], t["exp_hb"], t["ivb"], t["hb"]):
            ex, hx = _view(t["exp_hb"], hand), _view(t["hb"], hand)
            o.append(f'<line x1="{sx(ex):.1f}" y1="{sy(t["exp_ivb"]):.1f}" x2="{sx(hx):.1f}" y2="{sy(t["ivb"]):.1f}" '
                     f'stroke="{c}" stroke-width="1" opacity=".6"/>')
            o.append(f'<circle cx="{sx(ex):.1f}" cy="{sy(t["exp_ivb"]):.1f}" r="6.5" fill="#fff" stroke="{c}" '
                     f'stroke-width="1.8" stroke-dasharray="2.5 2"/>')
    for t in rep["types"]:
        if t["ivb"] is None or t["hb"] is None:
            continue
        x, y = sx(_view(t["hb"], hand)), sy(t["ivb"])
        o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6.5" fill="{get_pitch_color(t["type"])}" stroke="#fff" stroke-width="1.5"/>')
        o.append(_txt(x + 9, y + 3.5, SHORT.get(t["type"], t["type"][:2]), size=9.5, color=INK, anchor="start", weight=700))
    o.append("</svg>")
    return "".join(o)


# ------------------------------------------------------------------ tables
def _vs(t, hand="R"):
    # Dec 2026 fix: a pitch type can have a release (so park comps exist) but no movement reading at all
    # (older Rapsodo game pitches have HB but no IVB) -- then there's nothing to compare.
    if t["exp_ivb"] is None or t["ivb"] is None or t["hb"] is None or t["exp_hb"] is None:
        return f'<span class="muted">{t["n_comps"]} comps</span>' if t["n_comps"] else '<span class="muted">—</span>'
    dv, dh = round(t["ivb"] - t["exp_ivb"]) + 0, round(_view(t["hb"] - t["exp_hb"], hand)) + 0
    return f'{dv:+d} IVB, {dh:+d} HB'


def metrics_table(rep):
    hand = rep.get("throws") or "R"
    rows = []
    for t in rep["types"]:
        star = "*" if t["small"] else ""
        tell = f' <span class="tell" title="Release {t["tell_in"]:.0f} in from his fastball">&#9873;</span>' if t["tell_in"] else ""
        rows.append(
            f'<tr><td><span class="sw" style="background:{get_pitch_color(t["type"])}"></span><b>{_e(t["type"])}</b>{tell}</td>'
            f'<td class="{"sm" if t["small"] else ""}">{t["n"]}{star}</td><td>{t["pct"]}%</td>'
            f'<td><b>{_n(t["velo"])}</b></td><td>{_n(t["max"])}</td><td>{_n(t["ivb"])}</td><td>{_n(_view(t["hb"], hand))}</td>'
            f'<td>{_n(t["spin"], "{:,.0f}")}</td><td>{_e(t["tilt"] or "—")}</td><td>{_n(t["height"])}</td>'
            f'<td>{_n(t["side_cv"])}</td><td>{_n(t["ext"])}</td><td>{_vs(t, hand)}</td></tr>')
    return ('<table><thead><tr><th>Pitch</th><th>Seen</th><th>Mix</th><th>Velo</th><th>Max</th><th>IVB</th><th>HB</th>'
            '<th>Spin</th><th>Tilt</th><th>Height</th><th>Side</th><th>Ext</th><th>vs similar release</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


def timing_block(s):
    if not s:
        return ('<p class="muted">No video timing on him yet. Run the game video through the timing tracker '
                '(Running Game) to add his time to plate and holds.</p>')
    rng = s.get("hold_range")
    tiles = [
        ("Time to plate", _n(s.get("time_to_plate"), "{:.2f}") + " s", "est. flight" if s.get("plate_default_flight") else ""),
        ("Time to release", _n(s.get("time_to_release"), "{:.2f}") + " s",
         f'fastest {s["fastest_to_release"]:.2f}' if s.get("fastest_to_release") else ""),
        ("Hold, runners on", _n(s.get("hold")) + " s", f"usually {rng[0]:.1f}-{rng[1]:.1f}" if rng else ""),
        ("Tempo, empty", _n(s.get("tempo_empty")) + " s", f'{s["tempo_empty_pairs"]} pairs' if s.get("tempo_empty_pairs") else ""),
        ("Tempo, runners on", _n(s.get("tempo_on")) + " s", f'{s["tempo_on_pairs"]} pairs' if s.get("tempo_on_pairs") else ""),
        ("Pitches timed", f'{s.get("stretch_pitches", 0)} / {s.get("pitches", 0)}', "runners on / all"),
    ]
    cells = "".join(f'<div class="tile"><span>{a}</span><b>{b}</b><span>{c}</span></div>' for a, b, c in tiles)
    plate = s.get("time_to_plate")
    read = ""
    if plate is not None:
        read = ("<p><b>Steal read:</b> " + ("slow to the plate -- run on him." if plate >= 1.45 else
                "quick to the plate -- pick your spots." if plate < 1.3 else "about average to the plate.") + "</p>")
    return (f'<div class="tiles">{cells}</div>{read}<p class="muted small">From AWRE game video (beta): stretch times '
            'are within about 0.05 s of hand timing, holds about 0.2 s -- read holds as a pattern.</p>')


def outings_table(rep):
    rows = []
    for o in rep["outings"]:
        d = o["date"].strftime("%m/%d/%y") if o["date"] else "—"
        mx = " (max {:.0f})".format(o["fb_max"]) if o["fb_max"] else ""
        rows.append(f'<tr><td>{d}</td><td>{o["pitches"]}</td><td>{_n(o["fb_velo"])}{mx}</td>'
                    f'<td class="l">{_e(o["mix"])}</td></tr>')
    rows = "".join(rows)
    return ('<table><thead><tr><th>Date</th><th>Pitches</th><th>FB velo</th><th class="l">What we saw</th></tr></thead>'
            f'<tbody>{rows}</tbody></table>')


def legend(rep):
    items = [f'<span><span class="sw" style="background:{get_pitch_color(t["type"])}"></span>{_e(t["type"])}</span>'
             for t in rep["types"]]
    items.append(f'<span><svg width="14" height="14"><circle cx="7" cy="7" r="5.5" fill="none" stroke="{MUTED}" '
                 'stroke-width="1.5" stroke-dasharray="2.5 2"/></svg>' + ("Other PSU pitchers with his release" if rep.get("is_psu") else "Pitchers at our park with his release") + '</span>')
    if rep.get("park_release"):
        items.append(f'<span><svg width="14" height="14"><circle cx="7" cy="7" r="5.5" fill="none" stroke="{GOLD}" '
                     f'stroke-width="1.5" stroke-dasharray="3 2"/></svg>Avg fastball release at our park '
                     f'({rep["park_release"]["n_pitchers"]} pitchers)</span>')
    return f'<div class="legend">{"".join(items)}</div>'


def expected_block(rep):
    """Dec 18 2026 (Ryker): expected stats allowed from SmartPark contact, staff only."""
    x = rep.get("expected")
    if not x or not x.get("enough"):
        return ""
    r3 = lambda v: "—" if v is None else (f"{v:.3f}"[1:] if 0 <= v < 1 else f"{v:.3f}")
    who = "batters" if rep.get("is_psu") else "our hitters"
    tiles = [("xwOBA allowed", r3(x["xwoba"]), f'actual {r3(x["woba"])}'),
             ("xwOBAcon", r3(x["xwobacon"]), f'actual {r3(x["wobacon"])}'),
             ("xBA / xSLG", f'{r3(x["xba"])} / {r3(x["xslg"])}', f'actual {r3(x["avg"])} / {r3(x["slg"])}')]
    if x.get("xera") is not None:
        tiles.append(("xERA", f'{x["xera"]:.2f}', ""))
    cells = "".join(f'<div class="tile"><span>{a}</span><b>{b}</b><span>{c}</span></div>' for a, b, c in tiles)
    return (f'<h2 style="margin-top:10px">Contact quality allowed <span class="muted small" style="text-transform:none;letter-spacing:0">'
            f'staff only</span></h2><div class="tiles">{cells}</div>'
            f'<p class="muted small">Vs {who} in {x["games"]} SmartPark game{"s" if x["games"] != 1 else ""} '
            f'({x["measured_bip"]} tracked balls in play). Expected = what the exit velo, launch angle and direction '
            'of each ball usually produce; a big gap from actual is luck or defense.</p>')


# ------------------------------------------------------------------ page
def _page(rep):
    hand = {"R": "RHP", "L": "LHP"}.get(rep.get("throws"), "P")
    num = f'#{_e(rep["jersey"])} ' if rep.get("jersey") else ""
    n_out = len(rep["outings"])
    dates = [o["date"] for o in rep["outings"] if o["date"]]
    span = (f'{min(dates).strftime("%b %-d, %Y")}' + (f' – {max(dates).strftime("%b %-d, %Y")}' if len(dates) > 1 else "")
            ) if dates else ""
    sample = ("Small sample -- treat as a first look." if rep["pitches"] < 40 else "")
    takes = "".join(f"<li>{_e(x)}</li>" for x in rep["takeaways"]) or "<li class='muted'>Nothing stands out yet.</li>"
    notes = f'<h2 style="margin-top:10px">Coach notes</h2><div class="notes">{_e(rep["notes"])}</div>' if rep.get("notes") else ""
    return f"""
<div class="pg">
 <div class="top"><div><div class="kicker">{"Pitt State pitcher report" if rep.get("is_psu") else "Opponent pitcher report"} · {_e(rep.get("source") or "SmartPark")}</div>
   <h1>{num}{_e(rep.get("name", ""))}</h1>
   <div class="sub">{_e(rep.get("team", ""))} · {hand}{(" · " + fmt_height(rep["height_in"])) if rep.get("height_in") else ""} · {rep["pitches"]} pitches tracked · {n_out} outing{"s" if n_out != 1 else ""}{"" if rep.get("is_psu") else " at our park"} · {span}</div></div>
   <div class="sub" style="text-align:right">{_e(sample)}<br>Printed {date.today().strftime("%m/%d/%y")}</div></div>
 <div class="cols">
   <div><h2>Release window</h2>{release_svg(rep)}</div>
   <div><h2>Movement profile</h2>{movement_svg(rep)}</div>
   <div><h2>What stands out</h2><ul>{takes}</ul>{notes}</div>
 </div>
 {legend(rep)}
 <h2>Pitch metrics</h2>{metrics_table(rep)}
 <div class="cols" style="margin-top:10px">
   <div><h2>Running game</h2>{timing_block(rep.get("timing"))}</div>
   <div><h2>Outings we've tracked</h2>{outings_table(rep)}{expected_block(rep)}</div>
 </div>
 <div class="foot">{"Fall games and intrasquads (" + _e(rep.get("source") or "") + ")." if rep.get("is_psu") else "SmartPark readings from his outings at our park only (not his games elsewhere)."} Velo mph; IVB/HB inches,
 HB in the pitcher's view (righty's fastball +, righty's slider -; lefties mirror); height/side/extension feet, side from the catcher's view (+ = 1B side).
 * = fewer than {SMALL_SAMPLE} seen. &#9873; = released 3+ in from his fastball. "vs similar release" and the hollow circles = average of up to
 {K_COMPS} pitchers who've thrown that pitch at our park with the closest release (shown with {MIN_COMPS}+).
 {"" if rep.get("signs_checked") else "Break/release directions use the TrackMan default until enough park data confirms them."}</div>
</div>"""


# ------------------------------------------------------------------ page 2: locations, usage, looks like
STATE_LABELS = ("All", "0-0", "Behind", "Even", "Ahead", "Pre-2K", "2K")   # data keys: PITCHER's side


# Dec 13 2026, Ryker: ahead / behind read from the side of whoever the report is
# for. An opponent pitcher's report is for our HITTERS, so its columns are the
# hitter's count (Ahead = more balls than strikes). A Pitt State pitcher's report
# is for our pitchers, so it stays on the pitcher's side. The data underneath is
# always keyed pitcher-side (analytics/opponent_pitcher_report.count_states);
# only the column order and labels flip here.
_HITTER_VIEW = {"Ahead": "Behind", "Behind": "Ahead"}


def _state_columns(rep):
    """[(data_key, header)] for the usage table, in the reader's order."""
    if rep.get("is_psu"):
        return [(st, st) for st in STATE_LABELS]
    order = ("All", "0-0", "Ahead", "Even", "Behind", "Pre-2K", "2K")   # hitter's words
    return [(_HITTER_VIEW.get(h, h), h) for h in order]


def count_side_note(rep):
    return ("Counts from the pitcher's side: Ahead = more strikes than balls, Behind = more balls than strikes."
            if rep.get("is_psu") else
            "Counts from the hitter's side: Ahead = more balls than strikes (hitter's count), Behind = more strikes than balls.")
HEAT_MIN = 4


def heat_svg(pts, color, w=150):
    """Location density for one pitch type, catcher's (= hitter's) view, zone drawn. pts: [(x, z)]."""
    import math
    nx, nz, x0, z1, dx, dz, sig = 21, 19, -2.0, 4.5, .2, .25, .3
    grid = [[0.0] * nx for _ in range(nz)]
    for (px, pz) in pts:
        for j in range(nz):
            gz = z1 - j * dz
            for i in range(nx):
                gx = x0 + i * dx
                grid[j][i] += math.exp(-((gx - px) ** 2 + (gz - pz) ** 2) / (2 * sig * sig))
    mx = max(max(r) for r in grid) or 1
    ppf = w / 4.2
    H = int(5.0 * ppf)
    fx = lambda x: (x + 2.1) * ppf
    fz = lambda z: (4.6 - z) * ppf
    uid = f"h{abs(hash((tuple(pts), color))) % 10**8}"
    o = [f'<svg viewBox="0 0 {w} {H}" width="100%" style="display:block" role="img" aria-label="Pitch locations">',
         f'<defs><filter id="{uid}" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="3.5"/></filter></defs>',
         f'<rect width="{w}" height="{H}" fill="#fff"/><g filter="url(#{uid})">']
    for j in range(nz):
        for i in range(nx):
            v = grid[j][i] / mx
            if v < .08:
                continue
            o.append(f'<rect x="{fx(x0 + i*dx - dx/2):.1f}" y="{fz(z1 - j*dz + dz/2):.1f}" width="{dx*ppf+1:.1f}" '
                     f'height="{dz*ppf+1:.1f}" fill="{_heat_color(v)}"/>')
    o.append("</g>")
    from strike_zone import ZONE_HALF_WIDTH, ZONE_BOTTOM, ZONE_TOP
    zx0, zx1, zt, zb = fx(-ZONE_HALF_WIDTH), fx(ZONE_HALF_WIDTH), fz(ZONE_TOP), fz(ZONE_BOTTOM)
    o.append(f'<rect x="{zx0:.1f}" y="{zt:.1f}" width="{zx1-zx0:.1f}" height="{zb-zt:.1f}" fill="none" stroke="{INK}" stroke-width="1.3"/>')
    for k in (1, 2):
        o.append(f'<line x1="{zx0+(zx1-zx0)*k/3:.1f}" y1="{zt:.1f}" x2="{zx0+(zx1-zx0)*k/3:.1f}" y2="{zb:.1f}" stroke="{INK}" stroke-opacity=".2"/>')
        o.append(f'<line x1="{zx0:.1f}" y1="{zt+(zb-zt)*k/3:.1f}" x2="{zx1:.1f}" y2="{zt+(zb-zt)*k/3:.1f}" stroke="{INK}" stroke-opacity=".2"/>')
    py = fz(0.2)
    o.append(f'<path d="M{fx(-.708):.1f},{py:.1f}h{1.416*ppf:.1f}v3l{-.708*ppf:.1f},5l{-.708*ppf:.1f},-5z" fill="#f3f5f7" stroke="#aab2ba"/>')
    o.append("</svg>")
    return "".join(o)


def _heat_color(v):
    """0..1 -> pale blue -> purple -> red (light paper version of the advance-report heatmaps)."""
    stops = [(0.0, (90, 125, 220, .15)), (.35, (110, 140, 230, .6)), (.65, (175, 110, 190, .85)), (1.0, (190, 30, 45, 1))]
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if v <= b:
            t = (v - a) / (b - a)
            c = [ca[i] + (cb[i] - ca[i]) * t for i in range(4)]
            return f"rgba({c[0]:.0f},{c[1]:.0f},{c[2]:.0f},{c[3]:.2f})"
    return "rgba(190,30,45,1)"


def heat_rows(rep):
    order = [t["type"] for t in rep["types"]]
    out = []
    for side, lbl in (("R", "vs RHH"), ("L", "vs LHH")):
        cells = []
        for t in order:
            pts = [(x, z) for x, z, tt, s in rep.get("locs", []) if tt == t and s == side]
            seen = ((rep.get("usage") or {}).get(side) or {}).get("types", {}).get(t, {}).get("All", 0)
            if not seen:
                continue
            body = heat_svg(pts, get_pitch_color(t)) if len(pts) >= HEAT_MIN else \
                '<div class="muted small" style="padding:40px 4px;text-align:center">Not enough tracked</div>'
            cells.append(f'<div class="hcell"><div class="hcap"><span class="sw" style="background:{get_pitch_color(t)}"></span>'
                         f'<b>{_e(SHORT.get(t, t))}</b> <span class="muted">{seen} · {len(pts)} loc.</span></div>{body}</div>')
        if cells:
            out.append(f'<h2 style="margin-top:6px">Where it goes {lbl} <span class="muted small" style="text-transform:none;letter-spacing:0">'
                       f'hitter\'s view · red = most</span></h2><div class="hrow">{"".join(cells)}</div>')
    return "".join(out) or '<p class="muted">No pitch locations yet.</p>'


def usage_table(rep, side):
    u = (rep.get("usage") or {}).get(side)
    if not u:
        return '<p class="muted">None seen.</p>'
    tot = u["total"]
    cols = _state_columns(rep)
    rows = []
    for t in [t["type"] for t in rep["types"]]:
        c = u["types"].get(t)
        if not c:
            continue
        tds = []
        for st, _h in cols:
            n = tot.get(st, 0)
            v = 100 * c.get(st, 0) / n if n else None
            shade = 0 if v is None else min(1, v / 75)
            tds.append(f'<td style="background:rgba(122,31,43,{.05 + .5*shade:.2f})">{"—" if v is None else f"{v:.0f}%"}</td>')
        rows.append(f'<tr><td><span class="sw" style="background:{get_pitch_color(t)}"></span>{_e(t)}</td>{"".join(tds)}</tr>')
    rows.append('<tr class="nrow"><td class="muted">Pitches</td>' + "".join(f'<td class="muted">{tot.get(st, 0)}</td>' for st, _h in cols) + "</tr>")
    head = "".join(f"<th>{h}</th>" for _st, h in cols)
    return f'<table class="mini"><thead><tr><th>Pitch</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def looks_like_table(rep):
    """Two comps per pitch: the closest PSU pitch (see it in BP / live ABs) and the closest pitch from an
    opposing pitcher we've already faced (our hitters have seen it in a game)."""
    psu = {x["type"]: x["matches"] for x in (rep.get("looks_like") or [])}
    opp = {x["type"]: x["matches"] for x in (rep.get("looks_like_opp") or [])}
    order = [t["type"] for t in rep.get("types", []) if t["type"] in psu or t["type"] in opp]
    if not order:
        return ""
    is_psu = rep.get("is_psu")
    hand = {"R": "right-hander", "L": "left-hander"}.get(rep.get("throws"), "pitcher")
    ours = "teammate" if is_psu else "PSU pitch"

    def cell(m):
        if not m:
            return '<td class="l muted">—</td><td></td>'
        a = m[0]
        return (f'<td class="l"><b>{_e(a["name"])}</b> {_e(SHORT.get(a["type"], a["type"]))}</td>'
                f'<td><span class="score">{a["score"]}</span></td>')

    rows, prep = [], []
    for t in order:
        p, o = psu.get(t), opp.get(t)
        diff = p[0]["diff"] if p else (o[0]["diff"] if o else "")
        rows.append(f'<tr><td><span class="sw" style="background:{get_pitch_color(t)}"></span>{_e(t)}</td>'
                    f'{cell(p)}{cell(o)}<td class="l wrap">{_e(diff)}</td></tr>')
        bits = []
        if p:
            a = p[0]
            bits.append(f'see {_e(a["name"])}\'s {_e(a["type"].lower())} in BP or a live AB'
                        + ("" if a["diff"] == "nearly the same shape" else f' (his is {_e(a["diff"])})'))
        if o:
            nm, _, tm = o[0]["name"].partition(" (")
            bits.append(f'we\'ve faced it -- {_e(nm)}\'s {_e(o[0]["type"].lower())}' + (f' ({_e(tm)}' if tm else ""))
        prep.append(f'<li><b>{_e(t)}:</b> ' + "; ".join(bits) + ".</li>")
    src = rep.get("looks_like_source") or ""
    mixed = (src == "Rapsodo") != (rep.get("source") == "Rapsodo")
    return (f'<h2 style="margin-top:8px">Looks like <span class="muted small" style="text-transform:none;letter-spacing:0">'
            f'closest same-handed {hand}\'s pitch, same family</span></h2>'
            f'<table class="mini"><thead><tr><th>His pitch</th><th class="l">Closest {ours}</th><th>Match</th>'
            '<th class="l">Closest opponent we\'ve faced</th><th>Match</th>'
            f'<th class="l">His vs {"teammate" if is_psu else "ours"}</th></tr></thead><tbody>{"".join(rows)}</tbody></table>'
            f'<div class="cols" style="margin-top:6px"><div><b>Hitter prep</b><ul>{"".join(prep)}</ul></div></div>'
            f'<p class="muted small">Match = 100 for the same shape (velo, IVB and HB count most, then release height and side, '
            f'then extension); under about 60 is a loose comp. Opponents = pitchers we\'ve tracked with SmartPark in our home '
            f'games. PSU numbers from {_e(src)}'
            + (" -- a different system from his numbers, so read those matches loosely." if mixed else ".") + '</p>')


def _page2(rep):
    who = "Pitt State" if rep.get("is_psu") else "games vs PSU only"
    usage_note = (count_side_note(rep) + " "
                  + ("Fall games and intrasquads." if rep.get("is_psu") else
                     "Only the games he pitched against us -- read it as how he attacked our lineup, not his whole season."))
    return f"""
<div class="pg">
 <div class="top"><div><div class="kicker">{_e(rep.get("name", ""))} · locations &amp; usage</div>
   <div class="sub">{_e(rep.get("team", ""))} · {_e(who)}</div></div><div class="sub">Printed {date.today().strftime("%m/%d/%y")}</div></div>
 {heat_rows(rep)}
 <div class="cols" style="margin-top:8px">
  <div><h2>Usage vs RHH <span class="muted small" style="text-transform:none;letter-spacing:0">{_e(who)}</span></h2>{usage_table(rep, "R")}</div>
  <div><h2>Usage vs LHH <span class="muted small" style="text-transform:none;letter-spacing:0">{_e(who)}</span></h2>{usage_table(rep, "L")}</div>
 </div>
 {looks_like_table(rep)}
 <div class="foot">{usage_note} Heatmaps need {HEAT_MIN}+ located pitches of a type to a side.</div>
</div>"""


def render_pitcher(rep):
    return CSS + f'<div class="gbo-opr">{_page(rep)}{_page2(rep)}</div>'


def render_staff(reps):
    return CSS + '<div class="gbo-opr">' + "".join(_page(r) + _page2(r) for r in reps) + "</div>"
