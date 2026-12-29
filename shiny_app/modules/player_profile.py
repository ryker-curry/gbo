"""
GBO -- Player Profile (v2 design system, new page).

The hub for one athlete (Ryker's brief: "when a coach selects a player,
the profile serves as the central hub"). Layout, top to bottom:

  1. Page header: name, jersey/position/class/B-T/height/weight/
     hometown, and the page's actions.
  2. Hero row: the MLB-The-Show-style player card (ui_helpers.show_card)
     on the left; on the right, at-a-glance tiles (overall flag, last
     assessed, movement flag) and the development priorities -- the
     worst metrics in plain words, so the "Objective -> Analytics ->
     Insight" chain is visible before any table.
  3. Tabs: Overview (bucket summary cards + composite rings) ·
     Assessments (the scored breakdown from bucket_display, PLUS --
     Sept 2026 -- a "Full History" accordion, one panel per assessment
     category with data, raw dated entries via assessment_history.py)
     · Mobility (ROM report + movement flag) · Pitching (latest
     Rapsodo session summary) · Development (IDP goals) · Video.

Everything analytic is REUSED from bucket_system / bucket_display /
bullpen_metrics -- this page adds no new calculations.

Sept 2026 (Ryker's call): the Assessments page (shiny_app/modules/
assessments.py) was pared down to pure data entry -- viewing moved
here. Full History is this page's one genuinely new piece: two of the
11 assessment categories (Anthropometrics, Pitcher-Specific) never
feed bucket_system at all, so before this they had NO display anywhere
except the Assessments page's own history view. Full History covers
every category uniformly (not just those two) so nothing needs special-
casing here.

Who lands here: coaches via the Roster (app_state.deep_link_player_id
+ update_navs) or the in-page picker; a Player-role user always sees
their own linked player and gets no picker.
"""

from datetime import date, timedelta

from shiny import module, ui, render, reactive, req
from sqlalchemy import func
from sqlalchemy.orm import joinedload

from database import get_session
from models import (Player, StaffPlayerAssignment, Assessment, AssessmentCategory, BullpenSession,
                    RapsodoPitch, IDPGoal, Video)
from bucket_system import compute_bucket_system, list_seasons, current_season_label, season_date_range
from analytics.bullpen_metrics import session_summary, pitch_type_summary
from analytics.profile_queries import get_pitcher_profile_pitches, rapsodo_by_game_pitch_id
from game_stats import compute_pitching_line, get_pitching_extras_for_pitches
from assessment_history import assessment_history_query, assessment_history_rows
from pitch_type_config import FASTBALL_TYPES
import bucket_display
import nav
import profile_links
import college_career_display
import career_development_display
import vald_display
import hitting_tab_display
from assessment_period import period_label
import ui_helpers
import stats_only


def _fmt_height(inches):
    try:
        inches = float(inches)
    except (TypeError, ValueError):
        return None
    if not inches:
        return None
    return f"{int(inches // 12)}'{int(inches % 12)}\""


def _priorities(bd, limit=3):
    """Worst metrics across the bucket system + red/yellow ROM rows,
    as (status, title, detail). Drives the 'Development priorities'
    card and the card's flag."""
    items = []
    for row in bd.get("mobility_rom_report") or []:
        st = row.get("status")
        if st in ("red", "yellow"):
            name = row.get("test_name") or row.get("name") or row.get("label") or "Mobility"
            raw = row.get("raw"); unit = row.get("unit") or ""; thr = row.get("threshold")
            detail = row.get("explanation") or row.get("recommendation") or ""
            if not detail and raw is not None:
                detail = f"{raw:g}{unit}" + (f" · threshold {thr:g}{unit}" if thr is not None else "")
            items.append((0 if st == "red" else 1, ui_helpers.status_from_color_word(st), name.replace(": ", " — "), detail.strip()))
    groups = [("body_comp_metrics", None), ("speed_metrics", None), ("power_subgroup_metrics", "sub"), ("strength_subgroup_metrics", "sub"), ("capacity_subgroup_metrics", "sub")]
    for key, kind in groups:
        data = bd.get(key) or {}
        metrics = {}
        if kind == "sub":
            for sub, m in data.items():
                metrics.update(m)
        else:
            metrics = data
        if key == "body_comp_metrics":
            # Body Fat Mass / Percent Body Fat are reference-only, same
            # BODY_COMP_BAR_NAMES split bucket_display.py already uses
            # for the Assessments tab (Aug 2026, Ryker: they shouldn't
            # show up as a percentile OR as a Development priority --
            # a lean-team player's fat % looking "low percentile" isn't
            # a deficiency the way a weak lift is).
            metrics = {n: d for n, d in metrics.items() if n in bucket_display.BODY_COMP_BAR_NAMES}
        for name, d in metrics.items():
            pct = d.get("percentile")
            if pct is None:
                continue
            st = ui_helpers.status_from_percentile(pct)
            if st in (ui_helpers.STATUS_FLAG, ui_helpers.STATUS_WATCH):
                items.append((pct, st, name, f"{d.get('raw')}{(' ' + d['unit']) if d.get('unit') else ''} · {pct}% of {'target' if d.get('target') else 'team best'}"))
    items.sort(key=lambda x: x[0])
    return [(st, t, dt) for _, st, t, dt in items[:limit]]


@module.ui
def player_profile_ui():
    return ui.div(
        ui.div(ui.output_ui("picker"), ui.output_ui("season_picker"), style="display:flex; gap:12px; flex-wrap:wrap; align-items:flex-end;"),
        ui.output_ui("body"),
        ui_helpers.page_footer(),
    )


@module.server
def player_profile_server(input, output, session, app_state):
    _selected = reactive.Value(None)
    # None = current season (compute_bucket_system's own default) --
    # only set to something else once the coach actually picks a past
    # season from season_picker() below. Aug 2026, Ryker: "coaches
    # should be able to go back and look at a player's overall scores
    # for previous seasons" -- see SEASONS/list_seasons in
    # bucket_system.py for how a season's date window is defined.
    _selected_season = reactive.Value(None)

    def _visible_players(db):
        q = db.query(Player).options(joinedload(Player.player_position), joinedload(Player.player_class), joinedload(Player.status))
        if app_state.role_name() == "Player":
            return q.filter(Player.player_id == app_state.player_id()).all() if hasattr(app_state, "player_id") else []
        if not app_state.sees_full_roster():
            ids = [a.player_id for a in db.query(StaffPlayerAssignment).filter(StaffPlayerAssignment.staff_user_id == app_state.user_id()).all()]
            q = q.filter(Player.player_id.in_(ids))
        return q.filter(Player.active.is_(True)).order_by(Player.last_name, Player.first_name).all()

    profile_links.register_profile_links(input, output, session, app_state, _selected)

    _open_tab = reactive.Value(None)   # Oct 2026: deep link may be (pid, tab) -- Staff Compensation opens "Compensation"

    @reactive.effect
    def _consume_deep_link():
        pid = app_state.deep_link_player_id()
        if pid is not None:
            if isinstance(pid, tuple):
                pid, tab = pid
                _open_tab.set((int(pid), tab))
            else:
                _open_tab.set(None)
            _selected.set(int(pid))
            app_state.deep_link_player_id.set(None)
            ui.update_select("pick", selected=str(pid))

    @render.ui
    def picker():
        if not app_state.is_authenticated():
            return None
        if app_state.role_name() == "Player":
            return None
        db = get_session()
        try:
            players = _visible_players(db)
        finally:
            db.close()
        choices = {str(p.player_id): f"{p.name_last_first}" + (f"  #{p.jersey_number}" if p.jersey_number else "") for p in players}
        sel = str(_selected()) if _selected() and str(_selected()) in choices else (next(iter(choices)) if choices else None)
        return ui.div(ui.input_select("pick", "Player", choices, selected=sel, width="320px"), style="margin-bottom:8px;")

    @reactive.effect
    @reactive.event(input.pick)
    def _on_pick():
        try:
            _selected.set(int(input.pick()))
        except (TypeError, ValueError):
            pass

    @render.ui
    def season_picker():
        # Unlike picker() above, NOT gated behind role -- a Player-role
        # user should still be able to look back at their own past
        # seasons, they just never see the player dropdown next to it.
        if not app_state.is_authenticated():
            return None
        cur = current_season_label()
        choices = {label: (f"{label} (current)" if label == cur else label) for label, _, _ in list_seasons()}
        sel = _selected_season() if _selected_season() in choices else cur
        return ui.div(ui.input_select("season", "Season", choices, selected=sel, width="220px"), style="margin-bottom:8px;")

    @reactive.effect
    @reactive.event(input.season)
    def _on_season():
        _selected_season.set(input.season())

    @reactive.effect
    @reactive.event(input.go_assess)
    def _go_assess():
        ui.update_navs("main_nav", selected="Assessments", session=session.root_scope())

    @reactive.effect
    @reactive.event(input.go_idp)
    def _go_idp():
        ui.update_navs("main_nav", selected="IDP", session=session.root_scope())

    @reactive.effect
    @reactive.event(input.go_bullpen, input.go_bullpen2)
    def _go_bullpen():
        ui.update_navs("main_nav", selected="Bullpen Dashboard", session=session.root_scope())

    def _bullpen_btn(btn_id, label):
        """Bullpen Dashboard button, only for logins that have that page
        (hitting coaches don't -- it would go nowhere)."""
        keys = {pg.key for s in nav.build_nav_sections(app_state.role_name(), app_state.coach_specialty(),
                                                       app_state.is_pitcher()) for pg in s.pages}
        if "bullpen_dashboard" not in keys:
            return None
        return ui.input_action_button(btn_id, label, class_="btn-outline-light btn-sm")

    @render.ui
    def body():
        if not app_state.is_authenticated():
            return None
        pid = _selected()
        db = get_session()
        try:
            if app_state.role_name() == "Player":
                me = db.query(Player).join(Player.users).filter(Player.users.any(user_id=app_state.user_id())).first() if hasattr(Player, "users") else None
                if me is None:
                    from models import User
                    u = db.query(User).filter(User.user_id == app_state.user_id()).first()
                    me = db.query(Player).filter(Player.player_id == u.player_id).first() if u and u.player_id else None
                if me is None:
                    return ui_helpers.card(ui_helpers.empty_state("Your account isn't linked to a player record yet. Ask a coach to link it in User Management."))
                pid = me.player_id
            if pid is None:
                players = _visible_players(db)
                if not players:
                    return ui_helpers.card(ui_helpers.empty_state("No players to show yet."))
                pid = players[0].player_id
            p = db.query(Player).options(joinedload(Player.player_position), joinedload(Player.player_class), joinedload(Player.status)).filter(Player.player_id == pid).first()
            if p is None:
                return ui_helpers.card(ui_helpers.empty_state("That player doesn't exist or you don't have access."))
            # season_label=None resolves to the current season inside
            # compute_bucket_system -- _selected_season only holds a
            # real value once the coach (or player) has actually picked
            # a season from season_picker() above.
            bd = compute_bucket_system(db, pid, season_label=_selected_season() or None) or {}
            # Nov 2026 (bucket bars): change since last test + last-test ring on
            # the breakdown bars, same as My Assessments.
            try:
                from analytics import assessment_progress as _ap
                bd_changes = _ap.changes_for_bucket(_ap.history(db, pid), bd) if bd else {}
            except Exception:
                bd_changes = {}
            last_by_cat = db.query(AssessmentCategory.category_name, func.max(Assessment.assessment_date)).join(Assessment, Assessment.category_id == AssessmentCategory.category_id).filter(Assessment.player_id == pid).group_by(AssessmentCategory.category_name).all()
            last_date = max((d for _, d in last_by_cat), default=None)
            last_cat = next((c for c, d in last_by_cat if d == last_date), None)
            bullpen = db.query(BullpenSession).options(joinedload(BullpenSession.bullpen_type)).filter(BullpenSession.player_id == pid).order_by(BullpenSession.session_date.desc()).first()
            pitches = db.query(RapsodoPitch).options(joinedload(RapsodoPitch.pitch_type)).filter(RapsodoPitch.bullpen_id == bullpen.bullpen_id).order_by(RapsodoPitch.pitch_number).all() if bullpen else []
            n_bullpens = db.query(BullpenSession).filter(BullpenSession.player_id == pid).count()
            # Sept 2026 (Ryker's call): the hero card's VELO stat
            # (see game_fastball_summ below / _render) should reflect
            # real GAME outings, not bullpen reps -- a bullpen max/avg
            # can run hot or cold in a way a real outing doesn't.
            # Scoped to whichever season the page's season picker has
            # selected (falls back to current season), same as bd
            # above. GamePitch itself has no velocity column -- only
            # the RapsodoPitch it's linked to does (game_pitch_id set,
            # bullpen_id null -- see that column's own comment on
            # models.RapsodoPitch) -- so this goes GamePitch ->
            # game_pitch_id -> RapsodoPitch via the same
            # profile_queries helpers pitcher_profile.py already uses
            # for Stuff+. season_end is EXCLUSIVE (season_date_range's
            # own convention) but get_pitcher_profile_pitches' date_to
            # filters with <=, hence the -1 day.
            season_label = _selected_season() or current_season_label()
            season_start, season_end = season_date_range(season_label)
            game_date_to = (season_end - timedelta(days=1)) if season_end else None
            game_pitches = get_pitcher_profile_pitches(db, pid, date_from=season_start, date_to=game_date_to) if p.is_pitcher else []
            game_pitching_extras = get_pitching_extras_for_pitches(db, pid, game_pitches) if game_pitches else (0, 0, 0)
            game_pitch_ids = [gp.game_pitch_id for gp in game_pitches if gp.game_pitch_id is not None]
            game_rapsodo_by_id = rapsodo_by_game_pitch_id(db, game_pitch_ids)
            game_fastball_pitches = [rp for rp in game_rapsodo_by_id.values() if rp.pitch_type and rp.pitch_type.type_name in FASTBALL_TYPES]
            game_fastball_summ = session_summary(game_fastball_pitches) if game_fastball_pitches else None
            goals = db.query(IDPGoal).options(joinedload(IDPGoal.category), joinedload(IDPGoal.status)).filter(IDPGoal.player_id == pid).order_by(IDPGoal.created_at.desc()).all()
            videos = db.query(Video).filter(Video.player_id == pid).order_by(Video.recorded_date.desc().nullslast()).limit(10).all()
            mode = app_state.dark_mode() or "dark"
            # Full History (Sept 2026): every assessment category with
            # data for this player, not just the 6 that feed the bucket
            # score -- see the module docstring. One query per category
            # (11 total, cheap -- same as bucket_system's own per-
            # category queries elsewhere) rather than a lazily-loaded
            # picker, since this whole page is already one render pass.
            history_categories = db.query(AssessmentCategory).order_by(AssessmentCategory.display_order).all()
            history_panels = []
            for cat in history_categories:
                rows = assessment_history_rows(assessment_history_query(db, pid, cat.category_id).all())
                if rows:
                    history_panels.append(ui.accordion_panel(f"{cat.category_name} ({len(rows)})", ui_helpers.render_dict_table(rows)))
            # Nov 2026, Ryker: position players get a Hitting tab instead of
            # Pitching; a pitcher who also has charted plate appearances gets both.
            from models import GamePitch
            # Dec 2026, Ryker: "hide anything with no data" -- a tab only
            # shows when it has something in it. Hitting now needs charted
            # plate appearances for everyone (not just pitchers).
            hits = db.query(GamePitch.game_pitch_id).filter(
                ((GamePitch.is_our_team_batting.is_(True)) & (GamePitch.our_player_id == pid))
                | ((GamePitch.is_our_team_batting.is_(False)) & (GamePitch.opponent_our_player_id == pid))).first() is not None
            from models import ValdTest, CollegeSeasonStat, WhoopConnection
            has = {
                "vald": db.query(ValdTest.vald_test_id).filter(ValdTest.player_id == pid).first() is not None,
                "college": db.query(CollegeSeasonStat.player_id).filter(CollegeSeasonStat.player_id == pid).first() is not None,
                "rapsodo": db.query(RapsodoPitch.rapsodo_pitch_id).filter(RapsodoPitch.player_id == pid).first() is not None,
                "whoop": db.query(WhoopConnection.player_id).filter(WhoopConnection.player_id == pid,
                                                                    WhoopConnection.active.is_(True)).first() is not None,
            }
            return _render(p, bd, last_date, last_cat, bullpen, pitches, n_bullpens, goals, videos, mode, app_state, history_panels, game_fastball_summ, game_pitches, season_label, game_pitching_extras, show_hitting=hits, bd_changes=bd_changes, has=has)
        finally:
            db.close()

    def _render(p, bd, last_date, last_cat, bullpen, pitches, n_bullpens, goals, videos, mode, app_state, history_panels, game_fastball_summ, game_pitches, game_season_label, game_pitching_extras=(0, 0, 0), show_hitting=False, bd_changes=None, has=None):
        has = has or {}
        pos = p.player_position.position_name if p.player_position else None
        cls = p.player_class.class_name if p.player_class else None
        meta = " · ".join(x for x in [f"#{p.jersey_number}" if p.jersey_number else None, pos, cls, f"{p.bats or '-'}/{p.throws or '-'}",
                                      " ".join(x for x in [_fmt_height(p.height_in), f"{float(p.weight_lb):.0f} lb" if p.weight_lb else None] if x) or None, p.hometown] if x)
        can_edit = app_state.role_name() != "Player"
        # Dec 2026, Ryker: stats-only mode (stats_only.py) -- no hero card,
        # no goal/assessment buttons, stats tabs only.
        stats_mode = stats_only.applies(app_state.role_name())
        actions = [ui.input_action_button("go_idp", "Add goal", class_="btn-outline-light"), ui.input_action_button("go_assess", "Log assessment", class_="btn-primary")] if can_edit and not stats_mode else []
        # Called out in the subtitle whenever the season picker isn't on
        # "current" -- everything below (card, bucket scores, Mobility &
        # ROM, Assessments tab) is scoped to that past season's data,
        # not this player's live/current standing, and that's easy to
        # miss without an explicit flag here.
        season_label = bd.get("season_label")
        season_note = f" · Viewing {season_label} (historical)" if season_label and season_label != current_season_label() else ""
        header = ui_helpers.page_header(f"{p.first_name} {p.last_name}", meta + season_note, actions=actions)

        pris = _priorities(bd)
        flag = ui_helpers.STATUS_NEUTRAL if not bd.get("total_score") and not pris else (ui_helpers.STATUS_FLAG if any(s == "flag" for s, _, _ in pris) else ui_helpers.STATUS_WATCH if pris else ui_helpers.STATUS_GOOD)
        mf = bd.get("movement_flag") or {}
        summ = session_summary(pitches) if pitches else None
        # Sept 2026 (Ryker's call): the card's VELO stat now comes
        # from real GAME outings this season, not the latest bullpen
        # -- see game_fastball_summ's computation in body() above.
        # `summ` above (still bullpen-derived) is unchanged and still
        # feeds the Overview tab's "Latest bullpen" card and the
        # Pitching tab below, which are both explicitly about the
        # latest bullpen session, not the hero card.

        # Dec 2026, Ryker: development priorities stay out for now -- no
        # priorities box, no priority count / status chip (they disagreed
        # with the testing dots). Tiles show only when there's data.
        card = ui_helpers.show_card(p, bd, summ, ui_helpers.STATUS_NEUTRAL, fastball_summary=game_fastball_summ)
        open_goals = [g for g in goals if not (g.status and g.status.status_name == "Completed")]
        tile_list = []
        if last_date:
            tile_list.append(ui_helpers.kpi_tile("Last assessed", period_label(last_date), delta=f"{last_cat}"))
        if mf.get("color"):
            tile_list.append(ui_helpers.kpi_tile("Movement flag", mf["color"].title(), delta=mf.get("reason") or ("Score " + str(mf.get("score")) if mf.get("score") is not None else None), status="flag" if mf.get("color") == "red" else "watch" if mf.get("color") in ("yellow", "orange") else None))
        if open_goals:
            tile_list.append(ui_helpers.kpi_tile("Open goals", len(open_goals), delta=open_goals[0].description[:40]))
        tiles = ui.div(*tile_list, class_="gbo-kpi-row", style="margin-bottom:16px;") if tile_list else None
        hero = ui.div(card, ui.div(tiles), class_="gbo-profile-hero")

        # --- tabs (Dec 2026, Ryker): Overview, Pitching / Hitting, Testing,
        # Development, Career (+ Recovery with a WHOOP, staff Research).
        # A tab only shows when it has data. ---
        staff = app_state.role_name() != "Player"
        season_line = []
        if game_pitches:
            season_line.append(_pitching_results_card(game_pitches, game_season_label, game_pitching_extras))
        if show_hitting:
            season_line.append(ui.output_ui("hitting_summary"))
        goals_card = None
        if open_goals and not stats_mode:
            goals_card = ui_helpers.card(*[ui.div(ui.div(ui.tags.b(g.description[:80]), ui.span(f" — {g.category.category_name}" if g.category else "", style="color:var(--gbo-text-muted)"), ui.span(f" · due {g.target_date.strftime('%b %d')}" if g.target_date else "", style="color:var(--gbo-text-muted)")), ui_helpers.status_chip("neutral", g.status.status_name if g.status else "Open"), class_="gbo-li") for g in open_goals[:4]],
                                         title="Active goals", right=f"{len(open_goals)} open")
        overview = ui.div(*season_line, ui.output_ui("recent_games"), goals_card, class_="gbo-stack")

        # Testing: assessments + mobility + VALD, each only with data.
        testing = []
        if bd.get("total_score") is not None:
            testing.append(bucket_display.build_full_breakdown(bd, key_prefix="profile", mode=mode, changes=bd_changes, show_proposal=staff))
        if history_panels:
            testing.append(ui.div(ui.h5("Full History", class_="gbo-section-title", style="margin-top:20px;"),
                                  ui.accordion(*history_panels, open=False, id=None)))
        rom = bd.get("mobility_rom_report") or []
        if mf or rom:
            testing.append(ui.h5("Mobility & ROM", class_="gbo-section-title", style="margin-top:24px;"))
            if mf:
                testing.append(ui.div(bucket_display.build_movement_flag_ring(mf, rom, key_prefix="profile", mode=mode), style="margin-bottom:16px;"))
            if rom:
                testing.append(ui_helpers.card(bucket_display.build_mobility_rom_report(rom), title="Mobility & ROM", right="threshold-based, not percentile"))
        if has.get("vald"):
            testing.append(ui.h5("VALD (reference only)", class_="gbo-section-title", style="margin-top:24px;"))
            testing.append(ui.output_ui("vald_tab"))

        dev = []
        if goals and not stats_mode:
            dev.append(_dev_tab(goals))
        if videos:
            dev.append(ui_helpers.card(*[ui.div(ui.div(v.recorded_date.strftime("%b %d, %Y") if v.recorded_date else "—", class_="gbo-li-dt"), ui.div(ui.a(v.description or "Video", href=v.video_url, target="_blank") if v.video_url else (v.description or "Video")), class_="gbo-li") for v in videos], title="Video"))

        career = []
        if has.get("college") or staff:          # staff: the add-a-season form lives here
            career.append(ui.output_ui("college_career_tab"))
        if p.is_pitcher and has.get("rapsodo"):
            career.append(ui.output_ui("career_dev_tab"))

        def _panel(title, *content):
            return ui.nav_panel(title, ui.div(*content, class_="gbo-tab-body"))

        panels = [_panel("Overview", overview)]
        if game_pitches or pitches:
            panels.append(_panel("Pitching", _pitching_tab(p, bullpen, pitches, summ, n_bullpens, game_pitches, game_season_label, game_pitching_extras)))
        if show_hitting:
            panels.append(_panel("Hitting", ui.output_ui("hitting_tab")))
        if testing:
            panels.append(_panel("Testing", *testing))
        if dev:
            panels.append(_panel("Development", *dev))
        if career:
            panels.append(_panel("Career", *career))
        # Oct 2026, Ryker: WHOOP pilot. Dec 2026: only once a WHOOP is connected.
        if has.get("whoop"):
            panels.append(_panel("Recovery", ui.output_ui("recovery_tab")))
        # Staff-only research: athlete archetype + (pitchers) compensation.
        if staff:
            panels.append(_panel("Research", ui.output_ui("archetype_card"),
                                 ui.output_ui("comp_tab") if p.is_pitcher else None))
        open_tab = _take_open_tab(p.player_id)
        if stats_mode:
            keep = set(stats_only.PROFILE_TABS)
            panels = [pn for pn in panels if pn.get_value() in keep]
            if open_tab not in keep:
                open_tab = None
        tabs = ui.navset_tab(*panels, id="profile_tabs", selected=open_tab)
        # Oct 2026, Ryker: the profile is the coach's hub -- "Go to" buttons
        # and recent games open each page with this player already picked
        # (shiny_app/profile_links.py).
        return ui.div(header, ui.output_ui("jump_bar"), None if stats_mode else hero, ui.div(tabs, style="margin-top:24px;"))

    @render.ui
    def comp_tab():
        """Compensation profile (analytics/compensation.py) -- only rendered
        once the tab exists (staff, pitcher), computed when opened."""
        if not app_state.is_authenticated() or app_state.role_name() == "Player":
            return None
        req("profile_tabs" in input and input.profile_tabs() == "Research")
        from analytics import compensation as comp, velo_fade
        from analytics.bullpen_metrics import pitch_type_label
        from models import PitcherAvailability, RapsodoPitch
        import compensation_display as cd
        db = get_session()
        try:
            pid = _selected()
            if pid is None:
                players = _visible_players(db)
                pid = players[0].player_id if players else None
            data = comp.load(db)
            if pid not in data["players"]:
                return ui_helpers.card(ui_helpers.empty_state("Compensation profile covers active pitchers this season."))
            p = data["players"][pid]
            doms = data["doms"][pid]
            fl = comp.flags(pid, doms, data["derived"][pid], data["model"], data["velo"])
            hist = comp.test_history(db, list(data["players"]))
            avail_all = db.query(PitcherAvailability).filter(PitcherAvailability.player_id.in_(list(data["players"]))).all()
            avail_by = {}
            for a in avail_all:
                avail_by.setdefault(a.player_id, []).append(a)
            tl = comp.domain_timeline(hist.get(pid, []), p.throws, data["stats"])
            effects = {d: comp.change_effects(comp.changes(tl, d), data["fb"].get(pid, []), avail_by.get(pid, []))
                       for d in comp.DOMAIN_NAMES}
            raps = (db.query(RapsodoPitch).options(joinedload(RapsodoPitch.pitch_type))
                    .filter(RapsodoPitch.player_id == pid).all())
            months = comp.monthly(data["fb"].get(pid, []), avail_by.get(pid, []), comp.game_misses(db, pid),
                                  velo_fade.by_outing(raps, pitch_type_label))
            team = comp.team_effects(data, hist, avail_by)
            # Oct 2026 fine-tuning: his own history, delivery, IDP link.
            own = comp.own_drivers(hist.get(pid, []), p.throws, data["fb"].get(pid, []))
            dl = comp.load_delivery(db, data)
            from analytics import release_consistency as rc
            rg = rc.grade(rc.spreads(raps), rc.team_baselines(db))["overall"]
            _strong, weak = comp.read(doms)
            dfl = comp.delivery_flags(dl["drifts"].get(pid, {}), dl["el"].get(pid, (None, None)), dl["staff"], weak, rg)
            specs = {d: comp.idp_goal_spec(pid, d, data) for d in weak}
            _comp_ctx.set({"pid": pid, "weak": weak, "specs": specs})
            return ui.div(
                ui.p("How he gets his results: what he leans on, what he lacks, whether that pattern is a known arm-stress "
                     "risk, and whether fixing the limiter has paid off. Staff only.", class_="text-muted small"),
                cd.strengths_card(doms),
                _ladder_html(db, pid),
                cd.idp_buttons(weak, specs, "comp_idp") if app_state.can_edit_player_data() else None,
                cd.velo_card(pid, data["model"], data["velo"].get(pid)),
                cd.flags_card(fl),
                cd.delivery_card(dl["drifts"].get(pid, {}), dl["el"].get(pid, (None, None)), dl["staff"], rg, dfl),
                cd.own_card(own, len(hist.get(pid, []))),
                cd.tracking_card(doms, tl, effects, months),
                cd.team_card(team),
            )
        finally:
            db.close()

    _comp_ctx = reactive.Value({})

    # --- Recovery tab (Oct 2026 WHOOP pilot) ---------------------------
    def _recovery_visible(pid):
        """Staff: always. Player (his own profile only): only with an
        active WHOOP connection (Nov 2026, Ryker)."""
        if app_state.role_name() != "Player":
            return True
        from models import WhoopConnection
        db = get_session()
        try:
            return db.query(WhoopConnection).filter(WhoopConnection.player_id == pid,
                                                    WhoopConnection.active.is_(True)).first() is not None
        finally:
            db.close()

    # Data: models.WhoopDaily (written by the whoop-sync Edge Function).
    # Math: analytics/whoop_metrics.py. Display: shiny_app/whoop_display.py.
    _whoop_tick = reactive.Value(0)
    _whoop_msg = reactive.Value(None)

    def _profile_pid(db):
        """The player this page is showing -- same resolution body() uses."""
        if app_state.role_name() == "Player":
            from models import User
            u = db.query(User).filter(User.user_id == app_state.user_id()).first()
            return u.player_id if u and u.player_id else None
        pid = _selected()
        if pid is None:
            players = _visible_players(db)
            pid = players[0].player_id if players else None
        return pid

    college_career_display.register(input, output, session, app_state, _profile_pid)
    career_development_display.register(input, output, session, app_state, _profile_pid)
    vald_display.register(input, output, session, app_state, _profile_pid)
    hitting_tab_display.register(input, output, session, app_state, _profile_pid,
                                 lambda: _selected_season() or current_season_label())

    @render.ui
    def recovery_tab():
        if not app_state.is_authenticated():
            return None
        req("profile_tabs" in input and input.profile_tabs() == "Recovery")
        _whoop_tick()
        with get_session() as _db:
            if not _recovery_visible(_profile_pid(_db)):
                return None
        from datetime import timedelta as _td
        from models import WhoopConnection
        from analytics import whoop_metrics as wm
        from services import whoop_service
        import whoop_display as wd
        days = int(input.whoop_range()) if "whoop_range" in input and input.whoop_range() else 30
        db = get_session()
        try:
            pid = _profile_pid(db)
            if pid is None:
                return ui_helpers.card(ui_helpers.empty_state("No player selected."))
            p = db.query(Player).filter(Player.player_id == pid).first()
            conn = db.query(WhoopConnection).filter(WhoopConnection.player_id == pid, WhoopConnection.active.is_(True)).first()
            open_link = whoop_service.latest_open_link(db, pid)
            today = date.today()
            # Load enough history for the 60-day baseline behind the shown window.
            all_rows = wm.load_daily(db, pid, date_from=today - _td(days=days + wm.BASELINE_DAYS + wm.HRV_WINDOW))
            shown = [r for r in all_rows if r["day"] >= today - _td(days=days - 1)]
            ready = wm.readiness(all_rows, today) if all_rows else None
            games = []
            workouts = wm.load_workouts(db, pid, date_from=today - _td(days=days - 1)) if all_rows else []
            from analytics import whoop_performance as wp
            outcomes = wp.outcome_choices(db, pid) if all_rows else {}
            with reactive.isolate():   # changing the dropdowns re-renders only whoop_explorer
                sel_explorer = (input.whoop_outcome() if "whoop_outcome" in input else None,
                                input.whoop_predictor() if "whoop_predictor" in input else None)
            if all_rows:
                start = today - _td(days=days - 1)
                games = (wm.pitcher_outings(db, pid, all_rows, date_from=start) if p and p.is_pitcher
                         else wm.hitter_games(db, pid, all_rows, date_from=start))
        finally:
            db.close()
        msg = _whoop_msg()
        # Guest demo: show the page, but no connect/sync buttons (nothing real to connect).
        guest = bool(app_state.is_guest())
        top = wd.connection_card(conn, open_link, not guest, "whoop_make_link", "whoop_sync", allow_sync=not guest)
        notice = ui.p(msg[1], class_="small " + ("text-success" if msg[0] else "text-danger")) if msg else None
        if not all_rows:
            return ui.div(top, notice, ui_helpers.card(ui_helpers.empty_state(
                "No WHOOP data yet." if conn else "Connect his WHOOP to start seeing sleep, HRV and recovery here.")))
        sel = str(days)
        return ui.div(
            top, notice,
            ui.div(ui.div(wd.readiness_chip(ready), style="font-size:1.05rem"),
                   ui.input_radio_buttons("whoop_range", None, {"14": "14 days", "30": "30 days", "60": "60 days", "90": "90 days"},
                                          selected=sel, inline=True),
                   style="display:flex;gap:16px;align-items:center;flex-wrap:wrap;margin:6px 0 10px;"),
            wd.freshness_note(ready),
            wd.kpi_row(ready),
            wd.sleep_breakdown(ready["today"]),
            wd.health_card(ready),
            wd.trend_cards(shown, ready),
            wd.daily_table(shown),
            wd.workouts_table(workouts),
            ui_helpers.card(
                wd.explorer_controls("whoop_outcome", "whoop_predictor", outcomes, *sel_explorer),
                ui.output_ui("whoop_explorer"),
                title="WHOOP vs performance", right="velo, bullpens, force plate and every test"),
            wd.performance_section(games, bool(p and p.is_pitcher)),
            ui.p(wd.EXPLAIN, class_="text-muted small", style="margin-top:12px;"),
        )

    @render.ui
    def whoop_explorer():
        """WHOOP vs one performance measure for this player (all history)."""
        if not app_state.is_authenticated():
            return None
        req("profile_tabs" in input and input.profile_tabs() == "Recovery")
        with get_session() as _db:
            if not _recovery_visible(_profile_pid(_db)):
                return None
        req("whoop_outcome" in input and input.whoop_outcome() and "whoop_predictor" in input and input.whoop_predictor())
        from analytics import whoop_metrics as wm, whoop_performance as wp
        import whoop_display as wd
        db = get_session()
        try:
            pid = _profile_pid(db)
            if pid is None:
                return None
            key = input.whoop_outcome()
            labels = wp.outcome_choices(db, pid)
            rows = wm.load_daily(db, pid)
            paired, n_sess = wp.paired_sessions(db, pid, key, rows)
        finally:
            db.close()
        return wd.player_explorer(paired, n_sess, key, labels.get(key, key), input.whoop_predictor())

    @reactive.effect
    @reactive.event(input.whoop_make_link)
    def _whoop_make_link():
        if app_state.is_guest():
            return
        from services import whoop_service
        db = get_session()
        try:
            pid = _profile_pid(db)
            if pid is None or not _recovery_visible(pid):
                return
            whoop_service.make_connect_link(db, pid, app_state.user_id())
        finally:
            db.close()
        _whoop_msg.set((True, "New link made below -- it works once and expires in 7 days."))
        _whoop_tick.set(_whoop_tick() + 1)

    @reactive.effect
    @reactive.event(input.whoop_sync)
    def _whoop_sync():
        if app_state.is_guest():
            return
        from services import whoop_service
        db = get_session()
        try:
            pid = _profile_pid(db)
            if pid is None or not _recovery_visible(pid):
                return
            ui.notification_show("Syncing WHOOP...", duration=3)
            ok, text_msg = whoop_service.sync_now(db, pid)
        finally:
            db.close()
        _whoop_msg.set((ok, text_msg))
        _whoop_tick.set(_whoop_tick() + 1)

    def _ladder_html(db, pid):
        """Mobility -> stability -> strength (analytics/training_stage.py)."""
        from analytics import training_stage as ts
        import archetype_display as ad
        try:
            data, raw, stab = ts.load(db)
            return ui.HTML(ad.ladder_card(ts.ladder(pid, data, raw, stab)))
        except Exception:
            db.rollback()
            return None

    @render.ui
    def archetype_card():
        """Force-plate / jump archetype (analytics/athlete_archetype.py)."""
        if not app_state.is_authenticated():
            return None
        req("profile_tabs" in input and input.profile_tabs() == "Research")
        from analytics import athlete_archetype as aa
        import archetype_display as ad
        _arch_tick()
        db = get_session()
        try:
            # Nov 2026 fix: _selected() is the staff picker -- a player on his
            # own profile has none, so his spider chart never drew.
            pid = _profile_pid(db)
            if pid is None:
                return None
            prof, raw = aa.load_full(db, pid)
            _pl = db.query(Player).filter(Player.player_id == pid).first()
            is_p = bool(_pl.is_pitcher) if _pl is not None else True
            spec = aa.goal_spec(pid, raw, prof) if app_state.can_edit_player_data() else None
            _arch_ctx.set({"pid": pid, "spec": spec})
            btn = None
            if spec and aa.open_goal(db, pid, spec["test"]) is not None:
                btn = ui.p(f"Open IDP goal on {spec['label'].lower()} already in place.",
                           class_="text-muted small", style="margin:-6px 0 14px;")
            elif spec:
                verb = "Lower" if spec["target"] < spec["baseline"] else "Raise"
                btn = ui.div(ui.input_action_button(
                    "arch_idp", f"Make IDP goal: {verb.lower()} {spec['label'].lower()} to the team middle",
                    class_="btn-sm btn-outline-light"), style="margin:-6px 0 14px;")
            return ui.div(ui.HTML(ad.archetype_card(prof, is_pitcher=is_p)), btn)
        finally:
            db.close()

    _arch_ctx = reactive.Value({})
    _arch_tick = reactive.Value(0)

    @reactive.effect
    @reactive.event(input.arch_idp)
    def _arch_make_goal():
        """IDP goal on his biggest archetype opportunity (Oct 2026)."""
        ctx = _arch_ctx.get()
        sp = ctx.get("spec")
        if not sp or not app_state.can_edit_player_data():
            return
        from analytics import athlete_archetype as aa
        db = get_session()
        try:
            created, msg = aa.create_goal(db, ctx["pid"], sp, app_state.user_id())
            if created:
                msg += " Edit it under Development plans."
                _arch_tick.set(_arch_tick.get() + 1)    # redraw: button -> "goal already in place"
            ui.notification_show(msg, type="message" if created else "warning", duration=6)
        except Exception as e:
            db.rollback()
            ui.notification_show(f"Couldn't make the goal: {e}", type="error", duration=8)
        finally:
            db.close()

    def _take_open_tab(pid):
        """Tab to open for this player from a (pid, tab) deep link -- kept
        (not cleared) so the picker's own re-render lands on it too; a
        different player or a plain deep link resets it."""
        with reactive.isolate():
            ot = _open_tab.get()
        tab = ot[1] if ot and ot[0] == pid else None
        # Dec 2026: old tab names (deep links) -> the new tabs.
        return {"Compensation": "Research", "Assessments": "Testing", "Mobility": "Testing", "VALD Testing": "Testing",
                "College Career": "Career", "Career Development": "Career", "Video": "Development"}.get(tab, tab)

    def _make_idp_goal(i):
        ctx = _comp_ctx.get()
        weak = ctx.get("weak") or []
        if i >= len(weak) or not app_state.can_edit_player_data():
            return
        dom = weak[i]
        sp = (ctx.get("specs") or {}).get(dom)
        if not sp:
            return
        from datetime import timedelta as _td
        from models import IDPGoal, IDPStatus, AssessmentTestType
        from analytics import compensation as comp
        db = get_session()
        try:
            tt = db.query(AssessmentTestType).filter(AssessmentTestType.test_name == sp["test"]).first()
            st = db.query(IDPStatus).order_by(IDPStatus.display_order, IDPStatus.status_id).first()
            if tt is None or st is None:
                ui.notification_show("Couldn't make the goal -- test type or IDP statuses missing.", type="error")
                return
            db.add(IDPGoal(
                player_id=ctx["pid"], category_id=tt.category_id, target_test_type_id=tt.test_type_id,
                baseline_value=round(sp["baseline"], 3), target_value=round(sp["target"], 3),
                target_date=date.today() + _td(weeks=comp.IDP_WEEKS), status_id=st.status_id,
                description=(f"Compensation profile limiter: {dom}. Raise {sp['test']} from {sp['baseline']:.1f} to the "
                             f"staff average ({sp['target']:.1f}) -- so he doesn't have to make up for it elsewhere."),
                created_by_user_id=app_state.user_id(),
            ))
            db.commit()
            ui.notification_show(f"IDP goal created: {sp['test']}. Edit it under Development plans.", type="message", duration=6)
        except Exception as e:
            db.rollback()
            ui.notification_show(f"Couldn't make the goal: {e}", type="error", duration=8)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.comp_idp_0)
    def _comp_idp_0():
        _make_idp_goal(0)

    @reactive.effect
    @reactive.event(input.comp_idp_1)
    def _comp_idp_1():
        _make_idp_goal(1)

    def _overview_tab(bd, summ, pitches, bullpen, goals, mode):
        def flat(sub):
            m = {}
            for s, mm in (sub or {}).items(): m.update(mm)
            return m
        # Body Fat Mass / Percent Body Fat are reference-only (same
        # BODY_COMP_BAR_NAMES split bucket_display.py's Assessments-tab
        # breakdown already uses) -- excluded here too so they can't
        # show up as a percentile bar or drag the Body composition
        # panel's flagged/watch count (Aug 2026, Ryker's call).
        body_comp_bar_metrics = {n: d for n, d in (bd.get("body_comp_metrics") or {}).items() if n in bucket_display.BODY_COMP_BAR_NAMES}
        buckets = [
            ("Body composition", bd.get("body_comp_score"), body_comp_bar_metrics),
            ("Jump & rotational power", bd.get("power_score"), flat(bd.get("power_subgroup_metrics"))),
            ("Strength", bd.get("strength_score"), flat(bd.get("strength_subgroup_metrics"))),
            ("Speed", bd.get("speed_score"), bd.get("speed_metrics") or {}),
            ("Arm capacity", bd.get("capacity_score"), flat(bd.get("capacity_subgroup_metrics"))),
        ]
        bucket_cards = []
        for title, score, metrics in buckets:
            if not metrics:
                continue
            # Sept 1 2026 fix: this accordion used to grade both the
            # panel's own composite score AND each individual metric bar
            # with the app-wide 35/60 default (ui_helpers.status_from_
            # percentile) -- on this roster that read as "everyone
            # green," the same complaint that already drove build_score_
            # rings/build_metric_bars to stricter cut points elsewhere.
            # Now reuses those same two scales instead of a third copy:
            # composite_score_status for the panel/score badge (matches
            # the Composite scores ring for the identical value), individual_
            # metric_status for each metric row and the flagged/watch
            # counts that drive this panel's chip.
            st = ui_helpers.STATUS_GOOD if metrics else ui_helpers.STATUS_NEUTRAL   # Nov 2026: status from the tests, not a category score
            flagged = sum(1 for d in metrics.values() if bucket_display.individual_metric_status(d.get("percentile")) == "flag")
            watch = sum(1 for d in metrics.values() if bucket_display.individual_metric_status(d.get("percentile")) == "watch")
            if flagged: st = ui_helpers.STATUS_FLAG
            elif watch and st == ui_helpers.STATUS_GOOD: st = ui_helpers.STATUS_WATCH
            rows = [ui_helpers.metric_bar(n, f"{d.get('raw')}", d.get("percentile"), status=bucket_display.individual_metric_status(d.get("percentile")), unit=d.get("unit"), percentile_text=f"{bucket_display.ordinal(d['percentile'])} percentile" if d.get("percentile") is not None else "No team comparison yet") for n, d in metrics.items()]
            bucket_cards.append(ui.accordion_panel(
                # Nov 2026 (Ryker): no category score number -- the panel
                # header is just the category and a status dot (no
                # priority/attention counts); each test inside keeps its own percentile.
                ui.div(ui.div(title, class_="gbo-bucket-title"),
                       ui.span(style=f"display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--gbo-status-{st if st in ('good', 'watch', 'flag') else 'neutral'}, #8A8A8E);"), class_="gbo-bucket-head"),
                ui.div(*rows, class_="gbo-metric-bar-group") if rows else ui_helpers.empty_state("No metrics recorded."),
                value=title,
            ))
        left = ui.accordion(*bucket_cards, open=False, class_="gbo-bucket-accordion") if bucket_cards else ui_helpers.card(ui_helpers.empty_state("No scored assessments yet."))
        rings = None   # Nov 2026 (Ryker): "Composite scores" rings removed -- no combined/category scores
        latest_pen = None
        if summ:
            latest_pen = ui_helpers.card(
                ui.div(ui_helpers.kpi_tile("Pitches", summ["total_pitches"]), ui_helpers.kpi_tile("Avg velo", f"{summ['avg_velocity']:.1f}" if summ["avg_velocity"] else "—", unit="mph"), ui_helpers.kpi_tile("Avg spin", f"{summ['avg_spin_rate']:,.0f}" if summ["avg_spin_rate"] else "—", unit="rpm"), class_="gbo-kpi-row", style="margin-bottom:8px;"),
                _bullpen_btn("go_bullpen", "Open bullpen dashboard"),
                title="Latest bullpen", right=bullpen.session_date.strftime("%b %d") + (f" · {bullpen.bullpen_type.type_name}" if bullpen.bullpen_type else ""),
            )
        open_goals = [g for g in goals if not (g.status and g.status.status_name == "Completed")][:4]
        goals_card = ui_helpers.card(*([ui.div(ui.div(ui.tags.b(g.description[:80]), ui.span(f" — {g.category.category_name}" if g.category else "", style="color:var(--gbo-text-muted)"), ui.span(f" · due {g.target_date.strftime('%b %d')}" if g.target_date else "", style="color:var(--gbo-text-muted)")), ui_helpers.status_chip("neutral", g.status.status_name if g.status else "Open"), class_="gbo-li") for g in open_goals] or [ui_helpers.empty_state("No development goals yet. Coaches add them from the IDP page.")]), title="Active goals", right=f"{len(open_goals)} open")
        right = ui.div(rings, latest_pen, goals_card, class_="gbo-stack")
        return ui.div(left, right, class_="gbo-grid gbo-grid-2", style="align-items:start;")

    def _pitching_results_card(game_pitches, game_season_label, game_pitching_extras=(0, 0, 0)):
        """Season game line (Overview + Pitching tab)."""
        extra_runs, extra_outs, extra_unearned = game_pitching_extras
        line = compute_pitching_line(game_pitches, extra_earned_runs=extra_runs, extra_outs=extra_outs, extra_unearned_runs=extra_unearned)
        return ui_helpers.card(ui.div(
            ui_helpers.kpi_tile("IP", line["IP"]),
            ui_helpers.kpi_tile("Pitches", line["Pitches"]),
            ui_helpers.kpi_tile("K", line["K"]),
            ui_helpers.kpi_tile("BB", line["BB"]),
            ui_helpers.kpi_tile("ERA", f"{line['ERA']:.2f}" if line["ERA"] is not None else "—"),
            ui_helpers.kpi_tile("WHIP", f"{line['WHIP']:.2f}" if line["WHIP"] is not None else "—"),
            ui_helpers.kpi_tile("FIP", f"{line['FIP']:.2f}" if line["FIP"] is not None else "—"),
            ui_helpers.kpi_tile("Strike %", f"{line['Strike %']:.1f}%" if line["Strike %"] is not None else "—"),
            class_="gbo-kpi-row",
        ), title="Pitching", right=game_season_label)

    def _pitching_tab(p, bullpen, pitches, summ, n_bullpens, game_pitches, game_season_label, game_pitching_extras=(0, 0, 0)):
        if not p.is_pitcher and not pitches and not game_pitches:
            return ui_helpers.card(ui_helpers.empty_state("Not flagged as a pitcher. An administrator can mark him as a pitcher in Player setup."))

        sections = []

        # -- Results (Sept 2026, Ryker: "ERA, FIP, some rapsodo data,
        # number of total pitches, more results stats for now ... then
        # maybe add in stuff+, location+, command+ etc" -- traditional
        # game-outcome stats headline this tab; team-relative grades
        # are deferred to a later pass, same call as the Pitching Staff
        # Leaderboard's glossary makes for those). Scoped to
        # game_season_label (the page's season_picker selection, or
        # current season by default) -- same game_pitches already
        # computed in body() for the hero card's game-outings VELO/SPIN,
        # so this is season-accurate for free and never double-queries.
        if game_pitches:
            extra_runs, extra_outs, extra_unearned = game_pitching_extras
            line = compute_pitching_line(game_pitches, extra_earned_runs=extra_runs, extra_outs=extra_outs, extra_unearned_runs=extra_unearned)
            results_kpis = ui.div(
                ui_helpers.kpi_tile("IP", line["IP"]),
                ui_helpers.kpi_tile("Pitches", line["Pitches"]),
                ui_helpers.kpi_tile("K", line["K"]),
                ui_helpers.kpi_tile("BB", line["BB"]),
                ui_helpers.kpi_tile("ERA", f"{line['ERA']:.2f}" if line["ERA"] is not None else "—"),
                ui_helpers.kpi_tile("WHIP", f"{line['WHIP']:.2f}" if line["WHIP"] is not None else "—"),
                ui_helpers.kpi_tile("FIP", f"{line['FIP']:.2f}" if line["FIP"] is not None else "—"),
                ui_helpers.kpi_tile("Strike %", f"{line['Strike %']:.1f}%" if line["Strike %"] is not None else "—"),
                class_="gbo-kpi-row",
            )
            sections.append(ui_helpers.card(results_kpis, title="Results", right=game_season_label))
        else:
            sections.append(ui_helpers.card(ui_helpers.empty_state(f"No game pitches logged for {game_season_label} yet.")))

        # -- Latest bullpen session (Rapsodo, unchanged from before --
        # kept as a secondary section per Ryker's "some rapsodo data",
        # not replaced) --
        if pitches:
            rows = pitch_type_summary(pitches)
            cols = list(rows[0].keys()) if rows else []
            table = ui.tags.table(ui.tags.thead(ui.tags.tr(*[ui.tags.th(c, class_="text-end" if i else "") for i, c in enumerate(cols)])),
                                  ui.tags.tbody(*[ui.tags.tr(*[ui.tags.td(_fmt(r.get(c)), class_=("text-end gbo-num" if i else ""), style=("font-family:var(--gbo-mono);" if i else "")) for i, c in enumerate(cols)]) for r in rows]), class_="table")
            sections.append(ui.div(
                ui.div(ui_helpers.kpi_tile("Sessions", n_bullpens), ui_helpers.kpi_tile("Pitches (latest)", summ["total_pitches"]), ui_helpers.kpi_tile("Avg velo", f"{summ['avg_velocity']:.1f}" if summ["avg_velocity"] else "—", unit="mph"), ui_helpers.kpi_tile("Max velo", f"{summ['max_velocity']:.1f}" if summ["max_velocity"] else "—", unit="mph"), ui_helpers.kpi_tile("Avg spin", f"{summ['avg_spin_rate']:,.0f}" if summ["avg_spin_rate"] else "—", unit="rpm"), class_="gbo-kpi-row", style="margin-top:16px;"),
                ui_helpers.card(ui.div(table, class_="table-responsive"), ui.div(_bullpen_btn("go_bullpen2", "Open bullpen dashboard for charts"), style="margin-top:12px;"), title="Latest bullpen session by pitch type", right=bullpen.session_date.strftime("%b %d, %Y")),
            ))
        elif not game_pitches:
            # Neither game nor bullpen pitching data at all -- covered by
            # the is_pitcher guard above for non-pitchers, but a flagged
            # pitcher with zero of both still needs a plain explanation.
            sections.append(ui_helpers.card(ui_helpers.empty_state("No Rapsodo bullpen imported yet. Import a session from Import Rapsodo and it will show here.")))

        return ui.div(*sections)

    def _dev_tab(goals):
        if not goals:
            return ui_helpers.card(ui_helpers.empty_state("No development goals yet. Coaches add them from the IDP page, tied to the assessment that motivated them."), title="Development plan")
        rows = []
        for g in goals:
            rows.append(ui.div(
                ui.div(ui.tags.b(g.description), ui.div(" · ".join(x for x in [g.category.category_name if g.category else None, f"target {g.target_value}" if g.target_value is not None else None, f"by {g.target_date.strftime('%b %d, %Y')}" if g.target_date else None] if x), style="color:var(--gbo-text-muted); font-size:.8rem;")),
                ui_helpers.status_chip("neutral", g.status.status_name if g.status else "Open"), class_="gbo-li"))
        return ui_helpers.card(*rows, title="Development plan", right=f"{len(goals)} goals")


def _fmt(v):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.1f}" if abs(v) < 1000 else f"{v:,.0f}"
    return str(v)
