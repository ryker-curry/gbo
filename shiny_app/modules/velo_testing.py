"""
GBO -- Velo vs Testing page (Dec 2026, Ryker). Administrator only for now.

Each pitcher's max fall fastball vs the velo his force plate testing
predicts (analytics/velo_testing.py, model fit on Driveline's
OpenBiomechanics college pitchers). Over / under is judged against PSU's
own average gap.
"""

import html

from shiny import module, ui, render

from database import get_session
import ui_helpers

ALLOWED = ("Administrator",)
C_OVER, C_UNDER, C_MID = "#BF1E2D", "#4A90C2", "#8A8A90"


def _e(s):
    return html.escape(str(s))


CSS = """
<style>
.gbo-vt-board { width:100%; border-collapse:separate; border-spacing:0 4px; }
.gbo-vt-board th { font-size:.66rem; text-transform:uppercase; letter-spacing:.05em; color:var(--gbo-text-muted);
  text-align:left; padding:2px 8px; white-space:nowrap; }
.gbo-vt-board td { background:var(--gbo-bg-raised,#1D1D20); padding:8px; font-size:.85rem; vertical-align:top; }
.gbo-vt-board td:first-child { border-radius:8px 0 0 8px; font-weight:700; }
.gbo-vt-board td:last-child { border-radius:0 8px 8px 0; }
.gbo-vt-badge { padding:1px 8px; border-radius:6px; font-weight:800; font-size:.72rem; color:#fff; white-space:nowrap; }
.gbo-vt-sum { display:flex; gap:10px; flex-wrap:wrap; margin:6px 0 12px; }
.gbo-vt-sum div { border:1px solid var(--gbo-border); border-radius:10px; padding:8px 12px; min-width:150px; }
.gbo-vt-sum b { font-size:1.3rem; display:block; }
.gbo-vt-chart { max-width:560px; width:100%; height:auto; display:block; }
.gbo-vt-chart text { fill:var(--gbo-text-muted,#aaa); font-size:11px; }
</style>
"""


def _color(r):
    g = r.get("gap_vs_team")
    if g is None:
        return C_MID
    return C_OVER if r["read"].startswith("Throws") else C_UNDER if r["read"].startswith("Leaves") else C_MID


def _name(r):
    p = r.get("player")
    return f"{p.first_name} {p.last_name}" if p else f"Player {r['player_id']}"


def scatter_svg(rows, info):
    pts = [r for r in rows if r.get("actual") is not None]
    if not pts:
        return ""
    vals = [r["predicted"] for r in pts] + [r["actual"] for r in pts]
    lo, hi = int(min(vals)) - 2, int(max(vals)) + 2
    W, H, P = 520, 420, 46

    def X(v):
        return P + (v - lo) / (hi - lo) * (W - P - 12)

    def Y(v):
        return H - P - (v - lo) / (hi - lo) * (H - P - 12)

    tg, band = info["team_gap"], info["band"]
    s = [f'<svg class="gbo-vt-chart" viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg">',
         f'<defs><clipPath id="gbo-vt-clip"><rect x="{P}" y="12" width="{W - P - 12}" height="{H - P - 12}"/></clipPath></defs>',
         '<g clip-path="url(#gbo-vt-clip)">']
    # in-line band around the team line (actual = predicted + team gap), clipped to the plot
    poly = [(lo, lo + tg + band), (hi, hi + tg + band), (hi, hi + tg - band), (lo, lo + tg - band)]
    s.append('<polygon points="' + " ".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in poly)
             + '" fill="#8A8A90" fill-opacity=".12"/>')
    s.append(f'<line x1="{X(lo):.1f}" y1="{Y(lo + tg):.1f}" x2="{X(hi):.1f}" y2="{Y(hi + tg):.1f}" '
             'stroke="#8A8A90" stroke-dasharray="4 4"/></g>')
    for t in range(lo, hi + 1, 2):
        s.append(f'<text x="{X(t):.1f}" y="{H - P + 16}" text-anchor="middle">{t}</text>')
        s.append(f'<text x="{P - 8}" y="{Y(t) + 4:.1f}" text-anchor="end">{t}</text>')
    s.append(f'<line x1="{P}" y1="{H - P}" x2="{W - 12}" y2="{H - P}" stroke="#555"/>'
             f'<line x1="{P}" y1="12" x2="{P}" y2="{H - P}" stroke="#555"/>')
    s.append(f'<text x="{(W + P) / 2:.0f}" y="{H - 8}" text-anchor="middle">Predicted from testing (mph)</text>')
    s.append(f'<text transform="translate(14 {(H - P) / 2:.0f}) rotate(-90)" text-anchor="middle">Max fall fastball (mph)</text>')
    for r in pts:
        s.append(f'<circle cx="{X(r["predicted"]):.1f}" cy="{Y(r["actual"]):.1f}" r="6" fill="{_color(r)}" '
                 f'stroke="#fff" stroke-width="1"><title>{_e(_name(r))}: {r["actual"]:.1f} actual, '
                 f'{r["predicted"]:.1f} predicted ({r["gap_vs_team"]:+.1f} vs team)</title></circle>')
    s.append("</svg>")
    return "".join(s)


@module.ui
def velo_testing_ui():
    return ui.div(
        ui_helpers.page_header("Velo vs Testing", "How hard each pitcher throws compared with what his force plate "
                               "testing predicts."),
        ui.output_ui("body"),
    )


@module.server
def velo_testing_server(input, output, session, app_state):

    @render.ui
    def body():
        if not (app_state.is_authenticated() and app_state.role_name() in ALLOWED):
            return ui.p("Administrator only.", class_="text-muted")
        from analytics import velo_testing as vt
        from analytics.velo_testing import FEATURE_LABELS as FL
        db = get_session()
        try:
            rows, info = vt.team(db)
        finally:
            db.close()
        if not rows:
            return ui_helpers.empty_state("No pitchers have a countermovement jump on file this season yet.")
        m = vt.model()
        over = sum(1 for r in rows if r["read"].startswith("Throws"))
        under = sum(1 for r in rows if r["read"].startswith("Leaves"))
        summ = (f'<div><b>{info["n_scored"]}</b><span class="small">pitchers with testing + a fall fastball</span></div>'
                f'<div><b style="color:{C_OVER}">{over}</b><span class="small">throw harder than testing predicts</span></div>'
                f'<div><b style="color:{C_UNDER}">{under}</b><span class="small">leave velo on the table</span></div>'
                f'<div><b>±{info["band"]:.1f}</b><span class="small">mph typical model miss</span></div>')
        trs = []
        for r in rows:
            act = "—" if r["actual"] is None else f'{r["actual"]:.1f} <span class="text-muted small">({r["n_fastballs"]})</span>'
            gap = "—" if r["gap_vs_team"] is None else f'{r["gap_vs_team"]:+.1f}'
            best = f'{FL[r["best"][0]]} <span class="text-muted small">({r["best"][1]:+.1f})</span>' if r.get("best") else "—"
            worst = f'{FL[r["worst"][0]]} <span class="text-muted small">({r["worst"][1]:+.1f})</span>' if r.get("worst") else "—"
            bad = r.get("flagged") or []
            miss = ", ".join(FL[k] + (" (recheck)" if k in bad else "") for k in r["missing"]
                             if k != "body_weight_lb" or k in bad)
            miss = miss.replace("Hop jump height (recheck), Hop RSI (recheck)", "Hop test (recheck)") or "—"
            trs.append(
                f'<tr><td>{_e(_name(r))}</td><td>{act}</td><td>{r["predicted"]:.1f}</td><td>{gap}</td>'
                f'<td><span class="gbo-vt-badge" style="background:{_color(r)}">{_e(r["read"])}</span></td>'
                f'<td>{best}</td><td>{worst}</td><td class="small text-muted">{_e(miss)}</td></tr>')
        table = ('<div class="gbo-sg-wrap"><table class="gbo-vt-board"><thead><tr><th>Pitcher</th><th>Max FB (n)</th>'
                 '<th>Predicted</th><th>Gap vs team</th><th>Read</th><th>Biggest help</th><th>Biggest drag</th>'
                 f'<th>Missing / recheck</th></tr></thead><tbody>{"".join(trs)}</tbody></table></div>')
        how = (
            "Predicted velo comes from a model fit on "
            f'{m["n"]} Driveline college pitchers (OpenBiomechanics): body weight, CMJ jump height / peak power / '
            "RSI-mod, hop test jump height / RSI and IMTP net peak force (peak minus body weight). Actual = his max "
            "fall Rapsodo fastball, bullpens + games. Testing = latest CMJ and hop test, best IMTP this season. "
            f'IMTP is placed by where he ranks on our staff{"" if info["imtp_ranked"] else " (not enough IMTPs yet -- raw values used)"}, '
            "since our pull numbers sit well below Driveline's and the setups may differ. "
            f'Gap vs team = his (actual - predicted) minus the staff average ({info["team_gap"]:+.1f} mph), so a '
            f'device or setup offset cannot tilt everyone. Within ±{info["band"]:.1f} mph (the model\'s typical miss) '
            f'reads as in line. Testing explains about {m["cv_r2"] * 100:.0f}% of velo in Driveline\'s data -- '
            "mechanics, arm speed and everything else is the rest, which is what a big gap points to. "
            "Help / drag = the test pushing his prediction up or down most (mph). A missing test counts as average; "
            "a value far outside what Driveline's college pitchers ever posted is treated as a bad test (recheck).")
        credit = ("Model derived from The OpenBiomechanics Project (Driveline Baseball R&D; Boddy, K.), "
                  "openbiomechanics.org, CC BY-NC-SA 4.0. Coefficients fit by GBO; no raw data stored. "
                  "Non-commercial use only.")
        return ui.div(ui.HTML(CSS), ui.p(how, class_="text-muted small"), ui.HTML(f'<div class="gbo-vt-sum">{summ}</div>'),
                      ui.HTML(scatter_svg(rows, info)),
                      ui.p("Dashed line = in line with the team; shaded = within the typical miss. Red = throws harder "
                           "than predicted, blue = leaves velo on the table. Hover a dot for the name.",
                           class_="text-muted small", style="margin:4px 0 12px;"),
                      ui.HTML(table), ui.p(credit, class_="text-muted small", style="margin-top:14px;font-size:.7rem;"))
