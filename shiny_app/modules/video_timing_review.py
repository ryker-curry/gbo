"""
GBO -- Video Timing Review (Nov 2026, Ryker). Staff only. Pitches the video
script wasn't sure about. Open the pitch in AWRE (or the review picture on the
tracker Mac), then keep it or leave it out of every stat.
"""

from datetime import datetime

from shiny import module, ui, render, reactive

from database import get_session
from models import VideoPitchTiming
from analytics import video_timing as vt
from analytics import leg_lift
import video_timing_display as vtd
import ui_helpers

STAFF_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst", "Video Coordinator")


@module.ui
def video_timing_review_ui():
    return ui.div(
        ui_helpers.page_header("Video Timing Review", "Pitches the video timing wasn't sure about"),
        ui.output_ui("vr_body"),
        ui.hr(),
        ui.output_ui("vr_legs"),
        ui_helpers.page_footer(),
    )


@module.server
def video_timing_review_server(input, output, session, app_state):
    tick = reactive.value(0)

    def _allowed():
        return app_state.is_authenticated() and app_state.role_name() in STAFF_ROLES

    @render.ui
    def vr_body():
        if not app_state.is_authenticated():
            return None
        if not _allowed():
            return ui.p("You don't have access to this page.", class_="text-danger")
        tick()
        db = get_session()
        try:
            rows = vt.review_queue(db)
        finally:
            db.close()
        if not rows:
            return ui_helpers.empty_state("Nothing waiting for review.")
        choices = {str(r.timing_id): f"{r.game_date:%m/%d} {('Top' if r.is_top else 'Bot')} {r.inning_number} "
                                     f"{r.pitcher_name or 'Opponent'} {r.balls_before}-{r.strikes_before} ({r.awre_log_id})"
                   for r in rows}
        return ui.div(
            ui.p(f"{len(rows)} pitches flagged. Kept pitches count in every stat; left-out pitches don't. "
                 "Review pictures are in gbo-tracker's output/<game>/review folder on the tracker Mac.",
                 class_="text-muted small"),
            ui_helpers.render_dict_table(vtd.review_rows(rows)),
            ui.layout_columns(
                ui.input_select("vr_pick", "Pitch", choices=choices, width="100%"),
                ui.div(ui.input_action_button("vr_keep", "Looks right, keep it", class_="btn-primary"),
                       ui.input_action_button("vr_drop", "Wrong, leave it out", class_="btn-outline-danger"),
                       style="display:flex; gap:8px; align-items:end; height:100%;"),
                col_widths=[7, 5],
            ),
        )

    def _set(status):
        if not _allowed() or "vr_pick" not in input or not input.vr_pick():
            return
        db = get_session()
        try:
            r = db.query(VideoPitchTiming).filter(VideoPitchTiming.timing_id == int(input.vr_pick())).first()
            if r is not None:
                r.review_status = status
                r.reviewed_by_user_id = app_state.user_id()
                r.reviewed_at = datetime.utcnow()
                db.commit()
        finally:
            db.close()
        tick.set(tick() + 1)

    @reactive.effect
    @reactive.event(input.vr_keep)
    def _keep():
        _set("confirmed")

    @reactive.effect
    @reactive.event(input.vr_drop)
    def _drop():
        _set("rejected")

    # ---- Leg lift labels (Dec 18 2026, Ryker): fix a pitch's normal / slide step
    # by hand. A hand label wins over the automatic one (analytics/leg_lift.py).
    @render.ui
    def vr_legs():
        if not _allowed():
            return None
        tick()
        db = get_session()
        try:
            rows = vt.base_query(db, include_flagged=True).filter(VideoPitchTiming.runners_on.is_(True)).all()
        finally:
            db.close()
        head = [ui.h5("Leg lift labels", class_="gbo-section-title"),
                ui.p("Normal or slide step on every runners-on pitch. The automatic label compares the pitch with his "
                     f"own normal move: a slide step is at least {leg_lift.SLIDE_QUICKER_S:.2f} s quicker to release AND "
                     f"a lower leg lift (or {leg_lift.SLIDE_QUICKER_ALONE_S:.2f} s quicker when there's no lift reading). "
                     f"He needs {leg_lift.MIN_PITCHES} stretch pitches before pitches get labeled. Fix any pitch here; "
                     "your label wins.", class_="text-muted small")]
        if not rows:
            return ui.div(*head, ui_helpers.empty_state("No timed runners-on pitches yet."))
        games = {}
        for r in rows:
            if r.game_date is not None:
                games.setdefault((r.game_date, r.opponent_name or ""), None)
        game_choices = {f"{d.isoformat()}|{o}": f"{d:%m/%d/%y} {o}".strip() for d, o in sorted(games, reverse=True)}
        with reactive.isolate():
            cur = input.vr_leg_game() if "vr_leg_game" in input else None
        return ui.div(*head,
                      ui.input_select("vr_leg_game", "Game", choices=game_choices,
                                      selected=cur if cur in game_choices else None, width="320px"),
                      ui.output_ui("vr_leg_table"))

    def _leg_rows(db):
        d, opp = input.vr_leg_game().split("|", 1)
        from datetime import date as _date
        rows = (vt.base_query(db, include_flagged=True).filter(VideoPitchTiming.runners_on.is_(True),
                                         VideoPitchTiming.game_date == _date.fromisoformat(d)).all())
        rows = [r for r in rows if (r.opponent_name or "") == opp]
        rows.sort(key=lambda r: (r.inning_number or 0, float(r.release_epoch) if r.release_epoch is not None else 0,
                                 r.awre_log_id or 0))
        keys = {leg_lift.pitcher_key(r) for r in rows}
        hist = [h for h in vt.base_query(db).all() if leg_lift.pitcher_key(h) in keys]
        return rows, leg_lift.label_rows(rows, history=hist)

    @render.ui
    def vr_leg_table():
        if not _allowed() or "vr_leg_game" not in input or not input.vr_leg_game():
            return None
        tick()
        db = get_session()
        try:
            rows, labels = _leg_rows(db)
        finally:
            db.close()
        table = [{"Inning": f"{'Top' if r.is_top else 'Bot'} {r.inning_number}" if r.inning_number else "",
                  "Pitcher": r.pitcher_name or f"{r.pitcher_team or 'Opponent'} #{r.awre_pitcher_id}",
                  "Count": f"{r.balls_before}-{r.strikes_before}",
                  "To release": f"{float(r.time_to_release):.2f}" if r.time_to_release is not None else "—",
                  "Leg lift reading": f"{float(r.leg_lift):.2f}" if r.leg_lift is not None else "—",
                  "Label": leg_lift.LABELS.get(labels.get(id(r)), "not enough to label"),
                  "By": "hand" if (r.leg_lift_label or "").lower() in leg_lift.LABELS else "auto",
                  "AWRE pitch": str(r.awre_log_id)} for r in rows]
        choices = {str(r.timing_id): f"{t['Inning']} {t['Pitcher']} {t['Count']} -- {t['Label']} ({t['By']})"
                   for r, t in zip(rows, table)}
        return ui.div(
            ui_helpers.render_dict_table(table),
            ui.layout_columns(
                ui.input_select("vr_leg_pick", "Pitch", choices=choices, width="100%"),
                ui.div(ui.input_action_button("vr_leg_normal", "Normal", class_="btn-outline-secondary"),
                       ui.input_action_button("vr_leg_slide", "Slide step", class_="btn-primary"),
                       ui.input_action_button("vr_leg_auto", "Back to automatic", class_="btn-outline-secondary"),
                       style="display:flex; gap:8px; align-items:end; height:100%;"),
                col_widths=[6, 6],
            ),
        )

    def _set_leg(value):
        if not _allowed() or "vr_leg_pick" not in input or not input.vr_leg_pick():
            return
        db = get_session()
        try:
            r = db.query(VideoPitchTiming).filter(VideoPitchTiming.timing_id == int(input.vr_leg_pick())).first()
            if r is not None:
                r.leg_lift_label = value
                r.reviewed_by_user_id = app_state.user_id()
                r.reviewed_at = datetime.utcnow()
                db.commit()
        finally:
            db.close()
        tick.set(tick() + 1)

    @reactive.effect
    @reactive.event(input.vr_leg_normal)
    def _leg_normal():
        _set_leg("normal")

    @reactive.effect
    @reactive.event(input.vr_leg_slide)
    def _leg_slide():
        _set_leg("slide")

    @reactive.effect
    @reactive.event(input.vr_leg_auto)
    def _leg_auto():
        _set_leg(None)
