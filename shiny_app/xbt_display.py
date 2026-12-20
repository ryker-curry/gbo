"""
GBO -- Extra bases taken: what the pages show (Dec 2026, Ryker).

Running Game (staff): PSU runners vs D2, what PSU's defense allows, the PSU
leaderboard, allowed by where the hit went, unclear plays to check.
Hitter Deep Dive (Summary tab): the player's own line, players see their own.
Opponent scouting sheet: the team's line against all of D2 and against PSU.
Numbers: analytics/xbt_stats.py. Rules: analytics/xbt.py.
"""
from html import escape

from shiny import ui

import ui_helpers
from analytics import xbt, xbt_stats as xs

DEF = ("XBT% = how often a runner takes the extra base when he can: 1st to 3rd on a single, 2nd to home on a "
       "single, 1st to home on a double. Thrown out trying counts as a chance. Left out: a runner blocked by the "
       "runner ahead, ground-rule doubles, and moving up on an error.")


def _pct(v):
    return "—" if v is None else f"{v:.1f}%"


def _signed(v):
    return "—" if v is None else f"{'+' if v > 0 else ''}{v:.1f}"


def _frac(t):
    return f"{t[0]}/{t[1]}" if t and t[1] else "—"


def d2_note():
    d = xs.d2()
    if not d.get("games"):
        return None
    return (f"D2 = {d['season']} box scores from 11 D2 conferences ({d['games']:,} games, {len(d['teams'])} teams). "
            f"D2 average XBT% {_pct(xs.d2_avg_pct())}.")


# ------------------------------------------------------------------ Running Game
def running_game_section(rows, review, seasons, season, update_msg=None):
    head = ui.div(
        ui.h5("Extra Bases Taken", class_="gbo-section-title", style="margin-top:28px;margin-bottom:0;"),
        ui.div(ui.input_select("rg_xbt_season", None, choices={str(s): f"{s} season" for s in seasons} or {"": "No seasons"},
                               selected=str(season) if season else None, width="150px"),
               ui.input_action_button("rg_xbt_update", "Update from box scores", class_="btn-outline-secondary btn-sm"),
               style="display:flex;gap:8px;align-items:center;"),
        style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;",
    )
    parts = [head, ui.p(DEF, class_="text-muted small")]
    if update_msg:
        parts.append(ui.div(update_msg, class_="alert alert-info py-2 small"))
    if not rows:
        parts.append(ui_helpers.empty_state("No box-score plays loaded for this season yet. Press Update from box scores "
                                            "after a game (spring 2026: python3 -m migrations.migrate_xbt)."))
        return ui.div(*parts)

    tl = xs.team_lines(rows)
    psu, allowed = tl["psu"], tl["allowed"]
    off_rank, def_rank = xs.team_rank("Pittsburg State", "off"), xs.team_rank("Pittsburg State", "def")
    avg = xs.d2_avg_pct()

    def vs_avg(v, higher_good=True):
        if v is None or avg is None:
            return None, None
        d = v - avg
        if higher_good:
            return f"{abs(d):.1f} pts {'above' if d > 0 else 'below'} D2 avg", (d > 0) if abs(d) >= 1 else None
        return f"{abs(d):.1f} pts {'better' if d < 0 else 'worse'} than D2 avg", (d < 0) if abs(d) >= 1 else None

    d1, p1 = vs_avg(psu["xbt_pct"])
    d2_, p2 = vs_avg(allowed["xbt_pct"], higher_good=False)
    parts.append(ui_helpers.render_kpi_cards([
        {"label": "PSU runners XBT%", "value": _pct(psu["xbt_pct"]), "sub": f"{psu['xb']} of {psu['chances']} chances",
         "delta": d1, "delta_positive": p1},
        {"label": "Extra bases vs average", "value": _signed(psu["above_avg"]),
         "sub": f"vs an average D2 runner on the same chances ({psu['expected']})"},
        {"label": "Runners rank in D2 (2026)", "value": f"{off_rank['rank']} of {off_rank['of']}" if off_rank else "—",
         "sub": "1 = most extra bases taken"},
        {"label": "Opponents' XBT% vs PSU", "value": _pct(allowed["xbt_pct"]),
         "sub": f"{allowed['xb']} of {allowed['chances']} chances", "delta": d2_, "delta_positive": p2},
        {"label": "Defense rank in D2 (2026)", "value": f"{def_rank['rank']} of {def_rank['of']}" if def_rank else "—",
         "sub": "1 = fewest extra bases allowed"},
    ]))
    if off_rank or def_rank:
        parts.append(ui.p("D2 ranks use each team's full 2026 season (teams with 40+ chances).", class_="text-muted small"))

    bc = {r["chance"]: r for r in xs.by_chance(rows, True)}
    ba = {r["chance"]: r for r in xs.by_chance(rows, False)}
    parts.append(ui.h6("By type of chance", style="margin-top:14px;"))
    parts.append(ui_helpers.render_dict_table([
        {"Chance": k, "PSU runners": f"{_pct(bc[k]['pct'])} ({bc[k]['xb']}/{bc[k]['chances']})",
         "Opponents vs PSU": f"{_pct(ba[k]['pct'])} ({ba[k]['xb']}/{ba[k]['chances']})", "D2 average": _pct(bc[k]["d2_pct"])}
        for k in bc]))

    lines = xs.runner_lines(rows)
    parts.append(ui.h6("PSU runners", style="margin-top:14px;"))
    parts.append(ui_helpers.render_dict_table([
        {"Runner": r["runner"] + (" *" if r["small"] else ""), "Chances": r["chances"], "XBT%": _pct(r["xbt_pct"]),
         "1st to 3rd on 1B": _frac(r["S1"]), "2nd to home on 1B": _frac(r["S2"]), "1st to home on 2B": _frac(r["D1"]),
         "Thrown out": r["outs"], "XB vs avg": _signed(r["above_avg"]),
         "D2 pct": str(r["d2_pctile"]) if r["d2_pctile"] is not None else "—"} for r in lines]))
    parts.append(ui.p("Each cell is extra bases taken / chances. XB vs avg = extra bases taken minus what an average D2 "
                      "runner takes on the same chances. D2 pct = percentile of his XBT% among D2 runners with "
                      f"{xs.MIN_RUNNER}+ chances. * fewer than {xs.MIN_RUNNER} chances: small sample, no percentile -- "
                      "read XB vs avg instead (a few plays swing XBT% a lot).", class_="text-muted small"))

    ah = xs.allowed_by_hit(rows)
    if ah:
        parts.append(ui.h6("PSU defense: extra bases allowed by where the hit went", style="margin-top:14px;"))
        parts.append(ui_helpers.render_dict_table([
            {"Hit to": r["hit_to"], "Chances": r["chances"], "Extra bases": r["xb"], "XBT%": _pct(r["pct"])} for r in ah]))
        parts.append(ui.p("Direction from the box-score wording ('singled to right center'). Grounders through the "
                          "infield are listed separately.", class_="text-muted small"))

    if review:
        parts.append(ui.h6(f"Unclear plays to check ({len(review)})", style="margin-top:14px;"))
        parts.append(ui.p("The play-by-play couldn't place a runner. These stay out of every number until you count "
                          "them as read or drop them.", class_="text-muted small"))
        parts.append(ui_helpers.render_dict_table([
            {"Date": f"{r['game_date']:%m/%d}" if r["game_date"] else "", "Inning": r["inning"],
             "Runner": r["runner_name"], "Chance": xbt.CHANCE_LABEL[r["chance"]],
             "Read as": xbt.RESULT_LABEL.get(r["result"], r["result"]), "Why": r["flags"] or "",
             "Play-by-play": r["play_text"]} for r in review]))
        parts.append(ui.layout_columns(
            ui.input_select("rg_xbt_pick", "Play", choices={str(r["xbt_chance_id"]): f"{r['game_date']:%m/%d} {r['inning']} "
                                                                                      f"{r['runner_name']} ({r['chance']})"
                                                             for r in review}, width="100%"),
            ui.div(ui.input_action_button("rg_xbt_keep", "Count it as read", class_="btn-primary"),
                   ui.input_action_button("rg_xbt_drop", "Drop it", class_="btn-outline-danger"),
                   style="display:flex;gap:8px;align-items:end;height:100%;"),
            col_widths=[7, 5]))
    note = d2_note()
    if note:
        parts.append(ui.p(note, class_="text-muted small"))
    return ui.div(*parts)


# ------------------------------------------------------------------ Hitter Deep Dive
def hitter_section(line, name=None):
    """Player's own XBT line, every season he has."""
    if not line:
        return None
    cards, rows = [], []
    cur = line["seasons"][0]
    avg = xs.d2_avg_pct()
    delta = None
    if cur["xbt_pct"] is not None and avg is not None and not cur["small"]:
        d = cur["xbt_pct"] - avg
        delta = (f"{abs(d):.1f} pts {'above' if d > 0 else 'below'} D2 avg", (d > 0) if abs(d) >= 1 else None)
    cards.append({"label": f"XBT% ({cur['season']})", "value": _pct(cur["xbt_pct"]),
                  "sub": f"{cur['xb']} of {cur['chances']} chances" + (" · small sample" if cur["small"] else ""),
                  **({"delta": delta[0], "delta_positive": delta[1]} if delta else {})})
    cards.append({"label": "Extra bases vs average", "value": _signed(cur["above_avg"]),
                  "sub": "vs an average D2 runner on the same chances"})
    cards.append({"label": "D2 percentile", "value": str(cur["d2_pctile"]) if cur["d2_pctile"] is not None else "—",
                  "sub": f"among D2 runners with {xs.MIN_RUNNER}+ chances" if cur["d2_pctile"] is not None else f"shows at {xs.MIN_RUNNER}+ chances"})
    for s in line["seasons"]:
        rows.append({"Season": s["season"], "Chances": s["chances"], "XBT%": _pct(s["xbt_pct"]),
                     "1st to 3rd on 1B": _frac(s["S1"]), "2nd to home on 1B": _frac(s["S2"]),
                     "1st to home on 2B": _frac(s["D1"]), "Thrown out": s["outs"], "XB vs avg": _signed(s["above_avg"])})
    return ui.div(
        ui.p(ui.strong("Baserunning: extra bases taken"), style="margin:18px 0 4px;"),
        ui_helpers.render_kpi_cards(cards),
        ui_helpers.render_dict_table(rows),
        ui.p(DEF + " From box-score play-by-play; the page's date and pitch filters don't apply.",
             class_="text-muted small"),
    )


# ------------------------------------------------------------------ scouting sheet (HTML)
def scouting_block(sc) -> str:
    if not sc:
        return ""
    s, v = sc.get("season_line"), sc.get("vs_psu")
    parts = []
    if s:
        parts.append(f'<tr><td class="l">{sc["season"]} season vs D2</td><td><b>{_pct(s["xbt_pct"])}</b></td>'
                     f'<td>{s["xb"]}/{s["chances"]}</td><td>{s["rank"]} of {s["of"]}</td></tr>')
    if v:
        parts.append(f'<tr><td class="l">vs PSU</td><td><b>{_pct(v["xbt_pct"])}</b></td><td>{v["xb"]}/{v["chances"]}</td><td>—</td></tr>')
    read = f' <b>{escape(sc["read"])}</b>.' if sc.get("read") else ""
    return ('<h2 style="margin-top:10px">Running: extra bases taken</h2>'
            '<table class="mini"><thead><tr><th class="l"></th><th>XBT%</th><th>XB / chances</th><th>D2 rank</th></tr></thead>'
            f'<tbody>{"".join(parts)}</tbody></table>'
            f'<p class="muted small">{read} How often their runners go 1st to 3rd on a single, score from 2nd on a single '
            f'or score from 1st on a double. D2 average {_pct(sc.get("d2_avg"))}; rank 1 = most aggressive of the D2 teams '
            'with 40+ chances.</p>')
