"""
GBO -- My Bullpens module (Player role only).

Direct port of pages/player_bullpens.py -- read-only view of the
player's own bullpen sessions: a type-adaptive per-session summary
(pitch count/velocity/movement/execution, depending on bullpen type),
shared charts, pitch video, plus (for sessions with imported Rapsodo
data) an inline "Bullpen Dashboard" section reusing the same rendering
as the future coach-facing standalone page -- see
bullpen_dashboard_display.py's module docstring for the shared-module
rationale. (Named "display", not "render", specifically so it can't
collide on import with the repo root's own bullpen_dashboard_render.py
-- see that module's docstring for why the name has to differ, not just
live in a different directory.)

Charts here (movement/release-point/velocity-by-type bar, all fixed
dark theme, no on_select handling in the original) render as static
PNGs via chart_helpers.fig_to_img, same technique used throughout this
migration for decorative Plotly output.

Per-session accordions and per-session video pickers use dynamic,
session-scoped input/output IDs, same lazy-registration idiom as
player_hitting.py/training_routines.py elsewhere in this migration.

Sept 2026 addition: the inline "Bullpen Dashboard" section's View
picker now also lists a pitcher's command-tracking-only sessions (no
Rapsodo data at all -- logged by hand
instead), reusing the new command_dashboard_display.py the same way
this section already reuses bullpen_dashboard_display.py. Previously a
pitcher with zero Rapsodo sessions never saw this section at all, even
with command-tracked bullpens on record -- see bp_dashboard_body's own
docstring for the gating details.

Dec 2026: the page is tabs now. Overview, Video, Compare and Progress come
from bullpen_hub_display.py (shared with the Bullpen Dashboard); everything
described above is the "Sessions" tab.

Jan 2027: "Log a bullpen" lets a pitcher enter his own (bullpen_log_display.py,
shared with Bullpen Tracking). He can only log in his own bullpens, and not in
one a coach already charted (services/bullpen_log.can_log).
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from shiny import module, ui, render, reactive, req
import plotly.graph_objects as go
from sqlalchemy.orm import joinedload

from database import get_session
from models import Player, User, BullpenSession, BullpenType, RapsodoPitch, CommandPitch, BullpenPitch, Assessment, AssessmentResult, Video
from services import bullpen_log
from services.bullpen_video import logged_pitches, tracked_pitches, video_by_date
from services.drive_video_service import session_clips
from video_helpers import render_session_clips, render_video_by_date, render_video_clip

import ui_helpers
import chart_helpers
import bullpen_dashboard_display
import bullpen_hub_display
import bullpen_log_display
import command_dashboard_display
import bullpen_chart_helpers
from bullpen_chart_helpers import (
    PITCH_TYPE_COLORS, ZONE_SIDE_BOUNDS, ZONE_HEIGHT_BOUNDS, BURY_HEIGHT_THRESHOLD,
    FULL_ZONE_SIDE, FULL_ZONE_HEIGHT,
    render_strike_zone_plot as _render_strike_zone_plot,
    render_scatter_with_averages as _render_scatter_with_averages,
)

LOG_DAYS = 30   # how far back a pitcher can go to log or fix a bullpen


def _today():
    return datetime.now(ZoneInfo("America/Chicago")).date()   # the server runs on UTC


# PITCH_TYPE_COLORS / zone-boundary constants and the strike-zone/
# scatter chart builders: shared with bullpen_tracking.py, see
# bullpen_chart_helpers.py.


def _compute_actual_zone(plate_side_ft, plate_height_ft):
    if plate_height_ft < BURY_HEIGHT_THRESHOLD:
        return 0
    if plate_side_ft < ZONE_SIDE_BOUNDS[0]:
        col = 0
    elif plate_side_ft > ZONE_SIDE_BOUNDS[1]:
        col = 2
    else:
        col = 1
    if plate_height_ft > ZONE_HEIGHT_BOUNDS[1]:
        row = 0
    elif plate_height_ft < ZONE_HEIGHT_BOUNDS[0]:
        row = 2
    else:
        row = 1
    return row * 3 + col + 1


def _summarize(b):
    s_linked = 0
    s_hits = 0
    s_hits_by_type = {}
    s_counts_by_type = {}
    s_velos_by_type = {}
    s_movement_by_type = {}
    for p in b.pitches:
        pt_name = p.pitch_type.type_name if p.pitch_type else "—"
        s_counts_by_type[pt_name] = s_counts_by_type.get(pt_name, 0) + 1
        if p.linked_assessment:
            s_linked += 1
            results = {r.test_type.test_name: float(r.value) for r in p.linked_assessment.results}
            plate_side = results.get("Plate Side")
            plate_height = results.get("Plate Height")
            if plate_side is not None and plate_height is not None:
                a_zone = _compute_actual_zone(plate_side, plate_height)
                if a_zone == p.target_zone:
                    s_hits += 1
                    s_hits_by_type[pt_name] = s_hits_by_type.get(pt_name, 0) + 1
            v = results.get("Velocity")
            if v is not None:
                s_velos_by_type.setdefault(pt_name, []).append(v)
            s_movement_by_type.setdefault(pt_name, []).append(results)
    return {
        "linked": s_linked, "hits": s_hits, "hits_by_type": s_hits_by_type,
        "counts_by_type": s_counts_by_type, "velos_by_type": s_velos_by_type,
        "movement_by_type": s_movement_by_type, "total_pitches": len(b.pitches),
    }


@module.ui
def player_bullpens_ui():
    return ui.div(
        ui_helpers.page_header("My Bullpens"),
        ui.output_ui("my_tabs"),
        ui_helpers.page_footer(),
    )


@module.server
def player_bullpens_server(input, output, session, app_state):
    _refresh_tick = reactive.Value(0)
    _registered_video_outputs = set()
    _registered_chart_outputs = set()
    # bullpen_ids whose per-session charts have been explicitly requested
    # via that session's "Show charts" button -- see _register_chart_
    # section below. Every chart in every session's accordion panel used
    # to render unconditionally on every page load, even panels that were
    # never expanded (Shiny still builds all panel content up front
    # regardless of collapsed/expanded state); a player with several
    # data-heavy sessions could mean dozens of kaleido chart renders on
    # one page load. Same "gate behind an explicit click" fix already
    # applied to Bullpen Dashboard for the same reason.
    _charts_shown = reactive.Value(frozenset())
    # Shared cache for chart_helpers.render_chart_async -- see that
    # function's docstring for the "Loading chart..." two-tick mechanism.
    # One cache shared by every session's chart outputs is fine (see the
    # docstring's note on the harmless extra-churn tradeoff).
    _chart_cache = reactive.Value({})

    def _my_player(db):
        me = db.query(User).filter(User.user_id == app_state.user_id()).first()
        if me is None or me.player_id is None:
            return None
        return db.query(Player).filter(Player.player_id == me.player_id).first()

    def _get_bullpen_dashboard_target(input):
        """Resolves the "View" picker (defined by _bp_dashboard_body
        below) into a bullpen_dashboard_display target dict -- req()s on
        the view choice itself so both of bullpen_dashboard_display's
        registered outputs simply render nothing until a view is picked
        (same "not applicable yet" contract as its docstring).

        Sept 2026: the View list now also includes command-tracking-only
        sessions (see _bp_dashboard_body below), so a specific-session
        choice only resolves to a Rapsodo target when that session
        actually has Rapsodo data -- otherwise this returns None and
        _get_command_dashboard_target below is what actually resolves,
        so the Rapsodo display never has to handle a session with zero
        RapsodoPitch rows."""
        req("bp_view_choice" in input)
        db = get_session()
        try:
            my_player = _my_player(db)
            if my_player is None:
                return None
            choice = input.bp_view_choice()
            if choice == "__all__":
                rapsodo_bullpen_ids = [
                    row[0] for row in
                    db.query(RapsodoPitch.bullpen_id).filter(RapsodoPitch.player_id == my_player.player_id,
                                                  RapsodoPitch.bullpen_id.isnot(None)).distinct().all()  # game-linked Rapsodo has no bullpen (Oct 2026 fix)
                ]
                return {"kind": "combined", "player": my_player, "bullpen_ids": rapsodo_bullpen_ids}
            bullpen_id = int(choice)
            has_rapsodo = db.query(RapsodoPitch.bullpen_id).filter(RapsodoPitch.bullpen_id == bullpen_id).first() is not None
            if not has_rapsodo:
                return None
            return {"kind": "session", "bullpen_id": bullpen_id}
        finally:
            db.close()

    def _get_command_dashboard_target(input):
        """Command Tracking counterpart to _get_bullpen_dashboard_target
        above (Sept 2026 addition) -- no "__all__"/combined option yet,
        same not-yet call as the coach-facing Bullpen Dashboard page
        (shiny_app/modules/bullpen_dashboard.py's own
        _get_command_session_target): Overall/combined stays
        Rapsodo-only for now, revisit once there's more fall-ball
        command data to look at."""
        req("bp_view_choice" in input)
        choice = input.bp_view_choice()
        if choice == "__all__":
            return None
        bullpen_id = int(choice)
        db = get_session()
        try:
            has_command = db.query(CommandPitch.bullpen_id).filter(CommandPitch.bullpen_id == bullpen_id).first() is not None
        finally:
            db.close()
        if not has_command:
            return None
        return {"kind": "session", "bullpen_id": bullpen_id}

    _bp_dashboard_fragment = bullpen_dashboard_display.register_bullpen_dashboard(
        input, output, session, "bp", _get_bullpen_dashboard_target,
    )
    _bp_command_fragment = command_dashboard_display.register_command_dashboard(
        input, output, session, "bp_command", _get_command_dashboard_target,
    )

    @render.ui
    def bp_dashboard_body():
        """View picker for the inline Bullpen Dashboard section -- a
        separate render.ui block from _get_bullpen_dashboard_target's
        consumers (bullpen_dashboard_display's own registered outputs),
        same ordering-hazard-safe split as everywhere else.

        Sept 2026: widened from Rapsodo-only to also list
        command-tracking-only sessions (a bullpen never thrown on
        Rapsodo, logged by hand instead)
        -- previously this whole section, and the pitcher, simply never
        appeared here if they had no Rapsodo data at all, even with
        command-tracked bullpens on record. "All Sessions (Combined)"
        stays Rapsodo-only (only offered when there's at least one
        Rapsodo session) -- see _get_command_dashboard_target's
        docstring for why a combined command view is a deliberate
        not-yet."""
        _refresh_tick()
        if not app_state.is_authenticated() or app_state.role_name() != "Player":
            return None
        db = get_session()
        try:
            my_player = _my_player(db)
            if my_player is None or not my_player.is_pitcher:
                return None
            sessions = (
                db.query(BullpenSession)
                .options(joinedload(BullpenSession.bullpen_type))
                .filter(BullpenSession.player_id == my_player.player_id)
                .order_by(BullpenSession.session_date.desc())
                .all()
            )
            rapsodo_bullpen_ids = {
                row[0] for row in
                db.query(RapsodoPitch.bullpen_id).filter(RapsodoPitch.player_id == my_player.player_id,
                                                  RapsodoPitch.bullpen_id.isnot(None)).distinct().all()  # game-linked Rapsodo has no bullpen (Oct 2026 fix)
            }
            # CommandPitch has no player_id of its own (ownership comes
            # through BullpenSession.player_id, same reason
            # bullpen_log.py queries this way) -- scope by this
            # player's own session ids instead of a direct player filter.
            my_session_ids = [b.bullpen_id for b in sessions]
            command_bullpen_ids = {
                row[0] for row in
                db.query(CommandPitch.bullpen_id).filter(CommandPitch.bullpen_id.in_(my_session_ids)).distinct().all()
            } if my_session_ids else set()
            tracked_bullpen_ids = rapsodo_bullpen_ids | command_bullpen_ids
            if not tracked_bullpen_ids:
                return None
            tracked_sessions = [b for b in sessions if b.bullpen_id in tracked_bullpen_ids]

            choices = {}
            if rapsodo_bullpen_ids:
                choices["__all__"] = "All Sessions (Combined)"
            for b in tracked_sessions:
                type_label = b.bullpen_type.type_name if b.bullpen_type else "—"
                choices[str(b.bullpen_id)] = f"{b.session_date.strftime('%Y-%m-%d (%a)')} — {type_label}"

            return ui.div(
                ui.h5("Bullpen Dashboard", class_="gbo-section-title"),
                ui.p(
                    "Pick a specific session for its full pitch-type summary, filters, and charts, "
                    "or its spot scores and command chart if it was logged by hand -- "
                    "or view every Rapsodo session combined.",
                    class_="text-muted small",
                ),
                ui.input_select("bp_view_choice", "View", choices=choices),
                _bp_dashboard_fragment,
                _bp_command_fragment,
                ui.hr(),
            )
        finally:
            db.close()

    # --- Tabs shared with the coaches' Bullpen Dashboard (Dec 2026) ---
    @reactive.calc
    def _my_pitcher_id():
        if not app_state.is_authenticated() or app_state.role_name() != "Player":
            return None
        db = get_session()
        try:
            my_player = _my_player(db)
            return my_player.player_id if my_player is not None and my_player.is_pitcher else None
        finally:
            db.close()

    _hub = bullpen_hub_display.register_bullpen_hub(input, output, session, app_state, _my_pitcher_id)

    # --- Log a bullpen (Jan 2027) ---
    _log_id = reactive.Value(None)
    _log_sessions = reactive.Value(0)   # the list of bullpens changed
    _unseen = reactive.Value(False)     # something was logged since the other tabs loaded

    @reactive.calc
    def _log_open_id():
        """The bullpen he opened, if it's his and he can log in it."""
        player_id, bullpen_id = _my_pitcher_id(), _log_id()
        if player_id is None or bullpen_id is None:
            return None
        db = get_session()
        try:
            b = db.query(BullpenSession).filter(BullpenSession.bullpen_id == bullpen_id).first()
            return bullpen_id if bullpen_log.can_log(db, b, app_state.user_id(), False, player_id) else None
        finally:
            db.close()

    _log = bullpen_log_display.register_bullpen_log(input, output, session, app_state, _log_open_id, get_own_player_id=_my_pitcher_id,
                                                    on_change=lambda: _unseen.set(True), on_finish=lambda bid: _show_report(bid))

    def _show_report(bullpen_id):
        _unseen.set(True)   # the tab change below reloads Overview
        _hub["open_report"](bullpen_id)
        ui.update_navs("my_tab", selected="overview")

    @render.ui
    def log_pick_section():
        _log_sessions()
        player_id = _my_pitcher_id()
        if player_id is None:
            return None
        today = _today()
        db = get_session()
        try:
            mine = bullpen_log.own_open_bullpens(db, player_id, app_state.user_id(), today - timedelta(days=LOG_DAYS))
            choices = {"": "Start a new bullpen"} | {
                str(b.bullpen_id): f"{b.session_date.strftime('%b %-d')} · {b.bullpen_type.type_name if b.bullpen_type else 'Bullpen'}" for b in mine}
            with reactive.isolate():
                now = str(_log_id() or "")
            # Today's bullpen may already exist (made by a coach or from video), so open it instead of starting a second one.
            today_id = next((str(b.bullpen_id) for b in mine if b.session_date == today), "")
            return ui.input_select("log_pick", "Bullpen", choices=choices, selected=now if now in choices and now else today_id)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.log_pick)
    def _pick_log():
        _log_id.set(int(input.log_pick()) if input.log_pick() else None)

    @render.ui
    def log_new_form():
        if _my_pitcher_id() is None or "log_pick" not in input or input.log_pick():
            return None
        db = get_session()
        try:
            types = db.query(BullpenType).order_by(BullpenType.display_order).all()
            today = _today()
            return ui.div(
                ui.input_select("log_type", "Bullpen type", choices={str(t.bullpen_type_id): t.type_name for t in types}),
                ui.input_date("log_date", "Date", value=today, min=today - timedelta(days=LOG_DAYS), max=today),
                ui.input_text("log_focus", "Focus (optional)"),
                ui.input_action_button("log_start", "Start bullpen", class_="btn-primary"),
            )
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.log_start)
    def _start_log():
        player_id, day = _my_pitcher_id(), input.log_date()
        if player_id is None or input.log_pick():
            return
        if day is None or not _today() - timedelta(days=LOG_DAYS) <= day <= _today():
            ui.notification_show(f"Pick a date in the last {LOG_DAYS} days.", type="warning", duration=6)
            return
        db = get_session()
        try:
            new_id = bullpen_log.start_own_bullpen(db, player_id, app_state.user_id(), int(input.log_type()), day, input.log_focus())
        finally:
            db.close()
        _log_id.set(new_id)
        _unseen.set(True)
        _log_sessions.set(_log_sessions() + 1)

    @render.ui
    def log_remove_section():
        bullpen_id = _log_open_id()
        if bullpen_id is None or _log["pitches"]():
            return None
        db = get_session()
        try:
            b = db.query(BullpenSession).filter(BullpenSession.bullpen_id == bullpen_id).first()
            if not bullpen_log.can_remove_own(db, b, app_state.user_id()):
                return None
        finally:
            db.close()
        return ui.input_action_button("log_remove", "Remove this empty bullpen", class_="btn-outline-secondary btn-sm mt-3")

    @reactive.effect
    @reactive.event(input.log_remove)
    def _remove_log():
        bullpen_id = _log_open_id()
        if bullpen_id is None:
            return
        db = get_session()
        try:
            b = db.query(BullpenSession).filter(BullpenSession.bullpen_id == bullpen_id).first()
            if not bullpen_log.can_remove_own(db, b, app_state.user_id()):
                return
            db.delete(b)
            db.commit()
        finally:
            db.close()
        _log_id.set(None)
        _unseen.set(True)
        _log_sessions.set(_log_sessions() + 1)

    @reactive.effect
    @reactive.event(input.my_tab)
    def _show_what_was_logged():
        if input.my_tab() != "log" and _unseen():
            _unseen.set(False)
            _hub["refresh"]()
            _refresh_tick.set(_refresh_tick() + 1)

    @render.ui
    def my_tabs():
        if _my_pitcher_id() is None:
            return ui.output_ui("body")   # says why there's nothing to show
        return ui.navset_tab(
            ui.nav_panel("Overview", ui.div(_hub["overview"], class_="mt-3"), value="overview"),
            ui.nav_panel("Log a bullpen", ui.div(ui.output_ui("log_pick_section"), ui.output_ui("log_new_form"), _log["entry"], _log["summary"],
                                                 _log["log"], ui.output_ui("log_remove_section"), class_="mt-3"), value="log"),
            ui.nav_panel("Video", ui.div(_hub["video"], class_="mt-3"), value="video"),
            ui.nav_panel("Compare", ui.div(_hub["compare"], class_="mt-3"), value="compare"),
            ui.nav_panel("Progress", ui.div(_hub["progress"], class_="mt-3"), value="progress"),
            ui.nav_panel("Sessions", ui.div(ui.output_ui("body"), class_="mt-3"), value="sessions"),
            id="my_tab",
        )

    @render.ui
    def body():
        _refresh_tick()
        if not app_state.is_authenticated():
            return None
        if app_state.role_name() != "Player":
            return ui.p("This page is only available to Player accounts.", class_="text-danger")

        db = get_session()
        try:
            my_player = _my_player(db)
            if my_player is None:
                return ui.p("Your player profile isn't linked yet. Check with an administrator.", class_="text-muted")
            if not my_player.is_pitcher:
                return ui.p("This page is only available to pitchers -- see My Hitting instead.", class_="text-danger")

            sessions = (
                db.query(BullpenSession)
                .options(
                    joinedload(BullpenSession.bullpen_type),
                    # Was just joinedload(BullpenSession.pitches) -- pitches
                    # loaded eagerly, but nothing about them did (pitch_type,
                    # linked_assessment, that assessment's results, each
                    # result's test_type). _summarize() below touches every
                    # one of those per pitch, so with those left as lazy
                    # relationships, a page with several sessions of several
                    # pitches each fired 100+ individual queries -- the same
                    # N+1 pattern bucket_system.py had (see that fix's
                    # commit). Chaining joinedload all the way down collapses
                    # this back to a small constant number of queries.
                    joinedload(BullpenSession.pitches).joinedload(BullpenPitch.pitch_type),
                    joinedload(BullpenSession.pitches).joinedload(BullpenPitch.linked_assessment)
                    .joinedload(Assessment.results).joinedload(AssessmentResult.test_type),
                )
                .filter(BullpenSession.player_id == my_player.player_id)
                .order_by(BullpenSession.session_date.desc())
                .all()
            )
            # Video from days with no session (Dec 2026) -- same-day clips
            # already show under their session below.
            session_days = {b.session_date for b in sessions}
            loose = [(d, clips) for d, clips in video_by_date(db, my_player.player_id) if d not in session_days]
            loose_video = ui.div(ui.h5("Video without a session", class_="gbo-section-title mt-4"),
                                 render_video_by_date(loose)) if loose else None
            if not sessions:
                return loose_video or ui_helpers.empty_state("No bullpen sessions recorded yet.")

            # Precompute every session's summary once -- previously
            # _summarize(b) ran once for a session as "current" AND again
            # as "previous" whenever a later (older) same-bullpen_type
            # session needed it for its delta, doubling that work for any
            # session with a same-type predecessor.
            summaries_by_id = {b.bullpen_id: _summarize(b) for b in sessions}

            # Aug 2026 addition: general (Video Import) clips for this
            # player, grouped by recorded_date -- Ryker's call: match
            # purely by same player + same date, no explicit per-clip
            # linking step. One query for every session on this page
            # (not one per session in the loop below), same "avoid N+1"
            # discipline as summaries_by_id just above -- there's only
            # ever one player here (my_player), so this is a single
            # query regardless of how many sessions/clips exist.
            # KNOWN TRADEOFF (flagged per that decision, not a bug):
            # Video Import clips aren't tagged by activity type, so a
            # same-day clip from something other than this bullpen (a BP
            # round, side work) would also show up here -- there's no way
            # to tell those apart from just player+date.
            videos_by_date = {}
            for v in db.query(Video).filter(Video.player_id == my_player.player_id).all():
                # Clips attached to a session show under that session below.
                if v.recorded_date and v.bullpen_id is None:
                    videos_by_date.setdefault(v.recorded_date, []).append(v)

            clips_by_session = session_clips(db, [b.bullpen_id for b in sessions])
            logged = logged_pitches(db, [b.bullpen_id for b in sessions])
            tracked = tracked_pitches(db, [b.bullpen_id for b in sessions])

            hand_logged = {}
            for p in (db.query(CommandPitch).options(joinedload(CommandPitch.pitch_type), joinedload(CommandPitch.bullpen).joinedload(BullpenSession.player))
                      .filter(CommandPitch.bullpen_id.in_([b.bullpen_id for b in sessions])).order_by(CommandPitch.pitch_number)):
                hand_logged.setdefault(p.bullpen_id, []).append(p)

            sections = [ui.output_ui("bp_dashboard_body")]

            panels = []
            for idx, b in enumerate(sessions):
                bp_type_name = b.bullpen_type.type_name if b.bullpen_type else "—"
                date_label = b.session_date.strftime("%Y-%m-%d (%a)")
                panel_children = []
                if b.overall_notes:
                    panel_children.append(ui.p(b.overall_notes, class_="text-muted small"))

                # --- General video (Video Import clips, same-day match) ---
                # Deliberately OUTSIDE the has-pitches if/else below --
                # this was originally nested inside the "has pitches"
                # branch and silently never rendered for any session
                # with 0 logged/linked pitches (exactly the case for a
                # session whose only data source is a same-day Video
                # Import clip, e.g. a bullpen thrown but not yet
                # Rapsodo-imported). Video shouldn't depend on pitch
                # data existing at all.
                if b.video_url:
                    panel_children.append(ui.p(ui.strong("Session video"), class_="mb-1"))
                    panel_children.append(render_video_clip(b.video_url, height="320"))
                attached = render_session_clips(clips_by_session.get(b.bullpen_id, []), b.video_url, logged=logged, tracked=tracked)
                if attached is not None:
                    panel_children.append(attached)
                session_videos = videos_by_date.get(b.session_date, [])
                if session_videos:
                    panel_children.append(ui.p(ui.strong(f"Video ({len(session_videos)} clip{'s' if len(session_videos) != 1 else ''} from this date)")))
                    for v in session_videos:
                        if v.description:
                            panel_children.append(ui.p(v.description, class_="text-muted small mb-1"))
                        panel_children.append(render_video_clip(v.video_url))
                    panel_children.append(ui.p(
                        "Matched by date, not tied to this specific session -- if this looks like it's from "
                        "something else recorded the same day, that's why.",
                        class_="text-muted small mt-1",
                    ))

                panel_children.append(bullpen_log_display.summary_ui(hand_logged.get(b.bullpen_id, []), title="Logged pitches"))

                if not b.pitches and b.bullpen_id in hand_logged:
                    pass   # the summary just above is this bullpen
                elif not b.pitches:
                    panel_children.append(ui.p("No pitches recorded for this session.", class_="text-muted small"))
                else:
                    current = summaries_by_id[b.bullpen_id]
                    hits = current["hits"]
                    linked_count = current["linked"]
                    counts_by_type = current["counts_by_type"]
                    hits_by_type = current["hits_by_type"]
                    velos_by_type = current["velos_by_type"]
                    movement_by_type = current["movement_by_type"]

                    previous_session = next((sessions[j] for j in range(idx + 1, len(sessions)) if sessions[j].bullpen_type_id == b.bullpen_type_id), None)
                    prev_summary = summaries_by_id[previous_session.bullpen_id] if previous_session else None
                    prev_date_label = previous_session.session_date.strftime("%Y-%m-%d (%a)") if previous_session else None

                    panel_children.append(ui.p(ui.strong("Summary")))
                    if bp_type_name == "Velocity":
                        all_velos = [v for vs in velos_by_type.values() for v in vs]
                        if not all_velos:
                            panel_children.append(ui.p("No velocity data linked yet for this session.", class_="text-muted small"))
                        else:
                            avg_velo = sum(all_velos) / len(all_velos)
                            max_velo = max(all_velos)
                            avg_delta_str = max_delta_str = None
                            if prev_summary and prev_summary["velos_by_type"]:
                                prev_all = [v for vs in prev_summary["velos_by_type"].values() for v in vs]
                                if prev_all:
                                    avg_delta_str = f"{avg_velo - (sum(prev_all) / len(prev_all)):+.1f} vs {prev_date_label}"
                                    max_delta_str = f"{max_velo - max(prev_all):+.1f} vs {prev_date_label}"
                            panel_children.append(ui_helpers.render_kpi_cards([
                                {"label": "Max velocity", "value": f"{max_velo:.1f} mph", "delta": max_delta_str, "delta_positive": True},
                                {"label": "Average velocity", "value": f"{avg_velo:.1f} mph", "delta": avg_delta_str, "delta_positive": True},
                            ]))
                            by_type_lines = [f"{pt}: avg {sum(vs)/len(vs):.1f} mph, max {max(vs):.1f} mph" for pt, vs in velos_by_type.items()]
                            panel_children.append(ui.p(" · ".join(by_type_lines)))
                    elif bp_type_name == "Pitch Design":
                        if not movement_by_type:
                            panel_children.append(ui.p("No movement data linked yet for this session.", class_="text-muted small"))
                        else:
                            def _avg_of(entries, key):
                                vals = [e[key] for e in entries if key in e]
                                return round(sum(vals) / len(vals), 1) if vals else None

                            summary_rows = []
                            for pt, entries in movement_by_type.items():
                                row = {"Pitch Type": pt, "Count": len(entries)}
                                prev_entries = prev_summary["movement_by_type"].get(pt) if prev_summary else None
                                for label, key in [
                                    ("Avg Spin Rate (rpm)", "Spin Rate"),
                                    ("Avg Horizontal Break (in)", "Horizontal Break"),
                                    ("Avg Induced Vert. Break (in)", "Induced Vertical Break"),
                                ]:
                                    cur_avg = _avg_of(entries, key)
                                    row[label] = cur_avg if cur_avg is not None else "—"
                                    if cur_avg is not None and prev_entries:
                                        prev_avg = _avg_of(prev_entries, key)
                                        if prev_avg is not None:
                                            row[f"{label} vs last"] = f"{round(cur_avg - prev_avg, 1):+.1f}"
                                summary_rows.append(row)
                            panel_children.append(ui_helpers.render_dict_table(summary_rows))
                            if previous_session:
                                panel_children.append(ui.p(f'"vs last" compares to the previous {bp_type_name} session on {prev_date_label}.', class_="text-muted small"))
                    elif bp_type_name == "Command":
                        if linked_count == 0:
                            panel_children.append(ui.p("No pitches linked to Rapsodo data yet for this session.", class_="text-muted small"))
                        else:
                            pct = round(100 * hits / linked_count)
                            delta_str = None
                            if prev_summary and prev_summary["linked"] > 0:
                                prev_pct = round(100 * prev_summary["hits"] / prev_summary["linked"])
                                delta_str = f"{pct - prev_pct:+d} pts vs {prev_date_label}"
                            panel_children.append(ui_helpers.render_kpi_cards([
                                {"label": "Overall execution", "value": f"{hits}/{linked_count} ({pct}%)", "delta": delta_str, "delta_positive": (delta_str is not None and not delta_str.startswith("-"))},
                            ]))
                            by_type_lines = [f"{pt}: {hits_by_type.get(pt, 0)}/{count}" for pt, count in counts_by_type.items()]
                            panel_children.append(ui.p(" · ".join(by_type_lines)))
                    else:
                        delta = len(b.pitches) - prev_summary["total_pitches"] if prev_summary else None
                        panel_children.append(ui_helpers.render_kpi_cards([
                            {"label": "Total pitches", "value": str(len(b.pitches)), "delta": (f"{delta:+d} vs {prev_date_label}" if delta is not None else None), "delta_positive": (delta is not None and delta >= 0)},
                        ]))
                        by_type_lines = [f"{pt}: {count}" for pt, count in counts_by_type.items()]
                        panel_children.append(ui.p(" · ".join(by_type_lines)))

                    # --- Charts (gated behind "Show charts" -- see
                    # _register_chart_section below) ---
                    movement_data = current["movement_by_type"]
                    has_movement = any("Horizontal Break" in e and "Induced Vertical Break" in e for entries in movement_data.values() for e in entries)
                    has_release = any("Release Side" in e and "Release Height" in e for entries in movement_data.values() for e in entries)
                    has_location = any("Plate Side" in e and "Plate Height" in e for entries in movement_data.values() for e in entries)
                    has_velocity = any(vs for vs in current["velos_by_type"].values())

                    if has_movement or has_release or has_location or has_velocity:
                        panel_children.append(ui.p(ui.strong("Charts")))
                        panel_children.append(ui.output_ui(f"bp_charts_section_{b.bullpen_id}"))
                        _register_chart_section(
                            b.bullpen_id, movement_data, current["velos_by_type"],
                            has_movement, has_release, has_location, has_velocity,
                        )

                    # --- Pitch video ---
                    video_pitches = [p for p in b.pitches if p.video_url]
                    if video_pitches:
                        video_key = f"bp_video_choice_{b.bullpen_id}"
                        choices = {
                            str(p.bullpen_pitch_id): f"Pitch #{p.pitch_number}" + (f" ({p.pitch_type.type_name})" if p.pitch_type else "")
                            for p in video_pitches
                        }
                        panel_children.append(ui.p(ui.strong(f"Pitch video ({len(video_pitches)} of {len(b.pitches)} pitches)")))
                        panel_children.append(ui.input_select(video_key, "Watch", choices=choices))
                        panel_children.append(ui.output_ui(f"video_player_{b.bullpen_id}"))
                        _register_video_player(b.bullpen_id, video_key, video_pitches)

                panels.append(ui.accordion_panel(f"{date_label} — {bp_type_name} ({max(len(b.pitches), len(hand_logged.get(b.bullpen_id, [])))} pitches)", ui.div(*panel_children)))

            sections.append(ui.accordion(*panels, open=False, id=None))
            if loose_video is not None:
                sections.append(loose_video)

            return ui.div(*sections)
        finally:
            db.close()

    def _register_chart_section(bullpen_id, movement_data, velos_by_type, has_movement, has_release, has_location, has_velocity):
        """Registers this session's "Show charts" gate exactly once (per
        bullpen_id, same dedup-guard idiom as _register_video_player
        below) -- chart data is captured in the closure at first
        registration, same accepted staleness tradeoff _register_video_player
        already has for pitches_by_id (this session's pitches don't change
        after import, so it's a non-issue in practice)."""
        gate_output_id = f"bp_charts_section_{bullpen_id}"
        if gate_output_id in _registered_chart_outputs:
            return
        _registered_chart_outputs.add(gate_output_id)
        show_charts_key = f"bp_show_charts_{bullpen_id}"
        location_output_id = f"bp_chart_location_{bullpen_id}"
        movement_output_id = f"bp_chart_movement_{bullpen_id}"
        release_output_id = f"bp_chart_release_{bullpen_id}"
        velocity_output_id = f"bp_chart_velocity_{bullpen_id}"

        @output(id=gate_output_id)
        @render.ui
        def _charts_gate():
            """Cheap orchestration only (no chart rendering here) --
            either the "Show charts" button, or a placeholder per
            applicable chart type, each its own output (registered
            below) so they stream in individually instead of this one
            output blocking until every chart in the session is done.
            Same fix as bullpen_dashboard_display.py's chart outputs,
            for the same "~30 seconds with nothing visible" complaint."""
            if bullpen_id not in _charts_shown():
                return ui.input_action_button(show_charts_key, "Show charts", class_="btn-outline-secondary mt-2")
            children = []
            if has_location:
                children.append(ui.output_ui(location_output_id))
            children.append(ui.p("Bold labeled markers are the average per pitch type; smaller dots are individual pitches.", class_="text-muted small"))
            if has_movement:
                children.append(ui.output_ui(movement_output_id))
            if has_release:
                children.append(ui.output_ui(release_output_id))
            if has_velocity:
                children.append(ui.output_ui(velocity_output_id))
            return ui.div(*children)

        @reactive.effect
        @reactive.event(input[show_charts_key])
        def _on_show_charts():
            _charts_shown.set(_charts_shown() | {bullpen_id})

        if has_location:
            @output(id=location_output_id)
            @render.ui
            def _chart_location():
                if bullpen_id not in _charts_shown():
                    return None

                def _build():
                    return ui.div(
                        _render_strike_zone_plot("Actual Pitch Locations", movement_data),
                        ui.p("Where pitches actually crossed the plate -- from real Rapsodo Plate Side/Height, not the called intended zone.", class_="text-muted small"),
                    )

                return chart_helpers.render_chart_async(_chart_cache, (location_output_id, bullpen_id), _build)

        if has_movement:
            @output(id=movement_output_id)
            @render.ui
            def _chart_movement():
                if bullpen_id not in _charts_shown():
                    return None

                def _build():
                    return _render_scatter_with_averages(
                        "Movement Plot", "Horizontal Break (in)", "Induced Vertical Break (in)",
                        movement_data, "Horizontal Break", "Induced Vertical Break",
                    )

                return chart_helpers.render_chart_async(_chart_cache, (movement_output_id, bullpen_id), _build)

        if has_release:
            @output(id=release_output_id)
            @render.ui
            def _chart_release():
                if bullpen_id not in _charts_shown():
                    return None

                def _build():
                    return _render_scatter_with_averages(
                        "Release Point (tunneling)", "Release Side (ft)", "Release Height (ft)",
                        movement_data, "Release Side", "Release Height",
                    )

                return chart_helpers.render_chart_async(_chart_cache, (release_output_id, bullpen_id), _build)

        if has_velocity:
            @output(id=velocity_output_id)
            @render.ui
            def _chart_velocity():
                if bullpen_id not in _charts_shown():
                    return None

                def _build():
                    velo_fig = go.Figure()
                    for i, (pt_name, vs) in enumerate(velos_by_type.items()):
                        if not vs:
                            continue
                        color = PITCH_TYPE_COLORS[i % len(PITCH_TYPE_COLORS)]
                        velo_fig.add_trace(go.Bar(x=[pt_name], y=[sum(vs) / len(vs)], marker_color=color, showlegend=False, name=pt_name))
                    velo_fig.update_layout(
                        title="Average Velocity by Pitch Type", yaxis_title="mph",
                        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)", font=dict(color="#AEB6C2"),
                        yaxis=dict(gridcolor="#2A3039"), height=380, margin=dict(t=40, b=40, l=40, r=40),
                    )
                    return chart_helpers.fig_to_img(velo_fig, width=700, height=380)

                return chart_helpers.render_chart_async(_chart_cache, (velocity_output_id, bullpen_id), _build)

    def _register_video_player(bullpen_id, video_key, video_pitches):
        output_id = f"video_player_{bullpen_id}"
        if output_id in _registered_video_outputs:
            return
        _registered_video_outputs.add(output_id)
        pitches_by_id = {p.bullpen_pitch_id: p for p in video_pitches}

        @output(id=output_id)
        @render.ui
        def _player():
            req(video_key in input)
            p = pitches_by_id.get(int(input[video_key]()))
            if p is None:
                return None
            children = [ui.tags.video(ui.tags.source(src=p.video_url), controls=True, style="max-width:100%;")]
            if p.notes:
                children.append(ui.p(p.notes, class_="text-muted small"))
            return ui.div(*children)