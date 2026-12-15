"""
GBO -- Game Rating display (Dec 2026, Ryker). Partly filled 5-star
ratings like a restaurant review (3.3 = three full stars and a third of
the fourth), always with the number beside them. Stars are a text glyph
drawn in GBO crimson, not emoji (GBO design rule).

  - player_card(): his own process + result for one game, on the Pitcher /
    Hitter Game Breakdown. Staff see it always; players only when
    PLAYERS_SEE_RATINGS is on, and never the tag.
  - coach_board(): every player in a game, best first, with tags
    (staff only) -- the Ratings tab on Team Game Report.

Math: analytics/game_rating.py.
"""

import os

from shiny import ui

import ui_helpers

# Ryker (Dec 15 2026): staff only until he turns it on. Set the environment
# variable GBO_GAME_RATINGS_PLAYERS to "on" (Posit Connect) to show players
# their own ratings (never tags).
PLAYERS_SEE_RATINGS = os.environ.get("GBO_GAME_RATINGS_PLAYERS", "off").strip().lower() == "on"
STAFF_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst", "Video Coordinator")
CRIMSON = "#BF1E2D"
TAG_CHIP = {"Earned": "good", "Unlucky": "gold", "Lucky": "watch", "Needs work": "flag"}
TAG_HELP = {
    "Earned": "Good process, good result.",
    "Unlucky": "Good process, the result didn't follow.",
    "Lucky": "Good result, but the process was below his usual.",
    "Needs work": "Process and result both below a typical day.",
}


def can_see(role_name):
    if role_name in STAFF_ROLES:
        return True
    return role_name == "Player" and PLAYERS_SEE_RATINGS


def stars(value, size_px=16):
    """Five stars, filled to value/5 (e.g. 3.3 -> 66%)."""
    if value is None:
        return ui.span("—", class_="text-muted")
    pct = max(0.0, min(100.0, float(value) / 5.0 * 100.0))
    base = f"position:relative;display:inline-block;line-height:1;font-size:{size_px}px;letter-spacing:0;white-space:nowrap;"
    return ui.span(
        ui.span("★" * 5, style="color:var(--gbo-border, #CFCFCF);opacity:.55;"),
        ui.span("★" * 5, style=f"position:absolute;left:0;top:0;overflow:hidden;width:{pct:.1f}%;color:{CRIMSON};"),
        style=base, title=f"{float(value):.1f} out of 5", role="img", **{"aria-label": f"{float(value):.1f} out of 5"},
    )


def stars_with_number(value, size_px=16):
    num = "—" if value is None else f"{float(value):.1f}"
    return ui.span(stars(value, size_px), ui.span(num, style="margin-left:6px;font-weight:500;"),
                   style="white-space:nowrap;")


def tag_chip(tag, guardrail=False):
    if not tag:
        return ui.span("—", class_="text-muted")
    chip = ui_helpers.status_chip(TAG_CHIP.get(tag, "neutral"), tag)
    if guardrail:
        return ui.span(chip, ui.span(" *", title="Hard-contact guardrail: 75%+ hard contact on 4+ balls in play can't be Unlucky."))
    return chip


def _pct(v):
    return "—" if v is None else f"{100 * v:.0f}%"


def _tile(label, value, sub):
    return ui.div(
        ui.div(label, class_="gbo-kpi-label"),
        ui.div(f"{value:.1f}" if value is not None else "—", class_="gbo-kpi-value", style="margin:2px 0;"),
        stars(value, 20),
        ui.div(sub, class_="text-muted small", style="margin-top:4px;"),
        class_="gbo-kpi-card", style="min-width:160px;",
    )


def _inputs_line(row, side):
    if side == "pitcher":
        parts = [f"Strike {_pct(row.get('strike'))}", f"CSW {_pct(row.get('csw'))}",
                 "Miss " + ("—" if row.get("miss") is None else f"{row['miss']:.1f} in"),
                 "FB velo " + ("—" if row.get("stuff") is None else f"{row['stuff']:+.1f} mph vs his avg"),
                 f"Hard contact {_pct(row.get('hard'))}"]
    else:
        parts = [f"Decisions {_pct(row.get('decision'))}", f"Chase {_pct(row.get('chase'))}",
                 f"Zone contact {_pct(row.get('zone_contact'))}", f"Whiff {_pct(row.get('whiff'))}",
                 f"Hard contact {_pct(row.get('hard'))}"]
    return " · ".join(parts)


def drivers_text(row, side, short=False):
    from analytics import game_rating
    d = game_rating.drivers(row, side)
    if d is None:
        return None
    b, w = d["best"], d["worst"]
    if short:
        return f"+ {b['label']}" + (f" · − {w['label']}" if w else "")
    txt = f"Best: {b['label']} ({b['value']}), better than {b['pct']}% of outings like it."
    if w:
        txt += f" Hurt most: {w['label']} ({w['value']}), better than {w['pct']}%."
    return txt


def player_card(row, season_avg, side, role_name):
    """row: analytics.game_rating row (or None). side: 'pitcher' | 'hitter'."""
    if not can_see(role_name):
        return None
    staff = role_name in STAFF_ROLES
    title = "Game rating"
    if row is None:
        msg = ("Not rated: fewer than 15 pitches in this outing." if side == "pitcher"
               else "Not rated: fewer than 3 plate appearances in this game.")
        return ui_helpers.card(ui.p(msg, class_="text-muted small", style="margin:0;"), title=title, small=True)
    if side == "pitcher":
        sample = f"{row['pitches']} pitches · {row['bf']} batters · {'start' if row['role'] == 'SP' else 'relief'}"
    else:
        sample = f"{row['pa']} PA · {row['pitches']} pitches seen"
    avg_txt = None
    if season_avg and season_avg.get("games", 0) > 1:
        avg_txt = (f"Season average ({season_avg['games']} games): process "
                   f"{season_avg['process'] if season_avg['process'] is not None else '—'} · result "
                   f"{season_avg['result'] if season_avg['result'] is not None else '—'}")
    proc_sub = ("Not enough data this game" if row["process"] is None
                else "What he controlled" if staff else "What you controlled")
    right = tag_chip(row.get("tag"), row.get("guardrail")) if staff else None
    return ui_helpers.card(
        ui.div(_tile("Process", row["process"], proc_sub), _tile("Result", row["result"], "What happened"),
               style="display:flex;gap:12px;flex-wrap:wrap;"),
        ui.p(ui.strong("What drove it: "), drivers_text(row, side), style="margin:10px 0 0;font-size:.9rem;")
        if drivers_text(row, side) else None,
        ui.p(sample, class_="text-muted small", style="margin:8px 0 0;"),
        ui.p(avg_txt, class_="text-muted small", style="margin:2px 0 0;") if avg_txt else None,
        ui.p(_inputs_line(row, side), class_="text-muted small", style="margin:2px 0 0;") if staff else None,
        ui.p("1 to 5 vs. comparable outings this season; 3.5 is a typical day. Short outings are pulled toward the "
             "middle. Differences under half a point are normal game-to-game noise.",
             class_="text-muted small", style="margin:6px 0 0;"),
        ui.div(ui_helpers.how_to_link("game_rating", "How game ratings work"), style="margin-top:4px;"),
        title=title, right=right, small=True,
    )


def coach_board(rows, names, side, tag_filter=None):
    """rows: analytics.game_rating rows for one game. names: {player_id: display name}."""
    if tag_filter and tag_filter != "all":
        rows = [r for r in rows if r.get("tag") == tag_filter]
    if not rows:
        return ui_helpers.empty_state("No rated outings for this game." if not tag_filter or tag_filter == "all"
                                      else f"No {tag_filter} outings in this game.")
    head = ["Player", "Line", "Process", "Result", "Tag", "Drove it"]
    body = []
    for r in rows:
        if side == "pitcher":
            line = f"{'SP' if r['role'] == 'SP' else 'RP'} · {r['pitches']} P · {r['bf']} BF"
        else:
            line = f"{r['pa']} PA"
        body.append(ui.tags.tr(
            ui.tags.td(names.get(r["player_id"], f"Player {r['player_id']}")),
            ui.tags.td(line, class_="text-muted small"),
            ui.tags.td(stars_with_number(r["process"])),
            ui.tags.td(stars_with_number(r["result"])),
            ui.tags.td(tag_chip(r.get("tag"), r.get("guardrail")), title=TAG_HELP.get(r.get("tag"), "")),
            ui.tags.td(drivers_text(r, side, short=True) or "—", class_="small",
                       title=drivers_text(r, side) or ""),
        ))
    table = ui.tags.table(ui.tags.thead(ui.tags.tr(*[ui.tags.th(h) for h in head])), ui.tags.tbody(*body),
                          class_="table table-sm")
    return ui.div(table, class_="table-responsive")


def board_legend():
    return ui.p(
        "Process = what he controlled; Result = what happened (run value). 1 to 5 vs. comparable outings this "
        "season (starts and relief rated separately). Tags are staff only: ",
        *[ui.span(tag_chip(t), " ", TAG_HELP[t], " ") for t in TAG_CHIP],
        "* = hard-contact guardrail. Drove it: + biggest strength, − biggest drag (hover for numbers). ",
        ui_helpers.how_to_link("game_rating", "How game ratings work"),
        class_="text-muted small",
    )
