"""
GBO -- Hitter Profile (Aug 2026, Phase 0 of STUFF-LOCATION-PITCHING-
PLUS-PLAN.md; retiled into tabs Sept 2026). Batting-side counterpart to
pitcher_profile.py: a filterable, per-hitter deep dive across counting
stats/slash line, plate discipline (overall and by zone tier), batted-
ball profile, situational splits, and contact quality by zone/pitch
type -- all from the exact same game_stats.py/plate_discipline.py
functions Analytics/My Stats and Hitter Game Breakdown already use, just
scoped to this page's own date-range/pitch-type/game-scope filters
instead of one game_id. No Stuff+/Location+/Pitching+ here -- those
are pitcher-only grades (see pitcher_profile.py); a hitter's "how am I
doing against stuff" read is the Contact Quality by Zone/Pitch Type
view below.

Self-scoping, same pattern as pitcher_profile.py/player_profile.py: a
staff role sees a player picker (scoped to assigned players unless
sees_full_roster()); a "Player" role always sees their own linked
player, no picker, and gets nothing if that player IS a pitcher (pure
pitchers don't get a Hitter Profile -- mirrors My Bullpens/My Hitting's
existing is_pitcher split). A two-way player who bats and pitches only
ever gets routed to one of the two via nav.py's is_pitcher flag, same
simplification the rest of the app already makes.

View tabs (Sept 2026, Ryker: "make hitter profile similar to pitcher
to where it has tabs and you can choose what you want to see" -- same
"View" dropdown convention pitcher_profile.py/pitcher_game_report.py
already established, gating which of the render.ui sections below
actually queries/renders, rather than one long page everyone has to
scroll through): Overview (Line/Slash Line/OPS+/Performance), Plate
Discipline (BB%/K%, Zone discipline, Zone-Tier table, and -- Ryker's
own reference here was Baseball Savant's percentile-rank rows -- one
percentile bar each for wOBA/Chase %/Whiff %/Zone Swing %, reusing
performance_score's own single-metric z-score math one metric at a
time instead of blended), Batted Ball (GB/FB/LD/PopUp, Pull/Center/
Oppo or LF/CF/RF, Barrel %/Hard Contact %), Situational & Count
Leverage (RISP/2-Strike/Leadoff AVG, QAB %, Ahead/Even/Behind table),
Contact Quality by Zone (the existing Hitter Tracking zone-score
heat map), and Spray Chart (Sept 2026 addition, Ryker: "i want a hit
spray chart as well as an infield slice chart" -- Baseball Savant's
own two-panel Spray Chart/Infield Slice Chart, side by side, built
from visualizations/spray_chart.py; hits-only on the spray chart,
matching Savant's own default view -- see that module's docstring for
the full definitions). Each gated section function checks _view() itself
and returns None immediately when not selected -- switching the
dropdown is what stops the DB work for the other views, not CSS
visibility -- same discipline pitcher_profile.py's pp_view_picker
docstring spells out. GBO has no league-wide Statcast data (SmartPark
exit velo only covers our park, no xwOBA) -- the percentile-bar treatment here is GBO's own
team-relative "+" grade system re-used per-metric, not a real Statcast
percentile rank against the league.
"""

from datetime import date, timedelta

from shiny import module, ui, render, reactive, req
from shinywidgets import output_widget, render_plotly

from database import get_session
from models import Player, User, PitchType, StaffPlayerAssignment, Game, GamePitch, Season
from sqlalchemy import func
from game_stats import get_pitcher_hands, compute_batting_line, batting_line_for, compute_batted_ball_profile, ops_plus
from plate_discipline import compute_hitter_discipline, compute_zone_tier_discipline
from analytics import performance_score, profile_queries
from analytics import bat_speed
from analytics import xwoba
import expected_stats_display
from analytics import hitter_hot_zones, hitter_insights, league_baselines, trends
from analytics import decision_value, hitter_counts, leverage, zone_whiff, shape_results, decision_floor
from visualizations import zone_whiff_chart
from visualizations import trend_charts
from visualizations import hitter_insight_charts as hic
from visualizations.hitter_hot_zone_chart import hot_zone_figure
from modules.hitter_tracking import _compute_zone_scores, _build_zone_heatmap_figure, CONTACT_QUALITY_SCORE
from visualizations.spray_chart import hit_spray_chart, infield_slice_chart, all_bip_spray_chart

import ui_helpers
import scoring_chances_display
import deep_link
import format_helpers
import glossary_content
from format_helpers import format_pct as _fmt_pct

STAFF_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst", "Video Coordinator")

# One percentile bar per metric, in display order -- (HITTER_RESULTS_METRICS
# key, display label). wOBA's own bar is still labeled "wOBA*" (same
# generic-linear-weights caveat asterisk every other wOBA display in
# the app carries), even though the underlying baseline/line dict key
# is the plain "wOBA" performance_score.HITTER_RESULTS_METRICS uses.
DISCIPLINE_PERCENTILE_METRICS = [
    ("wOBA", "wOBA*"),
    ("Chase %", "Chase %"),
    ("Whiff %", "Whiff %"),
    ("Zone Swing %", "Zone Swing %"),
]


# Dec 2026, Ryker (Deep Dive cleanup, same as Pitcher Deep Dive): five tabs a
# coach can read fast; every older view stays full-length under "Research".
def _steal_section(db, pid):
    from analytics import steal_rv
    import steal_rv_display
    return steal_rv_display.hitter_section(steal_rv.player_lines(db, pid))


def _stance_section(db, pid):
    from analytics import catcher_stance
    import catcher_stance_display
    return catcher_stance_display.catcher_section(catcher_stance.catcher_season(db, pid))


HP_TABS = {"tab_summary": "Summary", "tab_approach": "Approach", "tab_matchups": "Matchups",
           "tab_contact": "Contact", "tab_trends": "Trends"}
HP_TAB_PARTS = {
    "tab_summary": {"coach_summary", "overview", "ranks", "baserunning"},
    "tab_approach": {"discipline", "swing_decisions"},
    "tab_matchups": {"pitch_type", "attack", "count_damage"},
    "tab_contact": {"batted_ball", "spray_chart", "hot_zones"},
    "tab_trends": {"trends"},
}
# Shared sample-size rules (sample_rules.py): D2 plus stats hidden behind
# "Show anyway" under PLUS_MIN_PA; any rate under MIN_RATE_CHANCES shows "—".
from sample_rules import PLUS_MIN_PA, MIN_RATE_CHANCES, dash_note
from analytics import d2_percentiles as d2p  # Dec 14 2026: D2 percentile badges


def _avg3(v):
    """Baseball style: .167, not 0.167."""
    if v is None:
        return "—"
    s_ = f"{float(v):.3f}"
    return s_[1:] if s_.startswith("0.") else s_


def _fmt(value, decimals=3):
    return format_helpers.format_num(value, decimals)


def _bat_speed_svg(pts, w=420, h=120):
    """Season-to-date estimated bat speed after each game (inline SVG line)."""
    if len(pts) < 2:
        return ""
    vals = [v for _, v in pts]
    lo, hi = min(vals) - 2, max(vals) + 2
    pad_l, pad_r, pad_t, pad_b = 34, 8, 8, 20
    def X(i):
        return pad_l + i * (w - pad_l - pad_r) / (len(pts) - 1)
    def Y(v):
        return pad_t + (hi - v) * (h - pad_t - pad_b) / (hi - lo)
    path = " ".join(f"{'M' if i == 0 else 'L'}{X(i):.1f},{Y(v):.1f}" for i, (_, v) in enumerate(pts))
    dots = "".join(f'<circle cx="{X(i):.1f}" cy="{Y(v):.1f}" r="2.5" fill="#BF1E2D"><title>{d:%m/%d}: {v:.1f} mph</title></circle>'
                   for i, (d, v) in enumerate(pts))
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" style="max-width:{w}px;display:block" role="img" '
            f'aria-label="Estimated bat speed over the season">'
            f'<text x="2" y="{Y(hi - 2) + 4:.1f}" font-size="10" fill="#777">{hi - 2:.0f}</text>'
            + (f'<text x="2" y="{Y(lo + 2) + 4:.1f}" font-size="10" fill="#777">{lo + 2:.0f}</text>'
               if round(hi - 2) != round(lo + 2) else "") +
            f'<path d="{path}" fill="none" stroke="#BF1E2D" stroke-width="2"/>{dots}'
            f'<text x="{pad_l}" y="{h - 4}" font-size="10" fill="#777">{pts[0][0]:%m/%d}</text>'
            f'<text x="{w - pad_r}" y="{h - 4}" font-size="10" fill="#777" text-anchor="end">{pts[-1][0]:%m/%d}</text></svg>')


def _bat_speed_section(db, pitches):
    """Staff-only Contact-tab card (Dec 10 2026, Ryker): estimated bat speed
    from SmartPark exit velo + pitch speed. See analytics/bat_speed.py."""
    from models import SmartParkPitch
    ids = [p.game_pitch_id for p in pitches if p.pitch_outcome == "In Play"]
    try:
        sp_by = {s.game_pitch_id: s for s in db.query(SmartParkPitch).filter(SmartParkPitch.game_pitch_id.in_(ids)).all()} if ids else {}
    except Exception:
        db.rollback()
        sp_by = {}
    dated = [(p.game.game_date if p.game else None, bat_speed.ball(sp_by.get(p.game_pitch_id), p.pitch_outcome)) for p in pitches]
    bs = bat_speed.summarize([b for _, b in dated])
    head = ui.p(ui.strong("Estimated Bat Speed"), ui.span(" staff only", class_="text-muted small"), style="margin:14px 0 4px;")
    if bs["est"] is None:
        return ui.div(head, ui.p(f"Needs {bs['min_balls']}+ SmartPark balls in play with exit velo and pitch speed "
                                 f"(has {bs['n_bip']}). SmartPark is home games only.", class_="text-muted small"))
    cards = [{"label": "Est. Bat Speed", "value": f"{bs['est']:.1f} mph"},
             {"label": f"Avg EV, hardest {bs['n_used']}", "value": f"{bs['top_ev']:.1f} mph"}]
    if bs["measured"] is not None:
        cards.append({"label": "SmartPark Measured", "value": f"{bs['measured']:.1f} mph"})
    svg = _bat_speed_svg(bat_speed.trend(dated))
    return ui.div(
        head, ui_helpers.render_kpi_cards(cards),
        ui.HTML(svg) if svg else None,
        ui.p("Season to date after each game." if svg else None, class_="text-muted small") if svg else None,
        ui.p(f"Worked out from exit velo and pitch speed on his hardest-hit 10% of {bs['n_bip']} SmartPark balls in play "
             f"(bat speed = (EV - {bs['q']} x pitch speed) / {1 + bs['q']:.1f}). An estimate, not a bat sensor -- "
             "mishits make it read low, which is why only his best contact counts.", class_="text-muted small"),
    )


def _my_player(db, app_state):
    me = db.query(User).filter(User.user_id == app_state.user_id()).first()
    if me is None or me.player_id is None:
        return None
    return db.query(Player).filter(Player.player_id == me.player_id).first()


@module.ui
def hitter_profile_ui():
    return ui.div(
        ui_helpers.page_header("Hitter Deep Dive", "One hitter, five tabs. Full views has the full-length versions.", actions=ui_helpers.how_to_link("hitter_profile")),
        ui.output_ui("hp_player_picker"),
        ui.output_ui("hp_filters"),
        # Sept 2026, Ryker: a "View" dropdown instead of every section
        # rendering at once and scrolling forever -- same convention
        # pitcher_profile.py already established. Each of these six
        # stays statically listed here (Shiny needs a placeholder in
        # the DOM for each output id) -- the gate inside each render.ui
        # function is what actually controls which one does anything.
        ui.output_ui("hp_view_picker"),
        # Dec 2026: order matters only on the tabs, which stack several of these.
        ui.output_ui("hp_coach_summary"),
        ui.output_ui("hp_overview_section"),
        ui.output_ui("hp_baserunning_section"),   # Dec 20 2026: extra bases taken (xbt_display.py)
        ui.output_ui("hp_zone_whiff_flag"),
        ui.output_ui("hp_discipline_section"),
        ui.output_ui("hp_insights_section"),
        ui.output_ui("hp_batted_ball_section"),
        ui.output_ui("hp_spray_chart_section"),
        ui.output_ui("hp_hot_zones_section"),
        ui.output_ui("hp_situational_section"),
        ui.output_ui("hp_shape_section"),
        ui.output_ui("hp_contact_section"),
        ui_helpers.page_footer(),
    )


@module.server
def hitter_profile_server(input, output, session, app_state):
    # Oct 2026: opened from Player Profile with the player/game picked (shiny_app/deep_link.py).
    _dl = deep_link.Pending(app_state, "Hitter Deep Dive", on_arrive=lambda p: [ui.update_select("hp_player_select", selected=str(p["pid"])) if "pid" in p else None])


    # ---- Tabs + Research menu (Dec 2026). _view() is the one place that says
    # which view is showing; every section reads it. ----
    def _view():
        req("hp_tab" in input)
        t = input.hp_tab()
        if t == "research":
            req("hp_research" in input)
            return input.hp_research()
        return t

    def _shows(part):
        """True when the current view is `part` itself, or a tab that includes it."""
        v = _view()
        return v == part or part in HP_TAB_PARTS.get(v, ())

    def _in_tab():
        return "hp_tab" in input and input.hp_tab() in HP_TAB_PARTS

    _RESEARCH = {
        "Summary": {"overview": "Overview (with D2 plus stats)", "ranks": "Team Percentile Ranks"},
        "Approach": {"discipline": "Discipline & Decisions (full)", "situational": "Counts & Situations",
                     "count_damage": "Damage by Count"},
        "Matchups": {"attack": "How Pitchers Attack Me (full)", "pitch_shape": "Results by Pitch Shape"},
        "Contact": {"spray_chart": "Spray & Infield Slice (full)", "contact_zone": "Contact Quality by Zone"},
    }

    @render.ui
    def hp_research_picker():
        req("hp_tab" in input)
        if input.hp_tab() != "research":
            return None
        with reactive.isolate():
            cur = input.hp_research() if "hp_research" in input else None
        flat = {k for g in _RESEARCH.values() for k in g}
        return ui.div(
            ui.input_select("hp_research", "Full view", choices=_RESEARCH,
                            selected=cur if cur in flat else None, width="340px"),
            ui.p("Full-length views. The tabs above are the short versions built for coaches.",
                 class_="text-muted small", style="margin-top:-6px;"),
            style="margin-top:12px;",
        )

    def _visible_hitters(db):
        q = db.query(Player).filter(Player.is_pitcher.is_(False))
        if not app_state.sees_full_roster():
            ids = [a.player_id for a in db.query(StaffPlayerAssignment).filter(StaffPlayerAssignment.staff_user_id == app_state.user_id()).all()]
            q = q.filter(Player.player_id.in_(ids))
        return q.filter(Player.active.is_(True)).order_by(Player.last_name, Player.first_name).all()

    def _current_player_id(db):
        if app_state.role_name() == "Player":
            me = _my_player(db, app_state)
            return me.player_id if (me is not None and not me.is_pitcher) else None
        if "hp_player_select" not in input or not input.hp_player_select():
            return None
        return int(input.hp_player_select())

    @render.ui
    def hp_player_picker():
        if not app_state.is_authenticated() or app_state.role_name() == "Player":
            return None
        if app_state.role_name() not in STAFF_ROLES:
            return ui.p("You don't have access to this page.", class_="text-danger")
        db = get_session()
        try:
            hitters = _visible_hitters(db)
        finally:
            db.close()
        if not hitters:
            return ui_helpers.empty_state("No hitters to show yet.")
        choices = {str(p.player_id): f"{p.name_last_first}" + (f"  #{p.jersey_number}" if p.jersey_number else "") for p in hitters}
        return ui.div(ui.input_select("hp_player_select", "Hitter", choices=choices, selected=_dl.take("pid", choices), width="320px"), style="margin-bottom:8px;")

    @render.ui
    def hp_filters():
        if not app_state.is_authenticated():
            return None
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return None
        if role in STAFF_ROLES:
            req("hp_player_select" in input)

        db = get_session()
        try:
            pid = _current_player_id(db)
            if pid is None:
                return None
            pitch_types = db.query(PitchType).order_by(PitchType.display_order).all()
            type_choices = {"__all__": "All Pitches"}
            for t in pitch_types:
                type_choices[t.type_name] = t.type_name
            # Season picker (Dec 2026, Ryker -- same as Pitcher Deep Dive):
            # every season, newest first; opens on the newest one he batted in.
            # His at-bats: our_player_id when we bat, or opponent_our_player_id
            # when he's on the "other" squad in an intrasquad game.
            batted = {
                gid for (gid,) in db.query(GamePitch.game_id)
                .filter(GamePitch.our_player_id == pid, GamePitch.is_our_team_batting.is_(True)).distinct()
            } | {
                gid for (gid,) in db.query(GamePitch.game_id)
                .filter(GamePitch.opponent_our_player_id == pid, GamePitch.is_our_team_batting.is_(False)).distinct()
            }
            played = {sid for (sid,) in db.query(Game.season_id).filter(Game.game_id.in_(batted)).distinct()} if batted else set()
            seasons = db.query(Season).all()
            first_game = dict(db.query(Game.season_id, func.min(Game.game_date)).group_by(Game.season_id).all())
            seasons.sort(key=lambda s_: s_.start_date or first_game.get(s_.season_id) or date.min, reverse=True)
            season_choices = {str(s_.season_id): s_.season_name + ("" if s_.season_id in played else " (no games yet)")
                              for s_ in seasons}
            season_choices["__range__"] = "Custom dates (From/To)"
            default_season = next((str(s_.season_id) for s_ in seasons if s_.season_id in played), "__range__")
        finally:
            db.close()

        return ui.div(
            ui.layout_columns(
                ui.input_select("hp_season", "Season", choices=season_choices, selected=default_season),
                ui.input_select("hp_pitch_type", "Pitch Type Seen", choices=type_choices),
                ui.input_select("hp_game_scope", "Opponent", choices={"all": "All games", "intrasquad": "Intrasquad only", "external": "Other teams only"}),
                col_widths=[4, 4, 4],
            ),
            ui.output_ui("hp_date_range"),
        )

    @render.ui
    def hp_date_range():
        """From/To, shown only when Season = Custom dates."""
        req("hp_season" in input)
        if input.hp_season() != "__range__":
            return None
        return ui.layout_columns(
            ui.input_date("hp_date_from", "From", value=date.today() - timedelta(days=365)),
            ui.input_date("hp_date_to", "To", value=date.today()),
            col_widths=[3, 3],
        )

    def _season_dates(season_id):
        """(first, last) date of a season: its own start/end when set, else
        its first/last game. (None, None) if neither."""
        db = get_session()
        try:
            s_ = db.query(Season).filter(Season.season_id == season_id).first()
            g0, g1 = db.query(func.min(Game.game_date), func.max(Game.game_date)).filter(Game.season_id == season_id).one()
            starts = [x for x in (s_.start_date if s_ else None, g0) if x]
            ends = [x for x in (s_.end_date if s_ else None, g1) if x]
            return (min(starts) if starts else None), (max(ends) if ends else None)
        finally:
            db.close()

    def _current_filters():
        req("hp_pitch_type" in input)
        req("hp_game_scope" in input)
        pitch_type = input.hp_pitch_type()
        season = input.hp_season() if "hp_season" in input else "__range__"
        if not season or season == "__range__":
            req("hp_date_from" in input)
            req("hp_date_to" in input)
            date_from, date_to = input.hp_date_from(), input.hp_date_to()
        else:
            # A season sets the dates; fallback to the last year if it has
            # neither dates nor games.
            date_from, date_to = _season_dates(int(season))
            if date_from is None:
                date_from, date_to = date.today() - timedelta(days=365), date.today()
        return {
            "date_from": date_from,
            "date_to": date_to,
            "pitch_type": None if pitch_type == "__all__" else pitch_type,
            "game_scope": input.hp_game_scope(),
        }

    def _current_pitches(db):
        pid = _current_player_id(db)
        if pid is None:
            return None, None
        f = _current_filters()
        pitches = profile_queries.get_hitter_profile_pitches(
            db, pid, date_from=f["date_from"], date_to=f["date_to"],
            pitch_type=f["pitch_type"], game_scope=f["game_scope"], pitcher_hand=None,
        )
        return pid, pitches

    @render.ui
    def hp_view_picker():
        """The "View" dropdown driving which of the sections below
        actually renders -- same convention pitcher_profile.py's own
        pp_view_picker already established (Sept 2026, Ryker: "make
        hitter profile similar to pitcher to where it has tabs and you
        can choose what you want to see"). Each gated section function
        below checks _view() itself and returns None
        immediately when not selected, before doing any query --
        switching this dropdown is what stops the DB work for the
        other views, not CSS visibility."""
        if not app_state.is_authenticated():
            return None
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return None
        if role in STAFF_ROLES:
            req("hp_player_select" in input)
        db = get_session()
        try:
            pid, pitches = _current_pitches(db)
            if pid is None or not pitches:
                return None
            from modules.pitcher_profile import PP_TAB_CSS
            with reactive.isolate():
                cur = input.hp_tab() if "hp_tab" in input else None
            choices = dict(HP_TABS)
            choices["research"] = "Full views"
            return ui.div(
                ui.tags.style(PP_TAB_CSS),
                ui.hr(),
                ui.div(ui.input_radio_buttons("hp_tab", None, choices=choices,
                                              selected=cur if cur in choices else "tab_summary", inline=True),
                       class_="gbo-pp-tabs"),
                ui.output_ui("hp_research_picker"),
            )
        finally:
            db.close()

    # -------------------------------------------------------------------
    # Overview: Line / Slash Line (incl. OPS+) / Performance -- the "at
    # a glance" numbers, same role pitcher_profile.py's Overview view
    # plays, and (Ryker's own reference) the top-of-page summary a
    # Baseball Savant player page opens with.
    # -------------------------------------------------------------------
    # Results by pitch shape (Oct 2026, analytics/shape_results.py)
    @render.ui
    def hp_shape_section():
        if not app_state.is_authenticated():
            return None
        if app_state.role_name() != "Player" and app_state.role_name() not in STAFF_ROLES:
            return None
        req("hp_tab" in input)
        if _view() != "pitch_shape":
            return None
        db = get_session()
        try:
            pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            f = _current_filters()
            team = profile_queries.get_team_hitting_pitches(db, f["date_from"], f["date_to"], f["pitch_type"], f["game_scope"])
            team_flat = [p for ps in team.values() for p in ps]
            ids = list({p.game_pitch_id for p in list(pitches) + team_flat})
            rap = profile_queries.rapsodo_by_game_pitch_id(db, ids)
            pitchers = {pl.player_id: pl for pl in db.query(Player).filter(Player.player_id.in_({r.player_id for r in rap.values()})).all()} if rap else {}
        finally:
            db.close()
        mine = shape_results.table(pitches, rap, pitchers)
        tm = shape_results.table(team_flat, rap, pitchers)
        head = [ui.p(ui.strong("Results by Pitch Shape"), "  ", ui_helpers.how_to_link("pitch_shape"), style="margin-bottom:0;"),
                ui.p("What kinds of pitches you handle and which ones beat you, by how the pitch actually moved. Uses "
                     "pitches with a Rapsodo reading -- our own pitchers in intrasquads -- so it's what you've seen in "
                     "practice games. Riding fastball = 16\"+ of ride; sinking/running = 10\" or less, or big arm-side "
                     "run; dead zone = in between (the flat, hittable look). RV/100 = runs per 100 pitches, + = good "
                     "for you. Hard contact = barreled or solid, of balls in play.", class_="text-muted small")]
        if not mine:
            return ui.div(*head, ui_helpers.empty_state("No pitches with a Rapsodo reading in this range yet."))

        def pc(v):
            return f"{v:.0f}%" if v is not None else "—"

        def rv(v):
            return f"{v:+.1f}" if v is not None else "—"
        blocks = [ui.p(ui.strong(t), class_="small", style="margin:4px 0;") for t in shape_results.takeaway(mine)]
        for dim in shape_results.DIMENSIONS:
            gs = mine.get(dim)
            if not gs:
                continue
            rows = []
            for g in shape_results.ORDER[dim]:
                r = gs.get(g)
                if not r:
                    continue
                t = (tm.get(dim) or {}).get(g)
                ok = r["n"] >= MIN_RATE_CHANCES      # Dec 2026: "—" under 5 pitches
                rows.append({dim: g, "Pitches": r["n"], "Swing %": pc(r["swing"]) if ok else "—",
                             "Whiff %": pc(r["whiff"]) if ok else "—", "CSW %": pc(r["csw"]) if ok else "—",
                             "Hard contact %": f"{pc(r['hard']) if (r['bip'] or 0) >= MIN_RATE_CHANCES else '—'} ({r['bip']})",
                             "RV/100": rv(r["rv100"]) if ok else "—", "Team RV/100": rv(t["rv100"]) if t else "—",
                             "Team whiff %": pc(t["whiff"]) if t else "—"})
            blocks += [ui.p(ui.strong(dim), style="margin:12px 0 2px;"), ui_helpers.render_dict_table(rows)]
        return ui.div(*head, *blocks)

    # In-zone whiff "check engine light" (Oct 2026, analytics/zone_whiff.py)
    def _zw():
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
        finally:
            db.close()
        return zone_whiff.rolling(pitches or [])

    @render.ui
    def hp_zone_whiff():
        if not _insight_gate("trends"):
            return None
        res = _zw()
        head = ui.p(ui.strong("In-zone whiff check"), "  ", ui_helpers.how_to_link("zone_whiff"), style="margin:16px 0 0;")
        if not res["points"]:
            return ui.div(head, ui.p(f"Needs {zone_whiff.WINDOW}+ swings at strikes in this range ({res['n']} so far).",
                                     class_="text-muted small"))
        msg = (f"Flag: missing {res['last']:.0f}% of strikes he swings at over his last {zone_whiff.WINDOW} -- "
               f"{res['gap']:+.0f} points over his normal. Worth a look at the swing (timing, bat path) before it shows "
               "up in the results." if res["flag"] else
               f"Last {zone_whiff.WINDOW} swings at strikes: {res['last']:.0f}% whiffs vs. his normal {res['base']:.0f}%.")
        return ui.div(
            head,
            ui.p(f"Swings and misses on pitches in the zone, rolling over his last {zone_whiff.WINDOW} in-zone swings. A "
                 f"jump of {zone_whiff.FLAG_PTS:.0f}+ points over his own normal is an early sign something changed in the "
                 "swing -- hitters tend to flip between a low-miss and a high-miss state.", class_="text-muted small"),
            ui.p(ui.strong(msg), class_="small",
                 style="color:var(--gbo-status-flag);" if res["flag"] else ""),
            ui.HTML(zone_whiff_chart.svg(res, zone_whiff.WINDOW)),
        )

    @render.ui
    def hp_zone_whiff_flag():
        if not app_state.is_authenticated():
            return None
        if app_state.role_name() != "Player" and app_state.role_name() not in STAFF_ROLES:
            return None
        req("hp_tab" in input)
        if not _shows("overview"):
            return None
        res = _zw()
        if not res["flag"]:
            return None
        return ui.div(
            ui.strong("Check engine light: "),
            f"missing {res['last']:.0f}% of strikes he swings at lately (normal {res['base']:.0f}%). See Trends.",
            class_="small", style="border-left:3px solid var(--gbo-status-flag);padding:6px 10px;margin:8px 0;",
        )

    @render.ui
    def hp_coach_summary():
        """Summary tab, staff only (Dec 2026, Ryker): key numbers vs D2 / team
        plus what's working and what to work on -- same logic as the Hitter
        Report (analytics/hitter_report.py), for this page's filters."""
        if not app_state.is_authenticated() or app_state.role_name() not in STAFF_ROLES:
            return None
        req("hp_tab" in input)
        if not _shows("coach_summary"):
            return None
        import pitch_insights_display as pid_html
        from analytics import hitter_report
        db = get_session()
        try:
            pid, pitches = _current_pitches(db)
            if pid is None:
                return None
            player = db.query(Player).filter(Player.player_id == pid).first()
            f = _current_filters()
            team = profile_queries.get_team_hitting_pitches(db, f["date_from"], f["date_to"], f["pitch_type"], f["game_scope"])
            summ = hitter_report.profile_summary(db, list(pitches or []), team)
        finally:
            db.close()
        label = f"{f['date_from']:%b %d, %Y} – {f['date_to']:%b %d, %Y}"
        return ui.HTML(pid_html.hitter_summary_html(summ, f"{player.first_name} {player.last_name}", label))

    @render.ui
    def hp_overview_section():
        if not app_state.is_authenticated():
            return None
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return None
        req("hp_tab" in input)
        if not _shows("overview"):
            return None

        db = get_session()
        try:
            pid, pitches = _current_pitches(db)
            if pid is None:
                return None
            player = db.query(Player).filter(Player.player_id == pid).first()
            if player is None:
                return None
            if not pitches:
                return ui_helpers.card(ui_helpers.empty_state(
                    "No pitches seen in this date range yet. Widen the filters, or check back once games are tracked."
                ))
            f = _current_filters()

            line = batting_line_for(db, pid, pitches)
            # Oct 2026: OPS+ (and the other "+" stats below) vs the 2026 D2 average.
            player_ops_plus = ops_plus(line["OBP"], line["SLG"])
            plus = league_baselines.hitting_plus(line)
            sections = [ui.div(
                ui.h5(f"{player.first_name} {player.last_name}", class_="gbo-section-title", style="margin-bottom:0;"),
                ui_helpers.glossary_link("hp_glossary_overview", "Overview Glossary"),
                style="display:flex; justify-content:space-between; align-items:baseline; gap:10px;",
            )]

            sections.append(ui.p(ui.strong("Line")))
            sections.append(ui_helpers.render_kpi_cards([
                {"label": "PA", "value": str(line["PA"])},
                {"label": "AB", "value": str(line["AB"])},
                {"label": "R", "value": str(line["R"])},
                {"label": "H", "value": str(line["H"])},
                {"label": "RBI", "value": str(line["RBI"])},
                {"label": "BB", "value": str(line["BB"])},
                {"label": "K", "value": str(line["K"])},
                {"label": "AVG", "value": _avg3(line["AVG"])},
            ]))
            _rv = line.get("Total RV")
            _rvpa = line.get("Avg RV/PA")
            sections.append(ui.p(
                f"1B: {line['1B']} · 2B: {line['2B']} · 3B: {line['3B']} · HR: {line['HR']} · HBP: {line['HBP']} · "
                f"SB: {line['SB']} · CS: {line['CS']} · "
                f"Run value: {f'{_rv:+.1f}' if _rv is not None else '—'} "
                f"({f'{_rvpa:+.2f}' if _rvpa is not None else '—'} per PA)",
                class_="text-muted small",
            ))

            sections.append(ui.p(ui.strong("Slash Line")))
            sections.append(ui_helpers.render_kpi_cards([
                {"label": "OBP", "value": _avg3(line["OBP"])},
                {"label": "SLG", "value": _avg3(line["SLG"])},
                {"label": "OPS", "value": _avg3(line["OPS"])},
                {"label": "OPS+", "value": str(player_ops_plus) if (player_ops_plus is not None and (line["PA"] or 0) >= PLUS_MIN_PA) else "—"},
                {"label": "ISO", "value": _avg3(line["ISO"])},
                {"label": "wOBA*", "value": _avg3(line["wOBA"])},
            ]))
            sections.append(ui.p(
                "*wOBA uses generic linear weights, a relative read within your own games, not MLB-exact. "
                f"OPS+ is vs the 2026 D2 average (100 = D2 average), shown from {PLUS_MIN_PA} PA.",
                class_="text-muted small",
            ))
            if _in_tab():
                # Summary tab: line + slash only; the D2 plus stats are in Research > Overview.
                return ui.div(*sections)
            sections.append(ui.p(ui.strong("Plus stats vs D2 (2026)")))
            plus_cards = ui_helpers.plus_stat_cards(plus, league_baselines.HITTING_PLUS_ORDER, league_baselines.hitting_actuals(line), d2p.plus_card_pcts_hitting(line))
            if (line["PA"] or 0) < PLUS_MIN_PA:
                # Dec 2026, Ryker: hidden under 50 PA (pitchers: under 15 IP).
                sections.append(ui.p(f"Only {line['PA']} PA -- these swing wildly until about {PLUS_MIN_PA} PA, so "
                                     "they're hidden. Open to see them anyway.", class_="text-muted small"))
                sections.append(ui.tags.details(ui.tags.summary("Show anyway"), plus_cards, class_="gbo-seq-details"))
            else:
                sections.append(plus_cards)
            sections.append(ui.p(league_baselines.PLUS_HELP, class_="text-muted small"))

            # Nov 2026 (Ryker: "get rid of the overall grades at this time ...
            # keep the idea but remove it from gbo"): the hitter Performance
            # composite (wOBA/AVG/Chase/Whiff/Zone Swing blend) is no longer
            # shown -- performance_score.hitter_results_score still exists.
            # The per-metric team-percentile bars elsewhere on this page stay.

            return ui.div(*sections)
        finally:
            db.close()

    # -------------------------------------------------------------------
    # Plate Discipline: BB %/K % + Zone discipline (Zone %/Swing %/
    # Chase %/Whiff %/SwStr %/1st-Pitch Swing %) + per-metric team-
    # percentile bars (Sept 2026, Ryker's reference: Baseball Savant's
    # percentile-rank rows) + Zone-Tier Discipline table.
    # -------------------------------------------------------------------
    @render.ui
    def hp_discipline_section():
        if not app_state.is_authenticated():
            return None
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return None
        req("hp_tab" in input)
        if not _shows("discipline"):
            return None

        db = get_session()
        try:
            pid, pitches = _current_pitches(db)
            if pid is None or not pitches:
                return None
            f = _current_filters()
            line = compute_batting_line(pitches)

            sections = [ui.div(
                ui.p(ui.strong("Plate Discipline"), style="margin-bottom:0;"),
                ui_helpers.glossary_link("hp_glossary_discipline", "Plate Discipline Glossary"),
                style="display:flex; justify-content:space-between; align-items:baseline; gap:10px;",
            )]
            sections.append(ui_helpers.render_kpi_cards([
                {"label": "BB %", "value": _fmt_pct(line["BB %"])},
                {"label": "K %", "value": _fmt_pct(line["K %"])},
                {"label": "BB/K", "value": _fmt(line["BB/K"], 2)},
            ]))

            sections.append(ui.hr())
            sections.append(ui.p(ui.strong("Plate Discipline (Zone)")))
            discipline = compute_hitter_discipline(pitches)
            if discipline["Pitches Seen"] == 0:
                sections.append(ui.p("No pitches seen yet.", class_="text-muted small"))
            else:
                sections.append(ui_helpers.render_kpi_cards([
                    {"label": "Zone %", "value": _fmt_pct(discipline["Zone %"])},
                    {"label": "Swing %", "value": _fmt_pct(discipline["Swing %"])},
                    {"label": "Chase %", "value": _fmt_pct(discipline["Chase %"])},
                    {"label": "Whiff %", "value": _fmt_pct(discipline["Whiff %"])},
                    {"label": "Zone Whiff %", "value": _fmt_pct(discipline["Zone Whiff %"])},
                    {"label": "SwStr %", "value": _fmt_pct(discipline["SwStr %"])},
                    {"label": "1st-Pitch Swing %", "value": _fmt_pct(discipline["First-Pitch Swing %"])},
                ]))
                sections.append(ui.p(
                    f"Zone Swing %: {_fmt_pct(discipline['Zone Swing %'])} · Zone Contact %: {_fmt_pct(discipline['Zone Contact %'])} · "
                    f"Chase Contact %: {_fmt_pct(discipline['Chase Contact %'])} · Pitches Seen: {discipline['Pitches Seen']} "
                    f"({discipline['Located Pitches']} with a recorded location)",
                    class_="text-muted small",
                ))

                # Per-metric team-percentile bars (Sept 2026, Ryker's
                # own reference: Baseball Savant's percentile-rank
                # rows). Reuses performance_score's own single-metric
                # z-score math -- performance_score._results_score
                # already blends N metrics into one grade by averaging
                # their z-scores; calling it with a ONE-metric baseline
                # dict is the exact same formula with N=1, so this is
                # not new math, just the existing Performance
                # composite's own per-metric building blocks shown one
                # at a time instead of averaged together.
                hitter_results_line = dict(line, **{
                    "Chase %": discipline["Chase %"],
                    "Whiff %": discipline["Whiff %"],
                    "Zone Swing %": discipline["Zone Swing %"],
                })
                team_hitting_lines = profile_queries.team_hitting_lines(db, date_from=f["date_from"], date_to=f["date_to"])
                metric_bars = []
                if len(team_hitting_lines) >= performance_score.MIN_BASELINE_PLAYERS:
                    results_baseline = performance_score.team_hitter_results_baseline(team_hitting_lines)
                    for metric_key, bar_label in DISCIPLINE_PERCENTILE_METRICS:
                        grade = performance_score._results_score(hitter_results_line, {metric_key: results_baseline[metric_key]})
                        metric_bars.append((bar_label, grade))

                # Dec 2026: this z-score grade is a different method from Team
                # Percentile Ranks (Summary tab) and used to share its name --
                # so it's labeled for what it is and kept to Research.
                if not _in_tab():
                    sections.append(ui.hr())
                    sections.append(ui.p(ui.strong("Grades vs the team (100 = team average)")))
                    sections.append(ui.p(
                        "A z-score grade per stat over this same date range (100 = team average). Different math from "
                        "Team Percentile Ranks on the Summary tab, which is a straight rank -- so the two won't match.",
                        class_="text-muted small",
                    ))
                    metric_percentile_bars = ui_helpers.render_percentile_bars(metric_bars) if metric_bars else None
                    if metric_percentile_bars is not None:
                        sections.append(metric_percentile_bars)
                    else:
                        sections.append(ui.p("Not enough team baseline yet for individual grades.", class_="text-muted small"))
            # Dec 2026: the Heart/Shadow/Chase/Waste table that used to sit here
            # repeated the one under Swing Decisions (same page) -- removed.

            return ui.div(*sections)
        finally:
            db.close()

    # -------------------------------------------------------------------
    # Batted Ball: GB %/FB %/LD %/Pop Up %, Pull/Center/Oppo (or LF/CF/
    # RF for switch-hitters/unknown bats), Barrel %/Hard Contact %.
    # -------------------------------------------------------------------
    @render.ui
    def hp_batted_ball_section():
        if not app_state.is_authenticated():
            return None
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return None
        req("hp_tab" in input)
        if not _shows("batted_ball"):
            return None

        db = get_session()
        try:
            pid, pitches = _current_pitches(db)
            if pid is None or not pitches:
                return None
            player = db.query(Player).filter(Player.player_id == pid).first()
            if player is None:
                return None

            sections = [ui.div(
                ui.p(ui.strong("Batted-Ball Profile"), style="margin-bottom:0;"),
                ui_helpers.glossary_link("hp_glossary_batted_ball", "Batted Ball Glossary"),
                style="display:flex; justify-content:space-between; align-items:baseline; gap:10px;",
            )]
            profile = compute_batted_ball_profile(pitches, bats=player.bats)
            if profile["Balls in Play"] == 0:
                sections.append(ui.p("No balls in play yet.", class_="text-muted small"))
            else:
                sections.append(ui_helpers.render_kpi_cards([
                    {"label": "Ground Ball %", "value": _fmt_pct(profile["Ground Ball %"])},
                    {"label": "Fly Ball %", "value": _fmt_pct(profile["Fly Ball %"])},
                    {"label": "Line Drive %", "value": _fmt_pct(profile["Line Drive %"])},
                    {"label": "Pop Up %", "value": _fmt_pct(profile["Pop Up %"])},
                ]))
                if profile["Spray Mode"] == "Pull/Center/Oppo":
                    sections.append(ui_helpers.render_kpi_cards([
                        {"label": "Pull %", "value": _fmt_pct(profile["Pull %"])},
                        {"label": "Center %", "value": _fmt_pct(profile["Center %"])},
                        {"label": "Oppo %", "value": _fmt_pct(profile["Oppo %"])},
                    ]))
                else:
                    sections.append(ui_helpers.render_kpi_cards([
                        {"label": "Left Field %", "value": _fmt_pct(profile["Left Field %"])},
                        {"label": "Center %", "value": _fmt_pct(profile["Center %"])},
                        {"label": "Right Field %", "value": _fmt_pct(profile["Right Field %"])},
                    ]))
                    sections.append(ui.p("Batter's hand isn't on file (or switch-hitter), so this shows raw field side instead of Pull/Oppo.", class_="text-muted small"))
                sections.append(ui_helpers.render_kpi_cards([
                    {"label": "Barrel %", "value": _fmt_pct(profile["Barrel %"])},
                    {"label": "Hard Contact %", "value": _fmt_pct(profile["Hard Contact %"])},
                ]))
                sections.append(ui.p(f"Balls in Play: {profile['Balls in Play']} ({profile['Located']} with a recorded field location).", class_="text-muted small"))

            if role in STAFF_ROLES:
                sections.append(_bat_speed_section(db, pitches))
                # Dec 18 2026 (Ryker): expected stats from SmartPark EV/LA/spray, staff only.
                sections.append(expected_stats_display.expected_card(xwoba.player_line(db, pitches, side="hitter")))

            return ui.div(*sections)
        finally:
            db.close()

    # -------------------------------------------------------------------
    # Situational & Count Leverage: RISP/2-Strike/Leadoff AVG + QAB %,
    # and the Ahead/Even/Behind count-leverage split table.
    # -------------------------------------------------------------------
    def _situational_extras(db, pid, pitches):
        """Count-by-count value, PA length + Early win %, high leverage (Oct 2026,
        analytics/hitter_counts.py and analytics/leverage.py)."""
        from models import GamePitch as _GP
        f = _current_filters()
        team = profile_queries.get_team_hitting_pitches(db, f["date_from"], f["date_to"], f["pitch_type"], f["game_scope"])
        team_flat = [p for tpid, ps in team.items() for p in ps]
        out = []

        def rv(v):
            return f"{v:+.1f}" if v is not None else "—"

        def pc(v):
            return f"{v:.0f}%" if v is not None else "—"
        rows = hitter_counts.count_table(pitches, team_flat)
        out += [
            ui.hr(),
            ui.p(ui.strong("Count by count"), "  ", ui_helpers.how_to_link("counts_situations"), style="margin-bottom:0;"),
            ui.p("Run value per 100 pitches in each count (+ = good for you), split fastballs vs. breaking/offspeed, "
                 "next to the team. ★ = the counts that separated hitters who got called up from AAA (2-0, 3-1, 2-1, "
                 "1-1) -- especially on offspeed. Small samples per count: read the pitch counts.",
                 class_="text-muted small"),
            # Dec 2026: "—" under 5 pitches (a -47.9 on 2 pitches read as real).
            ui_helpers.render_dict_table([{
                "Count": ("★ " if r["key"] else "") + r["count"], "Pitches": r["n"],
                "Swing %": pc(r["swing"]) if r["n"] >= MIN_RATE_CHANCES else "—",
                "RV/100": rv(r["rv"]) if r["n"] >= MIN_RATE_CHANCES else "—",
                "vs FB": f"{rv(r['fb_rv']) if r['fb_n'] >= MIN_RATE_CHANCES else '—'} ({r['fb_n']})",
                "vs BB/OS": f"{rv(r['other_rv']) if r['other_n'] >= MIN_RATE_CHANCES else '—'} ({r['other_n']})",
                "Team RV/100": rv(r["team_rv"]),
            } for r in rows if r["n"] or r["key"]]),
            ui.p(dash_note("pitches"), class_="text-muted small"),
        ]
        pl = hitter_counts.pa_length(pitches)
        tl = hitter_counts.pa_length(team_flat)
        out += [
            ui.hr(),
            ui.p(ui.strong("How long the at-bat went"), style="margin-bottom:0;"),
            ui.p("D1 data says working long counts rarely helps: strikeouts jump after the third pitch and results "
                 "don't improve. Early win % is another way to score a good at-bat -- you got to a hitter's count, or "
                 "you put pitch 1 or 2 in play hard (barreled / solid).", class_="text-muted small"),
            ui_helpers.render_kpi_cards([
                {"label": "Early win %", "value": pc(pl["early"])},
                {"label": "Team early win %", "value": pc(tl["early"])},
                {"label": "PAs", "value": str(pl["done"])},
            ]),
            ui_helpers.render_dict_table([{
                "PA length": r["label"], "PAs": r["pas"], "On-base %": pc(r["onbase"]), "K %": pc(r["k"]),
                "RV per PA": f"{r['rv_pa']:+.2f}" if r["rv_pa"] is not None else "—",
                "Team on-base %": pc(t["onbase"]), "Team K %": pc(t["k"]),
            } for r, t in zip(pl["rows"], tl["rows"])]),
        ]
        table = leverage.team_table(db)
        gids = {p.game_id for p in pitches}
        game_ps = db.query(_GP).filter(_GP.game_id.in_(gids)).all() if gids else []
        by_game = {}
        for p in game_ps:
            by_game.setdefault(p.game_id, []).append(p)
        scores = {}
        for ps in by_game.values():
            scores.update(leverage.score_before(ps))
        from analytics.hitter_insights import plate_appearances
        hi_pas, lo_pas = [], []
        for pa in plate_appearances(pitches):
            if not (pa[-1].ends_plate_appearance and pa[-1].ab_outcome not in (None, "No Result")):
                continue
            (hi_pas if leverage.pa_context(pa, table, scores)["high"] else lo_pas).append(pa)

        def summ(pas):
            n = len(pas)
            rvs = [float(p.run_value) for pa in pas for p in pa if p.run_value is not None]
            return {"PAs": n,
                    "On-base %": pc(100.0 * sum(1 for pa in pas if pa[-1].ab_outcome in hitter_counts.REACH) / n) if n else "—",
                    "K %": pc(100.0 * sum(1 for pa in pas if (pa[-1].ab_outcome or "").startswith("K")) / n) if n else "—",
                    "RV per PA": f"{sum(rvs) / n:+.2f}" if n and rvs else "—"}
        out += [
            ui.hr(),
            ui.p(ui.strong("High-leverage at-bats"), style="margin-bottom:0;"),
            ui.p(f"High leverage = run leverage {leverage.HIGH}+ (the outs/bases spot swings runs a lot more than an "
                 f"average PA on our charted games -- 1.0 = average) or late & close ({leverage.LATE_INNING}th inning on, "
                 f"within {leverage.CLOSE_RUNS} runs). GBO's own run-based version, not Tango's Leverage Index (that needs "
                 "a college win-expectancy table). Context, not a clutch rating -- clutch hitting doesn't carry over.",
                 class_="text-muted small"),
            ui_helpers.render_dict_table([{"Spot": "High leverage", **summ(hi_pas)},
                                          {"Spot": "Everything else", **summ(lo_pas)}]),
        ]
        return out

    @render.ui
    def hp_baserunning_section():
        """Dec 20 2026 (Ryker): extra bases taken from box scores, vs D2. Players see their own."""
        if not app_state.is_authenticated():
            return None
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return None
        req("hp_tab" in input)
        if not _shows("baserunning"):
            return None
        from analytics import xbt_stats
        import xbt_display
        db = get_session()
        try:
            pid = _current_player_id(db)
            line = xbt_stats.player_line(db, pid) if pid else None
            # Dec 31 2026 (Ryker): steal run value, and stance at release for catchers -- his own only.
            parts = [xbt_display.hitter_section(line)]
            for section in (_steal_section, _stance_section):
                try:
                    parts.append(section(db, pid) if pid else None)
                except Exception:  # noqa: BLE001 -- table not created yet, or a bad row: the rest of the page still shows
                    import sys as _sys, error_log as _el
                    db.rollback()
                    _el.record(*_sys.exc_info(), output_name="hp_baserunning_section")
        finally:
            db.close()
        return ui.div(*parts) if any(p is not None for p in parts) else None

    @render.ui
    def hp_situational_section():
        if not app_state.is_authenticated():
            return None
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return None
        req("hp_tab" in input)
        if _view() != "situational":
            return None

        db = get_session()
        try:
            pid, pitches = _current_pitches(db)
            if pid is None or not pitches:
                return None
            line = compute_batting_line(pitches)

            sections = [ui.div(
                ui.p(ui.strong("Situational"), style="margin-bottom:0;"),
                ui_helpers.glossary_link("hp_glossary_situational", "Situational Glossary"),
                style="display:flex; justify-content:space-between; align-items:baseline; gap:10px;",
            )]
            sections.append(ui_helpers.render_kpi_cards([
                {"label": "RISP AVG", "value": _fmt(line["RISP AVG"])},
                {"label": "2-Strike AVG", "value": _fmt(line["2-Strike AVG"])},
                {"label": "Leadoff AVG", "value": _fmt(line["Leadoff AVG"])},
                {"label": "QAB %", "value": _fmt_pct(line["QAB %"])},
            ]))
            sections.append(ui.p(f"QAB: {line['QAB']} of {line['PA']} PA", class_="text-muted small"))

            # Nov 2026: Runs per Scoring Chance (analytics/scoring_chances.py).
            f = _current_filters()
            sections.extend(scoring_chances_display.hitter_section(
                db, pid, f["date_from"], f["date_to"], f["game_scope"],
                note="(All pitch types -- the pitch-type filter doesn't apply here.)" if f["pitch_type"] else None))

            sections.append(ui.hr())
            sections.append(ui.p(ui.strong("Count Leverage (Ahead / Even / Behind)")))
            sections.append(ui_helpers.render_dict_table([
                {"Count State": "Ahead", "PA": line["Ahead PA"], "AVG": _fmt(line["Ahead AVG"]), "OBP": _fmt(line["Ahead OBP"]), "SLG": _fmt(line["Ahead SLG"]), "wOBA*": _fmt(line["Ahead wOBA"])},
                {"Count State": "Even", "PA": line["Even PA"], "AVG": _fmt(line["Even AVG"]), "OBP": _fmt(line["Even OBP"]), "SLG": _fmt(line["Even SLG"]), "wOBA*": _fmt(line["Even wOBA"])},
                {"Count State": "Behind", "PA": line["Behind PA"], "AVG": _fmt(line["Behind AVG"]), "OBP": _fmt(line["Behind OBP"]), "SLG": _fmt(line["Behind SLG"]), "wOBA*": _fmt(line["Behind wOBA"])},
            ]))
            sections.append(ui.p(
                "Split by the count when the at-bat ended -- Ahead = more balls than strikes, Behind = more strikes than balls, Even = equal.",
                class_="text-muted small",
            ))
            sections += _situational_extras(db, pid, pitches)

            return ui.div(*sections)
        finally:
            db.close()

    # -------------------------------------------------------------------
    # Contact Quality by Zone / Pitch Type -- same reused Hitter Tracking
    # zone-score math/heatmap builder Hitter Game Breakdown already uses,
    # just scoped by this page's own filters instead of one game_id. Own
    # top-level output (own render.ui/render_plotly split), same reason
    # as hitter_game_report.py: a render_plotly output needs its own
    # registered function -- and, same as pitcher_profile.py's own
    # nested per-view outputs, each of the three functions below
    # independently re-checks _view() itself rather than
    # relying only on DOM nesting/visibility.
    # -------------------------------------------------------------------

    @reactive.effect
    @reactive.event(input.hp_glossary_overview)
    def _hp_show_glossary_overview():
        ui.modal_show(ui_helpers.glossary_modal("Overview Glossary", glossary_content.HITTING_OVERVIEW))

    @reactive.effect
    @reactive.event(input.hp_glossary_discipline)
    def _hp_show_glossary_discipline():
        ui.modal_show(ui_helpers.glossary_modal("Plate Discipline Glossary", glossary_content.HITTING_DISCIPLINE))

    @reactive.effect
    @reactive.event(input.hp_glossary_batted_ball)
    def _hp_show_glossary_batted_ball():
        ui.modal_show(ui_helpers.glossary_modal("Batted Ball Glossary", glossary_content.HITTING_BATTED_BALL))

    @reactive.effect
    @reactive.event(input.hp_glossary_situational)
    def _hp_show_glossary_situational():
        ui.modal_show(ui_helpers.glossary_modal("Situational Glossary", glossary_content.HITTING_SITUATIONAL))

    @reactive.effect
    @reactive.event(input.hp_glossary_contact_zone)
    def _hp_show_glossary_contact_zone():
        ui.modal_show(ui_helpers.glossary_modal("Contact Quality by Zone Glossary", glossary_content.HITTING_CONTACT_ZONE))

    @reactive.effect
    @reactive.event(input.hp_glossary_spray)
    def _hp_show_glossary_spray():
        ui.modal_show(ui_helpers.glossary_modal("Spray Chart Glossary", glossary_content.HITTING_SPRAY))

    # -------------------------------------------------------------------
    # Hot Zones (Oct 2026, Ryker: "add heat maps for hitters based on vs
    # rhp, lhp and just one altogether. want hitters to know where their
    # hot zone is"). AVG/SLG on balls in play, 13 zones, three panels
    # side by side. Math in analytics/hitter_hot_zones.py.
    # -------------------------------------------------------------------
    _ZONE_WORDS = {1: "up and to the left", 2: "up the middle", 3: "up and to the right",
                   4: "middle-left", 5: "middle-middle", 6: "middle-right",
                   7: "down and to the left", 8: "down the middle", 9: "down and to the right",
                   "OUL": "up and off the plate to the left", "OUR": "up and off the plate to the right",
                   "ODL": "down and off the plate to the left", "ODR": "down and off the plate to the right"}

    @render.ui
    def hp_hot_zones_section():
        if not app_state.is_authenticated():
            return None
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return None
        req("hp_tab" in input)
        if not _shows("hot_zones"):
            return None
        return ui.div(
            ui.p(ui.strong("Hot Zones"), "  ", ui_helpers.how_to_link("hot_zones"), style="margin-bottom:0;"),
            ui.p(
                "Where you do damage when you put the ball in play -- every ball in play from your game at-bats "
                f"in this range, by where the pitch was (catcher's view). Red = hot, blue = cold. Zones with fewer "
                f"than {hitter_hot_zones.MIN_BIP} balls in play are gray. The 4 outer boxes are pitches off the plate.",
                class_="text-muted small",
            ),
            ui.input_radio_buttons("hp_hot_metric", None, choices={"avg": "AVG", "slg": "SLG"},
                                   selected="avg", inline=True),
            output_widget("hp_hot_zones_chart"),
            ui.output_ui("hp_hot_zones_notes"),
        )

    def _hot_panels(db):
        _pid, pitches = _current_pitches(db)
        if not pitches:
            return None
        return hitter_hot_zones.panels(db, pitches)

    @render_plotly
    def hp_hot_zones_chart():
        if not app_state.is_authenticated():
            return None
        req("hp_tab" in input)
        if not _shows("hot_zones"):
            return None
        metric = input.hp_hot_metric() if "hp_hot_metric" in input else "avg"
        db = get_session()
        try:
            panels = _hot_panels(db)
            req(panels and panels[0][2]["bip"])
            return hot_zone_figure(panels, metric, stacked=app_state.is_phone())
        finally:
            db.close()

    @render.ui
    def hp_hot_zones_notes():
        if not app_state.is_authenticated():
            return None
        req("hp_tab" in input)
        if not _shows("hot_zones"):
            return None
        metric = input.hp_hot_metric() if "hp_hot_metric" in input else "avg"
        db = get_session()
        try:
            panels = _hot_panels(db)
            if not panels or not panels[0][2]["bip"]:
                return ui.p("No located balls in play in this range yet (pitch locations come from Video Review).",
                            class_="text-muted small")
            lines = []
            for label, cells, t in panels:
                best = hitter_hot_zones.hottest(cells, metric)
                if best is None:
                    lines.append(ui.tags.li(f"{label}: not enough balls in play yet ({t['bip']})."))
                    continue
                z, c = best
                val = f"{c[metric]:.3f}".lstrip("0")
                lines.append(ui.tags.li(ui.strong(f"{label}: "),
                                        f"hottest {self_word(z)} -- {metric.upper()} {val} on {c['bip']} balls in play."))
            return ui.div(ui.tags.ul(*lines, style="margin-top:6px;"),
                          ui.p("Catcher's view: left on the chart = third-base side, right = first-base side.", class_="text-muted small"))
        finally:
            db.close()

    def self_word(z):
        return _ZONE_WORDS.get(z, str(z))

    # -------------------------------------------------------------------
    # Hitter insight views (Oct 2026, Ryker: "build 1-3. once those are
    # complete build 4-7"): Swing Decisions, How Pitchers Attack Me,
    # Results by Pitch Type, First Pitch & Two Strikes, Team Percentile
    # Ranks. One section output switches on the view; each chart is its
    # own render_plotly. Math in analytics/hitter_insights.py.
    # -------------------------------------------------------------------
    _INSIGHT_VIEWS = ("swing_decisions", "attack", "pitch_type", "fp_two", "ranks", "trends", "count_damage")
    _HAND_CHOICES = {"all": "All pitchers", "R": "vs RHP", "L": "vs LHP"}

    # Oct 2026 reorganization: views folded into another view's page.
    _MERGED = {"discipline": "swing_decisions", "situational": "fp_two"}

    # Dec 2026 tabs: a tab can show several of these, in this order.
    _INSIGHT_ORDER = ("ranks", "swing_decisions", "pitch_type", "attack", "count_damage", "fp_two", "trends")

    def _shown_insights():
        v = _view()
        if v in HP_TAB_PARTS:
            return [x for x in _INSIGHT_ORDER if x in HP_TAB_PARTS[v]]
        v = _MERGED.get(v, v)
        return [v] if v in _INSIGHT_VIEWS else []

    def _insight_gate(view):
        if not app_state.is_authenticated():
            return False
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return False
        req("hp_tab" in input)
        return view in _shown_insights()

    def _hand_pitches(db, pitches, input_id):
        choice = input[input_id]() if input_id in input else "all"
        if choice not in ("R", "L"):
            return pitches
        hands = get_pitcher_hands(db, pitches)
        return [p for p in pitches if hands.get(p.game_pitch_id) == choice]

    def _fmt3(v):
        return f"{v:.3f}".replace("0.", ".", 1) if v is not None else "—"

    def _fmtp(v):
        return f"{v:.0f}%" if v is not None else "—"

    def hitter_insights_league(key):
        """'D2 avg .296 · MIAA .292' for stats with a league number (Oct 2026)."""
        from analytics import league_baselines as lb
        return lb.short(key, "hitting")

    def _rank_bars(ranks, d2=None):
        rows = [ui.div(
            ui.div("", class_="gbo-pctbar-label"),
            ui.div("Rank on the team", class_="gbo-pctbar-header-pct"),
            ui.div("You", class_="gbo-pctbar-header-raw"),
            class_="gbo-pctbar-row gbo-pctbar-header",
        )]
        for key, label, _hib, desc in hitter_insights.PERCENTILE_METRICS:
            r = ranks.get(key)
            if r is None:
                continue
            v = r["value"]
            raw = "—" if v is None else (_fmt3(v) if key in ("AVG", "OBP", "SLG") else
                                         (f"{v:.1f}" if key == "Pitches/PA" else
                                          (f"{v:+.2f}" if key == "Decision RV/100" else
                                           (f"{v:.0f}" if key == "Decision Score" else f"{v:.0f}%"))))
            lg = hitter_insights_league(key)
            lab = ui.div(ui.div(label), ui.div(desc + (f" · {lg}" if lg else ""), class_="text-muted",
                                               style="font-size:.7rem;font-weight:400;"),
                         class_="gbo-pctbar-label")
            if r["pct"] is None:
                rows.append(ui.div(lab, ui.div("Not enough data yet", class_="gbo-pctbar-empty"),
                                   ui.div(raw, class_="gbo-pctbar-raw"), class_="gbo-pctbar-row"))
                continue
            pct = r["pct"]
            fill_hex, text_hex = ui_helpers.percentile_color(pct)
            rows.append(ui.div(
                lab,
                ui.div(
                    ui.div(class_="gbo-pctbar-fill", style=f"width:{max(pct, 3)}%; background:{fill_hex};"),
                    ui.div(str(pct), class_="gbo-pctbar-badge", style=f"left:{pct}%; background:{fill_hex}; color:{text_hex};"),
                    class_="gbo-pctbar-track",
                ),
                ui.div(raw, ui_helpers.d2_badge((d2 or {}).get(key)), class_="gbo-pctbar-raw"),
                class_="gbo-pctbar-row",
            ))
        return ui.div(*rows, class_="gbo-pctbar-group")

    @render.ui
    def hp_insights_section():
        if not app_state.is_authenticated():
            return None
        req("hp_tab" in input)
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return None
        views = _shown_insights()
        if not views:
            return None
        parts = []
        for b in (_insight_block(v) for v in views):
            if b is None:
                continue
            if parts:
                parts.append(ui.hr())
            parts.append(b)
        return ui.div(*parts) if parts else None

    def _insight_block(view):
        hand_select = lambda iid: ui.input_radio_buttons(iid, None, choices=_HAND_CHOICES, selected="all", inline=True)
        if view == "swing_decisions":
            return ui.div(
                ui.p(ui.strong("Swing Decisions"), "  ", ui_helpers.how_to_link("swing_decisions"), style="margin-bottom:0;"),
                ui.p("Every located pitch graded on the decision, not the result. Heart of the plate: swing. Way off the "
                     "plate: take. The edges: taking one before two strikes is a good take (a strike you can't drive); "
                     "with two strikes you protect. "
                     "Catcher's view (left = third-base side).", class_="text-muted small"),
                hand_select("hp_sd_hand"),
                ui.output_ui("hp_sd_summary"),
                ui.layout_columns(output_widget("hp_sd_chart"), ui.output_ui("hp_sd_table"), col_widths=[7, 5]),
                ui.output_ui("hp_dv_body"),
                None if _in_tab() else ui.output_ui("hp_floor_body"),
            )
        if view == "attack":
            return ui.div(
                ui.p(ui.strong("How Pitchers Attack Me"), "  ", ui_helpers.how_to_link("attack"), style="margin-bottom:0;"),
                ui.p("What pitchers throw you in each count and where they put it -- so you can walk up with a plan. "
                     "Inside/away is from your side of the plate.", class_="text-muted small"),
                hand_select("hp_atk_hand"),
                ui.output_ui("hp_atk_notes"),
                # Oct 2026, Ryker: every count state, the share of pitches
                # thrown in each, and location habits by count.
                ui.p(ui.strong("Every count: how often you see it and what's thrown"), style="margin:14px 0 2px;"),
                ui.p("% of pitches = how much of what you see comes in that count. The pitch columns are the mix "
                     "within that count.", class_="text-muted small"),
                ui.output_ui("hp_atk_count_table"),
                *([] if _in_tab() else [
                ui.p(ui.strong("Pitch mix by count"), style="margin:14px 0 0;"),
                output_widget("hp_atk_mix"),
                ui.p(ui.strong("Where they throw it, by count"), style="margin:14px 0 2px;"),
                ui.p("From your side of the plate (in = inner third or inside, away = outer third or off the plate). "
                     "Pick a count and a pitch.", class_="text-muted small"),
                ui.layout_columns(
                    ui.input_select("hp_atk_count", "Count", choices={
                        "all": "All counts",
                        **{f"c:{c}": c for c in hitter_insights.COUNTS},
                        **{f"g:{k}": f"{', '.join(v)} ({k.lower()})" for k, v in hitter_insights.COUNT_GROUPS.items()},
                    }),
                    ui.input_select("hp_atk_fam", "Pitch", choices={"all": "All pitches", "Fastball": "Fastballs",
                                                                     "Breaking": "Breaking balls", "Offspeed": "Offspeed"}),
                    col_widths=[3, 3],
                ),
                ui.layout_columns(output_widget("hp_atk_grid"), ui.output_ui("hp_atk_tendencies"), col_widths=[5, 7]),
                ui.p(ui.strong("Where they throw it (all counts, by pitch)"), style="margin:14px 0 0;"),
                output_widget("hp_atk_loc"),
                ]),
            )
        if view == "pitch_type":
            return ui.div(
                ui.p(ui.strong("Results by Pitch Type"), style="margin-bottom:0;"),
                ui.p("Fastballs (4-seam, 2-seam, sinker, cutter), breaking balls (slider, curveball) and offspeed "
                     "(changeup, splitter), split by pitcher hand. AVG/SLG count the at-bats that ended on that pitch.",
                     class_="text-muted small"),
                ui.output_ui("hp_pt_body"),
            )
        if view == "count_damage":
            return ui.div(
                ui.p(ui.strong("Damage by Count"), style="margin-bottom:0;"),
                ui.p("\"Can you hit it vs. should you hit it.\" Even in hitter's counts, damage happens over the middle "
                     "of the plate, not on the corners (Driveline / Hayden Lewis). Each box: how often you swing, how "
                     "often you miss, and your slugging on at-bats that ended on that pitch, with the team in gray "
                     "underneath. Color = slugging (blue .200 → red .900). Counts are grouped because our samples "
                     "are small. Locations come from Video Review. " + dash_note("at-bats (SLG) or pitches (swing / whiff)"),
                     class_="text-muted small"),
                hand_select("hp_cd_hand"),
                ui.output_ui("hp_cd_body"),
            )
        if view == "fp_two":
            return ui.div(
                ui.p(ui.strong("First Pitch & Two Strikes"), style="margin-bottom:0;"),
                ui.p("How you handle the first pitch, and how you battle once you have two strikes.", class_="text-muted small"),
                hand_select("hp_fp_hand"),
                ui.output_ui("hp_fp_body"),
            )
        if view == "trends":
            return ui.div(
                ui.p(ui.strong("Trends"), "  ", ui_helpers.how_to_link("trends"), style="margin-bottom:0;"),
                ui.p("Is he getting better? Dots = each game (or week), red line = rolling average (pools the "
                     "pitches, so one 1-PA game doesn't swing it). Dotted = his average over this range, gray dashed = "
                     "team, gold dashed = D2. Uses the date range above.", class_="text-muted small"),
                ui.layout_columns(
                    ui.input_radio_buttons("hp_trend_by", "Each point is", {"game": "A game", "week": "A week"},
                                           selected="game", inline=True),
                    ui.input_radio_buttons("hp_trend_roll", "Rolling line over", {"3": "3", "5": "5", "10": "10"},
                                           selected="5", inline=True),
                    col_widths=[6, 6],
                ),
                output_widget("hp_trend_metrics"),
                ui.output_ui("hp_zone_whiff"),
            )
        return ui.div(
            ui.p(ui.strong("Team Percentile Ranks"), style="margin-bottom:0;"),
            ui.p(f"Where you rank among active hitters with {hitter_insights.MIN_PA_FOR_RANK}+ plate appearances in the "
                 "same date range and filters. 100 = best on the team, 0 = last. Red = better, blue = worse "
                 "(for stats where lower is better, like Chase % and K %, the rank is already flipped).",
                 class_="text-muted small"),
            ui.output_ui("hp_ranks_body"),
        )

    # ---- 1. Swing decisions ----
    def _sd_data(db):
        _pid, pitches = _current_pitches(db)
        if not pitches:
            return None
        return hitter_insights.swing_decisions(_hand_pitches(db, pitches, "hp_sd_hand"))

    @render.ui
    def hp_sd_summary():
        if not _insight_gate("swing_decisions"):
            return None
        db = get_session()
        try:
            sd = _sd_data(db)
            if not sd or not sd["graded"]:
                return ui.p("No located pitches yet (locations come from Video Review).", class_="text-muted small")
            c = sd["counts"]
            return ui_helpers.render_kpi_cards([
                {"label": "Swing decision %", "value": _fmtp(sd["score"]),
                 "delta": f"{c['Good swing'] + c['Good take']} good of {sd['scored']} graded"},
                {"label": "Chased clear balls", "value": _fmtp(sd["chase_pct"]), "delta": f"{c['Chase']} chases (way off the plate)",
                 "delta_positive": (sd["chase_pct"] or 0) < 25},
                {"label": "Took a hittable strike", "value": _fmtp(sd["heart_take_pct"]),
                 "delta": f"{c['Taken strike']} taken", "delta_positive": (sd["heart_take_pct"] or 0) < 20},
                {"label": "Borderline pitches swung at", "value": str(c["Borderline"]), "delta": "edge swings before 2 strikes -- not graded"},
            ])
        finally:
            db.close()

    @render.ui
    def hp_floor_body():
        """Decision quality & floor (Oct 2026, analytics/decision_floor.py)."""
        if not _insight_gate("swing_decisions"):
            return None
        db = get_session()
        try:
            pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            table = decision_value.team_table(db)
            f = _current_filters()
            team = profile_queries.get_team_hitting_pitches(db, f["date_from"], f["date_to"], f["pitch_type"], f["game_scope"])
        finally:
            db.close()
        mine = decision_floor.floor(table, pitches)
        head = [ui.hr(), ui.p(ui.strong("Decision quality & floor"), "  ", ui_helpers.how_to_link("decision_floor"),
                              style="margin-bottom:0;"),
                ui.p(f"Decision quality = % of your swing/take choices that were the better one for that zone and count. "
                     f"The line is that % over every run of {decision_floor.WINDOW} straight plate appearances; your floor "
                     "is how good it stays in your worst stretches (25th percentile). The Dodgers' lineup won with "
                     "floors that barely dropped -- an approach that holds up in a slump.", class_="text-muted small")]
        if mine["floor"] is None:
            return ui.div(*head, ui.p(f"Needs {decision_floor.WINDOW}+ plate appearances with a located pitch "
                                      f"({mine['n_pa']} so far).", class_="text-muted small"))
        others = {tpid: decision_floor.floor(table, ps) for tpid, ps in team.items() if tpid != pid}
        floors = [o["floor"] for o in others.values() if o["floor"] is not None]
        rank = 1 + sum(1 for x in floors if x > mine["floor"]) if floors else None
        team_floor = sum(floors) / len(floors) if floors else None
        kpis = [{"label": "Decision quality", "value": f"{mine['quality']:.0f}%"},
                {"label": "Floor", "value": f"{mine['floor']:.0f}%"},
                {"label": "Gap", "value": f"{mine['gap']:.0f} pts"}]
        if rank is not None:
            kpis.append({"label": "Floor rank", "value": f"{rank} of {len(floors) + 1}"})
        return ui.div(
            *head,
            ui_helpers.render_kpi_cards(kpis),
            ui.p(ui.strong(mine["read"]), (" Early -- only a few windows so far." if mine["early"] else ""), class_="small"),
            ui.HTML(_floor_svg(mine, team_floor)),
        )

    @render.ui
    def hp_dv_body():
        """Decision runs (Oct 2026, analytics/decision_value.py)."""
        if not _insight_gate("swing_decisions"):
            return None
        db = get_session()
        try:
            pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            table = decision_value.team_table(db)
            mine = _hand_pitches(db, pitches, "hp_sd_hand")
            d = decision_value.score(table, mine)
            f = _current_filters()
            team = profile_queries.get_team_hitting_pitches(db, f["date_from"], f["date_to"], f["pitch_type"], f["game_scope"])
        finally:
            db.close()
        if not d["n"]:
            return None
        others = [decision_value.score(table, ps) for tpid, ps in team.items() if tpid != pid]
        others = [o["per100"] for o in others if o["n"] >= 40 and o["per100"] is not None]
        rank = None
        if others:
            rank = 1 + sum(1 for o in others if o > d["per100"])
        regions = decision_value.REGIONS
        groups = list(decision_value.COUNT_GROUPS)
        rows = []
        for r in regions:
            row = {"Zone": r}
            for g in groups:
                sw = d["by"].get((r, g, "swing"), {"runs": 0.0, "n": 0})
                tk = d["by"].get((r, g, "take"), {"runs": 0.0, "n": 0})
                n = sw["n"] + tk["n"]
                row[g] = f"{sw['runs'] + tk['runs']:+.1f} ({n})" if n else "—"
            rows.append(row)
        kpis = [
            {"label": "Decision runs", "value": f"{d['runs']:+.1f}"},
            {"label": "Per 100 pitches", "value": f"{d['per100']:+.2f}"},
            {"label": "Pitches graded", "value": str(d["n"])},
        ]
        if rank is not None:
            kpis.append({"label": "Team rank", "value": f"{rank} of {len(others) + 1}"})
        return ui.div(
            ui.hr(),
            ui.p(ui.strong("Decision runs: the same choices, valued in runs"), "  ", ui_helpers.how_to_link("decision_runs"), style="margin-bottom:0;"),
            ui.p("Every swing and take is worth what swings and takes in that zone and count are worth across all of our "
                 "charted games (run expectancy). Your credit is the value of what you did minus the value of the other "
                 "choice -- so taking a heater down the middle at 3-1 costs more than at 0-2. + = good decision. "
                 "Hitter's counts: 1-0, 2-0, 3-0, 2-1, 3-1. Pitcher's: 0-1, 0-2, 1-2. Team rank among hitters with 40+ "
                 "graded pitches. Shadow-in / Shadow-out = the edge just inside / just outside the zone.",
                 class_="text-muted small"),
            ui_helpers.render_kpi_cards(kpis),
            *[ui.p(ui.strong(n), class_="small", style="margin:4px 0;") for n in d["notes"]],
            *([] if _in_tab() else [
                ui.p("Runs gained (+) or lost (−) by zone and count, pitches in ( ):", class_="small", style="margin:10px 0 2px;"),
                ui_helpers.render_dict_table(rows)]),
        )

    @render_plotly
    def hp_sd_chart():
        req(_insight_gate("swing_decisions"))
        db = get_session()
        try:
            sd = _sd_data(db)
            req(sd and sd["graded"])
            return hic.swing_decision_chart(sd["graded"])
        finally:
            db.close()

    @render.ui
    def hp_sd_table():
        if not _insight_gate("swing_decisions"):
            return None
        db = get_session()
        try:
            sd = _sd_data(db)
            if not sd or not sd["graded"]:
                return None
            rows = [{"Zone": t["Zone"], "Pitches": t["Pitches"], "Swing %": _fmtp(t["Swing %"]),
                     "Whiff %": _fmtp(t["Whiff %"]), "Ideal": t["Ideal"]} for t in sd["tiers"]]
            return ui.div(
                ui_helpers.render_dict_table(rows),
                ui.p("Heart = middle of the zone. Shadow = the edges (just in or just off). Chase = a ball off the "
                     "plate. Waste = nowhere close. The dotted boxes on the chart are Heart and Shadow.",
                     class_="text-muted small", style="margin-top:6px;"),
            )
        finally:
            db.close()

    # ---- 2. How pitchers attack me ----
    def _atk_data(db):
        _pid, pitches = _current_pitches(db)
        if not pitches:
            return None
        choice = input.hp_atk_hand() if "hp_atk_hand" in input else "all"
        return hitter_insights.attack_profile(db, pitches, None if choice not in ("R", "L") else choice)

    @render.ui
    def hp_atk_notes():
        if not _insight_gate("attack"):
            return None
        db = get_session()
        try:
            prof = _atk_data(db)
            if not prof or not prof["n"]:
                return ui.p("No pitches seen in this range.", class_="text-muted small")
            s, h = prof["sides"], prof["heights"]
            cards = [
                {"label": "Pitches seen", "value": str(prof["n"]), "delta": f"{prof['located']} located"},
                {"label": "Inside / Middle / Away", "value": f"{_fmtp(s['In'])} / {_fmtp(s['Middle'])} / {_fmtp(s['Away'])}"},
                {"label": "Up / Middle / Down", "value": f"{_fmtp(h['Up'])} / {_fmtp(h['Middle'])} / {_fmtp(h['Down'])}"},
            ]
            lines = hitter_insights.attack_takeaways(prof)
            return ui.div(ui_helpers.render_kpi_cards(cards),
                          ui.tags.ul(*[ui.tags.li(l) for l in lines], style="margin-top:8px;") if lines else None)
        finally:
            db.close()

    def _atk_hand():
        choice = input.hp_atk_hand() if "hp_atk_hand" in input else "all"
        return None if choice not in ("R", "L") else choice

    @render.ui
    def hp_atk_count_table():
        if not _insight_gate("attack"):
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            ct = hitter_insights.count_table(db, pitches, _atk_hand())
            if not ct["rows"]:
                return ui.p("No pitches with a recorded count.", class_="text-muted small")
            types = ct["types"][:6]
            rows = []
            by_count = {r["Count"]: r for r in ct["rows"]}
            # Oct 2026, Ryker: every count always listed (3-2 "missing" was a
            # count this hitter hasn't been in yet) -- 0 seen shows as "—".
            for c in hitter_insights.COUNTS:
                r = by_count.get(c)
                if r is None:
                    rows.append({"Count": c, "Seen": 0, "% of pitches": "—", **{t: "—" for t in types}, "In zone": "—"})
                    continue
                # Dec 2026 shared rule: the mix and in-zone % need 5 seen.
                ok = r["Seen"] >= MIN_RATE_CHANCES
                row = {"Count": r["Count"], "Seen": r["Seen"], "% of pitches": _fmtp(r["% of pitches"])}
                for t in types:
                    row[t] = _fmtp(r["types"].get(t)) if (ok and r["types"].get(t)) else "—"
                row["In zone"] = _fmtp(r["In zone %"]) if ok else "—"
                rows.append(row)
            return ui.div(ui_helpers.render_dict_table(rows),
                          ui.p(dash_note("pitches seen in that count"), class_="text-muted small"))
        finally:
            db.close()

    @render_plotly
    def hp_atk_mix():
        req(_insight_gate("attack"))
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            req(pitches)
            ct = hitter_insights.count_table(db, pitches, _atk_hand())
            by_count = {r["Count"]: r for r in ct["rows"]}
            req(by_count)
            mix = [{"Count": c, "Pitches": by_count[c]["Seen"], **by_count[c]["families"]} if c in by_count
                   else {"Count": c, "Pitches": 0} for c in hitter_insights.COUNTS]
            return hic.count_mix_chart(mix)
        finally:
            db.close()

    def _atk_grid_args():
        c = input.hp_atk_count() if "hp_atk_count" in input else "all"
        f = input.hp_atk_fam() if "hp_atk_fam" in input else "all"
        counts = None
        label = "All counts"
        if c.startswith("g:"):
            label = c[2:]
            counts = hitter_insights.COUNT_GROUPS[label]
        elif c.startswith("c:"):
            label = c[2:]
            counts = (label,)
        fam = None if f == "all" else f
        return counts, fam, label

    @render_plotly
    def hp_atk_grid():
        req(_insight_gate("attack"))
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            req(pitches)
            counts, fam, label = _atk_grid_args()
            g = hitter_insights.location_grid(db, pitches, counts, fam, _atk_hand())
            req(g["n"])
            fam_word = {"Fastball": "fastballs", "Breaking": "breaking balls", "Offspeed": "offspeed"}.get(fam, "all pitches")
            return hic.location_grid_figure(g, f"{label} · {fam_word} · {g['n']} located")
        finally:
            db.close()

    @render.ui
    def hp_atk_tendencies():
        if not _insight_gate("attack"):
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            counts, fam, label = _atk_grid_args()
            g = hitter_insights.location_grid(db, pitches, counts, fam, _atk_hand())
            lines = hitter_insights.count_tendencies(db, pitches, _atk_hand())
            groups = [l for l in lines if l["group"]]
            singles = [l for l in lines if not l["group"]]
            kids = []
            if g["n"] and g["n"] < hitter_insights.MIN_TENDENCY:
                kids.append(ui.p(f"Only {g['n']} located pitches for this pick -- read it loosely.", class_="text-muted small"))
            if groups:
                kids.append(ui.p(ui.strong("Clear habits by count type"), style="margin:0 0 2px;"))
                kids.append(ui.tags.ul(*[ui.tags.li(l["text"]) for l in groups]))
            if singles:
                kids.append(ui.p(ui.strong("Clear habits in specific counts"), style="margin:6px 0 2px;"))
                kids.append(ui.tags.ul(*[ui.tags.li(l["text"]) for l in singles]))
            if not groups and not singles:
                kids.append(ui.p(f"No clear location habit yet -- a pitch needs {hitter_insights.MIN_TENDENCY}+ located "
                                 f"pitches in a count and {hitter_insights.TENDENCY_PCT:.0f}%+ in one spot to show here.",
                                 class_="text-muted small"))
            return ui.div(*kids, style="font-size:.9rem;")
        finally:
            db.close()

    @render_plotly
    def hp_atk_loc():
        req(_insight_gate("attack"))
        db = get_session()
        try:
            prof = _atk_data(db)
            req(prof and prof["located"])
            return hic.attack_location_chart(prof["by_family_loc"])
        finally:
            db.close()

    # ---- 3. Results by pitch type ----
    @render.ui
    def hp_pt_body():
        if not _insight_gate("pitch_type"):
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return ui.p("No pitches seen in this range.", class_="text-muted small")
            res = hitter_insights.pitch_type_results(db, pitches)
            lines = hitter_insights.pitch_type_takeaways(res)
            tabs = []
            for split in ("All", "vs RHP", "vs LHP"):
                rows = [{"Pitch": r["Pitch"], "Seen": r["Seen"], "Swing %": _fmtp(r["Swing %"]),
                         "Whiff %": _fmtp(r["Whiff %"]), "Chase %": _fmtp(r["Chase %"]), "AB": r["AB"],
                         "AVG": _fmt3(r["AVG"]), "SLG": _fmt3(r["SLG"]), "Hard contact %": _fmtp(r["Hard contact %"]),
                         "K": r["K"]} for r in res[split]]
                tabs.append(ui.nav_panel(split, ui_helpers.render_dict_table(rows)))
            return ui.div(
                ui.tags.ul(*[ui.tags.li(l) for l in lines]) if lines else
                ui.p("Not enough pitches yet to call out a strength or weakness (15+ of a type per hand).",
                     class_="text-muted small"),
                ui.navset_tab(*tabs),
                ui.p("Hard contact % = barreled or solid contact per ball in play. Chase % = swings at pitches out of "
                     "the zone.", class_="text-muted small", style="margin-top:6px;"),
            )
        finally:
            db.close()

    # ---- 4. First pitch & two strikes ----
    @render.ui
    def hp_cd_body():
        if not _insight_gate("count_damage"):
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return ui.p("No pitches seen in this range.", class_="text-muted small")
            f = _current_filters()
            mine = hitter_insights.count_damage(_hand_pitches(db, pitches, "hp_cd_hand"))
            team_p = trends.team_pitches_in_range(db, f["date_from"], f["date_to"], pitching=False)
            team = hitter_insights.count_damage(_hand_pitches(db, team_p, "hp_cd_hand"))
        finally:
            db.close()
        if not any(c["n"] for c in mine.values()):
            return ui.p("No located pitches yet (locations come from Video Review).", class_="text-muted small")

        def color(slg):
            if slg is None:
                return "transparent"
            t = max(0.0, min(1.0, (slg - 0.2) / 0.7))
            if t < 0.5:
                a = (0.5 - t) * 2
                return f"rgba(47,111,176,{0.15 + 0.6 * a:.2f})"
            a = (t - 0.5) * 2
            return f"rgba(191,30,45,{0.15 + 0.6 * a:.2f})"

        head = "".join(f"<th>{z}</th>" for _k, z in hitter_insights.ZONE_GROUPS)
        rows = []
        for cg, label in hitter_insights.DAMAGE_COUNT_GROUPS:
            tds = []
            for z, _zl in hitter_insights.ZONE_GROUPS:
                c = mine.get((cg, z)) or {"n": 0}
                t = team.get((cg, z)) or {}
                if not c["n"]:
                    tds.append('<td class="gbo-cd-cell"><span class="text-muted">—</span></td>')
                    continue
                # Dec 2026 shared rule: SLG (and its color) from 5 at-bats,
                # swing / whiff from 5 pitches.
                ab_ok = c.get("ab", 0) >= MIN_RATE_CHANCES
                slg = _fmt3(c["slg"]) if ab_ok else "—"
                rates_ok = c["n"] >= MIN_RATE_CHANCES
                tds.append(
                    f'<td class="gbo-cd-cell" style="background:{color(c["slg"] if ab_ok else None)}" '
                    f'title="{c["n"]} pitches, {c["ab"]} at-bats ended here">'
                    f'<b>{slg}</b><span>SLG · {c["ab"]} AB</span>'
                    f'<span>Swing {_fmtp(c["swing"]) if rates_ok else "—"} · Whiff {_fmtp(c["whiff"]) if rates_ok else "—"}</span>'
                    f'<span class="gbo-cd-team">Team {_fmt3(t.get("slg"))} · swing {_fmtp(t.get("swing"))}</span></td>')
            rows.append(f'<tr><th class="gbo-cd-row">{label}</th>{"".join(tds)}</tr>')
        css = ("<style>.gbo-cd{border-collapse:separate;border-spacing:4px;width:100%}.gbo-cd th{font-size:.7rem;"
               "color:var(--gbo-text-muted);text-transform:uppercase;letter-spacing:.04em}.gbo-cd th.gbo-cd-row{text-align:left;"
               "text-transform:none;font-size:.8rem;color:var(--gbo-text);max-width:170px}.gbo-cd-cell{border:1px solid "
               "var(--gbo-border);border-radius:8px;padding:8px;text-align:center;vertical-align:top}.gbo-cd-cell b{display:block;"
               "font-size:1.15rem}.gbo-cd-cell span{display:block;font-size:.72rem}.gbo-cd-team{color:var(--gbo-text-muted)}</style>")
        table = f'{css}<div class="gbo-sg-wrap"><table class="gbo-cd"><thead><tr><th></th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
        lines = hitter_insights.count_damage_lines(mine, team)
        return ui.div(ui.HTML(table), ui.tags.ul(*[ui.tags.li(x) for x in lines], class_="small") if lines else None)

    @render.ui
    def hp_fp_body():
        if not _insight_gate("fp_two"):
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return ui.p("No pitches seen in this range.", class_="text-muted small")
            d = hitter_insights.first_pitch_two_strike(_hand_pitches(db, pitches, "hp_fp_hand"))
            f, t = d["first"], d["two"]
            a1, a0 = f["After 0-1"], f["After 1-0"]
            first_cards = ui_helpers.render_kpi_cards([
                {"label": "First-pitch swing %", "value": _fmtp(f["Swing %"]), "delta": f"{f['PAs']} PAs"},
                {"label": "First pitch was a strike", "value": _fmtp(f["Strike seen %"])},
                {"label": "Took strike one", "value": _fmtp(f["Took a strike %"])},
                {"label": "First pitch put in play", "value": f"{_fmt3(f['AVG in play'])} AVG",
                 "delta": f"{f['In play']} times · {_fmt3(f['SLG in play'])} SLG"},
            ])
            split_rows = [
                {"After": "Strike one (0-1)", "PA": a1["PA"], "AVG": _fmt3(a1["AVG"]), "OBP": _fmt3(a1["OBP"]),
                 "SLG": _fmt3(a1["SLG"]), "K %": _fmtp(a1["K%"])},
                {"After": "Ball one (1-0)", "PA": a0["PA"], "AVG": _fmt3(a0["AVG"]), "OBP": _fmt3(a0["OBP"]),
                 "SLG": _fmt3(a0["SLG"]), "K %": _fmtp(a0["K%"])},
            ]
            two_cards = ui_helpers.render_kpi_cards([
                {"label": "2-strike PAs", "value": str(t["PAs"]), "delta": f"{_fmt3(t['AVG'])} AVG · {_fmt3(t['SLG'])} SLG"},
                {"label": "Strikeout %", "value": _fmtp(t["K %"]), "delta": f"{t['Looking Ks']} looking",
                 "delta_positive": (t["K %"] or 0) < 40},
                {"label": "2-strike chase %", "value": _fmtp(t["Chase %"]), "delta_positive": (t["Chase %"] or 0) < 30,
                 "delta": "swings off the plate"},
                {"label": "Foul-offs per PA", "value": f"{t['Foul-offs per PA']}" if t["Foul-offs per PA"] is not None else "—",
                 "delta": f"{t['Pitches per PA']} pitches per PA" if t["Pitches per PA"] is not None else None},
            ])
            return ui.div(
                ui.p(ui.strong("First pitch"), style="margin:8px 0 4px;"), first_cards,
                ui.p(ui.strong("How the at-bat goes after pitch one"), style="margin:12px 0 4px;"),
                ui_helpers.render_dict_table(split_rows),
                ui.p(ui.strong("Two strikes"), style="margin:16px 0 4px;"), two_cards,
                ui.p(f"With two strikes: {_fmtp(t['Contact %'])} contact on swings, {_fmtp(t['Whiff %'])} whiffs.",
                     class_="text-muted small", style="margin-top:6px;"),
            )
        finally:
            db.close()

    # ---- Trends (Oct 2026) ----
    @render_plotly
    def hp_trend_metrics():
        req(_insight_gate("trends"))
        f = _current_filters()
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            req(pitches)
            team = trends.team_pitches_in_range(db, f["date_from"], f["date_to"], pitching=False)
            by = input.hp_trend_by() if "hp_trend_by" in input else "game"
            roll = int(input.hp_trend_roll()) if "hp_trend_roll" in input else 5
            return trend_charts.metrics_figure(trends.build(db, pitches, team, False, by, roll))
        finally:
            db.close()

    # ---- 7. Team percentile ranks ----
    @render.ui
    def hp_ranks_body():
        if not _insight_gate("ranks"):
            return None
        db = get_session()
        try:
            pid = _current_player_id(db)
            if pid is None:
                return None
            f = _current_filters()
            team = profile_queries.get_team_hitting_pitches(db, f["date_from"], f["date_to"], f["pitch_type"], f["game_scope"])
            _pid, mine = _current_pitches(db)
            team[pid] = mine or []
            ranks = hitter_insights.team_percentiles(team, pid, decision_value.team_table(db))
            if not ranks:
                return ui.p("No at-bats in this range yet.", class_="text-muted small")
            n = max((r["n_players"] for r in ranks.values()), default=0)
            # Dec 14 2026: D2 percentile beside the team rank where D2 publishes
            # the stat (AVG / OBP / SLG / K% / BB%), from 50 PA.
            d2 = {}
            pa = hitter_insights.core_metrics(mine or [])["PA"] or 0
            if pa >= d2p.MIN_PA:
                for key in ("AVG", "OBP", "SLG", "K%", "BB%"):
                    v = (ranks.get(key) or {}).get("value")
                    if v is not None:
                        d2[key] = d2p.percentile("hitters", key, v)
            note = ui_helpers.d2_pool_note("hitters") if d2 else None
            return ui.div(ui.p(f"Compared against {n} hitters." + (f" {note}" if note else ""), class_="text-muted small"),
                          _rank_bars(ranks, d2))
        finally:
            db.close()

    @render.ui
    def hp_contact_section():
        if not app_state.is_authenticated():
            return None
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return None
        req("hp_tab" in input)
        if _view() != "contact_zone":
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            located = [p for p in pitches if p.pitch_zone is not None and p.contact_quality in CONTACT_QUALITY_SCORE]
            if not located:
                return None
            return ui.div(
                ui.div(
                    ui.p(ui.strong("Contact Quality by Zone / Pitch Type"), style="margin-bottom:0;"),
                    ui_helpers.glossary_link("hp_glossary_contact_zone", "Contact Zone Glossary"),
                    style="display:flex; justify-content:space-between; align-items:baseline; gap:10px;",
                ),
                ui.p(
                    "From this hitter's actual game at-bats in the selected range (located pitches only -- needs both "
                    "a recorded zone and a contact-quality call). Same 0-3 Barrel/Solid/Weak/Miss scale Hitter "
                    "Tracking uses.",
                    class_="text-muted small",
                ),
                output_widget("hp_contact_chart"),
                ui.output_ui("hp_contact_by_type_table"),
            )
        finally:
            db.close()

    @render_plotly
    def hp_contact_chart():
        if not app_state.is_authenticated():
            return None
        req("hp_tab" in input)
        if _view() != "contact_zone":
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            scores, counts = _compute_zone_scores(pitches)
            if not scores:
                return None
            return _build_zone_heatmap_figure("Contact Quality by Zone", scores, counts)
        finally:
            db.close()

    @render.ui
    def hp_contact_by_type_table():
        if not app_state.is_authenticated():
            return None
        req("hp_tab" in input)
        if _view() != "contact_zone":
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            by_type = {}
            for p in pitches:
                if p.contact_quality not in CONTACT_QUALITY_SCORE:
                    continue
                label = p.pitch_type.type_name if p.pitch_type else "Unspecified"
                by_type.setdefault(label, []).append(CONTACT_QUALITY_SCORE[p.contact_quality])
            if not by_type:
                return None
            rows = [
                {"Pitch Type": label, "Avg Score": f"{sum(vals) / len(vals):.2f}", "Swings": len(vals)}
                for label, vals in sorted(by_type.items(), key=lambda kv: -len(kv[1]))
            ]
            return ui_helpers.render_dict_table(rows)
        finally:
            db.close()

    # -------------------------------------------------------------------
    # Spray Chart / Infield Slice Chart -- Sept 2026, Ryker: "i want a
    # hit spray chart as well as an infield slice chart", referencing
    # Baseball Savant's own player-page Visuals for the concrete look
    # (both AskUserQuestion rounds answered with the recommended
    # defaults: a new "Spray Chart" tab here rather than folding it
    # into an existing view, and hits-only on the spray chart, matching
    # Savant's own default BASE HITS view over also plotting outs).
    # Two side-by-side charts from visualizations/spray_chart.py, same
    # Savant two-panel layout. Own top-level output/render_plotly split
    # for the same reason as Contact Quality by Zone above -- each of
    # the three functions below independently re-checks _view()
    # itself rather than relying only on DOM nesting/visibility.
    # -------------------------------------------------------------------
    @render.ui
    def hp_spray_chart_section():
        if not app_state.is_authenticated():
            return None
        role = app_state.role_name()
        if role != "Player" and role not in STAFF_ROLES:
            return None
        req("hp_tab" in input)
        if not _shows("spray_chart"):
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            # Gate on "any located ball in play at all" -- same
            # discipline hp_contact_section's own `located` check
            # follows: if there's nothing either chart could possibly
            # show, don't render an empty two-panel shell.
            located_in_play = [
                p for p in pitches
                if p.pitch_outcome == "In Play" and p.batted_ball_x is not None and p.batted_ball_y is not None
            ]
            if not located_in_play:
                return None
            if _in_tab():
                return ui.div(
                    ui.p(ui.strong("Spray chart"), style="margin-bottom:0;"),
                    ui.p("Every ball in play where it landed -- hits are solid dots, outs are open rings. Hits-only "
                         "and infield slice views: Full views > Spray & Infield Slice.", class_="text-muted small"),
                    output_widget("hp_all_bip_widget"),
                )
            return ui.div(
                ui.div(
                    ui.p(ui.strong("Spray Chart / Infield Slice Chart"), style="margin-bottom:0;"),
                    ui_helpers.glossary_link("hp_glossary_spray", "Spray Chart Glossary"),
                    style="display:flex; justify-content:space-between; align-items:baseline; gap:10px;",
                ),
                ui.p(
                    "Spray Chart: every base hit (1B/2B/3B/HR) at its recorded field location, colored by hit "
                    "type -- base hits only, same as Baseball Savant's own default view. Infield Slice Chart: the "
                    "share of all batted balls within 200 ft of home plate landing in each of five field wedges "
                    "-- Savant's own weak/short-contact definition.",
                    class_="text-muted small",
                ),
                ui.layout_columns(
                    output_widget("hp_spray_chart_widget"),
                    output_widget("hp_infield_slice_widget"),
                    col_widths=[6, 6],
                ),
                # Oct 2026, Ryker: every ball in play, outs included.
                ui.p(ui.strong("All Balls in Play"), class_="mt-3 mb-0"),
                ui.p("Every ball in play at its recorded field location -- hits are solid dots, outs and everything "
                     "else are open rings. Hover a dot for the exact result; click a legend item to hide it.",
                     class_="text-muted small"),
                output_widget("hp_all_bip_widget"),
            )
        finally:
            db.close()

    @render_plotly
    def hp_spray_chart_widget():
        if not app_state.is_authenticated():
            return None
        req("hp_tab" in input)
        if _view() != "spray_chart":
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            return hit_spray_chart(pitches, title="Spray Chart (Base Hits)")
        finally:
            db.close()

    @render_plotly
    def hp_all_bip_widget():
        if not app_state.is_authenticated():
            return None
        req("hp_tab" in input)
        if not _shows("spray_chart"):
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            return all_bip_spray_chart(pitches)
        finally:
            db.close()

    @render_plotly
    def hp_infield_slice_widget():
        if not app_state.is_authenticated():
            return None
        req("hp_tab" in input)
        if _view() != "spray_chart":
            return None
        db = get_session()
        try:
            _pid, pitches = _current_pitches(db)
            if not pitches:
                return None
            return infield_slice_chart(pitches, title="Infield Slice Chart")
        finally:
            db.close()


def _floor_svg(res, team_floor):
    """Rolling decision-quality line with his floor and the team's average floor."""
    from html import escape
    pts = res["windows"]
    W, H, L, R, T, B = 640, 200, 44, 130, 14, 30
    vals = pts + [res["floor"]] + ([team_floor] if team_floor is not None else [])
    y0, y1 = max(0.0, min(vals) - 8), min(100.0, max(vals) + 8)
    n = len(pts)

    def X(i):
        return L + (W - L - R) * (i / max(n - 1, 1))

    def Y(v):
        return T + (H - T - B) * (1 - (v - y0) / ((y1 - y0) or 1))
    out = [f'<svg viewBox="0 0 {W} {H}" class="gbo-progress-svg" role="img" aria-label="Rolling decision quality">']
    for k in range(4):
        v = y0 + (y1 - y0) * k / 3
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="grid"/>'
                   f'<text x="{L - 6}" y="{Y(v) + 4:.1f}" text-anchor="end" class="axis">{v:.0f}%</text>')
    out.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(res["floor"]):.1f}" y2="{Y(res["floor"]):.1f}" class="avg"/>'
               f'<text x="{W - R + 6}" y="{Y(res["floor"]) + (-4 if team_floor is not None and team_floor <= res["floor"] else 12):.1f}" class="avg-lbl">His floor {res["floor"]:.0f}%</text>')
    if team_floor is not None:
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(team_floor):.1f}" y2="{Y(team_floor):.1f}" '
                   'style="stroke:var(--gbo-series-2,#B58A22);stroke-width:1;stroke-dasharray:2 4"/>'
                   f'<text x="{W - R + 6}" y="{Y(team_floor) + (14 if team_floor <= res["floor"] else -4):.1f}" class="avg-lbl">Team avg floor {team_floor:.0f}%</text>')
    if n > 1:
        path = " ".join(f'{"M" if i == 0 else "L"}{X(i):.1f},{Y(v):.1f}' for i, v in enumerate(pts))
        out.append(f'<path d="{path}" class="line"/>')
    for i, v in enumerate(pts):
        out.append(f'<g class="pt"><title>{escape(f"PAs {i + 1}-{i + 10}: {v:.0f}% right")}</title>'
                   f'<circle cx="{X(i):.1f}" cy="{Y(v):.1f}" r="3.5" class="dot"/></g>')
    out.append(f'<text x="{(L + W - R) / 2:.0f}" y="{H - 6}" text-anchor="middle" class="axis">'
               'each point = his last 10 plate appearances, oldest to newest</text>')
    out.append("</svg>")
    return "".join(out)
