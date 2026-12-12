"""
GBO -- Play Race panel (Dec 2026, Ryker). One small Shiny module (play type
filter -> play picker -> diagram + race summary) that the Running Game page and
both Game Breakdown pages drop in. The parent passes `get_plays`, a zero-arg
callable returning a list of analytics.play_race.Play -- today that is the
sample plays; once the video timing models are locked it becomes the real
plays for that page's date range / game.
"""

from shiny import module, ui, render, reactive, req

from analytics import play_race as pr
import play_race_display as prd

ALL = "all"


@module.ui
def play_race_panel_ui():
    return ui.div(
        ui.output_ui("pr_filters"),
        ui.output_ui("pr_body"),
    )


@module.server
def play_race_panel_server(input, output, session, get_plays):

    @reactive.calc
    def _plays():
        return list(get_plays() or [])

    @render.ui
    def pr_filters():
        plays = _plays()
        if not plays:
            return None
        types = {ALL: "All plays"}
        types.update({k: v for k, v in pr.PLAY_TYPES.items() if any(p.play_type == k for p in plays)})
        with reactive.isolate():
            cur = input.pr_type() if "pr_type" in input else ALL
        return ui.div(
            ui.input_radio_buttons("pr_type", None, choices=types, selected=cur if cur in types else ALL, inline=True),
            ui.output_ui("pr_play_picker"),
            style="display:flex; flex-wrap:wrap; gap:16px; align-items:flex-end;",
        )

    @render.ui
    def pr_play_picker():
        req("pr_type" in input)
        shown = pr.plays_by_type(_plays(), input.pr_type())
        if not shown:
            return None
        choices = prd.play_choices(shown)
        with reactive.isolate():
            cur = input.pr_play() if "pr_play" in input else None
        return ui.input_select("pr_play", "Play", choices=choices, selected=cur if cur in choices else None, width="380px")

    @render.ui
    def pr_body():
        plays = _plays()
        if not plays:
            return prd.ui_helpers.empty_state("No plays timed for this yet.")
        req("pr_play" in input)
        return prd.play_view(pr.find_play(plays, input.pr_play()))
