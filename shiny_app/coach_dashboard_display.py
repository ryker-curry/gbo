"""
GBO -- Coach Dashboard display (Dec 2026, Ryker). Data comes from
analytics/coach_dashboard.py; this file only lays it out.

One shared layout, role-tuned order:
  Head Coach (and a Coach with no specialty): Next game, Team snapshot,
      Who's hot/cold (hitters, then pitchers).
  Pitching coach: Next game, Team snapshot (pitching first), pitchers'
      hot/cold first.
  Hitting coach: Next game, Team snapshot (hitting first), hitters'
      hot/cold first.
Player names link to Player Profile (same .gbo-hub-player click hook the
Hub used); the scouting button opens Advance Scouting on that opponent.
"""

from html import escape

from shiny import ui

from analytics import coach_dashboard as cd
from analytics import league_baselines
import ui_helpers

PITCHING_ORDER = ("ERA+", "FIP+", "K-BB%+", "WHIP+")
HITTING_ORDER = ("OPS+", "wOBA+", "K%+", "BB%+")


def focus_for(role_name, specialty):
    """"pitching" / "hitting" / "both" -- which side leads."""
    if role_name == "Coach" and specialty == "Pitching":
        return "pitching"
    if role_name == "Coach" and specialty == "Hitting":
        return "hitting"
    return "both"


def _card(title, *body, right=None):
    head = [ui.tags.h3(title)]
    if right is not None:
        head.append(ui.div(right, style="margin-left:auto;"))
    return ui.div(ui.div(*head, class_="gbo-card-head"), *body, class_="gbo-card", style="margin-bottom:16px;")


def _f3(v):
    if v is None:
        return "—"
    s = f"{v:.3f}"
    return s[1:] if s.startswith("0.") else s


def _f2(v):
    return "—" if v is None else f"{v:.2f}"


def _pct(v):
    return "—" if v is None else f"{v:.1f}%"


# --- Next game ---------------------------------------------------------------
def next_game_card(ng, scouting_button_id=None):
    if ng is None:
        return _card("Next game", ui_helpers.empty_state("No games on the schedule yet."))
    when = ng["date"].strftime("%a, %b %d")
    days = ng["days_away"]
    away_txt = "Today" if days == 0 else ("Tomorrow" if days == 1 else f"In {days} days")
    status = f" · {ng['status']}" if ng["status"] != "Scheduled" else ""
    top = ui.div(
        ui.div(ng["opponent"], style="font-size:1.35rem;font-weight:700;line-height:1.2;"),
        ui.div(f"{when} · {cd.home_away_label(ng['home'])} · {away_txt}{status}", class_="text-muted"),
        style="margin-bottom:12px;",
    )
    parts = [top]

    line = ng.get("d2_line")
    if line:
        parts.append(ui.p(ui.strong(f"{ng['d2_name']} 2026 season"),
                          f" ({line.get('conf')}, {line.get('G') or '—'} G)", class_="small mb-1"))
        parts.append(ui_helpers.render_kpi_cards([
            {"label": "Runs / game", "value": _f2(line.get("R/G"))},
            {"label": "AVG / OBP / SLG", "value": f"{_f3(line.get('AVG'))} / {_f3(line.get('OBP'))} / {_f3(line.get('SLG'))}"},
            {"label": "HR · SB", "value": f"{line.get('HR', '—')} · {line.get('SB', '—')}"},
            {"label": "Team ERA", "value": _f2(line.get("ERA"))},
            {"label": "WHIP", "value": _f2(line.get("WHIP"))},
            {"label": "Pitching K% · BB%", "value": f"{_pct(line.get('Pitching K %'))} · {_pct(line.get('Pitching BB %'))}"},
        ]))
    elif not ng["intrasquad"]:
        parts.append(ui.p("No 2026 D2 season line for this opponent (not in the D2 stats).", class_="text-muted small"))

    if ng["then"]:
        rest = " · ".join(f"{t['opponent']} ({t['date'].strftime('%a %b %d')})" for t in ng["then"])
        parts.append(ui.p(ui.strong("Then: "), rest, class_="small", style="margin-top:8px;margin-bottom:0;"))

    btn = None
    if scouting_button_id and ng.get("opponent_team_id") and not ng["intrasquad"]:
        btn = ui.input_action_button(scouting_button_id, "Scouting report", class_="btn-sm btn-outline-secondary")
    return _card("Next game", *parts, right=btn)


# --- Team snapshot -----------------------------------------------------------
def _side_block(kind, line):
    if kind == "pitching":
        if not line:
            return ui.div(ui.h6("Pitching", class_="gbo-section-title"), ui.p("No outside-game pitching yet.", class_="text-muted small"))
        return ui.div(
            ui.h6("Pitching", class_="gbo-section-title"),
            ui_helpers.plus_stat_cards(league_baselines.pitching_plus(line), PITCHING_ORDER,
                                       league_baselines.pitching_actuals(line)),
        )
    if not line:
        return ui.div(ui.h6("Hitting", class_="gbo-section-title"), ui.p("No outside-game hitting yet.", class_="text-muted small"))
    return ui.div(
        ui.h6("Hitting", class_="gbo-section-title"),
        ui_helpers.plus_stat_cards(league_baselines.hitting_plus(line), HITTING_ORDER,
                                   league_baselines.hitting_actuals(line)),
    )


def team_snapshot_card(snap, season_name, focus):
    if not snap["games"]:
        return _card(f"Team snapshot · {season_name}",
                     ui.p("No outside games this season -- intrasquads don't count toward the team line.",
                          class_="text-muted small"))
    rec = f"{snap['w']}-{snap['l']}" + (f"-{snap['t']}" if snap["t"] else "")
    order = ("hitting", "pitching") if focus == "hitting" else ("pitching", "hitting")
    return _card(
        f"Team snapshot · {season_name}",
        ui.div(ui.span(rec, style="font-size:1.5rem;font-weight:700;margin-right:10px;"),
               ui.span(f"record in {snap['games']} outside games", class_="text-muted small"),
               style="margin-bottom:10px;"),
        *[_side_block(k, snap[k if k == "pitching" else "batting"]) for k in order],
        ui.p("Plus stats: 100 = 2026 D2 average, higher is better on every one. Outside games only.",
             class_="text-muted small", style="margin:6px 0 0;"),
    )


# --- Hot / cold --------------------------------------------------------------
def _player_link(pid, names):
    return (f'<a href="#" class="gbo-hub-player" data-player-id="{int(pid)}">'
            f'{escape(names.get(pid, "Player"))}</a>')


def _rows_html(rows, names, kind, hot):
    if not rows:
        return '<div class="text-muted small" style="padding:6px 0;">Nobody right now.</div>'
    color = "#2E9C62" if hot else "#D94F3D"
    out = []
    for r in rows:
        if kind == "hitter":
            nums = f"wOBA {_f3(r['recent'])} last {r['games']} G vs {_f3(r['season'])} season"
            gap = f"{r['gap']:+.3f}".replace("0.", ".", 1)
        else:
            nums = f"FIP {_f2(r['recent'])} last {r['games']} G vs {_f2(r['season'])} season"
            gap = f"{r['gap']:+.2f}"
        out.append(
            '<div style="display:flex;gap:10px;align-items:baseline;padding:6px 0;border-bottom:1px solid var(--gbo-border);">'
            f'<span style="min-width:52px;font-weight:700;color:{color};">{escape(gap)}</span>'
            f'<div style="min-width:0;"><div>{_player_link(r["player_id"], names)}</div>'
            f'<div class="text-muted small">{escape(nums)} · {escape(r["recent_line"])}</div></div></div>'
        )
    return "".join(out)


def _hot_cold_block(title, hot, cold, names, kind, qualified):
    return ui.div(
        ui.h6(title, class_="gbo-section-title"),
        ui.layout_columns(
            ui.div(ui.div("Hot", style="font-weight:700;color:#2E9C62;margin-bottom:4px;"),
                   ui.HTML(_rows_html(hot, names, kind, True))),
            ui.div(ui.div("Cold", style="font-weight:700;color:#D94F3D;margin-bottom:4px;"),
                   ui.HTML(_rows_html(cold, names, kind, False))),
            col_widths=(6, 6),
        ),
        ui.p(f"{qualified} {'hitters' if kind == 'hitter' else 'pitchers'} qualified.", class_="text-muted small", style="margin:4px 0 12px;"),
    )


def hot_cold_card(hc, names, season_name, focus):
    hitters = _hot_cold_block("Hitters (wOBA)", *hc["hitters"], names, "hitter", hc["qualified"]["hitters"])
    pitchers = _hot_cold_block("Pitchers (FIP)", *hc["pitchers"], names, "pitcher", hc["qualified"]["pitchers"])
    blocks = (pitchers, hitters) if focus == "pitching" else (hitters, pitchers)
    rule = (f"Last {cd.LAST_N_GAMES} games he played vs his own {season_name} line, intrasquads included. "
            f"Hitters need {cd.HITTER_MIN_RECENT_PA}+ PA in those games ({cd.HITTER_MIN_SEASON_PA}+ on the season) and a "
            f"wOBA gap of {_f3(cd.HITTER_WOBA_GAP)}+; pitchers need {cd.PITCHER_MIN_RECENT_IP:g}+ IP "
            f"({cd.PITCHER_MIN_SEASON_IP:g}+ on the season) and a FIP gap of {cd.PITCHER_FIP_GAP:.2f}+.")
    return _card(f"Who's hot / cold · {season_name}", *blocks, ui.p(rule, class_="text-muted small", style="margin:0;"))
