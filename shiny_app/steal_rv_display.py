"""
GBO -- Basestealing run value: what the pages show (Dec 31 2026, Ryker).

Running Game (staff): PSU as a team and every PSU runner. Hitter Deep Dive:
the player's own line. Opponent scouting sheet: their runners, and how well
they stop steals. Numbers: analytics/steal_rv.py.
"""

from html import escape

from shiny import ui

import ui_helpers
from analytics.steal_rv import MIN_RANK

DEF = ("Steal runs = runs he added by stealing, next to an average D2 runner with the same chances. Stealing helps, getting caught or "
       "picked off hurts. 0 is average.")
LIMITS = ("From box scores, so a chance is a plate appearance with a base open to steal, not a pitch. Box scores rarely name the catcher, so the "
          "comparison is mostly against that team and pitcher. Attempt % and SB % leave out pickoffs. Steals of home and the back runner "
          "on a double steal aren't counted.")


def _pct(v):
    return "—" if v is None else f"{v:.0f}%"


def _runs(v):
    r = round(v, 1)
    return "0.0" if r == 0 else f"{r:+.1f}"


def _rank(r, n):
    return "—" if r is None else f"{r} of {n}"


def running_game_section(season, t, rows, n_teams, n_runners):
    head = ui.h5(f"Base Stealing{f' ({season})' if season else ''}", class_="gbo-section-title", style="margin-top:28px;")
    if t is None:
        return ui.div(head, ui_helpers.empty_state("No steal numbers loaded yet."))
    return ui.div(
        head, ui.p(DEF, class_="text-muted small"),
        ui_helpers.render_kpi_cards([
            {"label": "PSU steal runs", "value": _runs(t.run_steal_runs), "sub": f"ranked {_rank(t.run_rank, n_teams)} D2 teams"},
            {"label": "PSU steals", "value": f"{t.run_sb} of {t.run_sb + t.run_cs}", "sub": f"{_pct(t.run_sb_pct)} · {t.run_po} picked off"},
            {"label": "Runs saved vs their runners", "value": _runs(t.def_runs_saved), "sub": f"ranked {_rank(t.def_rank, n_teams)} D2 teams"},
            {"label": "Steals allowed", "value": f"{t.def_sb} of {t.def_sb + t.def_cs}", "sub": f"{_pct(t.def_sb_pct)} · we picked off {t.def_po}"},
        ]),
        ui.h6("PSU runners", style="margin-top:14px;"),
        ui_helpers.render_dict_table([
            {"Runner": r.runner, "Chances": r.opps, "SB": r.sb, "CS": r.cs, "Picked off": r.po, "Attempt %": _pct(r.att_pct), "SB %": _pct(r.sb_pct),
             "Bases gained": "—" if r.bases_gained is None else f"{r.bases_gained:+.1f}", "Steal runs": _runs(r.steal_runs),
             "D2 rank": _rank(r.d2_rank, n_runners)} for r in rows]),
        ui.p(f"Ranks cover the {n_teams} D2 teams we have box scores for, not all of D2. A runner needs {MIN_RANK}+ chances. Bases gained = extra bases next to that same average runner; steal runs also charge him for outs. " + LIMITS, class_="text-muted small"),
    )


def hitter_section(lines):
    """A player's own seasons, or None."""
    if not lines:
        return None
    r, n = lines[0]
    return ui.div(
        ui.p(ui.strong("Baserunning: stealing bases"), style="margin:18px 0 4px;"),
        ui_helpers.render_kpi_cards([
            {"label": f"Steal runs ({r.season})", "value": _runs(r.steal_runs), "sub": "0 = average D2 runner"},
            {"label": "Steals", "value": f"{r.sb} of {r.sb + r.cs}" if r.sb + r.cs else "None tried", "sub": f"{r.opps} chances · {r.po} picked off"},
            {"label": "D2 rank", "value": _rank(r.d2_rank, n), "sub": f"on teams we have box scores for, {MIN_RANK}+ chances"},
        ]),
        ui_helpers.render_dict_table([
            {"Season": x.season, "Chances": x.opps, "SB": x.sb, "CS": x.cs, "Picked off": x.po, "Attempt %": _pct(x.att_pct), "SB %": _pct(x.sb_pct),
             "Steal runs": _runs(x.steal_runs)} for x, _ in lines]),
        ui.p(DEF + " " + LIMITS + " The page's date and pitch filters don't apply.", class_="text-muted small"),
    )


def scouting_block(sc) -> str:
    if not sc:
        return ""
    t, n = sc["team"], sc["teams_ranked"]
    rows = "".join(f'<tr><td class="l"><b>{escape(r.runner)}</b></td><td>{r.sb}-{r.cs}</td><td>{r.po}</td><td>{r.opps}</td><td>{_pct(r.att_pct)}</td>'
                   f'<td>{_runs(r.steal_runs)}</td><td>{r.d2_rank or "—"}</td></tr>' for r in sc["runners"])
    table = ('<table class="mini"><thead><tr><th class="l">Runner</th><th>SB-CS</th><th>Picked off</th><th>Chances</th><th>Attempt %</th>'
             f'<th>Steal runs</th><th>D2 rank</th></tr></thead><tbody>{rows}</tbody></table>') if rows else '<p class="muted">Nobody on their team ran much.</p>'
    line = lambda read, words: f'<p style="margin:3px 0">{f"<b>{read}.</b> " if read else ""}{words}</p>'
    return (f'<h2 style="margin-top:10px">Stealing bases: {escape(t.team)}, {sc["season"]}</h2>'
            + line(sc["run_read"], f'Their runners: {t.run_sb} steals, {t.run_cs} caught, {_runs(t.run_steal_runs)} steal runs'
                   + (f' ({t.run_rank} of {n} D2 teams).' if t.run_rank else "."))
            + line(sc["def_read"], f'Running on them: opponents stole {t.def_sb} of {t.def_sb + t.def_cs}, {t.def_po} picked off, {_runs(t.def_runs_saved)} runs saved'
                   + (f' ({t.def_rank} of {n}).' if t.def_rank else "."))
            + table + f'<p class="muted small">Their most active runners that season, so check who is still there. Steal runs: 0 = average D2 runner. '
            f'Rank is out of {sc["runners_ranked"]:,} runners with {MIN_RANK}+ chances, on D2 teams we have box scores for.</p>')
