"""
GBO -- Running Game page (Nov 2026, Ryker). Staff only. Every pitcher's times
from the stretch (time to release, time to plate), hold time and tempo, from
AWRE video timing. Slowest to the plate first: those are the steal risks.
Math: analytics/video_timing.py. Display: video_timing_display.py.
"""

from datetime import date

from shiny import module, ui, render, req

from database import get_session
from analytics import video_timing as vt
from analytics.weekly_report import season_start
import video_timing_display as vtd
import play_race_panel
import ui_helpers
from analytics import play_race

STAFF_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst", "Video Coordinator")


@module.ui
def running_game_ui():
    return ui.div(
        ui_helpers.page_header("Running Game", "Times to the plate, holds and tempo from game video"),
        ui.output_ui("rg_filters"),
        ui.output_ui("rg_body"),
        # Dec 2026, Ryker: Play Races (UAB-style 2D tracking) -- defense clock vs runner clock.
        ui.output_ui("rg_play_races"),
        ui_helpers.page_footer(),
    )


@module.server
def running_game_server(input, output, session, app_state):
    def _allowed():
        return app_state.is_authenticated() and app_state.role_name() in STAFF_ROLES

    @render.ui
    def rg_filters():
        if not app_state.is_authenticated():
            return None
        if not _allowed():
            return ui.p("You don't have access to this page.", class_="text-danger")
        return ui.layout_columns(
            ui.input_date("rg_from", "From", value=season_start()),
            ui.input_date("rg_to", "To", value=date.today()),
            ui.input_select("rg_team", "Pitchers", choices={"ours": "PSU", "opp": "Opponents", "all": "Both"}),
            col_widths=[4, 4, 4],
        )

    # Sample plays until the video timing models are locked; then this becomes
    # the real plays for the page's date range.
    play_race_panel.play_race_panel_server("rg_pr", get_plays=play_race.sample_plays)

    @render.ui
    def rg_play_races():
        if not _allowed():
            return None
        return ui.div(
            ui.h5("Play Races", class_="gbo-section-title", style="margin-top:28px;"),
            ui.p("Defense clock vs runner clock on grounders, double plays, steals and bunts, with every "
                 "fielder's path drawn to scale.", class_="text-muted small"),
            play_race_panel.play_race_panel_ui("rg_pr"),
        )

    @render.ui
    def rg_body():
        if not _allowed():
            return None
        req("rg_team" in input)
        db = get_session()
        try:
            rows = vt.staff_table(db, input.rg_from(), input.rg_to(), input.rg_team())
        finally:
            db.close()
        if not rows:
            return ui_helpers.empty_state("No video timing in this range yet. Import a game with scripts/import_video_timing.py.")
        return ui.div(
            ui.div(ui.h5("Pitchers", class_="gbo-section-title", style="margin-bottom:0;"),
                   ui_helpers.how_to_link("running_game"),
                   style="display:flex; justify-content:space-between; align-items:baseline; gap:10px;"),
            ui.p("Slowest to the plate first. Time to plate = first move to the ball reaching the catcher; "
                 "under about 1.3 s gives the catcher a real chance on a steal.", class_="text-muted small"),
            vtd.staff_table(rows),
            ui.p(vtd.BETA_NOTE, class_="text-muted small"),
        )
