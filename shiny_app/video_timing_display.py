"""
GBO -- Video timing display (Nov 2026, Ryker). Shared by the Pitcher Deep Dive
"Running Game Timing" view, the Running Game page and the Video Timing Review
page. Math: analytics/video_timing.py.
"""

from shiny import ui

import ui_helpers

BETA_NOTE = ("Beta: timed automatically from AWRE game video. Checked against hand timing on 15 PSU pitches "
             "(Nov 2026): time to release and first move from the stretch are within about 0.05 s; hold time is "
             "within about 0.2 s, so read it as a trend, not pitch by pitch. Windup timing isn't shown yet.")


def _s(x, d=2):
    return "—" if x is None else f"{x:.{d}f}"


def pitcher_section(s):
    """Pitcher Deep Dive view. s = analytics.video_timing.summarize(...) or None."""
    if not s:
        return ui_helpers.empty_state("No video timing for this pitcher in this range yet.")
    rng = s["time_to_release_range"]
    hold_rng = s["hold_range"]
    tiles = [
        ui_helpers.kpi_tile("Time to release (stretch)", _s(s["time_to_release"]), "s",
                            delta=f"middle half {rng[0]:.2f}-{rng[1]:.2f}" if rng else None),
        ui_helpers.kpi_tile("Fastest to release", _s(s["fastest_to_release"]), "s"),
        ui_helpers.kpi_tile("Time to plate", _s(s["time_to_plate"]), "s",
                            delta="est. ball flight" if s["plate_default_flight"] else None),
        ui_helpers.kpi_tile("Hold, runners on", _s(s["hold"], 1), "s",
                            delta=f"usually {hold_rng[0]:.1f}-{hold_rng[1]:.1f}" if hold_rng else None),
        ui_helpers.kpi_tile("Slide step", "—" if s.get("slide_pct") is None else f"{s['slide_pct']}", "%",
                            delta=(f"to plate: slide {_s(s['ttp_slide'])} · normal {_s(s['ttp_normal'])}"
                                   if s.get("ttp_slide") is not None and s.get("ttp_normal") is not None
                                   else (f"of {s['leg_labeled']} labeled" if s.get("leg_labeled") else
                                         "needs 15 stretch pitches to label"))),
        ui_helpers.kpi_tile("Tempo, bases empty", _s(s["tempo_empty"], 1), "s",
                            delta=f"{s['tempo_empty_pairs']} pairs" if s["tempo_empty_pairs"] else None),
        ui_helpers.kpi_tile("Tempo, runners on", _s(s["tempo_on"], 1), "s",
                            delta=f"{s['tempo_on_pairs']} pairs" if s["tempo_on_pairs"] else None),
    ]
    notes = []
    if s["plate_default_flight"]:
        notes.append("Time to plate = time to release + ball flight. Flight is estimated (0.45 s) where the pitch has "
                     "no velo yet; SmartPark velo replaces it in the spring.")
    notes.append(BETA_NOTE)
    return ui.div(
        ui.h5("Running game timing", class_="gbo-section-title"),
        ui.p(f"{s['stretch_pitches']} pitches with runners on, out of {s['pitches']} timed.", class_="text-muted small"),
        ui.div(*tiles, class_="gbo-kpi-row"),
        ui.h6("By game", style="margin-top:14px;"),
        ui_helpers.render_dict_table(s["trend"], empty_message="No runners-on pitches timed yet."),
        *[ui.p(n, class_="text-muted small") for n in notes],
    )


def staff_table(rows):
    shown = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
    for r in shown:
        for k in ("Time to release", "Fastest", "Time to plate"):
            r[k] = _s(r[k])
        for k in ("Hold (median)", "Tempo empty", "Tempo on"):
            r[k] = _s(r[k], 1)
        if "Slide step %" in r:
            r["Slide step %"] = "—" if r["Slide step %"] is None else f"{r['Slide step %']}%"
    return ui_helpers.render_dict_table(shown, empty_message="No video timing in this range yet.")


def review_rows(rows):
    out = []
    for r in rows:
        out.append({
            "Date": r.game_date.strftime("%m/%d/%y"),
            "Inning": f"{'Top' if r.is_top else 'Bot'} {r.inning_number}" if r.inning_number else "",
            "Pitcher": r.pitcher_name or f"{r.pitcher_team or 'Opponent'} #{r.awre_pitcher_id}",
            "Count": f"{r.balls_before}-{r.strikes_before}",
            "Runners": r.bases or "",
            "Time to release": _s(float(r.time_to_release)) if r.time_to_release is not None else "—",
            "Hold": _s(float(r.hold_time), 1) if r.hold_time is not None else "—",
            "Leg lift": {"normal": "Normal", "slide": "Slide step"}.get((r.leg_lift_label or "").lower(), "auto"),
            "Why flagged": r.flag or "",
            "AWRE pitch": str(r.awre_log_id),
        })
    return out
