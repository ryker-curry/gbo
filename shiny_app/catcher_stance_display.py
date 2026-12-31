"""
GBO -- Catcher stance at release: what the pages show (Dec 31 2026, Ryker).
Hitter Deep Dive (his own season) and the opponent scouting sheet. Numbers:
analytics/catcher_stance.py.
"""

from html import escape

from shiny import ui

import ui_helpers
from analytics.catcher_stance import GROUPS, MIN_SPLIT

NOTE = ("From AWRE game video, at the moment the pitcher lets go. Knee down = a knee within 9 inches of the ground (Baseball Savant's rule). "
        "Leg out = left leg stretched to the side, sometimes with the right knee down too. Pitches the cameras couldn't measure are left out. Leg out can be missed: about 2 of 3 were caught when we checked.")
_p = lambda v: "—" if v is None else f"{v}%"


def catcher_section(cs):
    """One of our catchers' season, or None."""
    if not cs or not cs["summary"]["n"]:
        return None
    s = cs["summary"]
    rows = [{"": label, "Pitches": x["n"], "Knee down": _p(x["knee_pct"]), **{g: _p(x["mix"][g]) for g, _ in GROUPS}}
            for _, group in cs["splits"] for label, x in group]
    return ui.div(
        ui.p(ui.strong("Catching: stance at release"), style="margin:18px 0 4px;"),
        ui_helpers.render_kpi_cards([
            {"label": f"Knee down{' (' + cs['season'] + ')' if cs['season'] else ''}", "value": _p(s["knee_pct"]),
             "sub": f"{s['knee_down']} of {s['n']} pitches · {cs['games']} game{'s' if cs['games'] != 1 else ''}"}]
            + [{"label": g, "value": _p(s["mix"][g])} for g, _ in GROUPS]),
        ui_helpers.render_dict_table(rows) if rows else None,
        ui.p(NOTE + f" Splits need {MIN_SPLIT}+ pitches. The page's date and pitch filters don't apply.", class_="text-muted small"),
    )


def scouting_block(catchers) -> str:
    if not catchers:
        return ""
    cell = lambda x: f'{x["knee_pct"]}% <span class="muted small">({x["n"]})</span>' if x["n"] >= MIN_SPLIT else f'— <span class="muted small">({x["n"]})</span>'
    rows = "".join(f'<tr><td class="l"><b>{escape(c["name"])}</b></td><td>{cell(c["summary"])}</td><td>{cell(c["off"])}</td><td>{cell(c["on"])}</td>'
                   f'<td>{c["last"]:%m/%d/%y}</td></tr>' for c in catchers)
    return ('<h2 style="margin-top:10px">Their catchers: on a knee?</h2><table class="mini"><thead><tr><th class="l">Catcher</th><th>Knee down</th>'
            f'<th>Bases empty</th><th>Runners on</th><th>Last seen</th></tr></thead><tbody>{rows}</tbody></table>'
            f'<p class="muted small">How often he had a knee down when the pitcher let go, in games against us (pitches measured, {MIN_SPLIT}+ needed).</p>')
