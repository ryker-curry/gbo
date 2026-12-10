"""
GBO -- Opponent Pitchers page (Dec 2026, Ryker). Staff only.

Every opposing pitcher who has thrown at our park gets a SmartPark report
that stays in GBO: pick their team, pick the pitcher, print it for the
dugout. Reports update as soon as a SmartPark game is imported, so a
Friday starter we see again Sunday out of the pen already has a report.
Math: analytics/opponent_pitcher_report.py. Sheet: visualizations/opponent_pitcher_sheet.py.
"""

from shiny import module, ui, render, req

from database import get_session
from analytics import opponent_pitcher_report as opr
from analytics.weekly_report import season_start
from visualizations.opponent_pitcher_sheet import render_pitcher, render_staff
import ui_helpers

STAFF_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst", "Video Coordinator")
ALL = "__all__"
PSU = "psu"          # Dec 9 2026: our own pitchers in the same report (January intrasquads)

PRINT_JS = """
(function(){var el=document.querySelector('.gbo-opr');if(!el){return;}
var css=Array.from(document.querySelectorAll('style')).map(function(s){return s.outerHTML;}).filter(function(h){return h.indexOf('.gbo-opr')>-1;}).join('');
var w=window.open('','_blank');if(!w){alert('Allow pop-ups for this site to print the report.');return;}
w.document.write('<!doctype html><html><head><meta charset="utf-8"><title>Opponent Pitcher Report</title>'+css+'<style>@page{size:letter landscape;margin:.35in} body{margin:0;background:#fff}</style></head><body>'+el.outerHTML+'</body></html>');
w.document.close();w.focus();setTimeout(function(){w.print();},300);})();
"""


@module.ui
def opponent_pitchers_ui():
    return ui.div(
        ui_helpers.page_header("Opponent Pitchers",
                               "SmartPark reports on every pitcher who has thrown at our park -- kept for the next time we see him. "
                               "Pick Pitt State for our own pitchers (intrasquad scouting)."),
        ui.div(
            ui.output_ui("op_pickers"),
            ui.tags.button("Print / save as PDF", type="button", class_="btn btn-primary btn-sm", onclick=PRINT_JS,
                           style="align-self:flex-end;margin-bottom:16px;"),
            style="display:flex;gap:16px;flex-wrap:wrap;align-items:flex-start;",
        ),
        ui.output_ui("op_sheet"),
        ui_helpers.page_footer(),
    )


@module.server
def opponent_pitchers_server(input, output, session, app_state):
    def _allowed():
        return app_state.is_authenticated() and app_state.role_name() in STAFF_ROLES

    def _range():
        if "op_range" in input and input.op_range() == "season":
            return season_start(), None
        return None, None

    @render.ui
    def op_pickers():
        if not app_state.is_authenticated():
            return None
        if not _allowed():
            return ui.p("You don't have access to this page.", class_="text-danger")
        db = get_session()
        try:
            teams = opr.teams_with_pitchers(db)
            frm, to = _range()
            psu = opr.psu_pitchers(db, frm, to)
            if not teams and not psu:
                return ui_helpers.empty_state(
                    "No opponent pitchers yet. Reports appear here once a home game is imported on Import SmartPark Game.")
            team_choices = {PSU: f"Pitt State -- our pitchers ({len(psu)})"} if psu else {}
            team_choices.update({str(t): f"{n} ({c} pitcher{'s' if c != 1 else ''})" for t, n, c in teams})
            team_sel = input.op_team() if "op_team" in input and input.op_team() in team_choices else next(iter(team_choices))
            ps = psu if team_sel == PSU else opr.team_pitchers(db, int(team_sel), frm, to)
        finally:
            db.close()
        hand = {"R": "RHP", "L": "LHP"}
        choices = {str(p["id"]): (f'{p["name"]} ({hand.get(p["throws"], "P")}) · {p["pitches"]} pitches, '
                                  f'{p["outings"]} outing{"s" if p["outings"] != 1 else ""}'
                                  + (f', last {p["last"].strftime("%m/%d/%y")}' if p["last"] else ""))
                   for p in ps}
        if choices:
            choices[ALL] = "All our pitchers (two pages each)" if team_sel == PSU else "All their pitchers (two pages each)"
        cur = input.op_pitcher() if "op_pitcher" in input and input.op_pitcher() in choices else next(iter(choices), None)
        return ui.div(
            ui.input_select("op_team", "Team", team_choices, selected=team_sel),
            ui.input_select("op_pitcher", "Pitcher", choices, selected=cur) if choices
            else ui.p("No pitchers in this range.", class_="text-muted", style="margin-top:28px"),
            ui.input_select("op_range", "Games", {"all": "Every game we've seen him", "season": "This season"},
                            selected=input.op_range() if "op_range" in input else "all"),
            style="display:flex;gap:16px;flex-wrap:wrap;",
        )

    @render.ui
    def op_sheet():
        if not _allowed():
            return None
        req("op_pitcher" in input and input.op_pitcher())
        frm, to = _range()
        db = get_session()
        try:
            psu = input.op_team() == PSU
            one = opr.psu_report if psu else opr.report
            if input.op_pitcher() == ALL:
                ids = [p["id"] for p in (opr.psu_pitchers(db, frm, to) if psu else opr.team_pitchers(db, int(input.op_team()), frm, to))]
                reps = [r for r in (one(db, i, frm, to) for i in ids) if r]
                if not reps:
                    return ui_helpers.empty_state("No SmartPark readings on their pitchers in this range.")
                return ui.HTML(render_staff(reps))
            rep = one(db, int(input.op_pitcher()), frm, to)
        finally:
            db.close()
        if rep is None:
            return ui_helpers.empty_state("No SmartPark readings on him in this range.")
        return ui.HTML(render_pitcher(rep))
