"""
GBO -- Player dashboard, stats part (Dec 20 2026, Ryker). Data:
analytics/player_dashboard.py. Players land on it with stats-only mode on;
dashboard.py adds the development sections under it when the mode is off.

Sections: last outing, season line vs D2, next game + scouting report,
recent work. A two-way player picks Pitching / Hitting with the toggle in
dashboard.py's controls(). Links use admin_dashboard_display's click
handling, and only point at pages the player's sidebar has (nav.py gives
pitcher pages to is_pitcher players, hitter pages to everyone else, and
Scouting Reports to every player).
"""

from shiny import ui

import ui_helpers
from admin_dashboard_display import _go, click_script
from analytics import player_dashboard as pdash


def _table(headers, rows):
    return ui.div(ui.tags.table(
        ui.tags.thead(ui.tags.tr(*(ui.tags.th(h) for h in headers))),
        ui.tags.tbody(*(ui.tags.tr(*(ui.tags.td(c) for c in r)) for r in rows)),
        class_="table table-sm gbo-table"), class_="table-responsive")


def _stat_tiles(stats):
    return ui.div(*(ui_helpers.kpi_tile(label, "—" if v is None else (f"{v:.1f}%" if label == "Strike %" and isinstance(v, (int, float)) else v))
                    for label, v in stats), class_="gbo-kpi-row")


def _own_side(player, side):
    """True when this side's pages are in his sidebar."""
    return bool(player.is_pitcher) == (side == "pitching")


def last_card(d):
    last, player, side = d["last"], d["player"], d["side"]
    title = "Last outing" if side == "pitching" else "Last game"
    if not last:
        return ui_helpers.card(ui_helpers.empty_state("No games charted yet."), title=title)
    head = ui.div(ui.strong(f"{last['date'].strftime('%a, %b %d')} -- {last['opponent']}"),
                  ui.span(f"  {last['result']}" if last.get("result") else "", class_="text-muted"),
                  style="margin-bottom:8px;")
    pas = None
    if last.get("pas"):
        pas = ui.p("At-bats: " + " · ".join(last["pas"]), class_="text-muted small", style="margin-top:8px;")
    link = _go("My Game Breakdown", label="Full breakdown") if _own_side(player, side) else _go("My Stats", label="My Stats")
    return ui_helpers.card(head, _stat_tiles(last["stats"]), pas, title=title, right=link)


def _pct_badge(p):
    if p is None:
        return "—"
    cls = "good" if p >= 70 else "watch" if p >= 40 else "flag"
    return ui_helpers.status_chip(cls, f"{p:.0f}")


def _trend(t, last5):
    if t is None:
        return last5
    arrow, color = ("▲", "good") if t == "up" else ("▼", "flag")
    return ui.span(last5, " ", ui.span(arrow, style=f"color:var(--gbo-status-{color});font-weight:700;"))


def season_card(d):
    s = d["season"]
    title = f"{d['season_name']} season" if d.get("season_name") else "Season"
    if not s:
        return ui_helpers.card(ui_helpers.empty_state("No games this season yet."), title=title)
    rows = [(r["stat"], ui.strong(r["value"]), _pct_badge(r["d2_pct"]), _trend(r["trend"], r["last5"]))
            for r in s["rows"]]
    notes = [f"{s['sample']} in {s['games']} game{'s' if s['games'] != 1 else ''}."]
    if not s["qualified"]:
        notes.append(f"D2 percentiles show once you reach {s['floor']}.")
    notes.append("D2 percentile: how you rank among D2 regulars (higher is better). "
                 "Last 5: your last 5 games; arrows show a real change from your season.")
    return ui_helpers.card(_table(("Stat", "Season", "D2 pct", "Last 5"), rows),
                           ui.p(" ".join(notes), class_="text-muted small"),
                           title=title, right=_go("My Stats", label="My Stats"))


def next_card(d):
    ng = d["next"]
    if not ng:
        return ui_helpers.card(ui_helpers.empty_state("No games on the schedule yet."), title="Next game")
    where = "Home" if ng.get("home") is True else "Away" if ng.get("home") is False else ""
    days = ng.get("days_away")
    when = "Today" if days == 0 else "Tomorrow" if days == 1 else f"In {days} days"
    body = [ui.div(ui.strong(ng["opponent"]), style="font-size:1.15rem;"),
            ui.div(f"{ng['date'].strftime('%a, %b %d')} · {where} · {when}".replace(" ·  ·", " ·"), class_="text-muted")]
    if ng.get("then"):
        body.append(ui.div("Then: " + ", ".join(f"{t['opponent']} {t['date'].strftime('%b %d')}" for t in ng["then"]),
                           class_="text-muted small", style="margin-top:4px;"))
    rep = ng.get("report")
    if ng.get("intrasquad"):
        body.append(ui.p("Intrasquad -- no scouting report.", class_="text-muted small", style="margin-top:10px;"))
    elif rep:
        body.append(ui.div(ui_helpers.status_chip("good", "Scouting report is up"),
                           _go("Scouting Reports", label="Open it"),
                           style="margin-top:10px;display:flex;gap:10px;align-items:center;"))
    else:
        body.append(ui.p("No scouting report posted yet.", class_="text-muted small", style="margin-top:10px;"))
    return ui_helpers.card(*body, title="Next game")


def work_card(d):
    w, player, side = d["work"], d["player"], d["side"]
    own = _own_side(player, side)
    parts = []
    if side == "pitching":
        pens = w.get("bullpens") or []
        rows = [(p["date"].strftime("%b %d"), p["type"], str(p["pitches"])) for p in pens]
        parts.append(ui.div(ui.div(ui.strong("Bullpens"), _go("My Bullpens", label="All bullpens") if own else None,
                                   style="display:flex;justify-content:space-between;"),
                            _table(("Date", "Type", "Pitches"), rows) if rows
                            else ui.p("No bullpens yet.", class_="text-muted small")))
    else:
        bp = w.get("bp") or []
        rows = [(b["date"].strftime("%b %d"), str(b["swings"]),
                 "—" if b["ev_avg"] is None else f"{b['ev_avg']:.1f}",
                 "—" if b["ev_max"] is None else f"{b['ev_max']:.1f}") for b in bp]
        parts.append(ui.div(ui.div(ui.strong("BP"), _go("My BP", label="My BP") if own else None,
                                   style="display:flex;justify-content:space-between;"),
                            _table(("Date", "Swings", "Avg EV", "Max EV"), rows) if rows
                            else ui.p("No BP data yet.", class_="text-muted small")))
    v = w["video"]
    vid = (f"{v['new']} new in the last {v['days']} days" if v["new"]
           else f"Latest {v['latest'].strftime('%b %d')}" if v["latest"] else "No video yet")
    parts.append(ui.div(ui.strong("Video: "), ui.span(vid, class_="text-muted"), " ", _go("My Video", label="My Video"),
                        style="margin-top:10px;"))
    wk = w.get("week")
    if wk:
        parts.append(ui.div(ui.strong("Weekly report: "), ui.span(f"week of {wk.strftime('%b %d')}", class_="text-muted"),
                            " ", _go("My Weekly Report", label="Open"), style="margin-top:6px;"))
    return ui_helpers.card(*parts, title="Recent work")


def build(db, player, ns, side=None):
    try:
        d = pdash.build(db, player, side)
    except Exception as exc:  # noqa: BLE001 -- never take the dashboard down
        db.rollback()
        return ui_helpers.empty_state(f"Your dashboard couldn't load: {exc}")
    grid = "display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:12px;"
    return ui.div(
        ui.div(last_card(d), season_card(d), style=grid),
        ui.div(next_card(d), work_card(d), style=grid + "margin-top:12px;"),
        click_script(ns("body"), ns("admin_go")),
    )
