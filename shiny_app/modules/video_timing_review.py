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
import video_timing_display as vtd
import ui_helpers

STAFF_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst", "Video Coordinator")


@module.ui
def video_timing_review_ui():
    return ui.div(
        ui_helpers.page_header("Video Timing Review", "Pitches the video timing wasn't sure about"),
        ui.output_ui("vr_body"),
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
