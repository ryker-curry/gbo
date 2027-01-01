"""
GBO -- Bullpen Dashboard module (coach/staff-facing standalone page).

Direct port of pages/bullpen_dashboard.py -- an Overall Pitch Tracking
table (every one of a pitcher's Rapsodo sessions combined) sitting above
a single session's full drill-down (KPI cards, filters, pitch-type
summary, and the four core charts). All rendering is delegated to
bullpen_dashboard_display.register_bullpen_dashboard(), the same shared
helper modules/player_bullpens.py's inline "Bullpen Dashboard" section
already uses -- called TWICE here with distinct key_prefixes
("dash_overall" and "dash_session"), exactly as that file's own
docstring anticipated for a page that shows both sections at once.

Permissions mirror the original exactly: Players see only their own
sessions; coaches/staff see StaffPlayerAssignment-assigned players
unless sees_full_roster(); Administrator/Head Coach/Coach/Sports
Scientist/Data Analyst are the allowed staff roles.

Reached two ways, same as the original's ?bullpen_id=<id> URL param:
  - Cross-page deep link: rapsodo_import.py's "Open full Bullpen
    Dashboard" button sets app_state.deep_link_bullpen_id and switches
    the navset to this page. The one-shot consume-effect below reads it
    into a LOCAL reactive.Value (_target_bullpen_id) and immediately
    clears the shared app_state field back to None (per state.py's
    documented consume-once contract) -- the local copy is what
    actually drives this page from then on, so a stale app_state value
    can't re-trigger the jump on a later visit.
  - In-page picker: pick a pitcher (Step 1, reveals that pitcher's
    Overall Pitch Tracking table), then pick one of their sessions and
    click "Open dashboard" (Step 2) -- the click handler sets the same
    local _target_bullpen_id, so both entry paths converge on identical
    downstream state.

Deliberate small addition over the original (which has no way back
short of editing the URL): a "Choose a different session" button once
a target is open, since Shiny's reactive.Value persists for the whole
session the way a Streamlit query param never did -- without it, a
coach who opened one pitcher's dashboard would be stuck on it for the
rest of their session with no in-app way back to the picker.

Sept 2026 addition: the session picker (_sessions_with_tracked_data)
now also lists sessions with command-tracking data (CommandPitch rows,
logged on the separate Command Tracker page), not just Rapsodo data --
previously a command-focused bullpen never showed up on this page at
all. Opening such a session shows a read-only Command Tracking
scorecard + chart (command_dashboard_display.py) below/instead of the
Rapsodo section, via the same register_*_dashboard(get_target)
convention; a session with both kinds of data shows both. "Overall
Pitch Tracking" stays Rapsodo-only for now -- a combined view across a
pitcher's command sessions is a deliberate not-yet, revisit once
there's more fall-ball command data to look at (intrasquads start the
week of Sep 7 2026).

Dec 2026 rebuild (Ryker: "make the bullpen dashboard the best that it can
be"): the pitcher picker stays at the top and the page is tabs. Overview,
Video, Compare and Progress come from bullpen_hub_display.py, shared with My
Bullpens. "Session details" holds the Rapsodo and command views described
above, unchanged. A deep link picks that pitcher and opens Session details.
"""

from shiny import module, ui, render, reactive, req
from sqlalchemy.orm import joinedload

from database import get_session
from models import Player, StaffPlayerAssignment, User, BullpenSession, RapsodoPitch, CommandPitch

import scout_mode
import ui_helpers
import bullpen_dashboard_display
import command_dashboard_display
import bullpen_hub_display
from services import bullpen_report
from services.bullpen_video import player_ids_with_video, session_ids_with_video, video_by_date
from video_helpers import render_clip_list

ALLOWED_STAFF_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst")


def _allowed_player_ids(db, app_state):
    """Resolves who this session's user is allowed to see bullpen data
    for. Returns None if the user has no access at all (Player role
    with no linked player_id, or a staff role outside
    ALLOWED_STAFF_ROLES); otherwise a (possibly empty) list of
    player_ids -- same permission logic as the original page."""
    if app_state.role_name() == "Player":
        me = db.query(User).filter(User.user_id == app_state.user_id()).first()
        if me is None or me.player_id is None:
            return None
        return [me.player_id]
    if app_state.role_name() not in ALLOWED_STAFF_ROLES:
        return None
    q = db.query(Player).filter(Player.is_pitcher.is_(True))
    if not app_state.sees_full_roster():
        assigned_ids = [
            a.player_id for a in
            db.query(StaffPlayerAssignment).filter(StaffPlayerAssignment.staff_user_id == app_state.user_id()).all()
        ]
        q = q.filter(Player.player_id.in_(assigned_ids))
    return [p.player_id for p in q.all()]


def _sessions_with_tracked_data(db, allowed_player_ids):
    """Every bullpen session with Rapsodo data, command-tracking data, or
    both -- the Bullpen Dashboard's session picker shows all of them
    (Sept 2026: previously Rapsodo-only via an inner join to
    RapsodoPitch, so a command-focused bullpen logged on the separate
    Command Tracker page -- CommandPitch rows, no RapsodoPitch -- never
    showed up here at all).

    Two separate queries rather than one OR-joined query, kept simple
    and matching this file's existing query style; merged below into
    one dict so a session with both kinds of data (the schema allows
    it -- BullpenType's "Command" value is a default, not a constraint)
    appears exactly once. Returns (sessions_by_id, rapsodo_bullpen_ids,
    command_bullpen_ids) -- callers use the two id sets to decide which
    of the Rapsodo/Command display fragments actually apply to the
    selected session."""
    rapsodo_sessions = (
        db.query(BullpenSession)
        .options(joinedload(BullpenSession.bullpen_type), joinedload(BullpenSession.player))
        .join(RapsodoPitch, RapsodoPitch.bullpen_id == BullpenSession.bullpen_id)
        .filter(BullpenSession.player_id.in_(allowed_player_ids))
        .distinct()
        .all()
    )
    command_sessions = (
        db.query(BullpenSession)
        .options(joinedload(BullpenSession.bullpen_type), joinedload(BullpenSession.player))
        .join(CommandPitch, CommandPitch.bullpen_id == BullpenSession.bullpen_id)
        .filter(BullpenSession.player_id.in_(allowed_player_ids))
        .distinct()
        .all()
    )
    rapsodo_ids = {b.bullpen_id for b in rapsodo_sessions}
    command_ids = {b.bullpen_id for b in command_sessions}
    merged = {b.bullpen_id: b for b in rapsodo_sessions}
    for b in command_sessions:
        merged.setdefault(b.bullpen_id, b)
    sessions_by_id = dict(sorted(merged.items(), key=lambda kv: kv[1].session_date, reverse=True))
    return sessions_by_id, rapsodo_ids, command_ids


def _players(db, ids):
    return {p.player_id: p for p in db.query(Player).filter(Player.player_id.in_(ids))} if ids else {}


@module.ui
def bullpen_dashboard_ui():
    return ui.div(
        ui_helpers.page_header("Bullpen Dashboard"),
        ui.output_ui("access_gate"),
        ui.output_ui("pitcher_picker"),
        ui.output_ui("team_recent"),
        ui.output_ui("dash_tabs"),
        ui_helpers.page_footer(),
    )


@module.server
def bullpen_dashboard_server(input, output, session, app_state):
    _target_bullpen_id = reactive.Value(None)

    # --- Consume the cross-page deep link exactly once ------------------
    @reactive.effect
    def _consume_deep_link():
        incoming = app_state.deep_link_bullpen_id()
        if incoming is not None:
            _target_bullpen_id.set(incoming)
            app_state.deep_link_bullpen_id.set(None)
            _hub["open_report"](incoming)
            _hub["refresh"]()
            ui.update_navs("dash_tab", selected="overview")

    @reactive.effect
    @reactive.event(input.open_dashboard_btn)
    def _open_from_picker():
        req("session_select" in input)
        _target_bullpen_id.set(int(input.session_select()))

    @reactive.effect
    @reactive.event(input.pitcher_select)
    def _pitcher_changed():
        """Another pitcher was picked: close the session that was open."""
        if not input.pitcher_select():
            _hub["open_report"](None)   # back to all pitchers closes the report too
        target = _target_bullpen_id()
        if target is not None:
            b = _resolved()["sessions_by_id"].get(target)
            if b is None or str(b.player_id) != input.pitcher_select():
                _target_bullpen_id.set(None)

    @reactive.effect
    @reactive.event(input.change_session_btn)
    def _change_session():
        _target_bullpen_id.set(None)

    def _with_target(result):
        """Checks the open session is one this user may see."""
        raw_target = _target_bullpen_id()
        if raw_target is not None:
            if raw_target in result["sessions_by_id"]:
                result["target_bullpen_id"] = raw_target
            else:
                result["invalid_target"] = True
        return result

    @reactive.calc
    def _resolved():
        """Shared resolution used by every block below: allowed player
        ids, the scoped session list, and whether the current
        _target_bullpen_id is actually valid for this user. Returns a
        dict; callers pick out what they need.

        This used to be a plain function (`_resolve(db)`) called fresh,
        with its own database queries, from SEVEN different places on
        this one page (access_gate, pitcher_picker, session_picker,
        dashboard_header, both chart-target resolvers, and the session
        controls slot) -- every one of them re-running the identical
        "which players can this user see, which of their bullpen
        sessions have Rapsodo data" queries on every page load.
        @reactive.calc makes this a single computation, memoized and
        shared by all of those callers, that only reruns when something
        it actually reads (role/user/view-all-players, or which
        session/pitcher is targeted) changes -- exactly the same
        invalidation rule Shiny already uses for a render.ui, just
        computed once instead of seven times."""
        _main_input = session.root_scope().input
        if "main_nav" in _main_input:
            _main_input.main_nav()   # a bullpen started on another page shows up on the way back
        db = get_session()
        try:
            allowed_player_ids = _allowed_player_ids(db, app_state)
            result = {
                "allowed_player_ids": allowed_player_ids,
                "sessions_by_id": {},
                "rapsodo_bullpen_ids": set(),
                "command_bullpen_ids": set(),
                "players": {},
                "target_bullpen_id": None,
                "invalid_target": False,
            }
            if not allowed_player_ids:
                return result
            with_bullpen = {row[0] for row in db.query(BullpenSession.player_id).filter(BullpenSession.player_id.in_(allowed_player_ids)).distinct()}
            sessions_by_id, rapsodo_ids, command_ids = _sessions_with_tracked_data(db, allowed_player_ids)
            result["rapsodo_bullpen_ids"] = rapsodo_ids
            result["command_bullpen_ids"] = command_ids
            if scout_mode._is_scout_session(db):   # Guest login: video links are hidden, so list no video either
                result["sessions_by_id"] = sessions_by_id
                result["players"] = _players(db, with_bullpen)
                return _with_target(result)
            video_session_ids = session_ids_with_video(db, allowed_player_ids)
            video_only = video_session_ids - set(sessions_by_id)
            if video_only:
                for b in (db.query(BullpenSession)
                          .options(joinedload(BullpenSession.bullpen_type), joinedload(BullpenSession.player))
                          .filter(BullpenSession.bullpen_id.in_(video_only))):
                    sessions_by_id[b.bullpen_id] = b
                sessions_by_id = dict(sorted(sessions_by_id.items(), key=lambda kv: kv[1].session_date, reverse=True))
            result["players"] = _players(db, with_bullpen | set(player_ids_with_video(db, allowed_player_ids, video_session_ids)))
            result["sessions_by_id"] = sessions_by_id
            return _with_target(result)
        finally:
            db.close()

    @render.ui
    def access_gate():
        if not app_state.is_authenticated():
            return None
        if app_state.role_name() != "Player" and app_state.role_name() not in ALLOWED_STAFF_ROLES:
            return ui.p("You don't have access to this page.", class_="text-danger")

        resolved = _resolved()
        if resolved["allowed_player_ids"] is None:
            return ui.p("Your player profile isn't linked yet. Check with an administrator.", class_="text-warning") \
                if app_state.role_name() == "Player" else ui.p("You don't have access to this page.", class_="text-danger")
        if not resolved["allowed_player_ids"]:
            return ui_helpers.empty_state("No pitchers to show yet." if app_state.sees_full_roster() else "No pitchers are currently assigned to you.")
        if not resolved["players"]:
            return ui_helpers.empty_state("No bullpens or bullpen video yet.")
        return None

    @render.ui
    def pitcher_picker():
        if not app_state.is_authenticated():
            return None
        if app_state.role_name() != "Player" and app_state.role_name() not in ALLOWED_STAFF_ROLES:
            return None

        resolved = _resolved()
        if not resolved["allowed_player_ids"] or not resolved["players"]:
            return None
        warning = None
        if resolved["invalid_target"]:
            warning = ui.p("That session either doesn't exist, has no tracked data yet, or you don't have access to it.", class_="text-warning")

        pitchers_by_id = resolved["players"]
        everyone = {} if app_state.role_name() == "Player" else {"": "All pitchers"}
        sorted_ids = sorted(pitchers_by_id, key=lambda pid: (pitchers_by_id[pid].last_name, pitchers_by_id[pid].first_name))
        choices = everyone | {str(pid): f"{pitchers_by_id[pid].first_name} {pitchers_by_id[pid].last_name}" for pid in sorted_ids}

        # An open session decides the pitcher (deep links); otherwise keep the current pick.
        with reactive.isolate():
            now = input.pitcher_select() if "pitcher_select" in input else None
        if resolved["target_bullpen_id"] is not None:
            now = str(resolved["sessions_by_id"][resolved["target_bullpen_id"]].player_id)
        return ui.div(warning, ui.input_select("pitcher_select", "Pitcher", choices=choices, selected=now if now in choices else None))

    @reactive.calc
    def _player_id():
        """The pitcher on screen, checked against who this user may see."""
        if not app_state.is_authenticated():
            return None
        resolved = _resolved()
        if not resolved["allowed_player_ids"]:
            return None
        if resolved["target_bullpen_id"] is not None:
            return resolved["sessions_by_id"][resolved["target_bullpen_id"]].player_id
        if "pitcher_select" not in input or not input.pitcher_select():
            return None
        player_id = int(input.pitcher_select())
        return player_id if player_id in resolved["allowed_player_ids"] else None

    def _show_details(bullpen_id):
        _target_bullpen_id.set(bullpen_id)
        ui.update_navs("dash_tab", selected="session")

    _hub = bullpen_hub_display.register_bullpen_hub(input, output, session, app_state, _player_id, show_details=_show_details)

    # --- Everyone's recent bullpens (Jan 2027), until a pitcher is picked ---
    @reactive.calc
    def _team_rows():
        resolved = _resolved()
        _hub["tick"]()   # finishing a report updates its row
        if app_state.role_name() == "Player" or not resolved["allowed_player_ids"]:
            return []
        db = get_session()
        try:
            return bullpen_report.recent(db, resolved["allowed_player_ids"])
        finally:
            db.close()

    @render.ui
    def team_recent():
        if not app_state.is_authenticated() or app_state.role_name() not in ALLOWED_STAFF_ROLES or _player_id() is not None:
            return None
        rows = _team_rows()
        if not rows:
            return None
        show = {k: any(r[k] is not None for r in rows) for k in ("exec_score", "top")}
        table = []
        for r in rows:
            row = {"Date": ui.span(r["date"].strftime("%b %-d, %Y"), class_="text-nowrap"), "Pitcher": ui.tags.button(r["pitcher"], type="button", class_="btn btn-link btn-sm p-0 text-nowrap", onclick=(
                f"Shiny.setInputValue('{session.ns('team_open')}', {r['bullpen_id']}, {{priority: 'event'}})")), "Type": r["type"], "Pitches": str(r["pitches"]) if r["pitches"] else "Not charted"}
            if show["exec_score"]:
                row["Execution score"] = f"{r['exec_score']:.0f}%" if r["exec_score"] is not None else "—"
                row["Hit spot %"] = f"{r['hit']:.0f}%" if r["hit"] is not None else "—"
            if show["top"]:
                row["Top velo"] = f"{r['top']:.1f}" if r["top"] is not None else "—"
            row["Clips"] = str(r["clips"]) if r["clips"] else "—"
            row["Report"] = "Finished" if r["finished"] else ("Not finished" if r["charted"] else "—")
            table.append(row)
        return ui_helpers.card(ui_helpers.render_dict_table(table), ui.p("Tap a pitcher to open that bullpen's report.", class_="text-muted small mb-0"),
                               title="Recent bullpens, all pitchers", class_="mt-3")

    @reactive.effect
    @reactive.event(input.team_open)
    def _open_from_team():
        row = next((r for r in _team_rows() if r["bullpen_id"] == int(input.team_open())), None)
        if row is not None:
            _hub["open_report"](row["bullpen_id"])
            ui.update_select("pitcher_select", selected=str(row["player_id"]))
    _ready = reactive.Value(False)

    @reactive.effect
    def _sync_ready():
        _ready.set(_player_id() is not None)

    @render.ui
    def dash_tabs():
        """Drawn once a pitcher is known, then left alone, so changing
        pitcher keeps you on the same tab."""
        if not _ready():
            return None
        return ui.navset_tab(
            ui.nav_panel("Overview", ui.div(_hub["overview"], class_="mt-3"), value="overview"),
            ui.nav_panel("Video", ui.div(_hub["video"], class_="mt-3"), value="video"),
            ui.nav_panel("Compare", ui.div(_hub["compare"], class_="mt-3"), value="compare"),
            ui.nav_panel("Progress", ui.div(_hub["progress"], class_="mt-3"), value="progress"),
            ui.nav_panel("Rapsodo and charts", ui.div(
                ui.output_ui("session_picker"), ui.output_ui("dashboard_header"),
                ui.output_ui("dash_overall_controls_slot"), ui.output_ui("dash_session_controls_slot"),
                ui.output_ui("dash_command_controls_slot"), ui.output_ui("bullpen_video"), class_="mt-3"), value="session"),
            id="dash_tab", selected="overview",
        )

    @render.ui
    def session_picker():
        if not app_state.is_authenticated():
            return None
        if app_state.role_name() != "Player" and app_state.role_name() not in ALLOWED_STAFF_ROLES:
            return None

        resolved = _resolved()
        if resolved["target_bullpen_id"] is not None or not resolved["sessions_by_id"]:
            return None
        req("pitcher_select" in input)
        req(input.pitcher_select())   # blank = all pitchers
        target_player_id = int(input.pitcher_select())

        pitcher_sessions_by_id = {
            bid: b for bid, b in resolved["sessions_by_id"].items() if b.player_id == target_player_id
        }
        if not pitcher_sessions_by_id:
            return ui_helpers.empty_state("No sessions with pitch data or video for this pitcher yet.")

        def _label(bid):
            b = pitcher_sessions_by_id[bid]
            type_label = b.bullpen_type.type_name if b.bullpen_type else "—"
            video_only = bid not in resolved["rapsodo_bullpen_ids"] and bid not in resolved["command_bullpen_ids"]
            return f"{b.session_date.strftime('%Y-%m-%d (%a)')} — {type_label}" + (" (video only)" if video_only else "")

        choices = {str(bid): _label(bid) for bid in pitcher_sessions_by_id}
        return ui.div(
            ui.p(ui.strong("Select a session")),
            ui.input_select("session_select", None, choices=choices),
            ui.input_action_button("open_dashboard_btn", "Open dashboard", class_="btn-primary"),
        )

    @render.ui
    def dashboard_header():
        resolved = _resolved()
        if resolved["target_bullpen_id"] is None:
            return None
        b = resolved["sessions_by_id"][resolved["target_bullpen_id"]]
        title = None
        if b.bullpen_id not in resolved["rapsodo_bullpen_ids"] and b.bullpen_id not in resolved["command_bullpen_ids"]:
            name = f"{b.player.first_name} {b.player.last_name}" if b.player else "—"
            title = ui.h5(f"{name} — {b.session_date.strftime('%Y-%m-%d (%a)')} — {b.bullpen_type.type_name if b.bullpen_type else '—'}")
        return ui.div(
            title,
            ui.input_action_button("change_session_btn", "Choose a different session", class_="btn-outline-secondary btn-sm mb-2"),
        )

    def _get_overall_target(input):
        if not app_state.is_authenticated():
            return None
        if app_state.role_name() != "Player" and app_state.role_name() not in ALLOWED_STAFF_ROLES:
            return None
        resolved = _resolved()
        if not resolved["allowed_player_ids"]:
            return None
        if resolved["target_bullpen_id"] is not None:
            target_player_id = resolved["sessions_by_id"][resolved["target_bullpen_id"]].player_id
        else:
            req("pitcher_select" in input)
            req(input.pitcher_select())
            target_player_id = int(input.pitcher_select())
        db = get_session()
        try:
            target_player = db.query(Player).filter(Player.player_id == target_player_id).first()
        finally:
            db.close()
        if target_player is None:
            return None
        player_session_ids = [
            bid for bid, b in resolved["sessions_by_id"].items()
            if b.player_id == target_player_id and bid in resolved["rapsodo_bullpen_ids"]
        ]
        if not player_session_ids:
            return None
        return {"kind": "combined", "player": target_player, "bullpen_ids": player_session_ids}

    def _get_session_target(input):
        """Rapsodo dashboard target -- None (nothing to show) for a
        command-only session, so the Rapsodo display never has to
        handle a zero-RapsodoPitch session; see _get_command_session_
        target below for that session's actual data."""
        if not app_state.is_authenticated():
            return None
        if app_state.role_name() != "Player" and app_state.role_name() not in ALLOWED_STAFF_ROLES:
            return None
        resolved = _resolved()
        if resolved["target_bullpen_id"] is not None and resolved["target_bullpen_id"] in resolved["rapsodo_bullpen_ids"]:
            return {"kind": "session", "bullpen_id": resolved["target_bullpen_id"]}
        return None

    def _get_command_session_target(input):
        """Command Tracking target (Sept 2026 addition) -- mirrors
        _get_session_target exactly, just gated on command_bullpen_ids
        instead of rapsodo_bullpen_ids, so a command-focused bullpen
        (logged on the separate Command Tracker page) shows its
        scorecard/chart here even though it has no Rapsodo data at
        all. A session with both kinds of data resolves both targets
        at once -- dash_session_controls_slot/dash_command_controls_
        slot below render whichever fragment(s) actually apply."""
        if not app_state.is_authenticated():
            return None
        if app_state.role_name() != "Player" and app_state.role_name() not in ALLOWED_STAFF_ROLES:
            return None
        resolved = _resolved()
        if resolved["target_bullpen_id"] is not None and resolved["target_bullpen_id"] in resolved["command_bullpen_ids"]:
            return {"kind": "session", "bullpen_id": resolved["target_bullpen_id"]}
        return None

    _overall_fragment = bullpen_dashboard_display.register_bullpen_dashboard(
        input, output, session, "dash_overall", _get_overall_target,
    )
    _session_fragment = bullpen_dashboard_display.register_bullpen_dashboard(
        input, output, session, "dash_session", _get_session_target,
    )
    _command_fragment = command_dashboard_display.register_command_dashboard(
        input, output, session, "dash_command", _get_command_session_target,
    )

    @render.ui
    def dash_overall_controls_slot():
        if not app_state.is_authenticated():
            return None
        resolved = _resolved()
        if resolved["target_bullpen_id"] is not None:
            # A specific session is open below (dash_session_controls_
            # slot) -- if that's this pitcher's ONLY session with
            # Rapsodo data, "Overall Pitch Tracking" (which combines
            # every one of their sessions) would show byte-for-byte
            # identical numbers and charts to the single-session
            # drill-down beneath it, since there's only one session to
            # combine. Found via a real case (Aug 2026): a one-session
            # pitcher's dashboard rendered the entire page twice, which
            # reads as a bug even though it's actually two different
            # (currently identical) sections. Skip Overall here since it
            # adds no information in that case -- still shown normally
            # before a specific session is opened (Step 1's picker flow
            # needs it), and still shown once there are 2+ sessions to
            # actually aggregate.
            target_player_id = resolved["sessions_by_id"][resolved["target_bullpen_id"]].player_id
            session_count = sum(
                1 for bid, b in resolved["sessions_by_id"].items()
                if b.player_id == target_player_id and bid in resolved["rapsodo_bullpen_ids"]
            )
            if session_count <= 1:
                return None
        return _overall_fragment

    @render.ui
    def dash_session_controls_slot():
        if not app_state.is_authenticated():
            return None
        resolved = _resolved()
        if resolved["target_bullpen_id"] is None:
            return None
        return _session_fragment

    @render.ui
    def dash_command_controls_slot():
        if not app_state.is_authenticated():
            return None
        resolved = _resolved()
        if resolved["target_bullpen_id"] is None:
            return None
        return _command_fragment

    @render.ui
    def bullpen_video():
        """That day's video for the open session, minus what the Rapsodo
        section above already shows. All video by pitch type: Video tab."""
        if not app_state.is_authenticated():
            return None
        if app_state.role_name() != "Player" and app_state.role_name() not in ALLOWED_STAFF_ROLES:
            return None
        resolved = _resolved()
        bullpen_id = resolved["target_bullpen_id"]
        if bullpen_id is None:
            return None
        b = resolved["sessions_by_id"][bullpen_id]
        db = get_session()
        try:
            groups = video_by_date(db, b.player_id)
        finally:
            db.close()
        shown_above = bullpen_id in resolved["rapsodo_bullpen_ids"]
        clips = [c for c in dict(groups).get(b.session_date, [])
                 if not (shown_above and c["bullpen_id"] == bullpen_id and c["kind"] != "pitch")]
        if not clips:
            return None
        return ui.div(ui.h5("Bullpen video", class_="gbo-section-title mt-4"), render_clip_list(clips))
