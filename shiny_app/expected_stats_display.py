"""
GBO -- Expected stats card (expected_stats_display.py) (Dec 18 2026, Ryker). Staff only for now.

One shared card for Hitter Deep Dive, Pitcher Deep Dive and the opponent
scouting reports, so every page shows xwOBA / xBA / xSLG / xwOBAcon (and
xERA for pitchers) the same way. Math: analytics/xwoba.py.
"""

from shiny import ui

import ui_helpers


def _r3(v):
    if v is None:
        return "—"
    s = f"{float(v):.3f}"
    return s[1:] if s.startswith("0.") else s


def gap_sentence(line, side):
    """Plain-English read of actual vs expected wOBA (same games)."""
    x, a = line.get("xwoba"), line.get("woba")
    if x is None or a is None:
        return None
    d = a - x
    if abs(d) < 0.020:
        return "Results match the contact quality (actual wOBA within 20 points of xwOBA)."
    pts = f"{abs(d) * 1000:.0f} points"
    if side == "pitcher":
        return (f"Allowing {pts} {'more' if d > 0 else 'less'} wOBA than the contact deserves -- "
                + ("hits falling in / defense behind him (expect better)." if d > 0
                   else "outs on hard contact so far (expect some regression)."))
    return (f"Hitting {pts} {'above' if d > 0 else 'below'} what his contact deserves -- "
            + ("expect some regression." if d > 0 else "hard-luck outs; the process is better than the line."))


def expected_card(line, side="hitter", title="Expected Stats"):
    """line: analytics.xwoba.player_line(...) result (or None)."""
    head = ui.p(ui.strong(title), ui.span(" staff only", class_="text-muted small"), style="margin:14px 0 4px;")
    if line is None:
        return ui.div(head, ui.p("Not switched on yet -- turns on once the MLB starting curves are loaded "
                                 "(scripts/build_xwoba_prior.py).", class_="text-muted small"))
    if not line.get("enough"):
        from analytics.xwoba import MIN_BIP_SHOW
        return ui.div(head, ui.p(f"Needs {MIN_BIP_SHOW}+ SmartPark balls in play (has {line.get('measured_bip', 0)}). "
                                 "SmartPark is home games only.", class_="text-muted small"))
    against = " allowed" if side == "pitcher" else ""
    cards = [
        {"label": f"xwOBA{against} (actual {_r3(line['woba'])})", "value": _r3(line["xwoba"])},
        {"label": f"xBA (actual {_r3(line['avg'])})", "value": _r3(line["xba"])},
        {"label": f"xSLG (actual {_r3(line['slg'])})", "value": _r3(line["xslg"])},
        {"label": f"xwOBAcon (actual {_r3(line['wobacon'])})", "value": _r3(line["xwobacon"])},
    ]
    if side == "pitcher" and line.get("xera") is not None:
        cards.append({"label": "xERA", "value": f"{line['xera']:.2f}"})
    gap = gap_sentence(line, side)
    m = line.get("model") or {}
    return ui.div(
        head, ui_helpers.render_kpi_cards(cards),
        ui.p(gap, style="margin:6px 0 2px;") if gap else None,
        ui.p(f"SmartPark games only: {line['games']} game{'s' if line['games'] != 1 else ''}, "
             f"{line['measured_bip']} tracked balls in play, {line['pa']} PA. Actual numbers are from the same games. "
             "Each ball's exit velo, launch angle and pull/center/oppo direction -> its chance of an out, 1B, 2B, 3B or HR "
             f"(MLB curves moved to D2's level, blended with {m.get('psu_bip', 0)} balls in play at our park), "
             "times GBO's D2 wOBA weights. Walks, HBP and strikeouts count as they happened. xwOBAcon = balls in play only.",
             class_="text-muted small"),
    )
