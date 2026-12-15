"""
GBO -- Hitter Game Breakdown module.

Direct port of pages/hitter_game_report.py -- batting-side counterpart to
pitcher_game_report.py: single-game slash line + situational splits,
zone plate discipline, zone-tier discipline, and batted-ball profile,
all from the exact same game_stats.py/plate_discipline.py functions
Analytics/My Stats use, just scoped to one game_id instead of
season/all-time aggregate.

Same three-block ordering-hazard-safe chain as pitcher_game_report.py:
Game picker -> Batter picker (req("game_select" in input)) -> report
body (req on both).

Known gaps/assumptions carried over unchanged from the original (not
silently dropped, still worth surfacing to the user in the UI):
  - Pull/Center/Oppo uses the standard 30/30/30-degree spray-angle
    split -- documented convention, not Ryker-confirmed to the inch.
  - Switch-hitters (bats == 'S') and batters with no bats on file get
    side-neutral Left/Center/Right Field labels instead of Pull/Oppo.
  - Barrel %/Hard-Contact %: Statcast (exit velo + launch angle) on
    SmartPark balls, the coach's live contact call on earlier seasons
    (batted_ball.py, Dec 14 2026).
"""

from shiny import module, ui, render, reactive, req
from shinywidgets import output_widget, render_plotly
from sqlalchemy.orm import joinedload

from database import get_session
from models import Player, Game, GamePitch, User, OpponentPlayer
from game_stats import (
    get_batting_pitches, compute_batting_line, batting_line_for, compute_batted_ball_profile,
    _group_into_plate_appearances, ops_plus, get_batter_hands,
)
from plate_discipline import compute_hitter_discipline, compute_zone_tier_discipline
from analytics import profile_queries
from visualizations.hitter_pitch_chart import at_bat_pitch_locations_chart, swing_decision_chart
from visualizations.spray_chart import all_bip_spray_chart
from analytics import decision_value
from analytics import hitter_game_card
from sample_rules import MIN_RATE_CHANCES, dash_note
from visualizations import hitter_game_card as hitter_game_card_html
# Reusing Hitter Tracking's own zone-score math/heatmap builder and its
# CONTACT_QUALITY_SCORE/ZONE_LABELS constants -- rather than a second,
# parallel implementation -- so a batter's "how well do I make contact
# by zone" reads the same whether it comes from a simulated Hitter
# Tracking session or, as of this section, real in-game at-bats.
# _compute_zone_scores/_build_zone_heatmap_figure are generic over any
# object exposing .pitch_zone/.contact_quality, which GamePitch does too.
from modules.hitter_tracking import _compute_zone_scores, _build_zone_heatmap_figure, CONTACT_QUALITY_SCORE

from strike_zone import location_words  # noqa: F401 (moved to strike_zone, Oct 2026; shared with Pitcher Game Breakdown)
import ui_helpers
import run_replay
import game_filters
import pitch_replay
import play_race_panel
from analytics import play_race
import deep_link
from analytics import league_baselines
import format_helpers
import chart_helpers
import glossary_content
from format_helpers import (
    format_pct as _fmt_pct,
    opponent_display_name as _opponent_display_name,
    game_label as _game_label,
)


# Dec 2026, Ryker (view cleanup): four tabs -- one hitter's game is ~6 PA, so
# a fifth stat tab would be nearly empty. Full-length versions stay under "Full views"
# (was "Research"; renamed Dec 12 2026, Ryker). Running Game is its own tab.
HGR_TABS = {"tab_summary": "Summary", "tab_approach": "Approach", "tab_atbats": "At-Bats", "tab_batted": "Batted Balls",
            "tab_running": "Running Game"}
HGR_PARTS = {
    "tab_summary": {"card"},
    "tab_approach": {"decisions", "situational"},
    "tab_atbats": {"at_bats"},
    "tab_batted": {"spray", "bb_profile"},
    "tab_running": {"run_replay"},
    # Research (full)
    "approach": {"decisions", "situational", "discipline_full"},
    "batted": {"spray", "bb_profile", "contact_zone"},
}
HGR_RESEARCH = {"approach": "Approach (full: discipline, count leverage, zone tiers)",
                "batted": "Batted Balls (full: contact quality by zone)",
                # Dec 2026, Ryker: UAB-style play races. Staff only for now (sample plays).
                "play_races": "Play Races (defense vs runner)"}
HGR_STAFF_ONLY_RESEARCH = {"play_races"}


def _avg3(v):
    """Baseball style: .167, not 0.167."""
    if v is None:
        return "—"
    t = f"{float(v):.3f}"
    return t[1:] if t.startswith("0.") else t


def _fmt(value, decimals=3):
    return format_helpers.format_num(value, decimals)


def _pitcher_of(db, p):
    """(name, hand) of whoever threw this pitch to our batter. Same
    convention as game_stats.get_batting_pitches: when our team is
    batting, the pitcher is the opponent side (a roster player in an
    intrasquad, else an OpponentPlayer); when the row is the other
    intrasquad squad batting (is_our_team_batting False), OUR side
    (our_player_id) is the pitcher and the batter is opponent_our_player_id."""
    if not p.is_our_team_batting:
        pl = db.query(Player).filter(Player.player_id == p.our_player_id).first()
        if pl is not None:
            return f"{pl.first_name} {pl.last_name}", pl.throws
        return None, None
    if p.opponent_our_player_id is not None:
        pl = db.query(Player).filter(Player.player_id == p.opponent_our_player_id).first()
        if pl is not None:
            return f"{pl.first_name} {pl.last_name}", pl.throws
    if p.opponent_player_id is not None:
        op = db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id == p.opponent_player_id).first()
        if op is not None:
            return op.player_name, (op.throws if op.throws in ("R", "L") else p.opponent_hand)
    return None, p.opponent_hand


def _vs(name, hand):
    hp = f"{hand}HP" if hand in ("R", "L") else None
    if name and hp:
        return f"vs {name} ({hp})"
    return f"vs {name}" if name else (f"vs {hp}" if hp else "")



_BASES_WORDS = {"000": "Bases empty", "100": "Runner on 1st", "010": "Runner on 2nd", "001": "Runner on 3rd",
                "110": "1st & 2nd", "101": "1st & 3rd", "011": "2nd & 3rd", "111": "Bases loaded"}
HARD_HIT_MPH = 95.0


def _hitter_pitch_extras(db, p, r, hand):
    """Dec 2026, Ryker: under the pitch picture, what the replay tiles above
    don't already show -- batted ball (exit velo, launch angle, distance, bat
    speed from SmartPark; spray and hard-hit) and the pitch / situation
    (attack zone, run value, outs and runners, movement and spin, time to
    plate). SmartPark fields read "—" until spring games are linked."""
    import pitch_replay
    import strike_zone
    from field_location import classify_spray_direction, distance_from_plate
    sp = pitch_replay._smartpark_by_gp(db, [p.game_pitch_id]).get(p.game_pitch_id)

    def _num(v, fmt):
        return fmt.format(float(v)) if v is not None else "—"

    ev = getattr(sp, "exit_speed", None) if sp is not None else None
    la = getattr(sp, "launch_angle", None) if sp is not None else None
    dist = getattr(sp, "distance", None) if sp is not None else None
    if dist is None and p.batted_ball_x is not None and p.batted_ball_y is not None:
        dist = distance_from_plate(float(p.batted_ball_x), float(p.batted_ball_y))
    bat = getattr(sp, "bat_speed", None) if sp is not None else None
    spray = (classify_spray_direction(float(p.batted_ball_x), float(p.batted_ball_y), hand)
             if p.batted_ball_x is not None and p.batted_ball_y is not None else None)
    contact = p.pitch_outcome in ("In Play", "Foul")
    batted = [
        {"label": "Exit Velo", "value": _num(ev, "{:.1f} mph")},
        {"label": "Launch Angle", "value": _num(la, "{:.0f}°")},
        {"label": "Distance", "value": _num(dist, "{:.0f} ft")},
        {"label": "Spray", "value": spray or "—"},
        {"label": "Hard Hit", "value": ("Yes" if float(ev) >= HARD_HIT_MPH else "No") if ev is not None else "—"},
        {"label": "Bat Speed", "value": _num(bat, "{:.1f} mph")},
    ]
    # pitch movement / spin / time to plate: Rapsodo, else SmartPark
    trk = pitch_replay._tracking(r, sp)
    ttp = None
    if trk.get("v"):
        ext = trk.get("ext") or 6.0
        ttp = (60.5 - ext) / (float(trk["v"]) * 1.467 * 0.92)      # same ball-speed model as the replay
    zone = strike_zone.classify_attack_zone(
        float(p.actual_plate_x) if p.actual_plate_x is not None else None,
        float(p.actual_plate_z) if p.actual_plate_z is not None else None)
    rv = float(p.run_value) if p.run_value is not None else None
    situation = [
        {"label": "Attack Zone", "value": zone or "—"},
        {"label": "Run Value", "value": f"{rv:+.2f} runs" if rv is not None else "—"},
        {"label": "Outs / Runners", "value": (f"{p.outs_before} out · " if p.outs_before is not None else "")
                                             + _BASES_WORDS.get(p.bases_before or "", "—")},
        {"label": "Movement", "value": (f'{trk["ivb"]:.1f} IVB · {trk["hb"]:.1f} HB' if trk.get("ivb") is not None
                                        and trk.get("hb") is not None else "—")},
        {"label": "Spin", "value": f'{trk["spin"]:,.0f} rpm' if trk.get("spin") is not None else "—"},
        {"label": "Time to Plate", "value": f"{ttp:.2f} s" if ttp is not None else "—"},
    ]
    note = ("Exit velo, launch angle and bat speed come from SmartPark (home games from spring 2027); "
            "distance falls back to the charted spray spot. Hard hit = 95+ mph. Run value = how much this pitch "
            "changed the expected runs for us (+ good for the hitter). Attack zone: Heart / Shadow / Chase / Waste. "
            "Time to plate is estimated from velo and extension.")
    # Dec 2026, Ryker: "put where the ball in play went" -- the charted spray
    # spot on a field, same chart as the Batted Balls tab, just this ball.
    field = None
    if p.pitch_outcome == "In Play":
        fig = all_bip_spray_chart([p], title=f"Where it went{(' -- ' + p.ab_outcome) if p.ab_outcome else ''}")
        field = (ui.div(chart_helpers.fig_to_img(fig, width=420, height=380), style="text-align:center;margin-top:8px;")
                 if fig is not None else ui.p("Ball in play, but where it landed wasn't charted.", class_="text-muted small"))
    return ui.div(
        ui.p(ui.strong("Batted ball" if contact else "Batted ball (no contact on this pitch)"), style="margin:12px 0 4px;"),
        ui_helpers.render_kpi_cards(batted),
        field,
        ui.p(ui.strong("Pitch & situation"), style="margin:12px 0 4px;"),
        ui_helpers.render_kpi_cards(situation),
        ui.p(note, class_="text-muted small", style="margin-top:6px;"),
    )

@module.ui
def hitter_game_report_ui():
    return ui.div(
        ui_helpers.page_header("Hitter Game Breakdown", actions=ui_helpers.glossary_link("hgr_glossary", "Stats Glossary")),
        ui.output_ui("game_picker"),
        ui.output_ui("batter_picker"),
        ui.output_ui("game_rating_card"),
        # Dec 2026: the game line stays on top of every tab.
        ui.output_ui("report_body"),
        ui.output_ui("hgr_tab_bar"),
        # Oct 2026, Ryker: post-game hitter card (tiles vs team, every pitch
        # and his decision, where he swung, Heart / Edges / Chase).
        ui.output_ui("game_card"),
        # Oct 2026, Ryker: game visuals -- swing decisions map (Approach),
        # all-balls-in-play spray chart (Batted Balls).
        ui.output_ui("hgr_visuals"),
        ui.output_ui("report_detail"),
        # Oct 2026, Ryker: "go look at each individual at bat and pitch with
        # pitch type, location, as well as pitch result" -- replaces the old
        # all-at-bats chart grid.
        ui.output_ui("at_bat_section"),
        ui.output_ui("contact_by_zone_section"),
        ui.output_ui("hgr_play_races"),
        ui.output_ui("hgr_run_replay"),
        ui_helpers.page_footer(),
    )


@module.server
def hitter_game_report_server(input, output, session, app_state):
    # Oct 2026: opened from Player Profile with the player/game picked (shiny_app/deep_link.py).
    _dl = deep_link.Pending(app_state, "Hitter Game Breakdown", on_arrive=lambda p: [ui.update_select("game_select", selected=str(p["game_id"])) if "game_id" in p else None])

    # "Player" added Sept 2026 (Ryker: players should be able to see game
    # reports for themselves) -- same self-scoping pattern as
    # pitcher_game_report.py/hitter_profile.py: a Player sees no game/
    # batter pickers pointed at the whole roster, just their own outings;
    # every other gated section below is unchanged, since they all just
    # read game_select/batter_select, already restricted below to this
    # player's own data. Nav only links this page for a non-pitcher-
    # flagged Player (see nav.py's is_pitcher_player) -- the is_pitcher
    # check here is defense-in-depth, not the only gate.
    ALLOWED_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst", "Video Coordinator", "Player")

    def _view():
        req("hgr_tab" in input)
        t = input.hgr_tab()
        if t == "research":
            req("hgr_research" in input)
            return input.hgr_research()
        return t

    def _shows(part):
        return part in HGR_PARTS.get(_view(), ())

    @render.ui
    def hgr_tab_bar():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        req("batter_select" in input)
        from modules.pitcher_profile import PP_TAB_CSS
        with reactive.isolate():
            cur = input.hgr_tab() if "hgr_tab" in input else None
        choices = dict(HGR_TABS)
        choices["research"] = "Full views"
        return ui.div(
            ui.tags.style(PP_TAB_CSS),
            ui.div(ui.input_radio_buttons("hgr_tab", None, choices=choices,
                                          selected=cur if cur in choices else "tab_summary", inline=True),
                   class_="gbo-pp-tabs"),
            ui.output_ui("hgr_research_picker"),
            style="margin:6px 0 14px;",
        )

    @render.ui
    def hgr_research_picker():
        req("hgr_tab" in input)
        if input.hgr_tab() != "research":
            return None
        with reactive.isolate():
            cur = input.hgr_research() if "hgr_research" in input else None
        choices = {k: v for k, v in HGR_RESEARCH.items()
                   if k not in HGR_STAFF_ONLY_RESEARCH or app_state.role_name() != "Player"}
        return ui.div(
            ui.input_select("hgr_research", "Full view", choices=choices,
                            selected=cur if cur in choices else None, width="380px"),
            ui.p("Full-length views. The tabs above are the short versions built for coaches.",
                 class_="text-muted small", style="margin-top:-6px;"),
            style="margin-top:12px;",
        )

    # Dec 2026, Ryker: Play Races. Sample plays until the video timing models
    # are locked; then this becomes the real plays from the picked game.
    play_race_panel.play_race_panel_server("hgr_pr", get_plays=play_race.sample_plays)

    @render.ui
    def hgr_run_replay():
        """Dec 12 2026, Ryker: the running-game replay for this game -- every
        fully timed steal, pickoff and throwdown. A Player sees only plays he
        ran, caught or pitched in."""
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        req("hgr_tab" in input)
        if not _shows("run_replay"):
            return None
        req("game_select" in input)
        from analytics import run_game_plays
        db = get_session()
        try:
            plays = run_game_plays.timed_plays(db, game_id=int(input.game_select()))
            if app_state.role_name() == "Player":
                me = _my_hitter(db)
                plays = run_game_plays.for_player(plays, me.player_id) if me is not None else []
        finally:
            db.close()
        return ui.div(
            ui.h5("Running Game Replay", class_="gbo-section-title", style="margin-top:12px;"),
            ui.p("Steals, pickoffs and catcher throwdowns from this game, drawn to scale: the defense clock (time to "
                 "plate or the pitcher's move, plus the catcher's exchange and throw) racing the runner, and where the "
                 "throw arrived. Only plays with every piece timed from video show.", class_="text-muted small"),
            run_replay.replay_ui(plays, empty="No fully timed running-game plays for this game yet."),
        )

    @render.ui
    def hgr_play_races():
        if not app_state.is_authenticated() or app_state.role_name() in (None, "Player"):
            return None
        req("hgr_tab" in input)
        if _view() != "play_races":
            return None
        return ui.div(
            ui.h5("Play Races", class_="gbo-section-title", style="margin-top:12px;"),
            play_race_panel.play_race_panel_ui("hgr_pr"),
        )

    def _my_hitter(db):
        me = db.query(User).filter(User.user_id == app_state.user_id()).first()
        if me is None or me.player_id is None:
            return None
        player = db.query(Player).filter(Player.player_id == me.player_id).first()
        return player if (player is not None and not player.is_pitcher) else None

    # Dec 2026, Ryker: Savant-style filter bar (game_filters.py) -- Season,
    # Opponent, Hitter and Game, each narrowing the next, with a summary line
    # and Clear filters. Only games where one of our hitters actually batted.
    _gf_default = reactive.value("__all__")

    def _gf_ids(db):
        """(all offered game ids, {player_id: game ids} or None for a Player login)."""
        if app_state.role_name() == "Player":
            me = _my_hitter(db)
            if me is None:
                return None, None
            return game_filters.player_games(db, "hit").get(me.player_id, set()), None
        by_player = game_filters.player_games(db, "hit")
        return set().union(*by_player.values()) if by_player else set(), by_player

    def _gf_state():
        season = input.hgr_season() if "hgr_season" in input else "__all__"
        scope = input.hgr_scope() if "hgr_scope" in input else "all"
        player = input.hgr_player() if "hgr_player" in input else "__all__"
        return season, scope, player

    @render.ui
    def game_picker():
        if not app_state.is_authenticated():
            return None
        role = app_state.role_name()
        if role not in ALLOWED_ROLES:
            return ui.p("You don't have access to this page.", class_="text-danger")
        db = get_session()
        try:
            ids, by_player = _gf_ids(db)
            if ids is None:
                return ui.p("You don't have access to this page.", class_="text-danger")
            if not ids:
                return ui_helpers.empty_state("No games recorded for you as a batter yet." if role == "Player" else "No games with our hitters charted yet. Start one on Game Tracking first.")
            ch, default = game_filters.season_choices(db, ids, want_game_id=_dl.peek("game_id"))
        finally:
            db.close()
        _gf_default.set(default)
        return game_filters.bar("hgr", ch, default, show_player=(role != "Player"), player_label="Hitter")

    @render.ui
    def hgr_player_ui():
        if not app_state.is_authenticated() or app_state.role_name() in (None, "Player"):
            return None
        req("hgr_season" in input)
        season, scope, _ = _gf_state()
        db = get_session()
        try:
            ids, by_player = _gf_ids(db)
            games = game_filters.filtered_games(db, ids or set(), season, scope)
            ch = game_filters.player_choices(db, by_player or {}, {g.game_id for g in games}, "All hitters")
        finally:
            db.close()
        with reactive.isolate():
            cur = input.hgr_player() if "hgr_player" in input else "__all__"
        return ui.input_select("hgr_player", "Hitter", choices=ch, selected=cur if cur in ch else "__all__")

    def _gf_games(db):
        season, scope, player = _gf_state()
        ids, by_player = _gf_ids(db)
        if by_player is not None and player not in ("", "__all__"):
            ids = by_player.get(int(player), set())
        return game_filters.filtered_games(db, ids or set(), season, scope)

    @render.ui
    def hgr_game_ui():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        req("hgr_season" in input)
        db = get_session()
        try:
            games = _gf_games(db)
            if not games:
                return ui.p("No games for these filters.", class_="text-muted small", style="margin-top:28px;")
            choices = {str(g.game_id): _game_label(g) for g in games}
            with reactive.isolate():
                cur = input.game_select() if "game_select" in input else None
            sel = _dl.take("game_id", choices) or (cur if cur in choices else None)
            return ui.input_select("game_select", "Game", choices=choices, selected=sel)
        finally:
            db.close()

    @render.ui
    def hgr_summary():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        req("hgr_season" in input)
        season, scope, player = _gf_state()
        db = get_session()
        try:
            ids, by_player = _gf_ids(db)
            sch, _d = game_filters.season_choices(db, ids or set())
            pch = None
            if by_player is not None and player not in ("", "__all__"):
                pch = game_filters.player_choices(db, by_player, by_player.get(int(player), set()), "")
            n = len(_gf_games(db))
        finally:
            db.close()
        return game_filters.summary(sch, season, scope, pch, player, n)

    @reactive.effect
    @reactive.event(input.hgr_clear)
    def _gf_clear():
        ui.update_select("hgr_season", selected=_gf_default.get())
        ui.update_select("hgr_scope", selected="all")
        if "hgr_player" in input:
            ui.update_select("hgr_player", selected="__all__")

    @render.ui
    def batter_picker():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        req("game_select" in input)
        selected_game_id = int(input.game_select())

        db = get_session()
        try:
            if app_state.role_name() == "Player":
                me = _my_hitter(db)
                if me is None:
                    return ui.p("You don't have access to this page.", class_="text-danger")
                # No picker needed -- game_picker above already restricted
                # game_select to games this player batted in, so there's
                # exactly one batter to show: themselves. Still a real
                # input_select so downstream sections keep reading
                # input.batter_select() unchanged.
                return ui.input_select("batter_select", "Batter", choices={str(me.player_id): f"{me.first_name} {me.last_name}"})

            # Union our_player_id (our team's own batters) with
            # opponent_our_player_id (intrasquad games only -- the "other
            # squad" batters, who are also our own roster) so intrasquad
            # games show batters from both squads, not just one. Mirrors
            # pitcher_game_report.py's pitcher_picker() union.
            our_batter_ids = {
                pid for (pid,) in db.query(GamePitch.our_player_id)
                .filter(GamePitch.game_id == selected_game_id, GamePitch.is_our_team_batting.is_(True))
                .distinct().all() if pid is not None
            }
            other_squad_batter_ids = {
                pid for (pid,) in db.query(GamePitch.opponent_our_player_id)
                .filter(GamePitch.game_id == selected_game_id, GamePitch.is_our_team_batting.is_(False))
                .distinct().all() if pid is not None
            }
            batter_ids = list(our_batter_ids | other_squad_batter_ids)
            if not batter_ids:
                return ui_helpers.empty_state("No pitches recorded for any of our batters in this game yet.")
            batters = db.query(Player).filter(Player.player_id.in_(batter_ids)).order_by(Player.last_name, Player.first_name).all()
            choices = {str(p.player_id): f"{p.first_name} {p.last_name}" for p in batters}
            want = input.hgr_player() if "hgr_player" in input else None
            return ui.input_select("batter_select", "Batter", choices=choices,
                                   selected=_dl.take("pid", choices) or (want if want in choices else None))
        finally:
            db.close()

    @render.ui
    def game_card():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        if not _shows("card"):
            return None
        req("game_select" in input)
        req("batter_select" in input)
        db = get_session()
        try:
            gid, pid = int(input.game_select()), int(input.batter_select())
            card = hitter_game_card.load(db, pid, gid)
            if card is None or not card["me"]["pitches"]:
                return None
            batter = db.query(Player).filter(Player.player_id == pid).first()
            hand = batter.bats if batter is not None and batter.bats in ("R", "L") else None
            return ui.div(ui.p(ui.strong("Game card")), ui.HTML(hitter_game_card_html.card_html(card, hand)),
                          ui.p(dash_note("chances (pitches in the zone, swings, balls in play)") + " The counts "
                               "under each number always show.", class_="text-muted small"),
                          class_="mb-2")
        finally:
            db.close()

    @render.ui
    def report_body():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        req("game_select" in input)
        req("batter_select" in input)
        selected_game_id = int(input.game_select())
        selected_batter_id = int(input.batter_select())

        db = get_session()
        try:
            game = db.query(Game).options(joinedload(Game.opponent_team)).filter(Game.game_id == selected_game_id).first()
            batter = db.query(Player).filter(Player.player_id == selected_batter_id).first()
            if game is None or batter is None:
                return None

            pitches = get_batting_pitches(db, selected_batter_id, game_id=selected_game_id)
            if not pitches:
                return ui_helpers.empty_state("No pitches for this batter in this game.")

            line = batting_line_for(db, selected_batter_id, pitches)
            header = ui.h5(f"{batter.first_name} {batter.last_name} — {_game_label(game)}", class_="gbo-section-title")
            # Dec 2026, Ryker: the game line sits above the tabs. No D2 plus
            # stats / OPS+ on a single game -- one game is never a sample.
            _rv, _rvpa = line.get("Total RV"), line.get("Avg RV/PA")
            return ui.div(
                header,
                ui_helpers.render_kpi_cards([
                    {"label": "PA", "value": str(line["PA"])},
                    {"label": "AB", "value": str(line["AB"])},
                    {"label": "R", "value": str(line["R"])},
                    {"label": "H", "value": str(line["H"])},
                    {"label": "RBI", "value": str(line["RBI"])},
                    {"label": "BB", "value": str(line["BB"])},
                    {"label": "K", "value": str(line["K"])},
                    {"label": "AVG", "value": _avg3(line["AVG"])},
                    {"label": "OBP", "value": _avg3(line["OBP"])},
                    {"label": "SLG", "value": _avg3(line["SLG"])},
                ]),
                ui.p(
                    f"1B: {line['1B']} · 2B: {line['2B']} · 3B: {line['3B']} · HR: {line['HR']} · HBP: {line['HBP']} · "
                    f"SB: {line['SB']} · CS: {line['CS']} · "
                    f"Run value: {f'{_rv:+.1f}' if _rv is not None else '—'} "
                    f"({f'{_rvpa:+.2f}' if _rvpa is not None else '—'} per PA)",
                    class_="text-muted small",
                ),
            )
        finally:
            db.close()

    @render.ui
    def report_detail():
        """Per-tab blocks under the game line (Dec 2026): situational on
        Approach; batted-ball profile on Batted Balls; Full views > Approach
        (full) adds the discipline tiles, count leverage and zone tiers."""
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        req("game_select" in input)
        req("batter_select" in input)
        want_sit, want_full, want_bb = _shows("situational"), _shows("discipline_full"), _shows("bb_profile")
        if not (want_sit or want_full or want_bb):
            return None
        db = get_session()
        try:
            batter = db.query(Player).filter(Player.player_id == int(input.batter_select())).first()
            pitches = get_batting_pitches(db, int(input.batter_select()), game_id=int(input.game_select()))
            if not pitches or batter is None:
                return None
            line = batting_line_for(db, int(input.batter_select()), pitches)
        finally:
            db.close()
        _fmt = lambda v, d=3: _avg3(v) if d == 3 else format_helpers.format_num(v, d)   # .167 style here
        sections = []

        def _cl_row(st, ln):
            ok = (ln[f"{st} PA"] or 0) >= MIN_RATE_CHANCES      # shared rule: 5 PA
            return {"Count State": st, "PA": ln[f"{st} PA"],
                    **{k: (_avg3(ln[f"{st} {k.rstrip('*')}"]) if ok else "—") for k in ("AVG", "OBP", "SLG", "wOBA*")}}
        if want_sit:
            def _avg_or_dash(v, ab):
                return _avg3(v) if (ab or 0) >= MIN_RATE_CHANCES else "—"
            sections.append(ui.hr())
            sections.append(ui.p(ui.strong("Situational")))
            sections.append(ui_helpers.render_kpi_cards([
                {"label": "RISP AVG", "value": _avg_or_dash(line["RISP AVG"], line["RISP AB"])},
                {"label": "2-Strike AVG", "value": _avg_or_dash(line["2-Strike AVG"], line["2-Strike PA"])},
                {"label": "Leadoff AVG", "value": _avg_or_dash(line["Leadoff AVG"], line["Leadoff PA"])},
                {"label": "QAB %", "value": _fmt_pct(line["QAB %"]) if (line["PA"] or 0) >= MIN_RATE_CHANCES else "—"},
            ]))
            sections.append(ui.p(
                f"RISP: {line['RISP PA']} PA ({line['RISP AB']} AB) · 2-Strike: {line['2-Strike PA']} PA · "
                f"Leadoff: {line['Leadoff PA']} PA · QAB: {line['QAB']} of {line['PA']} PA. "
                + dash_note("at-bats / plate appearances"),
                class_="text-muted small",
            ))
        if want_full:
            sections.append(ui.hr())
            sections.append(ui.p(ui.strong("Plate Discipline")))
            sections.append(ui_helpers.render_kpi_cards([
                {"label": "BB %", "value": _fmt_pct(line["BB %"])},
                {"label": "K %", "value": _fmt_pct(line["K %"])},
                {"label": "BB/K", "value": _fmt(line["BB/K"], 2)},
            ]))

            sections.append(ui.p(ui.strong("Count Leverage (Ahead / Even / Behind)")))
            sections.append(ui_helpers.render_dict_table([
                _cl_row("Ahead", line),
                _cl_row("Even", line),
                _cl_row("Behind", line),
            ]))
            sections.append(ui.p(
                "Split by the count when the at-bat ended -- Ahead = more balls than strikes, Behind = more strikes than balls, Even = equal. "
                + dash_note("plate appearances"),
                class_="text-muted small",
            ))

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

            sections.append(ui.p(ui.strong("Zone-Tier Discipline")))
            sections.append(ui.p("Heart = down the middle, Shadow = straddles the zone edge, Chase = tempting but outside, Waste = nowhere near.", class_="text-muted small"))
            tier_rows = compute_zone_tier_discipline(pitches)
            sections.append(ui_helpers.render_dict_table(tier_rows))

        if want_bb:
            sections.append(ui.hr())
            sections.append(ui.p(ui.strong("Batted-Ball Profile")))
            profile = compute_batted_ball_profile(pitches, bats=batter.bats)
            if profile["Balls in Play"] < MIN_RATE_CHANCES:
                # Dec 2026 shared rule: the profile's percentages need 5 balls in play.
                sections.append(ui.p(f"{profile['Balls in Play']} ball{'s' if profile['Balls in Play'] != 1 else ''} in play -- "
                                     f"the profile percentages show from {MIN_RATE_CHANCES}. Every one is on the spray chart above.",
                                     class_="text-muted small"))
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

        return ui.div(*sections) if sections else None

    # -------------------------------------------------------------------
    # At-Bat by At-Bat (Oct 2026, Ryker) -- the hitting twin of Pitcher
    # Game Report's Pitch-by-Pitch: pick an at-bat -> its zone chart and
    # every pitch (count, type, velo when Rapsodo has it, location,
    # result) -> pick a pitch for its own picture and details.
    # -------------------------------------------------------------------

    def _plate_appearances(db):
        pitches = _selected_batter_pitches(db)
        if not pitches:
            return []
        return _group_into_plate_appearances(sorted(pitches, key=lambda p: p.pitch_sequence))

    @render.ui
    def at_bat_section():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        if not _shows("at_bats"):
            return None
        req("game_select" in input)
        req("batter_select" in input)
        db = get_session()
        try:
            pas = _plate_appearances(db)
            if not pas:
                return None
            choices = {}
            for i, pa in enumerate(pas, start=1):
                name, hand = _pitcher_of(db, pa[0])
                result = pa[-1].ab_outcome if pa[-1].ends_plate_appearance and pa[-1].ab_outcome else "In progress"
                choices[str(i)] = f"At-bat {i} -- Inning {pa[0].inning} {_vs(name, hand)} -- {result}"
            return ui.div(
                ui.p(ui.strong("At-Bat by At-Bat")),
                ui.p("Pick an at-bat to see every pitch: count, pitch type, location and result. Pick a pitch "
                     "below the table to watch it replayed.", class_="text-muted small"),
                ui.input_select("ab_select", "At-bat", choices=choices),
                ui.output_ui("at_bat_detail"),
            )
        finally:
            db.close()

    @render.ui
    def at_bat_detail():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        req("ab_select" in input)
        db = get_session()
        try:
            pas = _plate_appearances(db)
            k = int(input.ab_select())
            if not (1 <= k <= len(pas)):
                return None
            pa = pas[k - 1]
            hands = get_batter_hands(db, pa)
            rap = profile_queries.rapsodo_by_game_pitch_id(db, [p.game_pitch_id for p in pa])
            rows, pitch_choices = [], {}
            for p in pa:
                label = p.pitch_type.type_name if p.pitch_type else "Unspecified"
                r = rap.get(p.game_pitch_id)
                outcome = p.pitch_outcome or "--"
                if p.ends_plate_appearance and p.ab_outcome:
                    outcome += f" ({p.ab_outcome})"
                rows.append({
                    "#": p.pa_pitch_number,
                    "Count": f"{p.balls_before}-{p.strikes_before}" if p.balls_before is not None else "--",
                    "Pitch": label,
                    "Velo": f"{float(r.velocity):.1f}" if r is not None and r.velocity is not None else "--",
                    "Location": location_words(p.actual_plate_x, p.actual_plate_z, hands.get(p.game_pitch_id)),
                    "Result": outcome,
                })
                _cnt = f"{p.balls_before}-{p.strikes_before}" if p.balls_before is not None else "--"
                pitch_choices[str(p.game_pitch_id)] = f"AB {k} · Pitch {p.pa_pitch_number} ({_cnt}) -- {label} -- {p.pitch_outcome or 'no result'}"
            if not rap:                       # no Rapsodo on any pitch (external opponent): drop the column
                for row in rows:
                    row.pop("Velo")
            hand = hands.get(pa[0].game_pitch_id)
            located = [p for p in pa if p.actual_plate_x is not None and p.actual_plate_z is not None]
            result = pa[-1].ab_outcome if pa[-1].ends_plate_appearance else "In progress"
            chart = (chart_helpers.fig_to_img(at_bat_pitch_locations_chart(pa, batter_hand=hand, title=f"At-bat {k} -- {result or '--'}", zoom=True),
                                              width=460, height=460)
                     if located else ui.p("No pitch locations charted for this at-bat.", class_="text-muted small"))
            # Oct 2026, Ryker: "also add the pitcher they faced, the name of the pitcher"
            faced = []
            for p in pa:
                who = _pitcher_of(db, p)
                if who not in faced:
                    faced.append(who)
            if len(faced) > 1:                # pitching change mid at-bat: say who threw each pitch
                for row, p in zip(rows, pa):
                    n, h = _pitcher_of(db, p)
                    row["Pitcher"] = n or (f"{h}HP" if h else "--")
            facing = ", ".join(f"{n or 'Unknown pitcher'}" + (f" ({h}HP)" if h in ("R", "L") else "") for n, h in faced)
            # Oct 2026: run leverage of the spot (analytics/leverage.py)
            from analytics import leverage
            from models import GamePitch as _GP
            game_ps = db.query(_GP).filter(_GP.game_id == pa[0].game_id).all()
            ctx = leverage.pa_context(pa, leverage.team_table(db), leverage.score_before(game_ps))
            lev_line = ui.div(
                leverage.describe(ctx),
                (f" · {'up' if ctx['diff'] > 0 else 'down' if ctx['diff'] < 0 else 'tied'}"
                 f"{(' ' + str(abs(ctx['diff']))) if ctx['diff'] else ''} in the {ctx['inning']}"
                 f"{'st' if ctx['inning'] == 1 else 'nd' if ctx['inning'] == 2 else 'rd' if ctx['inning'] == 3 else 'th'}"
                 if ctx["diff"] is not None and ctx["inning"] else ""),
                title="Run leverage: how much this outs/bases spot swings runs vs an average PA on our charted games (1.0 = average).",
                class_="text-muted small")
            return ui.div(
                ui.div(ui.span("Pitcher faced", class_="gbo-kpi-label"), ui.div(facing, style="font-size:1.15rem;font-weight:700;"),
                       lev_line, style="margin:6px 0 10px;"),
                ui.layout_columns(
                    ui.div(chart, style="text-align:center;"),
                    ui.div(ui_helpers.render_dict_table(rows),
                           ui.p("Velo shows when the pitcher threw with Rapsodo running (our own pitchers in "
                                "intrasquads). Location is from your side: in = toward you.", class_="text-muted small")),
                    col_widths=[5, 7],
                ),
                ui.div(
                    ui.input_select("ab_pitch_select", "Pitch detail", choices=pitch_choices,
                                    selected=_take_pending_pitch(pitch_choices)),
                    ui.input_action_button("abp_prev", "Prev pitch", class_="btn-sm"),
                    ui.input_action_button("abp_next", "Next pitch", class_="btn-sm"),
                    style="display:flex; gap:8px; align-items:flex-end; flex-wrap:wrap;",
                ),
                ui.output_ui("ab_pitch_card"),
            )
        finally:
            db.close()

    # Dec 2026, Ryker: Prev / Next pitch buttons. They walk every pitch he
    # saw this game in order; at the end of an at-bat they jump to the next
    # (or previous) at-bat and land on the right pitch there.
    _pending_pitch = reactive.value(None)

    def _take_pending_pitch(choices):
        # isolated: reading/clearing this must not make at_bat_detail redraw
        with reactive.isolate():
            want = _pending_pitch.get()
            if want is not None and want in choices:
                _pending_pitch.set(None)
                return want
        return None

    def _go_to_pitch(gid):
        """Move the At-bat + Pitch detail pickers to this pitch (switching
        at-bats when needed) -- shared by Prev/Next and the replay."""
        db = get_session()
        try:
            pas = _plate_appearances(db)
        finally:
            db.close()
        ab = next((a for a, pa in enumerate(pas, start=1) if any(str(gp.game_pitch_id) == gid for gp in pa)), None)
        if ab is None or "ab_select" not in input:
            return
        if str(ab) != input.ab_select():
            _pending_pitch.set(gid)
            ui.update_select("ab_select", selected=str(ab))
        elif "ab_pitch_select" in input and input.ab_pitch_select() != gid:
            ui.update_select("ab_pitch_select", selected=gid)

    @reactive.effect
    @reactive.event(input.replay_pitch)
    def _sync_from_replay():
        gid = input.replay_pitch()
        if gid:
            _go_to_pitch(gid)

    def _step_ab_pitch(delta):
        if "ab_select" not in input or "ab_pitch_select" not in input:
            return
        db = get_session()
        try:
            pas = _plate_appearances(db)
        finally:
            db.close()
        flat = [(a, str(gp.game_pitch_id)) for a, pa in enumerate(pas, start=1) for gp in pa]
        if not flat:
            return
        cur = input.ab_pitch_select()
        i = next((n for n, (_, gid) in enumerate(flat) if gid == cur), -1)
        j = min(max(i + delta, 0), len(flat) - 1)
        if j == i:
            return
        ab, gid = flat[j]
        if str(ab) != input.ab_select():
            _pending_pitch.set(gid)           # at_bat_detail picks this up when it redraws
            ui.update_select("ab_select", selected=str(ab))
        else:
            ui.update_select("ab_pitch_select", selected=gid)

    @reactive.effect
    @reactive.event(input.abp_next)
    def _abp_next():
        _step_ab_pitch(1)

    @reactive.effect
    @reactive.event(input.abp_prev)
    def _abp_prev():
        _step_ab_pitch(-1)

    @render.ui
    def ab_pitch_card():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        req("ab_pitch_select" in input)
        raw = input.ab_pitch_select()
        if not raw:
            return None
        db = get_session()
        try:
            p = (db.query(GamePitch).options(joinedload(GamePitch.pitch_type))
                 .filter(GamePitch.game_pitch_id == int(raw)).first())
            batter_id = p.our_player_id if (p is not None and p.is_our_team_batting) else (p.opponent_our_player_id if p is not None else None)
            if p is None or "batter_select" not in input or batter_id != int(input.batter_select()):
                return None
            label = p.pitch_type.type_name if p.pitch_type else "Unspecified"
            hand = get_batter_hands(db, [p]).get(p.game_pitch_id)
            r = profile_queries.rapsodo_by_game_pitch_id(db, [p.game_pitch_id]).get(p.game_pitch_id)
            name, phand = _pitcher_of(db, p)
            located = p.actual_plate_x is not None and p.actual_plate_z is not None
            pic = (chart_helpers.fig_to_img(at_bat_pitch_locations_chart([p], batter_hand=hand, title=f"Pitch {p.pa_pitch_number} -- {label}", zoom=True),
                                            width=460, height=460)
                   if located else ui.p("Not located.", class_="text-muted small"))
            extra = []
            if p.contact_quality:
                extra.append(f"Contact: {p.contact_quality}")
            if p.batted_ball_type:
                extra.append(f"Batted ball: {p.batted_ball_type}")
            if p.ends_plate_appearance and p.ab_outcome:
                extra.append(f"At-bat result: {p.ab_outcome}")
            # Dec 2026, Ryker: same animated replay as the pitcher side
            # (pitch_replay.py), hitter version -- his swing decision instead
            # of the pitcher's call; Prev/Next walk every pitch he saw this game.
            try:
                game_ps = sorted(_selected_batter_pitches(db) or [], key=lambda gp: gp.pitch_sequence)
                batter = db.query(Player).filter(Player.player_id == int(input.batter_select())).first()
                replay_block = pitch_replay.replay_ui(
                    pitch_replay.build_hitter_payload(db, game_ps, batter), start_id=p.game_pitch_id,
                    caption="Prev / Next step through every pitch he saw this game.",
                    sync_input=session.ns("replay_pitch"),
                ) if game_ps else None
            except Exception:  # noqa: BLE001
                import sys as _sys, error_log as _el
                _el.record(*_sys.exc_info(), output_name="pitch_replay (hitter game breakdown)")
                replay_block = None
            return ui.div(
                ui.hr(),
                ui.p(ui.strong(f"Pitch {p.pa_pitch_number} -- {label}"), f"  {_vs(name, phand)}", class_="small"),
                replay_block,
                ui.layout_columns(
                    ui.div(pic, style="text-align:center;"),
                    ui.div(
                        ui_helpers.render_kpi_cards([
                            {"label": "Pitcher", "value": (name or "Unknown") + (f" ({phand}HP)" if phand in ("R", "L") else "")},
                            {"label": "Pitch", "value": label},
                            {"label": "Velocity", "value": f"{float(r.velocity):.1f} mph" if r is not None and r.velocity is not None else "--"},
                            {"label": "Count", "value": f"{p.balls_before}-{p.strikes_before}" if p.balls_before is not None else "--"},
                            {"label": "Result", "value": p.pitch_outcome or "--"},
                        ]),
                        ui.p(ui.strong("Location: "), location_words(p.actual_plate_x, p.actual_plate_z, hand), style="margin-top:10px;"),
                        ui.p(" · ".join(extra), class_="text-muted small") if extra else None,
                        _hitter_pitch_extras(db, p, r, hand),
                    ),
                    col_widths=[5, 7],
                ),
            )
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.hgr_glossary)
    def _hgr_show_glossary():
        ui.modal_show(ui_helpers.glossary_modal("Hitting Stats Glossary", glossary_content.HITTING))

    # -------------------------------------------------------------------
    # Contact Quality by Zone / Pitch Type -- simple first version (see
    # task discussion): sourced from real game at-bats only via the same
    # get_batting_pitches() call as report_body above, not from Hitter
    # Tracking's simulated sessions. A separate top-level section (its
    # own output_ui) rather than folded into report_body, since a
    # render_plotly output needs its own registered function -- the
    # nested-output_ui-inside-a-render.ui technique this whole migration
    # already relies on elsewhere (see game_tracking.py's module
    # docstring).
    # -------------------------------------------------------------------

    def _selected_batter_pitches(db):
        if "game_select" not in input or "batter_select" not in input:
            return None
        game_id_raw, batter_id_raw = input.game_select(), input.batter_select()
        if not game_id_raw or not batter_id_raw:
            return None
        return get_batting_pitches(db, int(batter_id_raw), game_id=int(game_id_raw))

    @render.ui
    def hgr_visuals():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        want_dec, want_spray = _shows("decisions"), _shows("spray")
        if not (want_dec or want_spray):
            return None
        req("game_select" in input)
        req("batter_select" in input)
        db = get_session()
        try:
            pitches = _selected_batter_pitches(db)
            if not pitches:
                return None
            if want_dec:
                if not any(p.actual_plate_x is not None and p.actual_plate_z is not None for p in pitches):
                    return None
                table = decision_value.team_table(db)
                sc = decision_value.score(table, pitches)
                graded = [decision_value.credit(table, p) for p in pitches]
                good = sum(1 for g in graded if g is not None and g[0] > 0)
                bad = sum(1 for g in graded if g is not None and g[0] <= 0)
                summary = (f"{good} good, {bad} bad decision{'s' if bad != 1 else ''} · Decision runs {sc['runs']:+.2f}"
                           if sc["n"] else "No pitches could be graded yet.")
                return ui.div(
                    ui.hr(),
                    ui.p(ui.strong("Swing Decisions"), class_="mb-0"),
                    ui.p(summary, class_="small mb-1"),
                    ui.p("Every pitch he saw this game. Filled = swung, open ring = took. Green = good decision, red = "
                         "bad, valued in runs for that zone spot and count from our own charted games (same table as "
                         "Decision Score). Hover a pitch for the at-bat, count, pitch type and result.",
                         class_="text-muted small"),
                    output_widget("hgr_decision_chart"),
                )
            located = [p for p in pitches if p.pitch_outcome == "In Play"
                       and p.batted_ball_x is not None and p.batted_ball_y is not None]
            if not located:
                return None
            return ui.div(
                ui.hr(),
                ui.p(ui.strong("Balls in Play"), class_="mb-0"),
                ui.p("Where every ball in play went this game -- hits solid, outs open rings. Hover for the exact "
                     "result, distance and contact quality.", class_="text-muted small"),
                output_widget("hgr_spray_chart"),
            )
        finally:
            db.close()

    @render_plotly
    def hgr_decision_chart():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        if not _shows("decisions"):
            return None
        db = get_session()
        try:
            pitches = _selected_batter_pitches(db)
            if not pitches:
                return None
            pas = _group_into_plate_appearances(pitches)
            ab_of = {p.game_pitch_id: k for k, pa in enumerate(pas, start=1) for p in pa}
            table = decision_value.team_table(db)
            items = []
            for p in pitches:
                if p.actual_plate_x is None or p.actual_plate_z is None:
                    continue
                g = decision_value.credit(table, p)
                items.append((p, g[0] if g is not None else None, ab_of.get(p.game_pitch_id, "—")))
            if not items:
                return None
            hands = {h for h in get_batter_hands(db, pitches).values() if h in ("R", "L")}
            return swing_decision_chart(items, batter_hand=hands.pop() if len(hands) == 1 else None,
                                        title=f"{len(items)} pitches seen")
        finally:
            db.close()

    @render_plotly
    def hgr_spray_chart():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        if not _shows("spray"):
            return None
        db = get_session()
        try:
            pitches = _selected_batter_pitches(db)
            return all_bip_spray_chart(pitches) if pitches else None
        finally:
            db.close()

    @render.ui
    def contact_by_zone_section():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        if not _shows("contact_zone"):
            return None
        req("game_select" in input)
        req("batter_select" in input)
        db = get_session()
        try:
            pitches = _selected_batter_pitches(db)
            if not pitches:
                return None
            located = [p for p in pitches if p.pitch_zone is not None and p.contact_quality in CONTACT_QUALITY_SCORE]
            if not located:
                return None
            return ui.div(
                ui.hr(),
                ui.p(ui.strong("Contact Quality by Zone / Pitch Type")),
                ui.p(
                    "From this batter's actual game at-bats (located pitches only -- needs both a recorded zone and "
                    "a contact-quality call). Same 0-3 Barrel/Solid/Weak/Miss scale Hitter Tracking uses.",
                    class_="text-muted small",
                ),
                output_widget("contact_by_zone_chart"),
                ui.output_ui("contact_by_pitch_type_table"),
            )
        finally:
            db.close()

    @render_plotly
    def contact_by_zone_chart():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        db = get_session()
        try:
            pitches = _selected_batter_pitches(db)
            if not pitches:
                return None
            scores, counts = _compute_zone_scores(pitches)
            if not scores:
                return None
            return _build_zone_heatmap_figure("Contact Quality by Zone (this game)", scores, counts)
        finally:
            db.close()

    @render.ui
    def contact_by_pitch_type_table():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_ROLES:
            return None
        db = get_session()
        try:
            pitches = _selected_batter_pitches(db)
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

    @render.ui
    def game_rating_card():
        """Dec 15 2026, Ryker: process / result stars for this game (staff only
        until GBO_GAME_RATINGS_PLAYERS is on; players never see the tag)."""
        import game_rating_display as grd
        from analytics import game_rating
        if not app_state.is_authenticated() or not grd.can_see(app_state.role_name()):
            return None
        req("game_select" in input and input.game_select())
        req("batter_select" in input and input.batter_select())
        db = get_session()
        try:
            game = db.query(Game).filter(Game.game_id == int(input.game_select())).first()
            if game is None or game.season_id is None:
                return None
            pid = int(input.batter_select())
            row = game_rating.player_game_rating(db, game, pid, "hitter")
            avg = game_rating.season_average(db, game.season_id, pid, "hitter")
        finally:
            db.close()
        return ui.div(grd.player_card(row, avg, "hitter", app_state.role_name()), style="margin:12px 0;")
