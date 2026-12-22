"""
GBO -- Game Tracking module (the last of "the big 3" pages).

Direct port of pages/game_tracking.py -- the real, live, pitch-by-pitch
game tracking sheet, both sides of the ball (our batting AND our
pitching share one GamePitch table via is_our_team_batting, matching
Ryker's own tracking sheet). Season management, a season filter + game
picker, new-game creation, and (once a game is active) five sections --
Live Tracking, Lineup & Setup, Video Review, Pitch Log, Manage Game --
ported from the original's five st.tabs into a single ui.navset_tab with
each tab's body as its own nested ui.output_ui, same nesting technique
bullpen_tracking.py's pitch_video_section/pitch_video_body already
established (an output_ui can live inside another dynamically-rendered
render.ui, as long as the inner one is a real top-level registered
output).

Deliberate UX simplifications made porting this page (disclosed here,
same as every other such deviation elsewhere in this migration):

  1. **Numeric coordinate entry, now paired with real click-to-place
     (Milestone 2, revised Aug 2026 -- see below).** This page
     originally paired a plain ui.input_numeric() pair with a
     read-only static-preview image instead of a true click interface.
     A first attempt at real clicking (shinywidgets' FigureWidget.
     on_click()) looked right in code review but was never actually
     live-tested end to end; it turned out to be broken (plotly 6.x's
     anywidget-based FigureWidget rewrite -- see click_widgets.py's
     module docstring for the live-debugging trail and the upstream
     GitHub issues). It's since been replaced with a plain client-side
     click listener (click_widgets.click_target/CLICK_CAPTURE_JS) that
     writes the clicked coordinates straight into the same numeric
     inputs the click-less version used, dispatching the same
     input/change events a real keystroke would. Those numeric inputs
     are KEPT as the actual source of truth (still directly typeable
     for fine correction or if a click misses) -- nothing downstream
     (_do_record_pitch, _vr_save, execution %, spray charts, etc.)
     changed at all, since it never read the click event itself, only
     the numeric inputs the click now also fills in.
  2. **Live cross-slot lineup exclusion IS implemented**, matching the
     original -- once a player is picked in one batting-order slot, he
     disappears from every OTHER slot's dropdown for that squad. This
     was initially simplified away (Shiny doesn't rerun the whole page
     on every keystroke the way Streamlit does) in favor of a save-time
     duplicate check alone; `_sync_lineup_exclusions` (inside
     `_register_squad_lineup`) restores the live behavior via an effect
     that watches every slot's current pick and pushes filtered choices
     to the others through `ui.update_select()`. The save-time
     duplicate check stays in place too, as a second line of defense.
     **This effect is debounced** (`_lineup_last_change_time`/
     `_lineup_track_change`, 2026-08-26) -- a real bug Ryker hit (already-
     filled slots randomly going blank while filling in later ones)
     turned out to be a race between overlapping invocations of this
     effect whenever it's still mid-DB-query when the user edits another
     slot; two or more such invocations racing can drive the client/
     server into a self-sustaining oscillation, not just a one-off
     glitch. Debouncing so the effect's real body only runs once edits
     go quiet for `_LINEUP_DEBOUNCE_SECONDS` guarantees no two
     invocations ever overlap, which is what actually fixed it (confirmed
     against a sandboxed reproduction of the exact failure before this
     shipped -- see `_sync_lineup_exclusions`'s own docstring for the
     full root-cause writeup).

Feature addition beyond the original page (requested after the initial
port): Squad B now gets a saved starting pitcher too, mirroring Squad
A's `games.starting_pitcher_id` via a new `games.squad_b_starting_pitcher_id`
column (see migrations/migrate_squad_b_starting_pitcher.py -- must be
run against the database before this field is usable). Unlike Squad A,
Squad B still has no formal pitching-change history (no parallel
PitchingChange-style table was added) -- `get_current_squad_b_pitcher_id()`
approximates it by falling back to the most recently recorded Squad B
pitcher in this game's own pitches, then to the saved starting pick.
This is used purely as a DEFAULT for the live per-plate-appearance
opposing-pitcher picker; the coach can still override it any at-bat.

Reactive design, worth calling out specifically:
  - `_active_game_id` replaces the original's st.query_params["game_id"]
    round-trip (see the migration plan's translation table) -- same
    local-reactive-value-as-query-param-replacement technique as every
    other page/session picker in this migration (_active_bullpen_id,
    _active_session_id, _target_bullpen_id), synced from game_select via
    a plain (non-evented) effect.
  - `_pa_tick` is a NARROW reactive.Value, bumped ONLY inside
    _record_pitch and _confirm_pitching_change -- deliberately NOT the
    broad `_refresh_tick` every other block on this page (and every
    other tab: Lineup & Setup, Video Review, Pitch Log, Manage Game)
    depends on. The Live Tracking cluster (game_state_display,
    who_is_up_*, pitch_type_and_outcome_picker, the location/result
    blocks, record_pitch_controls) depends on `_pa_tick` instead, so an
    unrelated refresh elsewhere on the page (saving a lineup, uploading
    video, changing game status) never remounts -- and so never
    silently resets -- an in-progress pitch entry. This replaces the
    original's st.session_state["gt_suggestion_applied_for_count"]
    guard, which existed for exactly the same reason under Streamlit's
    always-rerun-everything model.
  - Every place two widgets have a "read A to decide/default B"
    relationship (bullpen type -> script list, pitch outcome -> which
    extra fields show, AB outcome -> suggested outs/bases/runs, intended
    coordinates -> the preview image, etc.) is split into two blocks --
    one that defines the widget, a separate one that reads it -- per
    this migration's standing "never read a client input from the same
    render block that defines it" rule. Several of these (pitch-
    outcome-dependent fields, the AB-outcome-dependent result fields)
    also get re-validated at submit time from the CURRENT pitch_outcome
    value rather than trusting "was this id ever sent by the client" --
    Shiny keeps an input's last known value after its widget is removed
    from the DOM, so a naive `"x" in input` check could otherwise read
    a stale value left over from an outcome the coach has since changed
    away from (e.g. contact quality lingering after switching to
    "Ball"). _record_pitch and result_fields_body both recompute
    `ends_pa`/applicability fresh from pitch_outcome_select every time,
    rather than trusting field presence alone.
  - Squad A and Squad B's lineup setup/display/save is ONE set of
    functions, registered twice (via `_register_squad_lineup("A", ...)`
    / `_register_squad_lineup("B", ...)` at server-setup time) using
    `@output(id=...)` for the programmatic per-squad output ids -- same
    technique player_bullpens.py/player_hitting.py use for their own
    per-row dynamic outputs, just applied to a FIXED set of exactly two
    squads (not a lazily-registered, data-dependent set).
  - "Match clip to pitch" buttons (Video Review's bulk-upload section)
    are the one genuinely unbounded, data-dependent button set on this
    page -- lazily registered via _registered_clip_match_ids /
    _register_clip_match_handler, same pattern as bullpen_tracking.py's
    "Link" buttons for its own Rapsodo-linking section.

Restricted to Administrator/Head Coach/Coach/Sports Scientist/Data
Analyst (matches nav.py's Game Operations section) -- Data Analyst gets
real edit rights here specifically (can_edit_sessions is overridden the
same way the original did it, without touching the role's broader
can_edit_sessions flag used elsewhere), same as the original.

Milestone 1 -- "Reliability + speed during a live game" (see the plan
doc this shipped from), added on top of the original port, no schema
changes:
  - **Undo Last Pitch** -- a button next to Record Pitch in Live
    Tracking's record_pitch_controls. Deletes the single most-recent
    GamePitch row for the active game and, if it had ended a PA with
    runs scored, reverses that run adjustment on Game.our_score/
    opponent_score (the only piece of state this page persists outside
    GamePitch itself -- everything else, outs/bases/count/inning, is
    re-derived fresh from the remaining GamePitch rows by
    compute_current_state() on the next render, same as it always is).
    See _undo_last_pitch.
  - **Duplicate-submission guard** -- a session-scoped `_is_submitting`
    reactive.Value wraps _record_pitch (the real logic lives in
    _do_record_pitch now; _record_pitch is a thin guard wrapper) so a
    second Record Pitch click that arrives while the first is still
    being written is dropped rather than inserting a second pitch.
    Scoped to this page's record button only, per the Milestone 1 plan
    -- the same gap exists on hitter_tracking.py/bullpen_tracking.py's
    record buttons and is intentionally out of scope here.
  - **Live Pitch Sequence** -- a small table (live_pitch_sequence_display)
    showing only the pitches of the *current, still-open* plate
    appearance, computed by _current_pa_pitches() (everything after the
    last pitch that ended a PA). Depends on `_pa_tick`, not the broader
    `_refresh_tick`, same reasoning as the rest of the Live Tracking
    cluster.
  - **Live Game Dashboard** -- KPI cards (live_game_dashboard) at the
    top of Live Tracking: score/inning/outs/count, plus the current
    pitcher's and current batter's in-game line, reusing
    game_stats.py's get_pitching_pitches/compute_pitching_line and
    get_batting_pitches/compute_batting_line rather than computing new
    stats. Those functions only know about players in our own roster
    (see game_stats.py's docstring), so a true external opponent's
    pitcher/batter (non-intrasquad, not one of our players) shows a
    name-less "not tracked" note instead of a stat line --
    _resolve_current_pitcher_id_for_stats/_resolve_current_hitter_id_for_stats
    make that distinction explicit.
  - **Refresh recovery**: unchanged/no new code -- already-committed
    pitch and game state survive a browser refresh today, since
    compute_current_state() derives everything from committed GamePitch
    rows rather than session state. Only the active-game dropdown
    selection (_active_game_id) and any not-yet-submitted in-progress
    pitch entry are lost on refresh; picking the game again from
    game_picker immediately restores full context.

Milestone 2 -- real click-to-place pitch/batted-ball location, replacing
the numeric-entry-only workaround (see the "Deliberate UX
simplifications" note above for what this superseded). No schema
changes -- clicks still populate the exact same ui.input_numeric()
fields _do_record_pitch/_vr_save already read, so nothing downstream of
those inputs changed:
  - **_build_clickable_widget** -- wraps a plain plotly Figure (from
    strike_zone.build_zone_selector_figure/
    field_location.build_field_selector_figure -- both pure,
    Streamlit-free figure builders that already included an invisible,
    dense click-grid scatter trace at data index 0 specifically for
    this, left over from those modules' original Streamlit design) into
    a go.FigureWidget with the toolbar hidden.
  - **click_widgets.click_target()** -- wraps each output_widget(...)
    call site so a plain client-side 'plotly_click' listener (installed
    once, app-wide, by shiny_app/app.py's CLICK_CAPTURE_JS) knows which
    two numeric inputs to write a click's coordinates into. Replaced
    the original _register_click_to_numeric()/FigureWidget.on_click()
    Python-side round-trip in Aug 2026 after live debugging showed that
    round-trip never actually reached the browser (see
    click_widgets.py's module docstring) -- no server-side click
    handling code is involved at all any more.
  - **Three call sites**, all following the identical
    render_plotly-widget + caption-text pair shape (a render_plotly
    can't also return caption text, so each is split into a
    `..._widget` output_widget() and a separate `..._caption`
    ui.output_ui()): intended_location_widget (Live Tracking, intended
    pitch location while pitching), batted_ball_location_widget (Live
    Tracking, "In Play" batted-ball landing spot),
    video_review_widget (Video Review, actual pitch location).
  - **Verification caveat, disclosed for the same reason
    strike_zone.py/field_location.py's own docstrings already flag it**:
    this sandbox has no live Supabase/Postgres credentials and no
    browser, so an actual in-browser click was never click-tested here
    -- only the API contracts (shinywidgets' render_widget_base.widget
    property, plotly's Points/on_click signature, the existing
    click-grid trace ordering) were verified directly against the
    installed shinywidgets==0.8.1/shiny==1.7.0/plotly packages in this
    environment. If a click doesn't register live, the numeric inputs
    still work exactly as before (nothing about them changed), so nothing
    is lost even in that case -- but please click-test this for real and
    flag it if something's off.

Milestone 3 -- opponent scouting / pitch-calling ("what should we throw
this hitter?"), from GamePitch.opponent_player_id data. No schema
changes -- new query function only:
  - **game_stats.get_pitches_thrown_to_opponent_batter** (new function,
    living in game_stats.py alongside get_batting_pitches/
    get_pitching_pitches which it mirrors) -- every pitch WE threw to a
    given OpponentPlayer, keyed the same way get_pitching_pitches/
    get_batting_pitches are keyed on our own player_id, just on the
    opponent side instead. Its result plugs directly into the EXISTING
    compute_pitching_line()/compute_pitch_type_breakdown() unchanged --
    both are already generic over any list of pitches WE threw,
    regardless of whose stat line they're aggregating, so no new stats
    logic was needed, only the new query.
  - **opponent_scouting_card** -- shown live in Live Tracking whenever
    we're pitching to a known opposing batter (resolved by
    _resolve_current_opponent_batter_id): his career-vs-us line (PA,
    OBA, K, BB, whiffs) plus a per-pitch-type breakdown table
    (usage/strike%/whiff%/CSW%/chase%), sorted by CSW% so the most
    effective pitch against him surfaces first. This is the DATA, not
    an automated pitch-calling recommendation -- the coach still makes
    the call; an automated recommendation engine is explicitly a later,
    out-of-scope phase (the original spec's Phase 5 "Advanced
    Intelligence").
  - **Coverage caveat**: only pitches where the coach picked the batter
    from the opponent's roster (opp_roster_player_select, rather than
    "-- Not on roster / unknown --") are attributable this way -- an
    opponent with no roster on file, or at-bats logged without naming
    the batter, simply won't have a card (or will show "no pitch
    history yet") even if we've technically faced them before. This is
    an existing data-capture gap, not something this milestone changed;
    Opponent Teams' roster-building flow already exists (see
    opponent_lineup_setup_picker/who_is_up_identity_picker) and is the
    lever to improve coverage, not this card.

Milestone 4 -- batting lineup substitutions. The gap: once a squad's
starting lineup was saved, `who_is_up_identity_picker`'s batter choices
were hard-restricted to whoever was in that saved GameLineupSlot set --
for either squad, in intrasquad scrimmages OR real external games, with
no substitute/pinch-hitter/extra-hitter path anywhere on the page (only
whole-game delete). This blocked Ryker's stated goal of tracking data
for every player in an intrasquad scrimmage, and ordinary pinch-hitting
in real games. Pitching substitutions never had this problem (any active
pitcher, any time, via PitchingChange); the opponent's own batting order
was also already open (opp_roster_player_select offers their whole
roster every PA). So this milestone is scoped entirely to GameLineupSlot
(our own squads' batting slots). New schema, mirrors PitchingChange's
proven "a start + an ordered list of changes, most-recent-wins" shape,
scoped to an individual slot rather than the whole team (batting has N
*simultaneous* current occupants, one per slot, unlike pitching's single
role):
  - **LineupSubstitution** (new table, models.py) -- a formal record of
    a player entering an EXISTING slot, replacing whoever's there now.
    `GameLineupSlot.player_id`/`starting_position_id` keep their
    original meaning (that slot's ORIGINAL starter, immutable once
    saved) -- who's CURRENTLY in a slot is derived, via
    `get_current_slot_occupant_id`/`get_current_slot_position_id`
    below, the batting-side equivalent of `get_current_pitcher_id`.
  - **GamePitch.batting_slot_id** (new nullable column) -- which slot
    the batter occupied at the moment a pitch was recorded, stamped by
    `_do_record_pitch` via `_resolve_current_batting_slot` for both the
    Squad A batting case and the intrasquad Squad B batting case (NULL
    for external-opponent batting, and for any pitch recorded before
    this migration ran). Lets "who's up next" look up the next slot
    directly instead of re-matching by player identity, which breaks
    once a player can be subbed out and later re-enter the same slot.
  - **Adding a brand-new slot** that wasn't part of the original saved
    lineup (an "extra hitter" cycling into a scrimmage for reps) is a
    DIFFERENT, simpler operation -- just another GameLineupSlot row,
    via `_insert_lineup_slot_at`. Per Ryker's explicit choice, new slots
    are insertable at ANY position in the batting order, not just
    appended -- every existing slot at or after the insertion point
    shifts `batting_order` +1 (processed highest-order-first, with a
    `db.flush()` after each shift, so no two slots are ever briefly
    equal). This is safe because every FK that references a slot
    (`LineupSubstitution.lineup_slot_id`, `GamePitch.batting_slot_id`)
    points at the slot's stable `lineup_slot_id` primary key, never at
    the mutable `batting_order` value -- renumbering never invalidates
    a past pitch's or substitution's slot reference.
  - **Migration**: migrations/migrate_lineup_substitutions.py (not yet
    run against the live database as of this commit -- run it once
    before this milestone's UI is used against real data). Existing
    games are unaffected: no LineupSubstitution rows yet, and every
    existing GamePitch row defaults batting_slot_id=NULL, so
    suggest_next_our_batter/suggest_next_squad_b_batter fall back to
    identity-matching (against each slot's CURRENT occupant) for those
    older pitches.
  - **who_is_up_identity_picker**: both squads' batter-choice lists now
    use `get_current_slot_occupant_id(s)` instead of `s.player_id`, so a
    substituted-in player becomes immediately pickable the moment a
    LineupSubstitution row exists for his slot.
  - **suggest_next_our_batter/suggest_next_squad_b_batter**: now
    slot-aware -- prefer the last recorded batting pitch's
    `batting_slot_id` (advance to the next slot by batting_order, return
    ITS current occupant), falling back to identity-matching against
    current occupants for older, pre-migration pitches where the column
    is NULL.
  - **_register_squad_lineup's _display()**: shows each slot's current
    occupant + current position (via the two new helpers), tagging a
    changed occupant "(sub)", instead of only ever showing the original
    starter -- so Lineup & Setup always reflects live reality.
    _picker()/_slots() (first-time lineup creation) are unchanged.
  - **_register_lineup_moves(squad, prefix)** -- new factory, called for
    both squads at server setup (Squad B's panel only renders when
    game.is_intrasquad, same guard opponent_scouting_card-adjacent
    blocks use elsewhere). Lives entirely in Live Tracking, not
    duplicated into Lineup & Setup, since these are live in-game events
    tied to the current inning/outs -- same reasoning
    _confirm_pitching_change already follows, and it reads
    _load_tracking_context's own state for inning/outs_at_entry rather
    than re-deriving it. Two accordion panels, mirroring the existing
    pitching-change accordion's shape: "Substitute into a slot" (slot
    select, labelled with the current occupant + optional
    position-change select, eligible incoming players excluding anyone
    via `_currently_occupied_player_ids`) and "Add a batting slot"
    (eligible incoming player + a batting-order-position select
    covering every position 1..N+1, defaulting to the end). Both
    confirm handlers bump BOTH `_pa_tick` (so the live Who's Up picker
    updates immediately) and `_refresh_tick` (so Lineup & Setup's
    display updates too) -- the one place on this page a single action
    needs both. Eligible-player dropdowns are computed fresh on each
    render from `_currently_occupied_player_ids`, not synced live via
    ui.update_select() the way `_sync_lineup_exclusions` does for
    initial lineup entry -- acceptable here since these panels remount
    on every `_pa_tick`, unlike the one-time lineup-entry form.
  - **No changes needed**: Undo Last Pitch (Milestone 1) only ever
    deletes the highest-pitch_sequence GamePitch row and never
    renumbers remaining sequences, so it has zero interaction with
    LineupSubstitution.pitch_sequence_at_entry ordering. The
    opponent-scouting card (Milestone 3) is entirely OpponentPlayer-keyed
    and orthogonal.
"""

import json
import re
import time
from datetime import date, datetime, timedelta

from shiny import module, ui, render, reactive, req
from shinywidgets import output_widget, render_plotly
from sqlalchemy.orm import joinedload, selectinload

from database import get_session
import os as _os
from sqlalchemy import event as _sa_event
from sqlalchemy.orm import Session as _SASession

# Oct 2026 (Supabase egress fix, GAME-TRACKING-EGRESS-PLAN.md): the page's
# display blocks share ONE tracking-context load per Shiny flush instead of
# each re-downloading the whole game. GBO_SHARED_TRACKING=0 (Posit Connect env
# var) switches back to the old load-per-block behavior without a code change.
SHARED_TRACKING = _os.environ.get("GBO_SHARED_TRACKING", "1") != "0"
_commit_counter = [0]


@_sa_event.listens_for(_SASession, "after_commit")
def _count_commit(_session):
    """Any save anywhere in this process invalidates shared contexts."""
    _commit_counter[0] += 1
from format_helpers import opponent_display_name as _opponent_display_name
import strike_zone
import field_location
from sqlalchemy import func
from models import (
    Player, Position, PitchType, Game, GameLineupSlot, GamePitch, RunExpectancy,
    OpponentTeam, OpponentPlayer, Season, PitchingChange, PlayerPitchArsenal, OpponentLineupSlot,
    LineupSubstitution, GameRunnerEvent, GameForcedHalfInningEnd, GamePlayRunScorer,
    RapsodoPitch, GameVideoClip, OpponentLineupSubstitution, OpponentLineupRestart,
    DefensivePositionSwitch,
)
import defense_positions
import pitch_anchors
from game_stats import (
    get_pitching_pitches, get_batting_pitches, compute_pitching_line, compute_batting_line,
    get_pitches_thrown_to_opponent_batter, compute_pitch_type_breakdown,
)

import ui_helpers
import game_tracking_manage_display
import game_tracking_video_display
import game_tracking_pitch_log_display
import game_tracking_runner_events_display
import game_tracking_step_display

ALLOWED_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst", "Video Coordinator")

PITCH_OUTCOMES = ["Ball", "Called Strike", "Swing and Miss", "Foul", "In Play", "HBP"]
# Oct 2026, Ryker: things that change the count / end the at-bat WITHOUT a
# pitch being thrown. Saved as GamePitch rows with is_pitch=False so the
# count, replay, undo and Pitch Log all work as for a pitch, but they never
# add to a pitch count, strike % or any pitch chart.
CLOCK_BALL = "Clock Violation - Pitcher"     # pitcher violation: adds a ball
CLOCK_STRIKE = "Clock Violation - Batter"    # batter violation: adds a strike
IBB_OUTCOME = "Intentional Walk"             # ends the at-bat as IBB, no pitches
NON_PITCH_OUTCOMES = (CLOCK_BALL, CLOCK_STRIKE, IBB_OUTCOME)


def count_after(outcome, balls, strikes):
    """(balls, strikes) after this pitch / non-pitch event."""
    balls, strikes = balls or 0, strikes or 0
    if outcome in ("Ball", CLOCK_BALL):
        balls += 1
    elif outcome in ("Called Strike", "Swing and Miss", CLOCK_STRIKE):
        strikes += 1
    elif outcome == "Foul" and strikes < 2:
        strikes += 1
    return balls, strikes
AB_OUTCOMES = [
    "K", "K (Looking)", "K - Reached on Dropped 3rd", "BB", "IBB", "HBP", "1B", "2B", "3B", "HR", "E", "FC",
    "Sac Bunt", "Sac Fly", "Groundout", "Flyout", "Lineout", "Double Play",
    "No Result",
]
# "No Result" (Ryker, Sept 2026: a batter got hurt mid-at-bat in a
# scrimmage -- pitches already thrown should still count for the
# pitcher's pitch-level stats, but the at-bat itself shouldn't be
# charged as a PA/AB/K/BB/hit/out to either side). Deliberately left
# out of K_OUTCOMES below and out of NON_AB_OUTCOMES/OUT_AB_OUTCOMES/
# HIT_AB_OUTCOMES/XBH_AB_OUTCOMES (game_stats.py,
# analytics/pitcher_game_report.py) -- those modules instead exclude
# it directly from every completed-PA gate (completed_pas/pa_pitches/
# pa_ending) so it never counts as a PA at all, not even a
# non-AB one. suggest_after_state has no branch for it either, so
# outs/bases/runs fall through unchanged from before the pitch -- a
# true no-op close. See result_fields_body and the submission handler
# below for how it's forced to stay a no-op in the UI.
# Both count as a strikeout/out everywhere stats are computed from
# ab_outcome (game_stats.py, analytics/pitcher_game_report.py) -- "K
# (Looking)" exists only so a strikeout looking shows as its own
# result here, per Ryker's request (Sept 2026).
# Oct 2026, Ryker: batter strikes out but reaches 1st on a dropped third
# strike -- still a K (and an AB) for both pitcher and hitter, but NO out
# is recorded; suggest_after_state puts the batter on 1st instead.
DROPPED_K_OUTCOME = "K - Reached on Dropped 3rd"
K_OUTCOMES = ("K", "K (Looking)", DROPPED_K_OUTCOME)
# Sept 2026, Ryker: renamed/expanded from Barrel/Solid/Weak/Miss so
# "weak contact" splits into how it was actually mishit. "Miss" stays
# a separate 6th value (swung and made literally no contact -- not a
# contact-quality tier at all) -- shared with Hitter Tracking (see
# hitter_tracking.py's own copy of this list) EXCEPT for "Bunt" below,
# which is Game-Tracking-only.
# "Bunt" (Sept 2026, Ryker) -- Game Tracking only, not added to Hitter
# Tracking's practice-session options. Scored as weak contact wherever
# contact_quality feeds a rate stat or a quality score (game_stats.py's
# per-pitch-type Weak %, and hitter_tracking.py's CONTACT_QUALITY_SCORE
# used by the Hitter Game Breakdown/Profile zone-quality heatmaps on game
# data), per Ryker's call -- not its own 8th bucket.
CONTACT_QUALITY_OPTIONS = ["Barreled/Squared Up", "Solid", "Weak", "Jammed", "Off the End", "Clipped", "Miss", "Bunt"]

# Mid-plate-appearance base-running events -- see GameRunnerEvent's
# docstring in models.py for the full "why" (bases_before/outs_before
# previously had no way to change except on a pitch that ends the PA).
# RUNNER_EVENT_OUT_TYPES are the two that end in an out with no
# advance; every other type always advances (never an out) -- so the
# UI only ever needs to show a to-base picker OR an "out" note, never
# both, per event type.
RUNNER_EVENT_TYPES = ["Stolen Base", "Caught Stealing", "Picked Off", "Wild Pitch", "Passed Ball", "Balk", "Defensive Indifference", "Throwing Error",
                      # Oct 2026, Ryker: more ways a runner moves (drag-and-drop bases)
                      "Fielding Error", "Advanced on Throw", "Obstruction", "Interference", "Out on Bases"]
RUNNER_EVENT_OUT_TYPES = ("Caught Stealing", "Picked Off", "Interference", "Out on Bases")
RUNNER_ADVANCE_TYPES = [t for t in RUNNER_EVENT_TYPES if t not in RUNNER_EVENT_OUT_TYPES]
# Nov 2026: the base-runner walk moved to run_scorers.py (root) so the
# stats can use it too -- the diamond and the R stat can't disagree.
from run_scorers import (  # noqa: E402
    BATTER_REACH_BASE, place_runners as _place_runners, walk_game, predicted_scorers, batter_of as _batter_of,
    load_confirmed,
)

RUN_SCORER_MAX = 4  # same cap as the "Runs scored on play" box


def runners_on_base(pitches, runner_events, confirmed=None):
    """{base: identity} for the runners on base right now, identity being
    ("our", player_id) / ("opp", opponent_player_id) / None when GBO can't
    tell. Oct 2026, for the drag-and-drop bases. See run_scorers.walk_game
    for the rules (batter to his base, fewest-bases placement, lead runners
    score first, runner events move whoever they name). confirmed: the
    coach-confirmed scorers ({game_pitch_id: [identity, ...]})."""
    return walk_game(pitches, runner_events, confirmed=confirmed)["runners"]

# Display-only label for each squad letter (Sep 2026, Ryker: show "Team
# 1/2/3" instead of "Squad A/B/C"). Purely cosmetic -- the underlying
# squad column values ('A'/'B'/'C', on GameLineupSlot/GamePitch.
# batting_squad/GameRunnerEvent.batting_squad) and every variable/
# function name built around them are UNCHANGED, so this is the only
# place that ever needs to change if the wording changes again.
TEAM_LABEL = {"A": "Team 1", "B": "Team 2", "C": "Team 3"}


def _squad_display(game, squad):
    """Home/Away/Team-N word for `squad` in THIS game (Sep 2026,
    Ryker: "for two squad intrasquad want home and away lineups" --
    Team 1 vs Team 2 read wrong for an ordinary two-squad scrimmage).
    Three-squad intrasquad games keep the existing Team 1/2/3 wording
    (TEAM_LABEL) unconditionally -- there's no natural home/away with
    three teams rotating through the field. Every caller of this
    already only reaches squad B/C on an intrasquad game, so squad A
    on a real external game (no meaningful "home" here either, see
    Game.is_home instead) never hits this function.

    Which squad is Away comes from Game.intrasquad_away_squad (settable
    at game creation, or on Manage Game while still Scheduled -- see
    new_game_form_body/intrasquad_home_away_controls), NOT a fixed
    squad-letter mapping. NULL (unset) treated as 'A', matching
    compute_current_state's own NULL-safe default -- both read the
    same column so the label here and who ACTUALLY bats first always
    agree (Ryker first asked for Home/Away labels with a fixed A=Home
    mapping, then caught that Home was batting first when real
    baseball has Away bat first, then asked to just be able to pick
    which squad is which instead of guessing a fixed pairing)."""
    if game.uses_three_squad_intrasquad:
        return TEAM_LABEL[squad]
    away_squad = game.intrasquad_away_squad or "A"
    return "Away" if squad == away_squad else "Home"


def _lineup_label(game, squad):
    """'<word> Lineup' header for Lineup & Setup / its save-toast --
    squad A on a non-intrasquad game just says 'Lineup' (no second
    team to distinguish it from)."""
    if squad == "A" and not game.is_intrasquad:
        return "Lineup"
    return f"{_squad_display(game, squad)} Lineup"


# -----------------------------------------------------------------------
# Pure helpers -- ported verbatim from pages/game_tracking.py (none of
# these touched Streamlit in the original either).
# -----------------------------------------------------------------------

def build_re_lookup(db):
    rows = db.query(RunExpectancy).all()
    return {(r.outs, r.bases, r.count): float(r.re_value) for r in rows}


def compute_re_and_rv(re_lookup, outs_before, bases_before, balls_before, strikes_before,
                       ends_pa, outs_after, bases_after, runs_scored, new_balls=None, new_strikes=None):
    re_before = re_lookup.get((outs_before, bases_before, f"{balls_before}-{strikes_before}"))

    if ends_pa:
        if outs_after is not None and outs_after >= 3:
            re_after = 0.0
        else:
            re_after = re_lookup.get((outs_after, bases_after, "0-0"))
    else:
        re_after = re_lookup.get((outs_before, bases_before, f"{new_balls}-{new_strikes}"))

    run_value = None
    if re_before is not None and re_after is not None:
        run_value = round((re_after + runs_scored) - re_before, 3)

    return re_before, re_after, run_value


def _their_current_pitcher(db, game, pitches):
    """(opponent_player_id, hand) for the "Their pitcher" default when we
    bat vs an external opponent (Oct 2026, Advance Scouting): whoever
    threw our last batting pitch in this game, else their listed starter."""
    for p in reversed(pitches or []):
        if p.is_our_team_batting and p.opponent_player_id is not None:
            op = db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id == p.opponent_player_id).first()
            return p.opponent_player_id, (op.throws if op and op.throws in ("R", "L") else p.opponent_hand)
    if getattr(game, "opponent_starting_pitcher_id", None):
        op = db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id == game.opponent_starting_pitcher_id).first()
        return game.opponent_starting_pitcher_id, (op.throws if op and op.throws in ("R", "L") else None)
    return None, None


def get_current_pitcher_id(game):
    changes = sorted(game.pitching_changes, key=lambda c: (c.pitch_sequence_at_entry, c.created_at or datetime.min))
    if changes:
        return changes[-1].player_id
    return game.starting_pitcher_id


def get_current_squad_b_pitcher_id(game):
    """Squad B has no formal pitching-change history (unlike Squad A's
    PitchingChange-backed get_current_pitcher_id above) -- mirrors the
    same "most recent, falling back to the saved starting pick" idea
    using GamePitch history itself instead: the most recently recorded
    Squad B pitcher from a plate appearance we (Squad A) batted, or the
    saved games.squad_b_starting_pitcher_id if none has been recorded
    yet this game. Used only as a DEFAULT for the live opposing-pitcher
    picker -- always overridable per plate appearance, same as before."""
    our_batting_pitches = sorted(
        [p for p in game.pitches if p.is_our_team_batting and p.opponent_our_player_id],
        key=lambda p: p.pitch_sequence,
    )
    if our_batting_pitches:
        return our_batting_pitches[-1].opponent_our_player_id
    return game.squad_b_starting_pitcher_id


def get_current_slot_occupant_id(slot):
    """Milestone 4 -- batting-side equivalent of get_current_pitcher_id
    above. A slot's current occupant is whoever the most recent
    LineupSubstitution for that slot says entered, falling back to the
    slot's original starter (GameLineupSlot.player_id) if no
    substitution has happened yet."""
    subs = sorted(slot.substitutions, key=lambda s: (s.pitch_sequence_at_entry, getattr(s, "created_at", None) or datetime.min))
    if subs:
        return subs[-1].player_id
    return slot.player_id


def get_current_slot_position_id(slot):
    """Milestone 4 -- same "most recent, fall back to the original"
    idea as get_current_slot_occupant_id, but for the slot's current
    defensive position. A LineupSubstitution's new_position_id is only
    set when the incoming player takes over a DIFFERENT position (NULL
    means "unchanged from before"), so this walks the slot's
    substitution history newest-first for the first non-NULL
    new_position_id, falling all the way back to the slot's original
    starting_position_id if none was ever set."""
    # Dec 21 2026: also counts DefensivePositionSwitch rows (a player moving
    # positions with no sub), in the order everything happened.
    return defense_positions.slot_state_at(slot)[1]


def get_current_opp_slot_position_id(slot):
    """Dec 21 2026: the opponent spot's current defensive position."""
    return defense_positions.slot_state_at(slot)[1]


def fielding_defense_problem(db, game, state, squad_a_slots, squad_b_slots, opponent_lineup_slots, pitch_sequence):
    """Dec 21 2026 (Ryker): why the team in the field doesn't have all eight
    field positions filled for the pitch about to be recorded, or None.
    Three-squad intrasquads aren't checked (the fielding squad isn't fixed)."""
    if game.uses_three_squad_intrasquad:
        return None
    names = {pos.position_id: pos.position_name for pos in db.query(Position).all()}
    if game.is_intrasquad:
        squad = "B" if state["is_our_batting"] else "A"
        slots, label = (squad_b_slots if squad == "B" else squad_a_slots), _squad_display(game, squad)
    elif state["is_our_batting"]:
        slots = opponent_lineup_slots
        label = game.opponent_team.team_name if game.opponent_team else (game.opponent_name or "The opponent")
    else:
        slots, label = squad_a_slots, "Pitt State"
    if not slots:
        return (f"{label} has no lineup saved, so GBO doesn't know who's in the field. "
                "Save their lineup with positions on Lineup & Setup.")
    return defense_positions.problem_text(defense_positions.defense_at(slots, names, pitch_sequence), label)


def _currently_occupied_player_ids(game, squad):
    """Milestone 4 -- every player currently occupying a GameLineupSlot
    for this squad right now (original starters who haven't been subbed
    out, plus anyone substituted in since) -- used to exclude
    already-in-the-lineup players from the incoming-player choices on
    both "Substitute into a slot" and "Add a batting slot," so nobody
    can be picked into two slots at once."""
    slots = [s for s in game.lineup_slots if s.squad == squad]
    return {get_current_slot_occupant_id(s) for s in slots}


def _players_taken_by_other_squads(game, squad):
    """Which players are already committed to a DIFFERENT squad in this
    intrasquad game -- either in another squad's saved batting lineup
    (any slot, subbed-in occupant included) or as another squad's
    starting pitcher. Ryker's ask (Sep 2026): once a guy is picked for
    one team, he shouldn't show up as a pickable option for the other
    team(s) too -- a player can only be on one squad. Used to trim the
    batter/pitcher choices when SETTING UP a squad's lineup, and as the
    final save-time guard against a cross-squad duplicate slipping
    through (see _save below)."""
    other_squads = [s for s in ("A", "B", "C") if s != squad]
    taken = {get_current_slot_occupant_id(s) for s in game.lineup_slots if s.squad in other_squads}
    starting_pitcher_by_squad = {
        "A": game.starting_pitcher_id,
        "B": game.squad_b_starting_pitcher_id,
        "C": game.squad_c_starting_pitcher_id,
    }
    taken |= {starting_pitcher_by_squad[s] for s in other_squads}
    taken.discard(None)
    return taken


def _resolve_current_batting_slot(slots, batter_player_id):
    """Milestone 4 -- which GameLineupSlot the given batter currently
    occupies, used to stamp GamePitch.batting_slot_id at record time.
    Matches on each slot's CURRENT occupant (get_current_slot_occupant_id),
    not its original starter, so a substituted-in player is correctly
    attributed to the slot he entered. Returns None if batter_player_id
    doesn't currently occupy any slot in the list (an external opponent
    batter, or a squad with no saved lineup yet)."""
    if batter_player_id is None:
        return None
    for slot in slots:
        if get_current_slot_occupant_id(slot) == batter_player_id:
            return slot.lineup_slot_id
    return None


def _insert_lineup_slot_at(db, game_id, squad, batting_order_position, player_id, position_id):
    """Milestone 4 -- insert a brand-new GameLineupSlot at an arbitrary
    position in the batting order (an "extra hitter" who wasn't part of
    the original saved lineup, cycling into a scrimmage for reps).
    Every existing slot at or after the insertion point shifts
    batting_order +1, processed highest-order-first with a db.flush()
    after each shift so no two slots are ever briefly equal. Safe
    because every FK that references a slot (LineupSubstitution.
    lineup_slot_id, GamePitch.batting_slot_id) points at the slot's
    stable lineup_slot_id, never at the mutable batting_order value --
    see GameLineupSlot's docstring in models.py. Caller is responsible
    for committing."""
    shifting = (
        db.query(GameLineupSlot)
        .filter(
            GameLineupSlot.game_id == game_id,
            GameLineupSlot.squad == squad,
            GameLineupSlot.batting_order >= batting_order_position,
        )
        .order_by(GameLineupSlot.batting_order.desc())
        .all()
    )
    for slot in shifting:
        slot.batting_order += 1
        db.flush()
    new_slot = GameLineupSlot(
        game_id=game_id, squad=squad, batting_order=batting_order_position,
        player_id=player_id, starting_position_id=position_id,
    )
    db.add(new_slot)
    db.flush()
    return new_slot


def get_arsenal_pitch_type_names(db, pitcher_id, all_pitch_types):
    arsenal = (
        db.query(PlayerPitchArsenal)
        .filter(PlayerPitchArsenal.player_id == pitcher_id, PlayerPitchArsenal.active.is_(True))
        .all()
    )
    if not arsenal:
        return [pt.type_name for pt in all_pitch_types]
    arsenal_type_ids = {a.pitch_type_id for a in arsenal}
    return [pt.type_name for pt in all_pitch_types if pt.pitch_type_id in arsenal_type_ids]


def suggest_next_our_batter(game, lineup_slots):
    """Milestone 4 -- now slot-aware: prefers the last recorded batting
    pitch's batting_slot_id (a direct slot lookup, correct even after a
    substitution), falling back to identity-matching against each
    slot's CURRENT occupant for older, pre-migration pitches where that
    column is NULL. Always returns the resolved slot's CURRENT occupant
    (get_current_slot_occupant_id), not necessarily who started there."""
    if not lineup_slots:
        return None
    our_pa_endings = sorted(
        [p for p in game.pitches if p.is_our_team_batting and p.ends_plate_appearance and p.ab_outcome != "No Result"],
        key=lambda p: p.pitch_sequence,
    )
    if not our_pa_endings:
        return get_current_slot_occupant_id(lineup_slots[0])
    last_pitch = our_pa_endings[-1]
    if last_pitch.batting_slot_id is not None:
        last_slot = next((s for s in lineup_slots if s.lineup_slot_id == last_pitch.batting_slot_id), None)
    else:
        last_batter_id = last_pitch.our_player_id
        last_slot = next((s for s in lineup_slots if get_current_slot_occupant_id(s) == last_batter_id), None)
    if last_slot is None:
        return get_current_slot_occupant_id(lineup_slots[0])
    slot_orders = sorted(s.batting_order for s in lineup_slots)
    current_idx = slot_orders.index(last_slot.batting_order)
    next_order = slot_orders[(current_idx + 1) % len(slot_orders)]
    next_slot = next((s for s in lineup_slots if s.batting_order == next_order), lineup_slots[0])
    return get_current_slot_occupant_id(next_slot)


def suggest_next_squad_b_batter(game, squad_b_slots):
    """Milestone 4 -- see suggest_next_our_batter above; identical
    slot-aware logic, mirrored for Squad B's opponent_our_player_id/
    opponent-side pitch fields."""
    if not squad_b_slots:
        return None
    squad_b_pa_endings = sorted(
        [p for p in game.pitches if not p.is_our_team_batting and p.ends_plate_appearance and p.ab_outcome != "No Result" and p.opponent_our_player_id],
        key=lambda p: p.pitch_sequence,
    )
    if not squad_b_pa_endings:
        return get_current_slot_occupant_id(squad_b_slots[0])
    last_pitch = squad_b_pa_endings[-1]
    if last_pitch.batting_slot_id is not None:
        last_slot = next((s for s in squad_b_slots if s.lineup_slot_id == last_pitch.batting_slot_id), None)
    else:
        last_batter_id = last_pitch.opponent_our_player_id
        last_slot = next((s for s in squad_b_slots if get_current_slot_occupant_id(s) == last_batter_id), None)
    if last_slot is None:
        return get_current_slot_occupant_id(squad_b_slots[0])
    slot_orders = sorted(s.batting_order for s in squad_b_slots)
    current_idx = slot_orders.index(last_slot.batting_order)
    next_order = slot_orders[(current_idx + 1) % len(slot_orders)]
    next_slot = next((s for s in squad_b_slots if s.batting_order == next_order), squad_b_slots[0])
    return get_current_slot_occupant_id(next_slot)


# ---------------------------------------------------------------------
# Three-squad intrasquad mode (Sep 2026) -- helpers below are ONLY ever
# exercised for a game with uses_three_squad_intrasquad=True. See
# Game.uses_three_squad_intrasquad's docstring in models.py for the
# overall design: deliberately ADDITIVE, existing two-squad games are
# completely untouched by any of this.
#
# One structural note that explains several of the functions below:
# is_our_team_batting keeps alternating exactly as compute_current_state
# (UNCHANGED -- not touched by this feature at all) already makes it --
# outs/bases/inning tracking and run-expectancy stay exactly as
# reliable as they've always been. What CHANGES for a three-squad pitch
# is which id column that alternating flag points the BATTER at:
# our_player_id holds the batter when is_our_team_batting is True,
# opponent_our_player_id holds the batter when it's False (and the
# free-picked PITCHER sits in whichever of the two columns isn't the
# batter) -- the same "our_player_id flips role" convention Squad A/
# Squad B already use, just generalized so "our" isn't pinned to Squad
# A specifically. batting_squad ('A'/'B'/'C', stamped on the row
# separately) is what actually records which of the three squads was
# up, independent of that alternating column-role bookkeeping -- see
# _do_record_pitch.
# ---------------------------------------------------------------------

_THREE_SQUAD_ROTATION = {"A": "B", "B": "C", "C": "A"}


def suggest_current_batting_squad(pitches, state):
    """Which squad ('A'/'B'/'C') is up right now, in a three-squad game
    -- auto-suggested default for the live "team up to bat" picker
    (always overridable, same as every other suggestion on this page),
    and also used to resolve batting_squad for a mid-PA pitch/runner
    event so it stays the same squad the PA already started with.
    Deliberately reuses `state` (compute_current_state's UNCHANGED
    output) rather than re-deriving outs/rollover itself: a rollover
    to the next squad happened if and only if the game's inning
    advanced past the last three-squad pitch's own inning -- true
    whether that rollover came from the pitch's own outs_after or from
    a runner event supplying the 3rd out (compute_current_state
    already folds both into `state["inning"]` identically). Falls back
    to 'A' when no three-squad pitch has been recorded yet this game
    (including every ordinary, non-three-squad game, whose pitches
    never set batting_squad at all)."""
    relevant = [p for p in pitches if p.batting_squad]
    if not relevant:
        return "A"
    last = relevant[-1]
    if state["inning"] > last.inning:
        return _THREE_SQUAD_ROTATION.get(last.batting_squad, "A")
    return last.batting_squad


def _three_squad_batter_id(pitch):
    """Which id column holds the BATTER on a given three-squad pitch --
    see the module-level note above this section."""
    return pitch.our_player_id if pitch.is_our_team_batting else pitch.opponent_our_player_id


def _three_squad_pitcher_id(pitch):
    """Which id column holds the PITCHER on a given three-squad pitch
    -- the complement of _three_squad_batter_id, see the note above."""
    return pitch.opponent_our_player_id if pitch.is_our_team_batting else pitch.our_player_id


def suggest_next_squad_batter(game, squad, slots):
    """Three-squad intrasquad games only -- mirrors suggest_next_our_batter/
    suggest_next_squad_b_batter's slot-aware "last PA's slot + 1" logic,
    keyed on GamePitch.batting_squad instead of is_our_team_batting/
    opponent_our_player_id directly (see _three_squad_batter_id for why
    the batter's id isn't in a fixed column here). Returns None when
    this squad has no saved lineup yet -- same free-pick fallback every
    other squad already has."""
    if not slots:
        return None
    squad_pa_endings = sorted(
        [p for p in game.pitches if p.batting_squad == squad and p.ends_plate_appearance and p.ab_outcome != "No Result"],
        key=lambda p: p.pitch_sequence,
    )
    if not squad_pa_endings:
        return get_current_slot_occupant_id(slots[0])
    last_pitch = squad_pa_endings[-1]
    if last_pitch.batting_slot_id is not None:
        last_slot = next((s for s in slots if s.lineup_slot_id == last_pitch.batting_slot_id), None)
    else:
        last_batter_id = _three_squad_batter_id(last_pitch)
        last_slot = next((s for s in slots if get_current_slot_occupant_id(s) == last_batter_id), None)
    if last_slot is None:
        return get_current_slot_occupant_id(slots[0])
    slot_orders = sorted(s.batting_order for s in slots)
    current_idx = slot_orders.index(last_slot.batting_order)
    next_order = slot_orders[(current_idx + 1) % len(slot_orders)]
    next_slot = next((s for s in slots if s.batting_order == next_order), slots[0])
    return get_current_slot_occupant_id(next_slot)


def get_current_three_squad_pitcher_id(game):
    """Three-squad intrasquad games only -- mirrors
    get_current_squad_b_pitcher_id's "most recently used, no formal
    pitching-change history" idea, as a DEFAULT for the live free-pick
    pitcher picker (always overridable per plate appearance). Checks
    whichever of the two id columns actually holds the pitcher on the
    most recent three-squad pitch -- see _three_squad_pitcher_id."""
    candidates = sorted([p for p in game.pitches if p.batting_squad], key=lambda p: p.pitch_sequence)
    if not candidates:
        return None
    return _three_squad_pitcher_id(candidates[-1])


OPP_LINEUP_MAX_SLOTS = 12  # Oct 2026: fall outside-competition games can bat 10+ (extra hitters)


def get_current_opp_slot_occupant_id(slot):
    """Oct 31 2026: opponent-side get_current_slot_occupant_id -- the most
    recent OpponentLineupSubstitution into this spot, else the original."""
    subs = sorted(getattr(slot, "substitutions", None) or [], key=lambda s: (s.pitch_sequence_at_entry, s.created_at))
    if subs:
        return subs[-1].opponent_player_id
    return slot.opponent_player_id


def _opp_last_pa_ending(game):
    endings = [p for p in game.pitches if not p.is_our_team_batting and p.ends_plate_appearance
               and p.ab_outcome != "No Result" and (p.opponent_batting_order or p.opponent_player_id)]
    return max(endings, key=lambda p: p.pitch_sequence) if endings else None


def _opp_restart_since(game, last_ending):
    """True if the opponent went back to the top of their order (an
    OpponentLineupRestart) after their last completed plate appearance."""
    restarts = getattr(game, "opponent_lineup_restarts", None) or []
    if not restarts:
        return False
    if last_ending is None:
        return True
    return any(r.pitch_sequence_at_entry >= last_ending.pitch_sequence for r in restarts)


def suggest_next_opponent_order(game, opponent_lineup_slots=None, batter_id=None):
    """Suggested batting-order # for the next external-opponent batter.
    Oct 2026 (Ryker: outside-competition fall games bat 10+): if the
    picked batter is in the saved opponent lineup, use his slot; otherwise
    wrap at the saved lineup's length, or at the highest order seen this
    game (min 9) when no lineup was saved -- never a hard-coded 9.
    Oct 31 2026: follows opponent substitutions (current occupant of each
    spot) and lineup restarts (back to #1)."""
    if batter_id is not None and opponent_lineup_slots:
        slot = next((s for s in opponent_lineup_slots if get_current_opp_slot_occupant_id(s) == batter_id), None)
        if slot is not None:
            return slot.batting_order
    last = _opp_last_pa_ending(game)
    if last is None:
        return 1
    if _opp_restart_since(game, last):
        return min((s.batting_order for s in opponent_lineup_slots), default=1) if opponent_lineup_slots else 1
    last_order = last.opponent_batting_order
    if not last_order and opponent_lineup_slots:
        slot = next((s for s in opponent_lineup_slots if last.opponent_player_id in
                     (s.opponent_player_id, get_current_opp_slot_occupant_id(s))), None)
        last_order = slot.batting_order if slot else None
    if not last_order:
        return 1
    if opponent_lineup_slots:
        orders = sorted(s.batting_order for s in opponent_lineup_slots)
        later = [o for o in orders if o > last_order]
        return later[0] if later else orders[0]
    opp_orders = [p.opponent_batting_order for p in game.pitches if not p.is_our_team_batting and p.opponent_batting_order]
    wrap = max([9] + opp_orders)
    return (last_order % wrap) + 1


def suggest_next_opponent_lineup_player(game, opponent_lineup_slots):
    """Who's up next for the opponent, from their saved lineup. Oct 31
    2026: uses each spot's CURRENT occupant (substitutions) and the
    batting order # recorded on the last plate appearance, and restarts
    at #1 after an OpponentLineupRestart."""
    if not opponent_lineup_slots:
        return None
    slots = sorted(opponent_lineup_slots, key=lambda s: s.batting_order)
    next_order = suggest_next_opponent_order(game, slots)
    slot = next((s for s in slots if s.batting_order == next_order), slots[0])
    return get_current_opp_slot_occupant_id(slot)


def bases_display(bases_str):
    if not bases_str:
        return "Empty"
    labels = []
    if bases_str[0] == "1":
        labels.append("1st")
    if bases_str[1] == "1":
        labels.append("2nd")
    if bases_str[2] == "1":
        labels.append("3rd")
    return ", ".join(labels) if labels else "Empty"


def suggest_after_state(ab_outcome, bases_before, outs_before):
    b = list(bases_before or "000")
    outs = outs_before
    runs = 0

    def force_advance():
        nonlocal b, runs
        if b[0] == "1":
            if b[1] == "1":
                if b[2] == "1":
                    runs += 1
                b[2] = "1"
            b[1] = "1"
        b[0] = "1"

    if ab_outcome == DROPPED_K_OUTCOME:
        # No out; batter takes 1st, forced runners move up (overridable).
        force_advance()
    elif ab_outcome in K_OUTCOMES + ("Groundout", "Flyout", "Lineout"):
        outs += 1
    elif ab_outcome == "Double Play":
        outs += 2
        if b[0] == "1":
            b[0] = "0"
    elif ab_outcome in ("BB", "IBB", "HBP"):
        force_advance()
    elif ab_outcome == "1B":
        if b[2] == "1":
            runs += 1
            b[2] = "0"
        if b[1] == "1":
            b[2] = "1"
            b[1] = "0"
        if b[0] == "1":
            b[1] = "1"
        b[0] = "1"
    elif ab_outcome == "2B":
        if b[2] == "1":
            runs += 1
            b[2] = "0"
        if b[1] == "1":
            runs += 1
            b[1] = "0"
        if b[0] == "1":
            b[2] = "1"
            b[0] = "0"
        b[1] = "1"
    elif ab_outcome == "3B":
        runs += b.count("1")
        b = ["0", "0", "1"]
    elif ab_outcome == "HR":
        runs += b.count("1") + 1
        b = ["0", "0", "0"]
    elif ab_outcome == "Sac Fly":
        outs += 1
        if b[2] == "1":
            runs += 1
            b[2] = "0"
    elif ab_outcome == "Sac Bunt":
        outs += 1
        if b[0] == "1" and b[1] != "1":
            b[1] = "1"
            b[0] = "0"
    elif ab_outcome == "FC":
        if b[0] == "1":
            b[0] = "0"
        outs += 1
        force_advance()
    elif ab_outcome == "E":
        force_advance()

    # 3rd out ends the half-inning -- any runners still shown on base
    # don't carry over (Ryker, Sept 2026: base state should auto-clear
    # once 3 outs are recorded, not require a manual fix on the "Bases
    # after" field). compute_current_state already treats outs>=3 as
    # 000 for computing the NEXT pitch's starting state either way --
    # this makes the stored bases_after for THIS pitch, and what the
    # picker defaults to, agree with that instead of showing whoever
    # was left on base when the out was made.
    if outs >= 3:
        b = ["0", "0", "0"]
        # Oct 2026: a run can't count on the 3rd out of a force play / the
        # batter-runner (e.g. bases-loaded FC with 2 outs used to suggest
        # 1 run). The coach can still type one in for a timing play.
        runs = 0

    return outs, "".join(b), runs


def check_after_state(outs_before, bases_before, outs_after, runs, unearned=0):
    """Plain-English problem with a hand-entered play result, or None.
    Oct 2026: the number boxes' min/max only limit the browser, so
    impossible results (outs going down, 4 outs, more runs than runners
    plus the batter) could be saved."""
    if outs_after < (outs_before or 0):
        return f"Outs after ({outs_after}) can't be lower than outs before the pitch ({outs_before})"
    if outs_after > 3:
        return "Outs after can't be more than 3"
    max_runs = (bases_before or "000").count("1") + 1
    if runs < 0 or unearned < 0:
        return "Runs can't be negative"
    if runs > max_runs:
        return f"{runs} runs can't score with {max_runs - 1} runner(s) on base"
    return None


def apply_runner_events(bases, outs, events):
    """Folds a chronological list of GameRunnerEvent rows onto a
    (bases, outs) pair -- from_base's bit always clears (the runner
    leaves that base, whether by advancing, scoring, or being put out);
    to_base's bit sets only when there IS one (an out, or a run scored
    via to_base == 4, leaves no base occupied). Each is_out event adds
    one out. Does NOT itself roll to the next half-inning -- callers
    (compute_current_state) apply that uniformly, the same way whether
    the 3rd out came from a PA-ending pitch or a runner event."""
    b = list(bases or "000")
    for ev in events:
        idx = ev.from_base - 1
        if 0 <= idx < 3:
            b[idx] = "0"
        if not ev.is_out and ev.to_base in (2, 3):
            b[ev.to_base - 1] = "1"
        if ev.is_out:
            outs += 1
    return "".join(b), outs


def first_batting_is_ours(game):
    """Which side bats first (the top of the 1st) -- True when our side
    (Squad A, or "us" in an external game) leads off. Away always bats
    first:
      - two-squad intrasquad: Squad A unless intrasquad_away_squad == "B"
      - three-squad intrasquad: Squad A (the A -> B -> C rotation)
      - external game: us unless we're the home team (Oct 2026 fix --
        is_home used to be ignored, so a home game started with us
        batting in the top of the 1st)
    One helper for compute_current_state, replay_game and _inning_display
    so the live state, a Pitch Log replay and the Top/Bot label can never
    disagree about who started (Oct 2026: replay_game always assumed
    Squad A, so editing any pitch of a "B bats first" game flipped every
    pitch's side and swapped the score)."""
    if game is None:
        return True
    if game.is_intrasquad:
        if getattr(game, "uses_three_squad_intrasquad", False):
            return True
        return game.intrasquad_away_squad != "B"
    return game.is_home is not True


def compute_current_state(pitches, runner_events=None, forced_ends=None, game=None):
    """runner_events: every GameRunnerEvent for this game (any order --
    this function sorts and filters). Folded in AFTER the pitch-derived
    state below, using the SAME rollover rule (outs >= 3 -> next half-
    inning) whether the pitch-derived state or a runner event supplied
    the 3rd out -- see GameRunnerEvent's docstring in models.py for why
    this exists at all (mid-PA base-running events previously had no
    way to change bases/outs).

    forced_ends: every GameForcedHalfInningEnd for this game (any
    order). Folded in last, at the same anchor -- but UNCONDITIONALLY
    rolls to the next half-inning (a coach ended it here on purpose),
    regardless of whatever bases/outs the pitch- and runner-event-
    derived state above just computed. See models.GameForcedHalfInningEnd's
    docstring.

    game: optional -- only consulted in the no-pitches-yet branch below,
    to seed is_our_batting correctly for a two-squad intrasquad game
    whose Away squad is B, not the default A (Sep 2026, Ryker: "i want
    to be able to select which team is home and away" -- Away always
    bats first, top of the inning, real baseball convention). Every
    other case (game=None, a non-intrasquad game, or a three-squad
    game, which doesn't use is_our_batting to decide who's up at all --
    see who_is_up_three_squad_batter_and_pitcher) keeps the original
    fixed True (squad A bats first)."""
    runner_events = runner_events or []
    forced_ends = forced_ends or []
    # Sept 2026, Ryker (game #17 incident): a coach clicked "same team
    # continues" AFTER a pitcher's 3rd out had already been recorded as
    # a normal play -- by that point the block below (and the pending-
    # runner-event block further down) had ALREADY rolled the state
    # over to the next half-inning on its own (outs >= 3 always does
    # that, forced-end row or not). The forced_ends loop at the bottom
    # then applied ANOTHER, independent rollover on top -- inning
    # incremented twice, and "same team continues" did nothing to undo
    # the flip that already happened, so it ended up on the OTHER side
    # instead of staying put. already_rolled tracks whether one of
    # those two blocks already advanced the half this pitch's anchor,
    # so the forced_ends loop can correct for it instead of stacking a
    # second, independent rollover on top -- see that loop below.
    already_rolled = False
    if not pitches:
        state = {
            "inning": 1, "is_our_batting": first_batting_is_ours(game), "outs": 0, "bases": "000",
            "balls": 0, "strikes": 0, "pa_pitch_number": 1, "new_pa": True,
        }
        anchor = 0
    else:
        last = pitches[-1]
        anchor = last.pitch_sequence
        if not last.ends_plate_appearance:
            balls, strikes = count_after(last.pitch_outcome, last.balls_before, last.strikes_before)
            state = {
                "inning": last.inning, "is_our_batting": last.is_our_team_batting,
                "outs": last.outs_before, "bases": last.bases_before,
                "balls": balls, "strikes": strikes,
                "pa_pitch_number": (last.pa_pitch_number or 1) + 1, "new_pa": False,
                "current_our_player": last.our_player_id,
                "current_opp_hand": last.opponent_hand,
                "current_opp_order": last.opponent_batting_order,
                "current_opp_player": last.opponent_player_id,
                "current_opp_our_player": last.opponent_our_player_id,
            }
        else:
            outs = last.outs_after if last.outs_after is not None else last.outs_before
            bases = last.bases_after if last.bases_after is not None else "000"
            inning = last.inning
            is_our_batting = last.is_our_team_batting
            if outs >= 3:
                inning += 1
                is_our_batting = not is_our_batting
                outs = 0
                bases = "000"
                already_rolled = True
            state = {
                "inning": inning, "is_our_batting": is_our_batting,
                "outs": outs, "bases": bases,
                "balls": 0, "strikes": 0, "pa_pitch_number": 1, "new_pa": True,
            }

    pending = sorted(
        [e for e in runner_events if e.pitch_sequence_after == anchor],
        key=lambda e: e.created_at,
    )
    if pending:
        bases, outs = apply_runner_events(state["bases"], state["outs"], pending)
        if outs >= 3:
            # A runner event (caught stealing / picked off) supplied the
            # 3rd out mid-PA -- the batter's partial plate appearance
            # (whatever count he'd worked to) just ends with no
            # ends_plate_appearance row of its own, same as any other
            # incomplete trailing PA this schema already tolerates.
            state["inning"] += 1
            state["is_our_batting"] = not state["is_our_batting"]
            outs, bases = 0, "000"
            state["balls"], state["strikes"], state["pa_pitch_number"], state["new_pa"] = 0, 0, 1, True
            for k in ("current_our_player", "current_opp_hand", "current_opp_order", "current_opp_player", "current_opp_our_player"):
                state.pop(k, None)
            already_rolled = True
        state["outs"], state["bases"] = outs, bases

    # Loop (not `any(...)`) so two forced ends anchored at the identical
    # pitch (a real, supported case -- see the game #14 forced-end rows
    # from Sept 2026) each apply their own rollover instead of only one
    # of them counting, matching replay_game's own per-fe loop below.
    # ONLY the first forced_end at this anchor is affected by
    # already_rolled (see module comment above) -- a second forced_end
    # at the same anchor is a genuinely separate, additional rollover
    # (the already-rolled state has been "consumed" by the first one),
    # so it gets the normal unconditional-increment treatment.
    first_fe = True
    for fe in (e for e in forced_ends if e.pitch_sequence_after == anchor):
        if first_fe and already_rolled:
            # The state above already advanced to the next half-inning
            # on its own (a real 3rd out, or a runner event supplying
            # it) before this forced-end was ever recorded -- don't
            # increment the inning again. same_side_continues here
            # means "undo that automatic flip" (flip again, back to
            # the side that was actually still up), not "don't flip"
            # (which is what it means below, for a genuine early end
            # that hadn't rolled over on its own yet).
            if fe.same_side_continues:
                state["is_our_batting"] = not state["is_our_batting"]
        else:
            state["inning"] += 1
            if not fe.same_side_continues:
                state["is_our_batting"] = not state["is_our_batting"]
        state["outs"], state["bases"] = 0, "000"
        state["balls"], state["strikes"], state["pa_pitch_number"], state["new_pa"] = 0, 0, 1, True
        for k in ("current_our_player", "current_opp_hand", "current_opp_order", "current_opp_player", "current_opp_our_player"):
            state.pop(k, None)
        first_fe = False

    return state


def _inning_display(raw_inning, game=None, state=None):
    """compute_current_state's state["inning"] is a raw HALF-inning
    counter -- it increments by 1 every time a half-inning rolls over,
    so a 9-inning game runs 1..18, not 1..9 (see
    compute_staff_game_totals's "raw, inflated inning column" comment,
    and the Pitch Log's "Inn 8" meaning bottom of the 4th). That's fine
    internally, but showing it to a coach unconverted reads as a real
    inning number. Convert it to what a coach actually expects: the
    real inning (1st, 2nd, 3rd...) plus Top/Bottom. Away always bats
    first (raw inning 1), real baseball convention (see
    compute_current_state's away_is_squad_b docstring), so odd raw
    values are always Top and even are always Bottom, regardless of
    which squad is actually away. (Ryker, Sept 2026: scoring the Sept
    15 game live, finishing just the top of the 1st rolled the raw
    counter from 1 to 2, and both the Live Game Dashboard and the
    pitch-entry header printed "Inning 2" -- read as the 2nd inning
    starting, when it was really still the 1st, just the bottom half.)"""
    # Oct 2026 fixes:
    #  - Three-squad intrasquads rotate A -> B -> C one half at a time,
    #    so there's no Top/Bottom and odd/even parity means nothing --
    #    the old version labeled squad C's first turn "2nd (Top)". Show
    #    the half-inning count instead (the header already names which
    #    squad is batting).
    #  - In a two-sided game, a forced half-inning end with "same team
    #    continues" bumps the raw counter WITHOUT switching sides, which
    #    flipped the odd/even parity for the rest of the game (every
    #    later half showed Top/Bot backwards). Top/Bot now comes from
    #    which side is actually batting -- Top whenever the side that
    #    batted first (the away side, per compute_current_state's
    #    starting state) is up.
    if game is not None and getattr(game, "uses_three_squad_intrasquad", False):
        return f"Half-inning {raw_inning}"
    real_inning = (raw_inning + 1) // 2
    if state is not None and "is_our_batting" in state:
        is_top = state["is_our_batting"] == first_batting_is_ours(game)
    else:
        is_top = raw_inning % 2 == 1
    ordinal_suffix = "th" if real_inning % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(real_inning % 10, "th")
    return f"{real_inning}{ordinal_suffix} ({'Top' if is_top else 'Bot'})"


def replay_game(pitches, runner_events, re_lookup, forced_ends=None, game=None):
    """Recompute every pitch's forward-derived chain (balls_before,
    strikes_before, outs_before, bases_before, inning, is_our_team_batting,
    pa_pitch_number, re_before, re_after, run_value) plus the game's
    score totals, by walking the ENTIRE game from the start -- unlike
    compute_current_state (above), which only ever looks at the single
    last-recorded pitch to figure out what the NEXT pitch's state should
    be. This is that same one-step transition, just applied at every
    step of a full replay instead of once at the end.

    Built for the Pitch Log "edit any past pitch" feature (Ryker, Sept
    2026: "can we adjust game tracking to be able and go back and edit
    anything that has happened but not having to undo pitches"). Editing
    an EARLIER pitch's pitch_outcome/ab_outcome/outs_after/bases_after/
    runs_scored_on_play silently desyncs every later pitch's stored
    chain fields, since those were only ever computed once, at insert
    time, from whatever came before them at THAT moment -- nothing
    re-derives them when an earlier row changes. This function is the
    fix: give it the game's full pitch list (with a pending, not-yet-
    committed edit already applied in memory by the caller -- see
    game_tracking_pitch_log_display._save_pitch_log_edit) and every
    GameRunnerEvent, and it returns what SHOULD be stored everywhere,
    so the caller can diff against what IS stored and write only what
    changed.

    Deliberately INPUT, never recomputed/returned, because these are
    facts about what actually happened (or the coach's own judgment
    calls), not something derivable from count math: ab_outcome,
    outs_after, bases_after, runs_scored_on_play, unearned_runs_on_play,
    ends_plate_appearance, pitch_outcome, pitch_type_id, every location/
    contact/batted-ball field, notes, our_player_id, opponent_hand,
    opponent_player_id, opponent_our_player_id, opponent_batting_order,
    batting_slot_id, batting_squad, pitch_sequence. Each historical
    row's own ends_plate_appearance/outs_after/bases_after/
    runs_scored_on_play is trusted as given -- this only recomputes the
    count/RE/RV/inning/side chain that flows FROM those facts, exactly
    the same way compute_current_state does for one pitch at a time.

    inning and is_our_team_batting ARE recomputed/returned (an earlier
    edit that changes how many outs a half-inning took can shift where
    every later half-inning boundary falls) -- but a pitch whose
    recomputed inning/is_our_team_batting differs from what's currently
    stored is also listed separately in side_changed_pitch_ids, because
    that pitch's already-recorded our_player_id/opponent_* identity
    fields describe who was ACTUALLY batting/pitching live and this
    function has no way to know who that should be instead -- reassigning
    those is a human judgment call (see the module docstring's Milestone
    on Pitch Log editing), not something this replay attempts.

    Score reconstruction sums every PA-ending pitch's runs_scored_on_play
    and every runner event's to_base == 4, crediting our_score/
    opponent_score/squad_c_score with the exact same 5-way branch used
    at every other score-mutating site in this file (batting_squad
    'A'/'B'/'C' first, falling back to is_our_team_batting for ordinary
    two-side games) -- except that for a pitch, the is_our_team_batting
    used in that fallback is the just-RECOMPUTED value for that pitch
    (the value this function is about to have the caller write onto the
    row), not the stale stored one -- so the score total this function
    returns always agrees with the inning/side chain it also returns.
    batting_squad itself is never recomputed (same reasoning as player
    identity above: which of three squads was actually up isn't
    derivable from count math), so a three-squad game with a side change
    still needs the same manual review flagged by side_changed_pitch_ids.
    Runner events are simpler: neither their is_our_team_batting nor
    their batting_squad is ever recomputed (events aren't reordered or
    re-attributed by this function), so their score credit always uses
    their own stored values, unchanged.

    Args:
        pitches: every GamePitch for one game (any order -- sorted here
            by pitch_sequence). May already have one pending, not-yet-
            committed edit applied in memory; that's the caller's job.
        runner_events: every GameRunnerEvent for the same game (any
            order -- sorted here, same as compute_current_state).
        forced_ends: every GameForcedHalfInningEnd for the same game
            (any order), folded in at its own pitch_sequence_after the
            same way a runner event supplying the 3rd out is, except it
            ALWAYS forces the rollover (outs to 3, bases to "000",
            inning +1, is_our_team_batting flips) regardless of the
            actual bases/outs at that point, and its own runs_scored is
            credited via the same batting_squad/is_our_team_batting
            5-way branch every other score site here uses -- see
            models.GameForcedHalfInningEnd's docstring. Defaults to
            None/[] so every existing caller (no forced ends yet) is
            unaffected.
        re_lookup: build_re_lookup(db)'s {(outs, bases, count): re_value}
            dict.

    Returns a dict:
        "by_pitch": {game_pitch_id: {"balls_before", "strikes_before",
            "outs_before", "bases_before", "inning", "is_our_team_batting",
            "pa_pitch_number", "re_before", "re_after", "run_value"}}
            for every pitch passed in.
        "side_changed_pitch_ids": game_pitch_ids where the recomputed
            inning or is_our_team_batting differs from what's currently
            stored on that row.
        "our_score", "opponent_score", "squad_c_score": reconstructed
            from scratch (not incremental deltas).
    """
    ordered_pitches = sorted(pitches, key=lambda p: p.pitch_sequence)
    events = list(runner_events or [])
    forced = list(forced_ends or [])
    if game is None:
        # Every caller passes rows from one game -- take it off any of them
        # (Oct 2026: replay used to always start with Squad A batting).
        for row in list(ordered_pitches) + events + forced:
            game = getattr(row, "game", None)
            if game is not None:
                break

    state = {
        "inning": 1, "is_our_batting": first_batting_is_ours(game), "outs": 0, "bases": "000",
        "balls": 0, "strikes": 0, "pa_pitch_number": 1,
    }
    our_score = opponent_score = squad_c_score = 0

    def _credit(batting_squad, is_our_team_batting, runs):
        nonlocal our_score, opponent_score, squad_c_score
        if not runs:
            return
        if batting_squad == "A":
            our_score += runs
        elif batting_squad == "B":
            opponent_score += runs
        elif batting_squad == "C":
            squad_c_score += runs
        elif is_our_team_batting:
            our_score += runs
        else:
            opponent_score += runs

    def _fold_pending(anchor_seq, already_rolled=False):
        pending = sorted(
            (e for e in events if e.pitch_sequence_after == anchor_seq),
            key=lambda e: e.created_at,
        )
        for ev in pending:
            if ev.is_out is False and ev.to_base == 4:
                _credit(ev.batting_squad, ev.is_our_team_batting, 1)
        if pending:
            bases, outs = apply_runner_events(state["bases"], state["outs"], pending)
            if outs >= 3:
                state["inning"] += 1
                state["is_our_batting"] = not state["is_our_batting"]
                outs, bases = 0, "000"
                state["balls"], state["strikes"], state["pa_pitch_number"] = 0, 0, 1
                already_rolled = True
            state["outs"], state["bases"] = outs, bases

        # Forced half-inning ends (models.GameForcedHalfInningEnd) --
        # same anchor convention, but ALWAYS roll over (a coach ended
        # it here on purpose, regardless of the real out count) and
        # credit its own runs_scored, all-earned, to whichever score
        # column its batting_squad/is_our_team_batting resolves to.
        #
        # Sept 2026, Ryker (game #17 incident): mirrors the identical
        # fix in compute_current_state above -- see its module comment.
        # already_rolled (passed in from this pitch's own outs>=3
        # rollover in the main loop below, or set just above from a
        # runner event's own outs>=3 rollover) means the half-inning at
        # this exact anchor already flipped on its own before any
        # forced_end row existed. Only the FIRST forced_end at this
        # anchor is affected: for it, same_side_continues=True means
        # "undo that automatic flip" (flip back), not "don't flip" --
        # and the inning is NOT incremented again. A second forced_end
        # at the same anchor is a genuinely separate, additional
        # rollover (already_rolled has been "consumed" by the first
        # one), so it gets the normal unconditional treatment.
        first_fe = True
        for fe in (e for e in forced if e.pitch_sequence_after == anchor_seq):
            _credit(fe.batting_squad, fe.is_our_team_batting, fe.runs_scored)
            if first_fe and already_rolled:
                if fe.same_side_continues:
                    state["is_our_batting"] = not state["is_our_batting"]
            else:
                state["inning"] += 1
                if not fe.same_side_continues:
                    state["is_our_batting"] = not state["is_our_batting"]
            state["outs"], state["bases"] = 0, "000"
            state["balls"], state["strikes"], state["pa_pitch_number"] = 0, 0, 1
            first_fe = False

    by_pitch = {}
    side_changed_pitch_ids = []

    # Events recorded before this game's very first pitch (anchor 0),
    # same convention compute_current_state uses for an empty pitch list.
    _fold_pending(0)

    for p in ordered_pitches:
        by_pitch[p.game_pitch_id] = {
            "balls_before": state["balls"],
            "strikes_before": state["strikes"],
            "outs_before": state["outs"],
            "bases_before": state["bases"],
            "inning": state["inning"],
            "is_our_team_batting": state["is_our_batting"],
            "pa_pitch_number": state["pa_pitch_number"],
        }
        if state["inning"] != p.inning or state["is_our_batting"] != p.is_our_team_batting:
            side_changed_pitch_ids.append(p.game_pitch_id)

        ends_pa = bool(p.ends_plate_appearance)
        if ends_pa:
            new_balls = new_strikes = None
        else:
            new_balls, new_strikes = count_after(p.pitch_outcome, state["balls"], state["strikes"])

        re_before, re_after, run_value = compute_re_and_rv(
            re_lookup, state["outs"], state["bases"], state["balls"], state["strikes"],
            ends_pa, p.outs_after if ends_pa else None, p.bases_after if ends_pa else None,
            (p.runs_scored_on_play or 0) if ends_pa else 0,
            new_balls=new_balls, new_strikes=new_strikes,
        )
        by_pitch[p.game_pitch_id]["re_before"] = re_before
        by_pitch[p.game_pitch_id]["re_after"] = re_after
        by_pitch[p.game_pitch_id]["run_value"] = run_value

        if ends_pa and p.runs_scored_on_play:
            # Use the just-recomputed is_our_team_batting (state["is_our_batting"],
            # already stashed above as this pitch's "is_our_team_batting" result)
            # rather than the pitch's own stale stored value, so the score this
            # function returns always agrees with the side/inning chain it also
            # returns -- see docstring.
            _credit(p.batting_squad, state["is_our_batting"], p.runs_scored_on_play)

        pitch_rolled_over = False
        if not ends_pa:
            state["balls"], state["strikes"] = new_balls, new_strikes
            state["pa_pitch_number"] = (state["pa_pitch_number"] or 1) + 1
            # inning/is_our_batting/outs/bases are unchanged by a pitch
            # that doesn't end the PA.
        else:
            outs = p.outs_after if p.outs_after is not None else state["outs"]
            bases = p.bases_after if p.bases_after is not None else "000"
            inning = state["inning"]
            is_our_batting = state["is_our_batting"]
            if outs >= 3:
                inning += 1
                is_our_batting = not is_our_batting
                outs, bases = 0, "000"
                pitch_rolled_over = True
            state["inning"], state["is_our_batting"] = inning, is_our_batting
            state["outs"], state["bases"] = outs, bases
            state["balls"], state["strikes"], state["pa_pitch_number"] = 0, 0, 1

        # Sept 2026, Ryker (game #17 incident): tell _fold_pending whether
        # THIS pitch's own outs>=3 already rolled the half over, so a
        # forced_end anchored at this same pitch_sequence (the "same team
        # continues" button clicked after a real 3rd out already posted)
        # doesn't stack a second rollover on top -- see _fold_pending's
        # own comment and compute_current_state's module comment above.
        _fold_pending(p.pitch_sequence, already_rolled=pitch_rolled_over)

    return {
        "by_pitch": by_pitch,
        "side_changed_pitch_ids": side_changed_pitch_ids,
        "our_score": our_score,
        "opponent_score": opponent_score,
        "squad_c_score": squad_c_score,
    }


def _insert_missed_pitch_at(db, game_id, anchor_seq, field_values):
    """Insert a brand-new GamePitch immediately after the pitch at
    pitch_sequence == anchor_seq, shifting every later pitch (and every
    other table that anchors to a specific pitch_sequence) up by one to
    make room. Ryker, Sept 2026: "if i missed a pitch in game tracking
    how can we go in and add it to where it should be so i don't have
    to undo all of the pitches."

    pitch_sequence has no DB uniqueness constraint (see GamePitch's
    docstring in models.py, and the Pitch Log delete handler's comment
    about a deleted pitch leaving a harmless gap) -- it's purely an
    ordering column -- so this is safe the same way _insert_lineup_
    slot_at's batting_order shift is: every row with pitch_sequence >
    anchor_seq shifts +1, highest-first with a db.flush() after each so
    no two pitches are ever briefly equal, then the new pitch is
    inserted at the now-empty anchor_seq + 1.

    Four OTHER tables anchor to a specific pitch_sequence value instead
    of owning a row in the pitch sequence themselves --
    GameRunnerEvent.pitch_sequence_after, GameForcedHalfInningEnd.
    pitch_sequence_after, PitchingChange.pitch_sequence_at_entry,
    LineupSubstitution.pitch_sequence_at_entry -- each meaning "this
    happened right after the pitch with THIS pitch_sequence." Shifting
    the pitches without also shifting these would leave them silently
    pointing at the wrong pitch once numbers move, so every anchor
    STRICTLY GREATER than anchor_seq shifts +1 too, for the same reason
    and by the same amount.

    An anchor sitting at EXACTLY anchor_seq is genuinely ambiguous -- it
    means "right after the anchor pitch," which could mean before OR
    after the newly inserted pitch, and only the coach knows which.
    Left unshifted here (at worst off by one pitch, never corrupted),
    but every such anchor found is returned so the caller can warn the
    coach instead of silently guessing -- same "flag it for human
    judgment" posture as replay_game's side_changed_pitch_ids.

    field_values must supply every NOT NULL GamePitch column other than
    game_id/pitch_sequence (set here) -- including a placeholder
    inning/is_our_team_batting; replay_game recomputes and overwrites
    both immediately afterward, same as it does for every other pitch,
    so the caller's guess for those two only needs to be valid, not
    correct.

    Deliberately NOT extended to three-squad intrasquad games in this
    first version -- batting_squad rotation is a rabbit hole of its own
    (see the three-squad helpers above) and no three-squad game has hit
    this need yet. Caller is responsible for guarding that.

    Returns (new_pitch, coincident_anchor_labels) -- new_pitch is
    flushed (has a real game_pitch_id) but never committed here; caller
    decides whether to commit (confirm) or just close the session
    without committing (preview -- discarded on close, same as every
    other Pitch Log preview)."""
    shifting_pitches = (
        db.query(GamePitch)
        .filter(GamePitch.game_id == game_id, GamePitch.pitch_sequence > anchor_seq)
        .order_by(GamePitch.pitch_sequence.desc())
        .all()
    )
    for p in shifting_pitches:
        p.pitch_sequence += 1
        db.flush()

    coincident_anchor_labels = []

    def _shift_anchors(model, column, label):
        greater = db.query(model).filter(model.game_id == game_id, column > anchor_seq).all()
        for row in greater:
            setattr(row, column.key, getattr(row, column.key) + 1)
        if db.query(model).filter(model.game_id == game_id, column == anchor_seq).count():
            coincident_anchor_labels.append(label)

    _shift_anchors(GameRunnerEvent, GameRunnerEvent.pitch_sequence_after, "a runner event")
    _shift_anchors(GameForcedHalfInningEnd, GameForcedHalfInningEnd.pitch_sequence_after, "a forced half-inning end")
    _shift_anchors(PitchingChange, PitchingChange.pitch_sequence_at_entry, "a pitching change")
    _shift_anchors(LineupSubstitution, LineupSubstitution.pitch_sequence_at_entry, "a lineup substitution")
    _shift_anchors(OpponentLineupSubstitution, OpponentLineupSubstitution.pitch_sequence_at_entry, "an opponent substitution")
    _shift_anchors(OpponentLineupRestart, OpponentLineupRestart.pitch_sequence_at_entry, "an opponent lineup restart")
    _shift_anchors(DefensivePositionSwitch, DefensivePositionSwitch.pitch_sequence_at_entry, "a position switch")
    db.flush()

    new_pitch = GamePitch(game_id=game_id, pitch_sequence=anchor_seq + 1, **field_values)
    db.add(new_pitch)
    db.flush()
    return new_pitch, coincident_anchor_labels


def _current_pa_pitches(pitches, state=None):
    """Trailing pitches of the still-open plate appearance -- everything
    after the last pitch that ended a PA (sorted ascending, same order
    as the `pitches` argument). Naturally empty right when a PA just
    ended (compute_current_state's `new_pa` is True then, since the
    very last pitch itself has ends_plate_appearance=True and the walk
    below stops immediately), non-empty mid-PA. Used by
    live_pitch_sequence_display.

    Oct 2026 fix (Ryker, 9/17 game): an inning that ends on a caught
    stealing / pickoff (or a forced end) leaves the batter's partial PA
    with no ends_plate_appearance row, so the old walk kept showing
    those pitches as "This At-Bat" for the NEXT half-inning's hitter.
    Now: if compute_current_state says a new PA is starting, there are
    no current-PA pitches, and the walk also stops at a half-inning
    change."""
    if state is not None and state.get("new_pa"):
        return []
    current = []
    half = None
    for p in reversed(pitches):
        if p.ends_plate_appearance:
            break
        key = (p.inning, bool(p.is_our_team_batting))
        if half is None:
            half = key
        elif key != half:
            break
        current.append(p)
    return list(reversed(current))


def _resolve_current_pitcher_id_for_stats(game, state):
    """The player_id (from OUR roster) currently on the mound, for
    live_game_dashboard's stat line -- always resolvable when we're the
    ones pitching (get_current_pitcher_id), and resolvable when a Squad
    B intrasquad pitcher is up (get_current_squad_b_pitcher_id, also
    always one of our own players). Returns None only when we're
    batting against a genuine external opponent, whose pitcher is an
    OpponentPlayer, not a Player -- game_stats.py's
    get_pitching_pitches() has no way to look that player up (see its
    docstring), so there's no stat line to show for them.

    Three-squad intrasquad games are handled first and separately --
    see suggest_current_batting_squad's module-level note for the
    "pitcher sits in whichever of our_player_id/opponent_our_player_id
    isn't the batter" convention this mirrors."""
    if game.uses_three_squad_intrasquad:
        if not state["new_pa"]:
            cur_our, cur_opp = state.get("current_our_player"), state.get("current_opp_our_player")
            return cur_opp if state["is_our_batting"] else cur_our
        return get_current_three_squad_pitcher_id(game)
    if state["is_our_batting"]:
        if game.is_intrasquad:
            return get_current_squad_b_pitcher_id(game)
        return None
    return get_current_pitcher_id(game)


def _resolve_current_hitter_id_for_stats(game, state, squad_a_slots, squad_b_slots, squad_c_slots=None):
    """Mirrors _resolve_current_pitcher_id_for_stats for the current
    batter. Mid-PA (state['new_pa'] is False), the committed identity
    is already on `state`. At the start of a new PA, nothing's been
    committed yet, so this falls back to the same suggestion the
    who's-up picker itself shows (suggest_next_our_batter /
    suggest_next_squad_b_batter / suggest_next_squad_batter) -- a
    reasonable "who's up" answer for a dashboard even before the coach
    has explicitly confirmed it. Returns None for a genuine external
    opponent's batter (an OpponentPlayer, not one of our own Players --
    no game_stats.py line available for them, same reasoning as the
    pitcher side)."""
    if game.uses_three_squad_intrasquad:
        if not state["new_pa"]:
            cur_our, cur_opp = state.get("current_our_player"), state.get("current_opp_our_player")
            return cur_our if state["is_our_batting"] else cur_opp
        squad = suggest_current_batting_squad(game.pitches, state)
        slots = {"A": squad_a_slots, "B": squad_b_slots, "C": squad_c_slots or []}.get(squad, [])
        return suggest_next_squad_batter(game, squad, slots) if slots else None
    if not state["new_pa"]:
        if state["is_our_batting"]:
            return state.get("current_our_player")
        if game.is_intrasquad:
            return state.get("current_opp_our_player")
        return None
    if state["is_our_batting"]:
        return suggest_next_our_batter(game, squad_a_slots) if squad_a_slots else None
    if game.is_intrasquad:
        return suggest_next_squad_b_batter(game, squad_b_slots) if squad_b_slots else None
    return None


def _ends_plate_appearance(state, outcome, force=False):
    """force=True (from the "This pitch ends the at-bat" override
    checkbox, see pitch_outcome_dependent_fields) makes the AB Result
    picker show up regardless of the ball/strike math below -- a
    manual escape hatch for anything the automatic count doesn't
    already cover (Ryker, Sept 2026: needed a guaranteed way to record
    a hit-by-pitch, or confirm a walk, no matter what count it
    happened on)."""
    new_balls, new_strikes = count_after(outcome, state["balls"], state["strikes"])
    ends_pa = (force or outcome in ("In Play", "HBP", IBB_OUTCOME) or new_balls >= 4
               or (new_strikes >= 3 and outcome != "Foul"))
    return ends_pa, new_balls, new_strikes


def _game_label(g):
    loc = "vs" if g.is_home else ("@" if g.is_home is False else "vs (neutral)")
    season_label = f"[{g.season.season_name}] " if g.season else ""
    return f"{season_label}{g.game_date.strftime('%Y-%m-%d (%a)')} — {loc} {_opponent_display_name(g)} ({g.status}) — {g.our_score}-{g.opponent_score}"


# _build_clickable_widget used to be defined here directly -- moved to
# the repo-root click_widgets.py (see that module's docstring, including
# the Aug 2026 pivot away from register_click_to_numeric's broken
# FigureWidget.on_click() round-trip to click_widgets.click_target()'s
# plain client-side listener) so Command Tracker's location widgets can
# reuse the exact same click-capture code instead of a second
# copy-pasted implementation. build_clickable_widget aliased back to its
# original name on import so every call site below is unchanged;
# click_target() is used via the click_widgets module directly at each
# output_widget(...) call site (see live_tracking_body/video review UI).
import click_widgets  # noqa: E402
from analytics.pitch_card import PITCH_DIGIT  # noqa: E402  (Ryker's 1 FB, 2 CB, 3 SL, 4 CH, 5 CT digits)

# Oct 2026, Ryker: drag-and-drop bases. The diamond's config (runners,
# cause lists, roster) comes from the server as JSON on the element; moves
# queue up client-side and one Confirm sends them all as a single input.
_DIAMOND_JS = r"""
(function(){
  if (window.gboDiamondInit) return;
  var BASE = {1: '1st', 2: '2nd', 3: '3rd', 4: 'Home', out: 'Out'};
  window.gboDiamondInit = function(root){
    if (!root || root.__gboInit) return; root.__gboInit = true;
    var cfg = JSON.parse(root.getAttribute('data-config'));
    var occ = {};                       // base -> runner key
    var runners = {};                   // key -> {name, who, base}
    Object.keys(cfg.bases).forEach(function(b){
      var r = cfg.bases[b]; if (!r) return;
      var k = 'r' + b; runners[k] = {name: r.name, who: r.who || '', base: +b}; occ[b] = k;
    });
    var moves = [];
    var list = root.querySelector('.gbo-dia-moves'), bar = root.querySelector('.gbo-dia-bar');
    function chip(k){
      var r = runners[k], el = document.createElement('div');
      el.className = 'gbo-dia-chip'; el.textContent = r.name; el.setAttribute('data-k', k);
      el.title = 'Drag to the base he reached, or to Out';
      return el;
    }
    function draw(){
      root.querySelectorAll('.gbo-dia-chip').forEach(function(c){ c.remove(); });
      Object.keys(occ).forEach(function(b){
        var slot = root.querySelector('.gbo-dia-base[data-base="' + b + '"]');
        if (slot && occ[b]) slot.appendChild(chip(occ[b]));
      });
      list.innerHTML = '';
      moves.forEach(function(m, i){
        var row = document.createElement('div'); row.className = 'gbo-dia-move';
        var causes = m.to === 'out' ? cfg.out_causes : cfg.advance_causes;
        var sel = '<select data-i="' + i + '" data-f="cause">' + causes.map(function(c){
          return '<option' + (c === m.cause ? ' selected' : '') + '>' + c + '</option>'; }).join('') + '</select>';
        var who = '<select data-i="' + i + '" data-f="who"><option value="">Runner (unknown)</option>' + cfg.roster.map(function(o){
          return '<option value="' + o.v + '"' + (o.v === m.who ? ' selected' : '') + '>' + o.label + '</option>'; }).join('') + '</select>';
        row.innerHTML = '<span class="gbo-dia-path">' + BASE[m.from] + ' &rarr; ' + BASE[m.to] + '</span>' + sel + who +
                        '<button type="button" class="btn btn-sm btn-outline-secondary" data-undo="' + i + '">&times;</button>';
        list.appendChild(row);
      });
      bar.style.display = moves.length ? '' : 'none';
      root.querySelector('.gbo-dia-confirm').textContent = 'Save ' + moves.length + ' runner move' + (moves.length === 1 ? '' : 's');
    }
    function undoFrom(i){
      // take back move i and everything after it (later moves may depend on it)
      for (var j = moves.length - 1; j >= i; j--){
        var m = moves[j], k = m.k;
        if (m.to !== 'out' && m.to !== 4) delete occ[m.to];
        occ[m.from] = k; runners[k].base = m.from;
      }
      moves = moves.slice(0, i); draw();
    }
    list.addEventListener('change', function(e){
      var i = +e.target.getAttribute('data-i'), f = e.target.getAttribute('data-f');
      if (!isNaN(i) && f) { moves[i][f] = e.target.value; if (f === 'who') runners[moves[i].k].who = e.target.value; }
    });
    list.addEventListener('click', function(e){
      var u = e.target.getAttribute && e.target.getAttribute('data-undo'); if (u !== null && u !== undefined) undoFrom(+u);
    });
    root.querySelector('.gbo-dia-clear').addEventListener('click', function(){ undoFrom(0); });
    root.querySelector('.gbo-dia-confirm').addEventListener('click', function(){
      if (!moves.length) return;
      Shiny.setInputValue(cfg.input, {moves: moves.map(function(m){ return {from: m.from, to: m.to, cause: m.cause, who: m.who}; }), t: Date.now()}, {priority: 'event'});
    });
    var drag = null;
    root.addEventListener('pointerdown', function(e){
      var c = e.target.closest && e.target.closest('.gbo-dia-chip'); if (!c) return;
      e.preventDefault();
      var g = c.cloneNode(true); g.classList.add('gbo-dia-ghost'); document.body.appendChild(g);
      drag = {k: c.getAttribute('data-k'), ghost: g, src: c}; c.classList.add('gbo-dia-dragging');
      move(e);
    });
    function move(e){ if (!drag) return; drag.ghost.style.left = (e.clientX - 28) + 'px'; drag.ghost.style.top = (e.clientY - 16) + 'px';
      root.querySelectorAll('.gbo-dia-drop').forEach(function(z){
        var r = z.getBoundingClientRect(); z.classList.toggle('gbo-dia-over', e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom);
      });
    }
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', function(e){
      if (!drag) return;
      var d = drag; drag = null; d.ghost.remove(); d.src.classList.remove('gbo-dia-dragging');
      var hit = null;
      root.querySelectorAll('.gbo-dia-drop').forEach(function(z){
        var r = z.getBoundingClientRect(); z.classList.remove('gbo-dia-over');
        if (e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) hit = z.getAttribute('data-base');
      });
      if (!hit) return;
      var r = runners[d.k], from = r.base, to = hit === 'out' ? 'out' : +hit;
      var msg = root.querySelector('.gbo-dia-msg'); msg.textContent = '';
      if (to !== 'out' && to <= from) { msg.textContent = 'Runners only move forward -- drag to a later base, Home, or Out.'; return; }
      if (to !== 'out' && to !== 4 && occ[to]) { msg.textContent = 'Someone is on ' + BASE[to] + ' -- move the lead runner first.'; return; }
      delete occ[from];
      if (to !== 'out' && to !== 4) { occ[to] = d.k; r.base = to; }
      moves.push({k: d.k, from: from, to: to, who: r.who, cause: to === 'out' ? cfg.out_causes[0] : cfg.advance_causes[0]});
      draw();
    });
    draw();
  };
})();
"""

# Oct 2026: keyboard shortcuts for the live charter (Track-A-Pitch / chartIT
# style). Only acts while Live Tracking's Record button is on screen and
# never while typing in a text box (Enter in the pitch-code box applies the
# code; Enter in the notes box records). __NS__ is the module namespace.
_SHORTCUT_JS = """
(function(){
  if (window.__gboGtKeys) return; window.__gboGtKeys = true;
  var NS = '__NS__';
  var OUT = {b: 'Ball', c: 'Called Strike', s: 'Swing and Miss', f: 'Foul', x: 'In Play', h: 'HBP'};
  function el(id){ return document.getElementById(NS + id); }
  function setSel(id, v){
    var s = el(id); if (!s) return false;
    if (s.selectize) { s.selectize.setValue(v); return true; }
    if (![].some.call(s.options, function(o){ return o.value === v; })) return false;
    s.value = v; s.dispatchEvent(new Event('change', {bubbles: true})); return true;
  }
  function flash(id){ var s = el(id); if (!s) return; s.classList.add('gbo-key-flash'); setTimeout(function(){ s.classList.remove('gbo-key-flash'); }, 350); }
  document.addEventListener('keydown', function(e){
    var rec = el('record_pitch_btn');
    if (!rec || !rec.offsetParent || e.metaKey || e.ctrlKey || e.altKey) return;
    var t = e.target, tag = (t && t.tagName) || '';
    var typing = tag === 'TEXTAREA' || tag === 'SELECT' || (tag === 'INPUT' && !/checkbox|radio|button/.test(t.type));
    if (e.key === 'Enter') {
      if (t && t.id === NS + 'pitch_code_input') { e.preventDefault(); var a = el('apply_pitch_code_btn'); if (a) a.click(); t.blur(); return; }
      if (typing && t.id !== NS + 'pitch_notes_input') return;
      if (tag === 'BUTTON') return;
      e.preventDefault(); if (!rec.disabled) rec.click(); return;
    }
    if (typing) return;
    var k = (e.key || '').toLowerCase();
    if (OUT[k]) { if (setSel('pitch_outcome_select', OUT[k])) { e.preventDefault(); flash('pitch_outcome_select'); } return; }
    if (/^[1-5]$/.test(k)) {
      var m = el('gt_digit_map'); var map = m ? JSON.parse(m.getAttribute('data-map') || '{}') : {};
      if (map[k] && setSel('pitch_type_select', map[k])) { e.preventDefault(); flash('pitch_type_select'); }
    }
  });
  document.addEventListener('click', function(e){
    var b = e.target && e.target.closest ? e.target.closest('#' + NS + 'record_pitch_btn, #' + NS + 'undo_last_pitch_btn') : null;
    if (!b) return;
    setTimeout(function(){ b.disabled = true; setTimeout(function(){ b.disabled = false; }, 1200); }, 0);
  }, true);
})();
"""
from click_widgets import build_clickable_widget as _build_clickable_widget  # noqa: E402


@module.ui
def game_tracking_ui():
    return ui.div(
        ui_helpers.page_header("Game Tracking"),
        ui.output_ui("season_manage_section"),
        ui.output_ui("season_filter_picker"),
        ui.output_ui("game_picker"),
        ui.output_ui("new_game_season_picker"),
        ui.output_ui("new_game_opponent_picker"),
        ui.output_ui("new_game_form_body"),
        ui.output_ui("no_game_notice"),
        ui.output_ui("game_header"),
        ui.output_ui("game_tabs"),
        ui_helpers.page_footer(),
        # Oct 2026: step-by-step Live Tracking on phones/tablets -- decides
        # the mode once, as the page loads (see game_tracking_step_display).
        ui.tags.script(game_tracking_step_display.STEP_JS),
        ui.tags.script(f"gboStepModeInit('{module.resolve_id('step_mode')}');"),
    )


@module.server
def game_tracking_server(input, output, session, app_state):
    _refresh_tick = reactive.Value(0)
    _pa_tick = reactive.Value(0)
    _active_game_id = reactive.Value(None)
    _is_submitting = reactive.Value(False)  # duplicate-submission guard for _record_pitch, see module docstring

    # Pitch Log edit/delete -- same lazy per-row button registration shape
    # as Video Review's _registered_clip_match_ids (and as Command Tracker's own
    # pitch log, shiny_app/modules/command_tracker.py's
    # _registered_pitch_row_ids), applied to GamePitch rows instead of
    # video clips. Only one row can be mid-edit or mid-delete-confirm at
    # once, so those two states are fixed-id reactive.Values rather than
    # needing per-row storage themselves -- the per-row buttons only need
    # to know their OWN pitch id, which they get via closure at
    # registration time (see _register_pitch_row_handlers).
    _registered_pitch_row_ids = set()
    _gt_editing_pitch_id = reactive.Value(None)
    _gt_pending_delete_pitch_id = reactive.Value(None)
    _pitch_log_limit = reactive.Value(50)  # "Load more" bumps this by 50 at a time -- see pitch_log_body
    # Oct 2026: Data Health "Fix" on one ball in play -> (game_id, game_pitch_id).
    # Held here until that game is active, then opens Pitch Log on that pitch.
    _gt_fix_target = reactive.Value(None)
    # Set only while a state-affecting Pitch Log edit (pitch_outcome/
    # ab_outcome/ends_plate_appearance/outs_after/bases_after/
    # runs_scored_on_play/unearned_runs_on_play) is awaiting the
    # coach's explicit "Confirm & Save" -- holds the pending edit's
    # values plus the replay_game()-computed preview to render. See
    # game_tracking_pitch_log_display.py's module docstring for the
    # full preview-then-confirm design (Sept 2026, Ryker: "can we
    # adjust game tracking to be able and go back and edit anything
    # that has happened but not having to undo pitches").
    _gt_pl_pending_preview = reactive.Value(None)
    # Pending "End half-inning after this pitch" confirmation (Pitch Log
    # retroactive fix -- see forced_half_inning_end_panel above for the
    # live version, and game_tracking_pitch_log_display.py for how this
    # is built/rendered/confirmed). A separate Value from
    # _gt_pl_pending_preview above rather than reusing it -- inserting a
    # brand-new GameForcedHalfInningEnd is a different shape of pending
    # action from "here's the edited pitch's replay preview", and
    # keeping them separate avoids teaching that dict two shapes.
    _gt_pl_pending_forced_end = reactive.Value(None)
    # Retroactive "Log runner event after this pitch" (Pitch Log --
    # the counterpart to the live "+ Log a runner event" form in
    # runner_events_panel below, which can only ever anchor to
    # whatever pitch was just thrown; this one can anchor to ANY
    # past pitch in an already-tracked game, live or completed --
    # Ryker, Sept 2026: "if i need to add a runner event to
    # something that i logged before how do i do that"). Two
    # separate Values, same reasoning as the forced-end pair above:
    # _gt_pl_adding_runner_event_pitch_id is which pitch's row has
    # the add-form open (None otherwise); _gt_pl_pending_runner_add
    # is the built-but-not-yet-saved preview once that form is
    # submitted (see game_tracking_pitch_log_display.py).
    _gt_pl_adding_runner_event_pitch_id = reactive.Value(None)
    _gt_pl_pending_runner_add = reactive.Value(None)
    # Retroactive "Insert a missed pitch" (Pitch Log -- Ryker, Sept
    # 2026: "if i missed a pitch in game tracking how can we go in and
    # add it to where it should be so i don't have to undo all of the
    # pitches"). Same two-Values shape as the runner-add pair above:
    # _gt_pl_inserting_pitch_id is which pitch's row has the "insert
    # missed pitch after this" form open (None otherwise);
    # _gt_pl_pending_insert is the built-but-not-yet-saved preview once
    # that form is submitted -- see _insert_missed_pitch_at below and
    # game_tracking_pitch_log_display.py. Scoped to ordinary (non-
    # three-squad) games for now -- see _insert_missed_pitch_at's
    # docstring.
    _gt_pl_inserting_pitch_id = reactive.Value(None)
    _gt_pl_pending_insert = reactive.Value(None)
    _runner_event_form_open = reactive.Value(False)  # collapsed by default -- see runner_events_panel (Ryker, 2026-08-26)
    _forced_end_form_open = reactive.Value(False)  # collapsed by default -- see forced_half_inning_end_panel (Ryker, Sept 2026)

    # Runner Events Log tab (Sept 2026, Ryker: "also need to be able to
    # edit runner events such as wild pitch, stolen base etc.") -- same
    # editing/delete/preview-then-confirm shape as Pitch Log, since a
    # GameRunnerEvent feeds replay_game exactly like a GamePitch does.
    # See game_tracking_runner_events_display.py's module docstring.
    _registered_runner_event_row_ids = set()
    _gt_re_editing_event_id = reactive.Value(None)
    # Holds either an edit-preview (kind="edit", built after "Save" on a
    # state-affecting field change) or a delete-preview (kind="delete",
    # built immediately on "Delete" -- deleting an event always needs a
    # replay pass too, since it might have supplied an out or a base
    # advance later state depends on, unlike Pitch Log's delete which
    # is safe without one; see game_tracking_runner_events_display.py).
    # No separate pending-delete Value needed -- delete has no form of
    # its own to show before its preview, unlike edit.
    _gt_re_pending_preview = reactive.Value(None)

    def _bump_refresh():
        _refresh_tick.set(_refresh_tick() + 1)

    def _bump_pa():
        _pa_tick.set(_pa_tick() + 1)

    def _access_ok():
        if not app_state.is_authenticated():
            return False
        return app_state.role_name() in ALLOWED_ROLES

    def _can_edit():
        return app_state.can_edit_sessions() or app_state.role_name() in ("Data Analyst", "Video Coordinator")

    def _resolve_current_opponent_batter_id(game, state):
        """Milestone 3 -- see module docstring. Which OpponentPlayer is
        up right now, for opponent_scouting_card below -- only
        meaningful when we're pitching (state['is_our_batting'] is
        False) against a genuine external opponent (never intrasquad,
        which has no OpponentPlayer rows at all -- Squad B batters are
        just our own Players, already covered by
        _resolve_current_hitter_id_for_stats). Mid-PA, the committed
        identity already lives on state (compute_current_state's
        'current_opp_player'). At the start of a new PA, nothing's
        committed yet, so this reads whatever's currently selected in
        opp_roster_player_select -- the same picker
        who_is_up_identity_picker shows, defined in a separate render
        block, so reading it here is fine (see this file's read/define
        rule)."""
        if game.is_intrasquad or state["is_our_batting"]:
            return None
        if not state["new_pa"]:
            return state.get("current_opp_player")
        if "opp_roster_player_select" in input and input.opp_roster_player_select():
            return int(input.opp_roster_player_select())
        return None

    def _load_tracking_context(db, game_id):
        game = (
            db.query(Game)
            .options(
                # selectinload, not joinedload (Oct 2026 egress fix): three
                # joined collections multiplied into changes x events x ends
                # rows, each repeating the whole game row.
                selectinload(Game.pitching_changes), selectinload(Game.runner_events),
                selectinload(Game.forced_half_inning_ends), selectinload(Game.opponent_lineup_restarts),
                selectinload(Game.position_switches),
            )
            .filter(Game.game_id == game_id)
            .first()
        )
        if game is None:
            return None
        pitches = sorted(game.pitches, key=lambda p: p.pitch_sequence)
        runner_events = sorted(game.runner_events, key=lambda e: (e.pitch_sequence_after, e.created_at))
        forced_ends = sorted(game.forced_half_inning_ends, key=lambda e: e.pitch_sequence_after)
        squad_a_slots = (
            db.query(GameLineupSlot).options(joinedload(GameLineupSlot.player), joinedload(GameLineupSlot.substitutions), selectinload(GameLineupSlot.position_switches))
            .filter(GameLineupSlot.game_id == game_id, GameLineupSlot.squad == "A")
            .order_by(GameLineupSlot.batting_order).all()
        )
        squad_b_slots = (
            db.query(GameLineupSlot).options(joinedload(GameLineupSlot.player), joinedload(GameLineupSlot.substitutions), selectinload(GameLineupSlot.position_switches))
            .filter(GameLineupSlot.game_id == game_id, GameLineupSlot.squad == "B")
            .order_by(GameLineupSlot.batting_order).all()
        )
        # Only ever populated for uses_three_squad_intrasquad games (Squad
        # C lineup slots only ever get created for those, via
        # _register_squad_lineup("C", ...) above) -- an empty list for
        # every other game, same as squad_a_slots/squad_b_slots are empty
        # lists (not None) when no lineup has been saved yet.
        squad_c_slots = (
            db.query(GameLineupSlot).options(joinedload(GameLineupSlot.player), joinedload(GameLineupSlot.substitutions), selectinload(GameLineupSlot.position_switches))
            .filter(GameLineupSlot.game_id == game_id, GameLineupSlot.squad == "C")
            .order_by(GameLineupSlot.batting_order).all()
        )
        opponent_lineup_slots = (
            db.query(OpponentLineupSlot).options(joinedload(OpponentLineupSlot.opponent_player),
                                                 selectinload(OpponentLineupSlot.substitutions), selectinload(OpponentLineupSlot.position_switches))
            .filter(OpponentLineupSlot.game_id == game_id)
            .order_by(OpponentLineupSlot.batting_order).all()
        )
        state = compute_current_state(pitches, runner_events, forced_ends, game=game)
        # squad_c_slots is appended at the END of this tuple (not
        # interleaved alongside squad_a_slots/squad_b_slots) so every
        # existing index-based access (ctx[0], ctx[5], etc.) elsewhere in
        # this file keeps pointing at exactly what it always has.
        return game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots

    # --- shared, read-only context for display blocks (egress fix) -------
    # One load per Shiny flush (+ reload after any commit in this process),
    # held on its own session so lazy relationships still work, and closed
    # when the flush ends so it never sits on a pooled connection. Only
    # @render blocks use this -- every save/edit/delete handler keeps its own
    # fresh _load_tracking_context so writes always see current data.
    _ctx_memo = {"key": None, "db": None, "ctx": None}

    def _drop_ctx_memo():
        db_old = _ctx_memo["db"]
        _ctx_memo.update(key=None, db=None, ctx=None)
        if db_old is not None:
            try:
                db_old.close()
            except Exception:
                pass

    def _render_tracking_context(_caller_db, game_id):
        if not SHARED_TRACKING or game_id is None:
            return _load_tracking_context(_caller_db, game_id)
        key = (game_id, _commit_counter[0])
        if _ctx_memo["key"] != key:
            _drop_ctx_memo()
            db_new = get_session()
            try:
                ctx = _load_tracking_context(db_new, game_id)
            except Exception:
                db_new.close()
                raise
            _ctx_memo.update(key=key, db=db_new, ctx=ctx)
        return _ctx_memo["ctx"]

    try:
        session.root_scope().on_flushed(_drop_ctx_memo, once=False)
        session.root_scope().on_ended(_drop_ctx_memo)
    except Exception:
        pass  # hooks unavailable; the memo is still reset on every commit

    # -------------------------------------------------------------------
    # Seasons + game picker
    # -------------------------------------------------------------------

    @render.ui
    def season_manage_section():
        _refresh_tick()
        if not _access_ok() or not _can_edit():
            return None
        db = get_session()
        try:
            seasons = db.query(Season).order_by(Season.start_date.desc().nullslast(), Season.season_name.desc()).all()
            children = []
            if seasons:
                rows = [{"Season": s.season_name, "Official": "Yes" if s.is_official else "No (practice/fall)", "Games": len(s.games)} for s in seasons]
                children.append(ui_helpers.render_dict_table(rows))
            children.append(ui.input_text("new_season_name", "New season name", placeholder="e.g. Fall 2026, Spring 2027"))
            children.append(ui.input_checkbox("new_season_official", "Official (counts toward real record -- uncheck for fall/practice)", value=True))
            children.append(ui.input_action_button("create_season_btn", "Create season", class_="btn-primary mt-2"))
            return ui.accordion(ui.accordion_panel("Manage seasons", *children), open=False, id=None)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.create_season_btn)
    def _create_season():
        name = (input.new_season_name() or "").strip()
        if not name:
            ui.notification_show("Season name is required.", type="error", duration=8)
            return
        db = get_session()
        try:
            if db.query(Season).filter(Season.season_name == name).first():
                ui.notification_show(f'A season named "{name}" already exists.', type="error", duration=8)
                return
            db.add(Season(season_name=name, is_official=input.new_season_official(), created_by_user_id=app_state.user_id()))
            db.commit()
            ui.notification_show(f"Created season: {name}.", type="message", duration=8)
            _bump_refresh()
        finally:
            db.close()

    @render.ui
    def season_filter_picker():
        _refresh_tick()
        if not _access_ok():
            return None
        db = get_session()
        try:
            seasons = db.query(Season).order_by(Season.start_date.desc().nullslast(), Season.season_name.desc()).all()
            choices = {"": "-- All seasons --"}
            choices.update({str(s.season_id): s.season_name + ("" if s.is_official else " (practice/fall, not official)") for s in seasons})
            return ui.div(ui.hr(), ui.input_select("season_filter_select", "Season", choices=choices))
        finally:
            db.close()

    @render.ui
    def game_picker():
        _refresh_tick()
        app_state.deep_link_game_id()  # re-render when Data Health sends us a game
        if not _access_ok():
            return None
        req("season_filter_select" in input)
        season_filter_raw = input.season_filter_select()
        db = get_session()
        try:
            games_query = db.query(Game).options(joinedload(Game.season), joinedload(Game.opponent_team)).order_by(Game.game_date.desc())
            if season_filter_raw:
                games_query = games_query.filter(Game.season_id == int(season_filter_raw))
            games = games_query.all()
            choices = {"": "-- Start a new game --"}
            for g in games:
                choices[str(g.game_id)] = _game_label(g)
            # Oct 2026: Data Health's "Fix in Game Tracking" deep link --
            # read once (isolated so clearing it doesn't loop), then cleared.
            with reactive.isolate():
                deep = app_state.deep_link_game_id()
            if isinstance(deep, tuple):          # (game_id, game_pitch_id) from Data Health's per-pitch Fix
                _gt_fix_target.set(deep)
                deep = deep[0]
            if deep is not None and str(deep) not in choices:
                g = db.query(Game).options(joinedload(Game.opponent_team)).filter(Game.game_id == deep).first()
                if g is not None:
                    choices[str(g.game_id)] = _game_label(g)
            active_id = deep if deep is not None else _active_game_id()
            if deep is not None:
                _active_game_id.set(deep)
                app_state.deep_link_game_id.set(None)
            selected = str(active_id) if active_id is not None and str(active_id) in choices else ""
            return ui.input_select("game_select", "Game", choices=choices, selected=selected)
        finally:
            db.close()

    @reactive.effect
    def _sync_active_game_id():
        req("game_select" in input)
        raw = input.game_select()
        _active_game_id.set(int(raw) if raw else None)
        # Per-game Pitch Log UI state shouldn't survive a switch to a
        # different game -- same reasoning as Command Tracker's
        # _sync_active_bullpen_id resetting its own editing/delete state
        # on a real session switch (this session's earlier fix for a
        # stale-state bug of the same shape).
        _gt_editing_pitch_id.set(None)
        _gt_pending_delete_pitch_id.set(None)
        _pitch_log_limit.set(50)
        _gt_pl_pending_preview.set(None)
        _gt_pl_pending_forced_end.set(None)
        _gt_pl_adding_runner_event_pitch_id.set(None)
        _gt_pl_pending_runner_add.set(None)
        _gt_pl_inserting_pitch_id.set(None)
        _gt_pl_pending_insert.set(None)
        _gt_re_editing_event_id.set(None)
        _gt_re_pending_preview.set(None)
        with reactive.isolate():
            tab = _gt_open_tab.get()
        if tab and tab[0] != _active_game_id.get():
            _gt_open_tab.set(None)
        _open_fix_target()

    # Oct 2026: Data Health per-pitch Fix -- (game_id, tab) to land on.
    _gt_open_tab = reactive.Value(None)

    def _open_fix_target():
        """Open Pitch Log with the Data Health target pitch's edit form, if the
        target's game is the active one. Called after the game switch's own
        state reset (above) and when the target arrives for the game that's
        already open (below)."""
        with reactive.isolate():
            t = _gt_fix_target.get()
            gid = _active_game_id.get()
        if not t or t[0] != gid:
            return
        _gt_fix_target.set(None)
        _open_pitch_edit(gid, t[1])

    def _open_pitch_edit(gid, game_pitch_id):
        """Jump to Pitch Log with this pitch's edit form open and scrolled
        into view (Data Health's Fix, and Live Tracking's half-inning review)."""
        t = (gid, game_pitch_id)
        db = get_session()
        try:
            target = db.query(GamePitch).filter(GamePitch.game_pitch_id == t[1], GamePitch.game_id == gid).first()
            if target is None:
                return
            newer = db.query(GamePitch).filter(GamePitch.game_id == gid,
                                               GamePitch.pitch_sequence >= target.pitch_sequence).count()
        finally:
            db.close()
        _pitch_log_limit.set(max(50, newer + 5))      # make sure the pitch is in the loaded page
        _gt_editing_pitch_id.set(t[1])
        _gt_open_tab.set((gid, "Pitch Log"))
        ui.update_navs("gt_tabs", selected="Pitch Log")
        ui.insert_ui(ui.tags.script(
            "(function(n){var f=function(){var e=document.getElementById('gt-pl-editing');"
            "if(e){e.scrollIntoView({block:'start',behavior:'smooth'});}else if(n-->0){setTimeout(f,250);}};f();})(24);"),
            selector="body", where="beforeEnd", immediate=True)

    @reactive.effect
    def _leave_fix_tab():
        """Picking any other game tab ends the Data Health fix landing."""
        if "gt_tabs" in input and input.gt_tabs() and input.gt_tabs() != "Pitch Log":
            _gt_open_tab.set(None)

    @reactive.effect
    def _fix_target_same_game():
        t = _gt_fix_target()
        if t and "game_select" in input and input.game_select() == str(t[0]):
            _open_fix_target()

    # -------------------------------------------------------------------
    # New game
    # -------------------------------------------------------------------

    @render.ui
    def new_game_season_picker():
        _refresh_tick()
        if not _access_ok() or not _can_edit():
            return None
        if _active_game_id() is not None:
            return None
        db = get_session()
        try:
            seasons = db.query(Season).order_by(Season.start_date.desc().nullslast(), Season.season_name.desc()).all()
            if not seasons:
                return ui.div(
                    ui.h5("Start a new game", class_="gbo-section-title"),
                    ui.p('Create a season above first (e.g. "Fall 2026") before starting a game.', class_="text-warning small"),
                )
            choices = {str(s.season_id): s.season_name + ("" if s.is_official else " (practice/fall, not official)") for s in seasons}
            return ui.div(
                ui.h5("Start a new game", class_="gbo-section-title"),
                ui.input_select("new_game_season_choice", "Season", choices=choices),
                ui.input_checkbox("new_game_intrasquad", "Intrasquad scrimmage (Home vs Away, our own roster on both sides)"),
                ui.input_checkbox("new_game_three_squad", "Three-team intrasquad (Team 1/2/3 rotating through, one team bats while the other two field -- only used when Intrasquad scrimmage above is also checked)"),
            )
        finally:
            db.close()

    @render.ui
    def new_game_opponent_picker():
        _refresh_tick()
        if not _access_ok() or not _can_edit():
            return None
        if _active_game_id() is not None:
            return None
        req("new_game_intrasquad" in input)
        if input.new_game_intrasquad():
            return None
        db = get_session()
        try:
            opponent_teams = db.query(OpponentTeam).order_by(OpponentTeam.team_name).all()
            choices = {"": "-- One-off opponent, just type a name --"}
            choices.update({str(t.team_id): t.team_name for t in opponent_teams})
            return ui.div(
                ui.input_select("new_game_opponent_team_choice", "Opponent", choices=choices),
                ui.p("Not in your list yet? Add them as a reusable team on Opponent Teams for next time -- or just type a name below for a one-off.", class_="text-muted small"),
            )
        finally:
            db.close()

    @render.ui
    def new_game_form_body():
        _refresh_tick()
        if not _access_ok() or not _can_edit():
            return None
        if _active_game_id() is not None:
            return None
        req("new_game_season_choice" in input)
        req("new_game_intrasquad" in input)
        is_intrasquad = input.new_game_intrasquad()
        uses_three_squad = bool(is_intrasquad and "new_game_three_squad" in input and input.new_game_three_squad())
        opponent_team_raw = (input.new_game_opponent_team_choice() if "new_game_opponent_team_choice" in input else "") if not is_intrasquad else ""

        children = []
        if not is_intrasquad and not opponent_team_raw:
            children.append(ui.input_text("new_game_opponent_name", "Opponent name"))
        children.append(ui.input_date("new_game_date", "Date", value=date.today()))
        # Sep 2026 (Ryker: "i want to be able to select which team is
        # home and away") -- ordinary two-squad intrasquad games get a
        # real Home/Away pick instead of the "Location" select, which
        # was always meaningless there anyway (is_home is forced to
        # None for every intrasquad game either way, see _create_game
        # below -- this picker's value was previously read and simply
        # discarded). Three-squad games get neither -- no natural
        # home/away with three teams rotating through.
        if is_intrasquad:
            if not uses_three_squad:
                children.append(ui.input_select(
                    "new_game_away_squad", "Which team bats first (Away)?",
                    choices={"A": "Team A", "B": "Team B"}, selected="A",
                ))
                children.append(ui.p(
                    "You'll set up each team's actual lineup afterward on Lineup & Setup -- whichever you pick "
                    "here bats first (top of the inning), same as the Away team in a real game; the other is Home. "
                    "Changeable later on Manage Game, until the game starts.",
                    class_="text-muted small",
                ))
        else:
            children.append(ui.input_select("new_game_location", "Location", choices=["Home", "Away", "Neutral site"], selected="Home"))
        children.append(ui.input_action_button("create_game_btn", "Create game", class_="btn-primary mt-2"))
        return ui.div(*children)

    @reactive.effect
    @reactive.event(input.create_game_btn)
    def _create_game():
        is_intrasquad = input.new_game_intrasquad()
        uses_three_squad = bool(is_intrasquad and "new_game_three_squad" in input and input.new_game_three_squad())
        opponent_team_raw = (input.new_game_opponent_team_choice() if "new_game_opponent_team_choice" in input else "") if not is_intrasquad else ""
        opponent_name_raw = (input.new_game_opponent_name() if "new_game_opponent_name" in input else "") or ""
        if not is_intrasquad and not opponent_team_raw and not opponent_name_raw.strip():
            ui.notification_show("Opponent name is required.", type="error", duration=8)
            return
        db = get_session()
        try:
            season_id = int(input.new_game_season_choice())
            opponent_team_id = int(opponent_team_raw) if opponent_team_raw else None
            # "Location" isn't rendered at all for intrasquad games
            # (see new_game_form_body) -- guard the read the same way
            # every other maybe-absent widget on this page is read.
            location_choice = input.new_game_location() if "new_game_location" in input else "Home"
            is_home = None if is_intrasquad else {"Home": True, "Away": False, "Neutral site": None}[location_choice]
            away_squad_raw = input.new_game_away_squad() if "new_game_away_squad" in input else "A"
            intrasquad_away_squad = (away_squad_raw if away_squad_raw in ("A", "B") else "A") if (is_intrasquad and not uses_three_squad) else None
            new_game = Game(
                season_id=season_id,
                opponent_team_id=opponent_team_id if not is_intrasquad else None,
                opponent_name=(opponent_name_raw.strip() if opponent_name_raw else None) if not is_intrasquad else "Intrasquad Scrimmage",
                is_intrasquad=is_intrasquad,
                uses_three_squad_intrasquad=uses_three_squad,
                intrasquad_away_squad=intrasquad_away_squad,
                game_date=input.new_game_date(),
                is_home=is_home,
                status="Scheduled",
                created_by_user_id=app_state.user_id(),
            )
            db.add(new_game)
            db.commit()
            _active_game_id.set(new_game.game_id)
            if is_intrasquad:
                display_name = "Intrasquad Scrimmage"
            elif opponent_team_id:
                opp = db.query(OpponentTeam).filter(OpponentTeam.team_id == opponent_team_id).first()
                display_name = opp.team_name if opp else "opponent"
            else:
                display_name = opponent_name_raw.strip()
            season = db.query(Season).filter(Season.season_id == season_id).first()
            ui.notification_show(f"Created game vs {display_name} ({season.season_name if season else ''}).", type="message", duration=8)
            _bump_refresh()
        finally:
            db.close()

    @render.ui
    def no_game_notice():
        _refresh_tick()
        if not _access_ok():
            return None
        if _active_game_id() is not None or _can_edit():
            return None
        return ui.p("Your role has read-only access to game tracking.", class_="text-muted")

    # -------------------------------------------------------------------
    # Game header + tabs shell
    # -------------------------------------------------------------------

    @render.ui
    def game_header():
        _refresh_tick()
        if not _access_ok():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            g = db.query(Game).options(joinedload(Game.season), joinedload(Game.opponent_team)).filter(Game.game_id == game_id).first()
            if g is None:
                return None
            loc = "vs" if g.is_home else ("@" if g.is_home is False else "vs (neutral)")
            title = f"{loc} {_opponent_display_name(g)} — {g.game_date.strftime('%Y-%m-%d (%a)')}"
            score_cards = (
                [
                    {"label": "Team 1", "value": str(g.our_score)},
                    {"label": "Team 2", "value": str(g.opponent_score)},
                    {"label": "Team 3", "value": str(g.squad_c_score)},
                ]
                if g.uses_three_squad_intrasquad else
                [
                    {"label": "Us", "value": str(g.our_score)},
                    {"label": "Opponent", "value": str(g.opponent_score)},
                ]
            )
            return ui.div(
                ui.hr(),
                ui.h4(title, class_="gbo-section-title"),
                ui_helpers.render_kpi_cards(score_cards + [{"label": "Status", "value": g.status}]),
            )
        finally:
            db.close()

    @render.ui
    def game_tabs():
        # Oct 2026: no longer redrawn on every _refresh_tick. Every recorded
        # pitch bumps that tick, and redrawing the tab set rebuilt all six
        # tabs (and every output inside them) after each pitch. Each tab body
        # already follows the ticks it needs on its own.
        if not _access_ok():
            return None
        if _active_game_id() is None:
            return None
        with reactive.isolate():
            open_tab = _gt_open_tab.get()
        return ui.navset_tab(
            ui.nav_panel("Live Tracking", ui.output_ui("live_tracking_body")),
            ui.nav_panel("Lineup & Setup", ui.output_ui("lineup_setup_body")),
            ui.nav_panel("Video Review", ui.output_ui("video_review_body")),
            ui.nav_panel("Pitch Log", ui.output_ui("pitch_log_body")),
            ui.nav_panel("Runner Events", ui.output_ui("runner_events_log_body")),
            ui.nav_panel("Manage Game", ui.output_ui("manage_game_body")),
            id="gt_tabs",
            selected=open_tab[1] if open_tab and open_tab[0] == _active_game_id() else None,
        )

    # -------------------------------------------------------------------
    # Lineup & Setup
    # -------------------------------------------------------------------

    @render.ui
    def lineup_setup_body():
        _refresh_tick()
        if not _access_ok():
            return None
        if _active_game_id() is None:
            return None
        return ui.div(
            ui.output_ui("squad_a_lineup_setup_picker"),
            ui.output_ui("squad_a_lineup_slots_body"),
            ui.output_ui("squad_a_lineup_display"),
            ui.output_ui("squad_a_lineup_edit_body"),
            ui.hr(),
            ui.output_ui("squad_b_lineup_setup_picker"),
            ui.output_ui("squad_b_lineup_slots_body"),
            ui.output_ui("squad_b_lineup_display"),
            ui.output_ui("squad_b_lineup_edit_body"),
            ui.hr(),
            # Squad C's lineup setup/slots/display -- rendered like Squad
            # A/B above, but each of these three outputs returns None on
            # its own whenever the active game isn't flagged
            # uses_three_squad_intrasquad, so this is always safe to
            # include even for every ordinary (non-three-squad) game.
            ui.output_ui("squad_c_lineup_setup_picker"),
            ui.output_ui("squad_c_lineup_slots_body"),
            ui.output_ui("squad_c_lineup_display"),
            ui.output_ui("squad_c_lineup_edit_body"),
            ui.hr(),
            ui.output_ui("opponent_lineup_setup_picker"),
            ui.output_ui("opponent_lineup_display"),
            ui.output_ui("position_check_body"),
        )

    # Dec 21 2026 (Ryker): after the game, compare GBO's positions with the box score.
    _position_check_result = reactive.Value(None)  # (game_id, [lines]) or None
    _position_check_url = reactive.Value("")

    @render.ui
    def position_check_body():
        _refresh_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            game = db.query(Game).filter(Game.game_id == game_id).first()
            if game is None or game.is_intrasquad:
                return None
        finally:
            db.close()
        children = [
            ui.hr(),
            ui.h5("Check positions against the box score", class_="gbo-section-title"),
            ui.p("After the game, paste the box score link from pittstategorillas.com. GBO lists every player whose "
                 "positions don't match what was tracked (both teams; pinch hitters, pinch runners, DH and pitchers are skipped).",
                 class_="text-muted small"),
            ui.input_text("position_check_url", None, value=_position_check_url.get(), placeholder="https://pittstategorillas.com/sports/baseball/stats/2027/.../boxscore/...", width="100%"),
            ui.input_action_button("position_check_btn", "Check positions", class_="btn-sm btn-primary"),
        ]
        res = _position_check_result.get()
        if res and res[0] == game_id:
            lines = res[1]
            if not lines:
                children.append(ui.p("Every position matches the box score.", class_="text-success mt-2"))
            else:
                children.append(ui.tags.ul(*[ui.tags.li(x) for x in lines], class_="mt-2 small"))
        return ui.div(*children)

    @reactive.effect
    @reactive.event(input.position_check_btn)
    def _run_position_check():
        from analytics import position_check as pc
        game_id = _active_game_id()
        url = (input.position_check_url() or "").strip() if "position_check_url" in input else ""
        if game_id is None or not url:
            ui.notification_show("Paste the box score link first.", type="error", duration=8)
            return
        _position_check_url.set(url)
        try:
            tables = pc.parse_lineups(pc.fetch(url))
        except Exception:
            import traceback
            traceback.print_exc()
            ui.notification_show("Couldn't open that box score. Check the link and try again.", type="error", duration=10)
            return
        psu = next((t for t in tables if "pittsburg" in t["team"].lower()), None)
        opp = next((t for t in tables if t is not psu), None)
        if psu is None or opp is None:
            ui.notification_show("That page doesn't look like a Pitt State box score.", type="error", duration=10)
            return
        db = get_session()
        try:
            ctx = _load_tracking_context(db, game_id)
            if ctx is None:
                return
            game, pitches, squad_a_slots, _b, opponent_lineup_slots, _state, _c = ctx
            names = {pos.position_id: pos.position_name for pos in db.query(Position).all()}
            our_ids = {sl.player_id for sl in squad_a_slots} | {sb.player_id for sl in squad_a_slots for sb in sl.substitutions}
            our_people = {pl.player_id: (pl.first_name, pl.last_name) for pl in db.query(Player).filter(Player.player_id.in_(our_ids)).all()} if our_ids else {}
            opp_ids = {sl.opponent_player_id for sl in opponent_lineup_slots} | {sb.opponent_player_id for sl in opponent_lineup_slots for sb in sl.substitutions}
            opp_people = {}
            for op in (db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id.in_(opp_ids)).all() if opp_ids else []):
                parts = (op.player_name or "").replace(",", " ").split()
                if "," in (op.player_name or ""):
                    opp_people[op.opponent_player_id] = (parts[-1] if len(parts) > 1 else "", parts[0] if parts else "")
                else:
                    opp_people[op.opponent_player_id] = (parts[0] if len(parts) > 1 else "", parts[-1] if parts else "")
            opp_label = game.opponent_team.team_name if game.opponent_team else (game.opponent_name or "Opponent")
            psu_field = [pt.pitch_sequence for pt in pitches if not pt.is_our_team_batting]
            opp_field = [pt.pitch_sequence for pt in pitches if pt.is_our_team_batting]
            lines = pc.compare(psu["rows"], pc.gbo_positions_by_player(squad_a_slots, names, psu_field), our_people, "Pitt State")
            lines += pc.compare(opp["rows"], pc.gbo_positions_by_player(opponent_lineup_slots, names, opp_field), opp_people, opp_label)
            _position_check_result.set((game_id, lines))
        finally:
            db.close()

    def _register_squad_lineup(squad, prefix):
        # squad: 'A' / 'B' / 'C'. 'C' is only ever registered for games
        # with uses_three_squad_intrasquad=True (see the three
        # _register_squad_lineup(...) calls below) -- every _picker/
        # _slots/_display function below still independently re-checks
        # game.uses_three_squad_intrasquad before showing anything for
        # squad "C", the same way they already re-check game.is_intrasquad
        # for squad "B", so this stays safe even if that ever changes.
        _edit_open = reactive.Value(False)  # toggles the "Edit lineup" form below _display -- Ryker's ask (Sep 2026): edit a saved lineup directly in Lineup & Setup

        @output(id=f"{prefix}_setup_picker")
        @render.ui
        def _picker():
            _refresh_tick()
            if not _access_ok() or not _can_edit():
                return None
            game_id = _active_game_id()
            if game_id is None:
                return None
            db = get_session()
            try:
                game = db.query(Game).filter(Game.game_id == game_id).first()
                if game is None or (squad == "B" and not game.is_intrasquad) or (squad == "C" and not game.uses_three_squad_intrasquad):
                    return None
                existing = db.query(GameLineupSlot).filter(GameLineupSlot.game_id == game_id, GameLineupSlot.squad == squad).count()
                if existing:
                    return None
                label = _lineup_label(game, squad)
                return ui.div(
                    ui.h5(f"Set {label}", class_="gbo-section-title"),
                    ui.input_checkbox(f"{prefix}_include_pitchers", "Include pitchers in the batting order (two-way players)"),
                    ui.input_numeric(f"{prefix}_num_spots", "Number of batting order spots", value=9, min=9, max=20, step=1),
                    ui.p(
                        "Set the count above, then fill in each slot below. Once a player is picked in one slot, "
                        "or a position is assigned in one slot, neither shows up as an option in any other slot -- "
                        "the dropdowns below live-filter as you go, and save still double-checks for duplicates "
                        "just in case.",
                        class_="text-muted small",
                    ),
                )
            finally:
                db.close()

        @output(id=f"{prefix}_slots_body")
        @render.ui
        def _slots():
            _refresh_tick()
            if not _access_ok() or not _can_edit():
                return None
            game_id = _active_game_id()
            if game_id is None:
                return None
            req(f"{prefix}_num_spots" in input)
            db = get_session()
            try:
                game = db.query(Game).filter(Game.game_id == game_id).first()
                if game is None or (squad == "B" and not game.is_intrasquad) or (squad == "C" and not game.uses_three_squad_intrasquad):
                    return None
                existing = db.query(GameLineupSlot).filter(GameLineupSlot.game_id == game_id, GameLineupSlot.squad == squad).count()
                if existing:
                    return None
                num_spots = int(input[f"{prefix}_num_spots"]())
                include_pitchers = input[f"{prefix}_include_pitchers"]()
                players = db.query(Player).filter(Player.active.is_(True)).order_by(Player.last_name, Player.first_name).all()
                # Lineup slots need the real, specific fielding position (so
                # e.g. a 2B and a SS can both be in the lineup at once without
                # tripping the "no duplicate position" exclusion below) --
                # exclude the grouped INF/OF entries added for the Players
                # page's Primary/Secondary Position picker, which are for a
                # player's profile only and were never meant to be a
                # selectable defensive assignment for an actual game.
                positions = db.query(Position).filter(Position.position_name.notin_(["INF", "OF"])).order_by(Position.display_order).all()
                # "Include pitchers" only surfaces pitchers who actually have
                # a secondary position on file (Player.secondary_position_id)
                # -- a real two-way player, not every pitcher on the roster.
                # Ryker's ask (Sep 2026): a pitcher with no secondary
                # position isn't someone who'd ever hit/field for us, so
                # they shouldn't clutter this dropdown even with the box
                # checked.
                # Once a player's picked for a DIFFERENT squad in this game
                # (saved lineup slot or saved starting pitcher), he drops
                # out of every OTHER squad's choices entirely -- a guy can
                # only be on one team. See _players_taken_by_other_squads.
                taken_elsewhere = _players_taken_by_other_squads(game, squad)
                batter_candidates = [p for p in players if p.player_id not in taken_elsewhere and (not p.is_pitcher or (include_pitchers and p.secondary_position_id))]
                pitcher_candidates = [p for p in players if p.is_pitcher and p.player_id not in taken_elsewhere]

                player_choices = {"": "-- Select --"}
                player_choices.update({str(p.player_id): f"{p.first_name} {p.last_name}" for p in batter_candidates})
                position_choices = {"": "-- Position --"}
                position_choices.update({str(pos.position_id): pos.position_name for pos in positions})

                rows = []
                for i in range(1, num_spots + 1):
                    rows.append(ui.layout_columns(
                        ui.p(f"{i}.", class_="mb-0 fw-bold"),
                        ui.input_select(f"{prefix}_slot_player_{i}", None, choices=player_choices),
                        ui.input_select(f"{prefix}_slot_position_{i}", None, choices=position_choices),
                        col_widths=[1, 6, 5],
                    ))
                children = [ui.div(*rows)]
                # Three-squad intrasquad games skip the "starting pitcher"
                # pick entirely, for every squad (A included) -- per
                # Ryker's explicit ask (Sep 2026): in this mode there's no
                # upfront designation at all, just a live free-pick pitcher
                # each plate appearance (see
                # who_is_up_three_squad_batter_and_pitcher /
                # get_current_three_squad_pitcher_id), so a "starting
                # pitcher" field here would just be unused clutter. Two-
                # squad games (including ordinary intrasquad) are
                # unaffected -- Squad A still gets its formal starting
                # pitcher + pitching-change history, Squad B still gets
                # its own saved default.
                if not game.uses_three_squad_intrasquad:
                    pitcher_choices = {"": "-- Select --"}
                    pitcher_choices.update({str(p.player_id): f"{p.first_name} {p.last_name}" for p in pitcher_candidates})
                    pitcher_label = "Starting pitcher" if squad == "A" else f"Starting pitcher ({_squad_display(game, squad)})"
                    children.append(ui.input_select(f"{prefix}_starting_pitcher", pitcher_label, choices=pitcher_choices))
                    if squad in ("B", "C"):
                        children.append(ui.p(
                            "Saved as a default for the live \"who's pitching\" picker during other teams' at-bats -- "
                            f"{_squad_display(game, squad)} doesn't get formal pitching-change history the way {_squad_display(game, 'A')} does, so this is a "
                            "starting point you can still override any at-bat, not a lock-in.",
                            class_="text-muted small",
                        ))
                children.append(ui.input_action_button(f"{prefix}_save_btn", "Save lineup", class_="btn-primary mt-2"))
                return ui.div(*children)
            finally:
                db.close()

        @output(id=f"{prefix}_display")
        @render.ui
        def _display():
            _refresh_tick()
            if not _access_ok():
                return None
            game_id = _active_game_id()
            if game_id is None:
                return None
            db = get_session()
            try:
                game = db.query(Game).filter(Game.game_id == game_id).first()
                if game is None or (squad == "B" and not game.is_intrasquad) or (squad == "C" and not game.uses_three_squad_intrasquad):
                    return None
                slots = (
                    db.query(GameLineupSlot)
                    .options(
                        joinedload(GameLineupSlot.player),
                        joinedload(GameLineupSlot.starting_position),
                        joinedload(GameLineupSlot.substitutions),
                    )
                    .filter(GameLineupSlot.game_id == game_id, GameLineupSlot.squad == squad)
                    .order_by(GameLineupSlot.batting_order).all()
                )
                if not slots:
                    return None
                label = _lineup_label(game, squad)
                # Milestone 4 -- shows each slot's CURRENT occupant/position
                # (post-substitution), not the original starter; see
                # get_current_slot_occupant_id/get_current_slot_position_id.
                occupant_ids = {s.lineup_slot_id: get_current_slot_occupant_id(s) for s in slots}
                position_ids = {s.lineup_slot_id: get_current_slot_position_id(s) for s in slots}
                players_by_id = {
                    p.player_id: p for p in db.query(Player).filter(
                        Player.player_id.in_([pid for pid in occupant_ids.values() if pid])
                    ).all()
                }
                positions_by_id = {
                    p.position_id: p for p in db.query(Position).filter(
                        Position.position_id.in_([pid for pid in position_ids.values() if pid])
                    ).all()
                }
                rows = []
                for s in slots:
                    occupant = players_by_id.get(occupant_ids[s.lineup_slot_id])
                    position = positions_by_id.get(position_ids[s.lineup_slot_id])
                    player_label = f"{occupant.first_name} {occupant.last_name}" if occupant else "—"
                    if occupant_ids[s.lineup_slot_id] != s.player_id:
                        player_label += " (sub)"
                    rows.append({
                        "#": s.batting_order,
                        "Player": player_label,
                        "Position": position.position_name if position else "—",
                    })
                children = [ui.h5(label, class_="gbo-section-title"), ui_helpers.render_dict_table(rows)]
                # No starting-pitcher concept at all in three-squad mode
                # (see the setup form's own comment) -- always None here,
                # skip the line entirely rather than show a stale/blank one.
                starting_pitcher_id = None if game.uses_three_squad_intrasquad else {"A": game.starting_pitcher_id, "B": game.squad_b_starting_pitcher_id, "C": game.squad_c_starting_pitcher_id}[squad]
                pitcher_prefix = "Starting pitcher" if squad == "A" else "Starting pitcher (default -- overridable live)"
                if starting_pitcher_id:
                    p = db.query(Player).filter(Player.player_id == starting_pitcher_id).first()
                    if p:
                        children.append(ui.p(f"{pitcher_prefix}: {p.first_name} {p.last_name}", class_="text-muted small"))
                if _can_edit() and not _edit_open():
                    children.append(ui.input_action_button(f"{prefix}_edit_toggle_btn", "Edit lineup", class_="btn-outline-secondary btn-sm mt-2"))
                return ui.div(*children)
            finally:
                db.close()

        @output(id=f"{prefix}_edit_body")
        @render.ui
        def _edit_body():
            _refresh_tick()
            if not _access_ok() or not _can_edit() or not _edit_open():
                return None
            game_id = _active_game_id()
            if game_id is None:
                return None
            db = get_session()
            try:
                game = db.query(Game).filter(Game.game_id == game_id).first()
                if game is None or (squad == "B" and not game.is_intrasquad) or (squad == "C" and not game.uses_three_squad_intrasquad):
                    return None
                slots = (
                    db.query(GameLineupSlot)
                    .options(joinedload(GameLineupSlot.player), joinedload(GameLineupSlot.substitutions), selectinload(GameLineupSlot.position_switches))
                    .filter(GameLineupSlot.game_id == game_id, GameLineupSlot.squad == squad)
                    .order_by(GameLineupSlot.batting_order).all()
                )
                if not slots:
                    _edit_open.set(False)
                    return None
                # A slot counts as "used" (its original player pick is locked)
                # once any pitch has been recorded against it, or it already
                # has substitution history -- changing player_id on either
                # would corrupt already-recorded stat attribution (see
                # GameLineupSlot's docstring: player_id is "this slot's
                # ORIGINAL occupant -- kept immutable once saved"). Position
                # and batting order are always safe to change regardless --
                # GBO doesn't track fielding stats at all, and every FK that
                # cares about a slot points at lineup_slot_id, never at
                # batting_order (see the same docstring).
                slot_ids = [s.lineup_slot_id for s in slots]
                used_slot_ids = {
                    row[0] for row in db.query(GamePitch.batting_slot_id)
                    .filter(GamePitch.game_id == game_id, GamePitch.batting_slot_id.in_(slot_ids))
                    .distinct().all()
                }
                players = db.query(Player).filter(Player.active.is_(True)).order_by(Player.last_name, Player.first_name).all()
                positions = db.query(Position).filter(Position.position_name.notin_(["INF", "OF"])).order_by(Position.display_order).all()
                # Unlike the original setup form, this doesn't filter players
                # by is_pitcher at all -- a two-way player needs to stay
                # pickable here regardless of which squad's slot this is,
                # same as the setup form's own "Include pitchers" checkbox
                # already allows when checked.
                player_choices = {"": "-- Select --"}
                player_choices.update({str(p.player_id): f"{p.first_name} {p.last_name}" for p in players})
                position_choices = {"": "-- Position --"}
                position_choices.update({str(pos.position_id): pos.position_name for pos in positions})

                rows = [ui.layout_columns(
                    ui.p("Order", class_="mb-0 small text-muted"),
                    ui.p("Player", class_="mb-0 small text-muted"),
                    ui.p("Position", class_="mb-0 small text-muted"),
                    col_widths=[2, 6, 4],
                )]
                for s in slots:
                    locked = s.lineup_slot_id in used_slot_ids or bool(s.substitutions)
                    order_input = ui.input_numeric(f"{prefix}_edit_order_{s.lineup_slot_id}", None, value=s.batting_order, min=1, max=99, step=1)
                    position_input = ui.input_select(f"{prefix}_edit_position_{s.lineup_slot_id}", None, choices=position_choices, selected=str(s.starting_position_id) if s.starting_position_id else "")
                    if locked:
                        player_cell = ui.p(
                            (f"{s.player.first_name} {s.player.last_name}" if s.player else "—") + " 🔒",
                            class_="mb-0",
                            title="Already used in this game -- the player can't be changed without corrupting recorded stats. Position/order can still be changed.",
                        )
                    else:
                        player_cell = ui.input_select(f"{prefix}_edit_player_{s.lineup_slot_id}", None, choices=player_choices, selected=str(s.player_id))
                    rows.append(ui.layout_columns(order_input, player_cell, position_input, col_widths=[2, 6, 4]))

                pitcher_children = []
                if not game.uses_three_squad_intrasquad:
                    current_pitcher_id = {"A": game.starting_pitcher_id, "B": game.squad_b_starting_pitcher_id, "C": game.squad_c_starting_pitcher_id}[squad]
                    pitcher_candidates = [p for p in players if p.is_pitcher]
                    pitcher_choices = {"": "-- Select --"}
                    pitcher_choices.update({str(p.player_id): f"{p.first_name} {p.last_name}" for p in pitcher_candidates})
                    pitcher_label = "Starting pitcher" if squad == "A" else f"Starting pitcher ({_squad_display(game, squad)})"
                    pitcher_children.append(ui.input_select(f"{prefix}_edit_starting_pitcher", pitcher_label, choices=pitcher_choices, selected=str(current_pitcher_id) if current_pitcher_id else ""))

                edit_label = _lineup_label(game, squad)
                return ui.div(
                    ui.h5(f"Edit {edit_label}", class_="gbo-section-title"),
                    ui.p(
                        "Players already used in this game (🔒) are locked in so past pitches stay attributed correctly -- "
                        "batting order and position can still be changed for every slot. To swap in a different player for "
                        "an unused slot, just pick someone new below.",
                        class_="text-muted small",
                    ),
                    ui.div(*rows),
                    *pitcher_children,
                    ui.input_action_button(f"{prefix}_edit_save_btn", "Save changes", class_="btn-primary mt-2"),
                    ui.input_action_button(f"{prefix}_edit_cancel_btn", "Cancel", class_="btn-outline-secondary mt-2 ms-2"),
                )
            finally:
                db.close()

        @reactive.effect
        @reactive.event(input[f"{prefix}_edit_toggle_btn"])
        def _open_edit():
            _edit_open.set(True)

        @reactive.effect
        @reactive.event(input[f"{prefix}_edit_cancel_btn"])
        def _cancel_edit():
            _edit_open.set(False)

        @reactive.effect
        @reactive.event(input[f"{prefix}_edit_save_btn"])
        def _save_edit():
            game_id = _active_game_id()
            if game_id is None:
                return
            db = get_session()
            try:
                game = db.query(Game).filter(Game.game_id == game_id).first()
                if game is None:
                    return
                if (squad == "B" and not game.is_intrasquad) or (squad == "C" and not game.uses_three_squad_intrasquad):
                    return
                slots = (
                    db.query(GameLineupSlot)
                    .options(joinedload(GameLineupSlot.substitutions))
                    .filter(GameLineupSlot.game_id == game_id, GameLineupSlot.squad == squad)
                    .all()
                )
                if not slots:
                    return
                slot_ids = [s.lineup_slot_id for s in slots]
                used_slot_ids = {
                    row[0] for row in db.query(GamePitch.batting_slot_id)
                    .filter(GamePitch.game_id == game_id, GamePitch.batting_slot_id.in_(slot_ids))
                    .distinct().all()
                }

                new_player_ids = {}
                new_position_ids = {}
                new_orders = {}
                for s in slots:
                    order_key = f"{prefix}_edit_order_{s.lineup_slot_id}"
                    position_key = f"{prefix}_edit_position_{s.lineup_slot_id}"
                    player_key = f"{prefix}_edit_player_{s.lineup_slot_id}"
                    if order_key not in input:
                        continue  # stale slot list (lineup changed since the form rendered) -- skip rather than guess
                    order_raw = input[order_key]()
                    new_orders[s.lineup_slot_id] = int(order_raw) if order_raw else s.batting_order
                    position_raw = input[position_key]() if position_key in input else None
                    new_position_ids[s.lineup_slot_id] = int(position_raw) if position_raw else None
                    locked = s.lineup_slot_id in used_slot_ids or bool(s.substitutions)
                    if not locked and player_key in input:
                        player_raw = input[player_key]()
                        new_player_ids[s.lineup_slot_id] = int(player_raw) if player_raw else None

                # Duplicate checks -- same protection _save (the original
                # setup form) already has, applied across the post-edit
                # state of every slot together.
                final_player_ids = [new_player_ids.get(s.lineup_slot_id, s.player_id) for s in slots]
                final_player_ids = [pid for pid in final_player_ids if pid]
                if len(final_player_ids) != len(set(final_player_ids)):
                    ui.notification_show("The same player would end up in more than one slot -- fix the duplicate(s) before saving.", type="error", duration=10)
                    return
                final_position_ids = [new_position_ids.get(s.lineup_slot_id, s.starting_position_id) for s in slots]
                final_position_ids = [pid for pid in final_position_ids if pid]
                if len(final_position_ids) != len(set(final_position_ids)):
                    ui.notification_show("The same position would be assigned to more than one slot -- fix the duplicate(s) before saving.", type="error", duration=10)
                    return
                final_orders = [new_orders.get(s.lineup_slot_id, s.batting_order) for s in slots]
                if len(final_orders) != len(set(final_orders)):
                    ui.notification_show("Two slots would end up with the same batting order number -- fix the duplicate(s) before saving.", type="error", duration=10)
                    return

                skipped_locked_players = 0
                for s in slots:
                    if s.lineup_slot_id in new_player_ids:
                        if s.lineup_slot_id in used_slot_ids or bool(s.substitutions):
                            skipped_locked_players += 1  # defensive -- shouldn't happen, the form doesn't offer a player select for locked slots
                        else:
                            new_pid = new_player_ids[s.lineup_slot_id]
                            if new_pid:
                                s.player_id = new_pid
                    if s.lineup_slot_id in new_position_ids:
                        s.starting_position_id = new_position_ids[s.lineup_slot_id]
                    if s.lineup_slot_id in new_orders:
                        s.batting_order = new_orders[s.lineup_slot_id]

                if not game.uses_three_squad_intrasquad and f"{prefix}_edit_starting_pitcher" in input:
                    pitcher_raw = input[f"{prefix}_edit_starting_pitcher"]()
                    new_pitcher_id = int(pitcher_raw) if pitcher_raw else None
                    if squad == "A":
                        game.starting_pitcher_id = new_pitcher_id
                    elif squad == "B":
                        game.squad_b_starting_pitcher_id = new_pitcher_id
                    else:
                        game.squad_c_starting_pitcher_id = new_pitcher_id

                db.commit()
                msg = "Lineup updated."
                if skipped_locked_players:
                    msg += " (A locked player pick was skipped -- that slot's already been used in this game.)"
                ui.notification_show(msg, type="message", duration=8)
                _edit_open.set(False)
                _bump_refresh()
            finally:
                db.close()

        # ---------------------------------------------------------------
        # _sync_lineup_exclusions used to be a single plain @reactive.effect
        # that read every slot on every keystroke and immediately pushed
        # fresh choices to all of them. That caused a real, reproducible
        # bug Ryker hit (2026-08-26): already-filled slots would randomly
        # revert to blank while filling in later ones. Root-caused via a
        # sandboxed reproduction of this exact pattern (see chat) -- it's
        # NOT a duplicate-player edge case (that's the separate carve-out
        # below), it's this: the effect's own DB query takes real wall-
        # clock time, and if the user edits ANOTHER slot while a previous
        # invocation is still mid-query, the two invocations' ui.update_
        # select() calls interleave and race. Confirmed in the sandbox
        # that touching 2+ selects from one effect, back to back, with
        # ANY latency in between, can drive the client and server into a
        # self-sustaining oscillation (each invocation's stale push gets
        # echoed back as a fresh "change", re-triggering the effect again
        # with a NOW-stale snapshot, indefinitely) -- not just a one-time
        # glitch. A per-slot "does the live value still match what I
        # think it is" recheck does NOT fix this, because Shiny only
        # applies queued client messages at flush boundaries, so a still-
        # running invocation can't see a newer edit no matter how it
        # rechecks mid-run.
        #
        # The fix that actually held up under the sandboxed adversarial
        # test (rapid edits + an artificial slow DB call, both human-
        # paced and rapid-fire): debounce this effect so its real body
        # only ever runs once edits have been quiet for DEBOUNCE_SECONDS.
        # That guarantees no two invocations ever overlap, so there's
        # nothing left to race -- by construction, not by getting lucky
        # on timing. _lineup_last_change_time/_lineup_track_change below
        # implement the debounce (shiny.reactive has no built-in
        # debounce/throttle as of the version this project pins);
        # _lineup_last_synced skips redoing the DB query + push when nothing
        # actually changed since the last successful sync, so this doesn't
        # needlessly re-hit Supabase forever once things settle.
        # ---------------------------------------------------------------
        _lineup_last_change_time = reactive.Value(0.0)
        _lineup_last_synced = {"v": None}
        _LINEUP_DEBOUNCE_SECONDS = 0.6

        @reactive.calc
        def _lineup_raw_picks():
            req(f"{prefix}_num_spots" in input)
            num_spots = int(input[f"{prefix}_num_spots"]())
            include_pitchers = input[f"{prefix}_include_pitchers"]() if f"{prefix}_include_pitchers" in input else False
            current_player_picks = {}
            current_position_picks = {}
            for i in range(1, num_spots + 1):
                player_key = f"{prefix}_slot_player_{i}"
                if player_key in input:
                    raw = input[player_key]()
                    if raw:
                        current_player_picks[i] = int(raw)
                position_key = f"{prefix}_slot_position_{i}"
                if position_key in input:
                    raw = input[position_key]()
                    if raw:
                        current_position_picks[i] = int(raw)
            return (num_spots, include_pitchers, current_player_picks, current_position_picks)

        @reactive.effect
        def _lineup_track_change():
            _lineup_raw_picks()  # depend on every slot -- this is the "did anything change" tripwire
            _lineup_last_change_time.set(time.monotonic())

        @reactive.effect
        def _sync_lineup_exclusions():
            """See the block comment above _lineup_raw_picks for why this
            is debounced. Live cross-slot exclusion: once a player -- or
            a defensive position -- is picked in one slot, every OTHER
            slot's dropdown stops offering it. This restores the
            original Streamlit page's live-filtering behavior (each pick
            immediately removed that player from every other slot) that
            the initial port had simplified away in favor of a save-time
            duplicate check -- both protections are kept: this prevents
            the duplicate from being pickable in the first place, and
            _save below still double-checks in case a slot's stale
            choice list briefly allowed one through mid-interaction.

            Position exclusion is the same idea, added per Ryker's
            explicit ask (2026-08-23): once one slot is set to Catcher,
            no other slot can also be set to Catcher, matching real
            baseball -- exactly one player occupies each position at a
            time. Applies to every row in the Positions table (RHP,
            LHP, C, 1B, 2B, 3B, SS, LF, CF, RF, DH, UTL), not just the
            obvious fielding spots -- no exception was asked for and
            none seemed clearly warranted; easy to carve one out later
            if a position turns out to need to repeat."""
            game_id = _active_game_id()
            if game_id is None:
                return
            elapsed = time.monotonic() - _lineup_last_change_time()
            if elapsed < _LINEUP_DEBOUNCE_SECONDS:
                reactive.invalidate_later(_LINEUP_DEBOUNCE_SECONDS - elapsed)
                return  # still mid-edit -- check again once things go quiet
            with reactive.isolate():
                num_spots, include_pitchers, current_player_picks, current_position_picks = _lineup_raw_picks()
            snapshot = (num_spots, include_pitchers, current_player_picks, current_position_picks)
            if snapshot == _lineup_last_synced["v"]:
                return  # already synced this exact state, nothing to do
            if not current_player_picks and not current_position_picks:
                _lineup_last_synced["v"] = snapshot
                return

            db = get_session()
            try:
                game = db.query(Game).filter(Game.game_id == game_id).first()
                if game is None:
                    return
                players = db.query(Player).filter(Player.active.is_(True)).order_by(Player.last_name, Player.first_name).all()
                # Same "two-way = has a secondary position" rule as the
                # initial batter_candidates filter above -- see that comment.
                # Also drops anyone already saved to a DIFFERENT squad's
                # lineup, same as the initial form -- see
                # _players_taken_by_other_squads.
                taken_elsewhere = _players_taken_by_other_squads(game, squad)
                candidates = [p for p in players if p.player_id not in taken_elsewhere and (not p.is_pitcher or (include_pitchers and p.secondary_position_id))]
                names_by_id = {p.player_id: f"{p.first_name} {p.last_name}" for p in candidates}
                # Lineup slots need the real, specific fielding position (so
                # e.g. a 2B and a SS can both be in the lineup at once without
                # tripping the "no duplicate position" exclusion below) --
                # exclude the grouped INF/OF entries added for the Players
                # page's Primary/Secondary Position picker, which are for a
                # player's profile only and were never meant to be a
                # selectable defensive assignment for an actual game.
                positions = db.query(Position).filter(Position.position_name.notin_(["INF", "OF"])).order_by(Position.display_order).all()
                position_names_by_id = {pos.position_id: pos.position_name for pos in positions}
            finally:
                db.close()

            for i in range(1, num_spots + 1):
                player_key = f"{prefix}_slot_player_{i}"
                if player_key in input:
                    current_val = current_player_picks.get(i)
                    taken_elsewhere = {pid for slot, pid in current_player_picks.items() if slot != i}
                    choices = {"": "-- Select --"}
                    # A slot's own current pick must ALWAYS survive into its
                    # own choices dict, even if that same player_id also
                    # happens to be sitting in another slot right now. That
                    # can genuinely happen for a moment -- e.g. slot 2's
                    # dropdown still listed a player as available because
                    # this effect hadn't caught up yet, and the user picked
                    # them there right after already picking them in slot 1.
                    # Without this `or pid == current_val` carve-out, BOTH
                    # slots would exclude that player from their own
                    # choices (each sees the other's pick as "taken
                    # elsewhere"), so the selected= value below would point
                    # at an option that no longer exists in the list --
                    # Shiny's <select> can't select a missing option and
                    # silently falls back to blank. That's the exact bug
                    # Ryker reported (2026-08-26): already-filled slots
                    # reverting to blank as later slots are edited. The
                    # save-time duplicate check further down still catches
                    # and rejects a real duplicate before it's persisted --
                    # this carve-out only stops the LIVE dropdown from
                    # erasing a valid pick out from under the user while
                    # they're mid-interaction.
                    choices.update({
                        str(pid): name for pid, name in names_by_id.items()
                        if pid not in taken_elsewhere or pid == current_val
                    })
                    ui.update_select(player_key, choices=choices, selected=str(current_val) if current_val else "")

                position_key = f"{prefix}_slot_position_{i}"
                if position_key in input:
                    current_val = current_position_picks.get(i)
                    taken_elsewhere = {pid for slot, pid in current_position_picks.items() if slot != i}
                    choices = {"": "-- Position --"}
                    # Same carve-out as the player select above, for the
                    # same reason -- see the comment there.
                    choices.update({
                        str(pid): name for pid, name in position_names_by_id.items()
                        if pid not in taken_elsewhere or pid == current_val
                    })
                    ui.update_select(position_key, choices=choices, selected=str(current_val) if current_val else "")

            _lineup_last_synced["v"] = snapshot

        @reactive.effect
        @reactive.event(input[f"{prefix}_save_btn"])
        def _save():
            game_id = _active_game_id()
            if game_id is None:
                return
            num_spots = int(input[f"{prefix}_num_spots"]())
            db = get_session()
            try:
                game = db.query(Game).filter(Game.game_id == game_id).first()
                if game is None:
                    return
                if (squad == "B" and not game.is_intrasquad) or (squad == "C" and not game.uses_three_squad_intrasquad):
                    return
                picks = []
                chosen_ids = []
                chosen_position_ids = []
                for i in range(1, num_spots + 1):
                    player_raw = input[f"{prefix}_slot_player_{i}"]()
                    position_raw = input[f"{prefix}_slot_position_{i}"]()
                    if player_raw:
                        picks.append((i, int(player_raw), int(position_raw) if position_raw else None))
                        chosen_ids.append(int(player_raw))
                        if position_raw:
                            chosen_position_ids.append(int(position_raw))
                if len(chosen_ids) != len(set(chosen_ids)):
                    ui.notification_show("The same player is picked in more than one slot -- fix the duplicate(s) before saving.", type="error", duration=10)
                    return
                if len(chosen_position_ids) != len(set(chosen_position_ids)):
                    ui.notification_show("The same position is assigned to more than one slot -- fix the duplicate(s) before saving.", type="error", duration=10)
                    return
                pitcher_raw = input[f"{prefix}_starting_pitcher"]() if f"{prefix}_starting_pitcher" in input else ""
                pitcher_id = int(pitcher_raw) if pitcher_raw else None
                # Final guard against a cross-squad duplicate -- the live
                # dropdowns already filter these out, but this is the
                # authoritative check at the moment of saving (e.g. another
                # squad's lineup could've been saved in a different tab
                # since this form was opened). See
                # _players_taken_by_other_squads.
                taken_elsewhere = _players_taken_by_other_squads(game, squad)
                collision_ids = (set(chosen_ids) | ({pitcher_id} if pitcher_id else set())) & taken_elsewhere
                if collision_ids:
                    collision_names = [f"{p.first_name} {p.last_name}" for p in db.query(Player).filter(Player.player_id.in_(collision_ids)).all()]
                    ui.notification_show(
                        f"{', '.join(collision_names) or 'A picked player'} is already on another team in this game -- fix before saving.",
                        type="error", duration=10,
                    )
                    return
                for i, player_id, position_id in picks:
                    db.add(GameLineupSlot(game_id=game_id, squad=squad, batting_order=i, player_id=player_id, starting_position_id=position_id))
                if squad == "A":
                    game.starting_pitcher_id = pitcher_id
                elif squad == "B":
                    game.squad_b_starting_pitcher_id = pitcher_id
                else:
                    game.squad_c_starting_pitcher_id = pitcher_id
                db.commit()
                label = "lineup" if squad == "A" else f"{_squad_display(game, squad)} lineup"
                pos_names = {pos.position_id: pos.position_name for pos in db.query(Position).all()}
                filled = {pos_names.get(pos_id) for _i, _pl, pos_id in picks}
                missing = [x for x in defense_positions.FIELD_POSITIONS if x not in filled]
                msg = f"Saved {label} ({len(picks)} batters)."
                if missing:
                    msg += " Still need a player at " + ", ".join(missing) + " -- set it on the lineup form and save again."
                ui.notification_show(msg, type="message" if not missing else "warning", duration=10)
                _bump_refresh()
            finally:
                db.close()

    _register_squad_lineup("A", "squad_a_lineup")
    _register_squad_lineup("B", "squad_b_lineup")
    _register_squad_lineup("C", "squad_c_lineup")

    @render.ui
    def opponent_lineup_setup_picker():
        _refresh_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            game = db.query(Game).options(joinedload(Game.opponent_team)).filter(Game.game_id == game_id).first()
            if game is None or game.is_intrasquad:
                return None
            existing_count = db.query(OpponentLineupSlot).filter(OpponentLineupSlot.game_id == game_id).count()
            if existing_count:
                return None
            opp_label = game.opponent_team.team_name if game.opponent_team else (game.opponent_name or "the opponent")
            roster = game.opponent_team.roster if game.opponent_team else []
            roster_choices = {"": "-- Existing roster --"}
            roster_choices.update({str(p.opponent_player_id): p.player_name + (f" (#{p.jersey_number})" if p.jersey_number else "")
                                   + (f" ({p.bats})" if p.bats else "") for p in roster})
            bats_choices = {"": "Bats", "R": "R", "L": "L", "S": "S (switch)"}
            pos_choices = {"": "Pos"}
            pos_choices.update({str(pos.position_id): pos.position_name for pos in _game_positions(db)})

            rows = [
                ui.h5(f"Set {opp_label}'s lineup (with positions -- needed before the first pitch)", class_="gbo-section-title"),
                ui.p(
                    "Up to 12 batting order slots (fill 9, or 10-12 for fall games with extra hitters -- the order "
                    "cycles through however many you fill) + starting pitcher. Pick each hitter's hand (R/L/S); it's "
                    "saved to that player for next time (leave it blank to keep what's on file). "
                    "Pick a name from their roster if you've got one "
                    "built out, or just type a new name -- typing a name adds them to a reusable roster for this "
                    "opponent, so next time you play them you can pick from a list instead of retyping. Skip this "
                    "and Game Tracking still works -- you'll just pick the batter manually each at-bat instead of "
                    "it being suggested automatically.",
                    class_="text-muted small",
                ),
            ]
            for i in range(1, OPP_LINEUP_MAX_SLOTS + 1):
                if i == 10:
                    rows.append(ui.p("Extra hitters (optional)", class_="text-muted small mt-2 mb-1"))
                rows.append(ui.layout_columns(
                    ui.p(f"{i}.", class_="mb-0 fw-bold"),
                    ui.input_select(f"opp_lineup_existing_{i}", None, choices=roster_choices),
                    ui.input_text(f"opp_lineup_new_{i}", None, placeholder="...or type a new name"),
                    ui.input_text(f"opp_lineup_jersey_{i}", None, placeholder="#"),
                    ui.input_select(f"opp_lineup_bats_{i}", None, choices=bats_choices),
                    ui.input_select(f"opp_lineup_pos_{i}", None, choices=pos_choices),
                    col_widths=[1, 4, 2, 1, 2, 2],
                ))
            rows.append(ui.p("Their starting pitcher", class_="fw-bold mt-2 mb-1"))
            rows.append(ui.layout_columns(
                ui.input_select("opp_pitcher_existing", None, choices=roster_choices),
                ui.input_text("opp_pitcher_new_name", None, placeholder="...or type a new name"),
                ui.input_text("opp_pitcher_new_jersey", None, placeholder="#"),
                ui.input_select("opp_pitcher_throws", None, choices={"": "Throws", "R": "R", "L": "L"}),
                col_widths=[4, 4, 2, 2],
            ))
            rows.append(ui.input_action_button("opp_lineup_save_btn", "Save opponent lineup", class_="btn-primary mt-2"))
            return ui.div(*rows)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.opp_lineup_save_btn)
    def _save_opponent_lineup():
        game_id = _active_game_id()
        if game_id is None:
            return
        db = get_session()
        try:
            game = db.query(Game).options(joinedload(Game.opponent_team)).filter(Game.game_id == game_id).first()
            if game is None:
                return
            opp_team = game.opponent_team
            if opp_team is None:
                lookup_name = (game.opponent_name or "").strip()
                if lookup_name:
                    opp_team = db.query(OpponentTeam).filter(OpponentTeam.team_name == lookup_name).first()
                if opp_team is None:
                    opp_team = OpponentTeam(team_name=lookup_name or f"Opponent (Game #{game.game_id})", created_by_user_id=app_state.user_id())
                    db.add(opp_team)
                    db.flush()
                game.opponent_team_id = opp_team.team_id

            def _resolve(existing_raw, new_name_raw, new_jersey_raw):
                if existing_raw:
                    return int(existing_raw)
                name = (new_name_raw or "").strip()
                if not name:
                    return None
                new_player = OpponentPlayer(team_id=opp_team.team_id, player_name=name, jersey_number=(new_jersey_raw or "").strip() or None)
                db.add(new_player)
                db.flush()
                return new_player.opponent_player_id

            added = 0
            used_ids = set()
            field_names = {pos.position_id: pos.position_name for pos in _game_positions(db)}
            used_field = {}
            for i in range(1, OPP_LINEUP_MAX_SLOTS + 1):
                existing_raw = input[f"opp_lineup_existing_{i}"]() if f"opp_lineup_existing_{i}" in input else ""
                new_name_raw = input[f"opp_lineup_new_{i}"]() if f"opp_lineup_new_{i}" in input else ""
                new_jersey_raw = input[f"opp_lineup_jersey_{i}"]() if f"opp_lineup_jersey_{i}" in input else ""
                bats_raw = input[f"opp_lineup_bats_{i}"]() if f"opp_lineup_bats_{i}" in input else ""
                resolved = _resolve(existing_raw, new_name_raw, new_jersey_raw)
                if resolved is not None:
                    if resolved in used_ids:
                        db.rollback()
                        ui.notification_show(f"The same player is in more than one batting order slot (slot {i}). Fix it and save again.", type="error", duration=8)
                        return
                    used_ids.add(resolved)
                    pos_raw = input[f"opp_lineup_pos_{i}"]() if f"opp_lineup_pos_{i}" in input else ""
                    pos_id = int(pos_raw) if pos_raw else None
                    if field_names.get(pos_id) in defense_positions.FIELD_POSITIONS:
                        if field_names[pos_id] in used_field:
                            db.rollback()
                            ui.notification_show(f"{field_names[pos_id]} is picked for slots {used_field[field_names[pos_id]]} and {i}. Fix it and save again.", type="error", duration=8)
                            return
                        used_field[field_names[pos_id]] = i
                    if bats_raw in ("R", "L", "S"):
                        op = db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id == resolved).first()
                        if op is not None:
                            op.bats = bats_raw
                    db.add(OpponentLineupSlot(game_id=game_id, batting_order=i, opponent_player_id=resolved, starting_position_id=pos_id))
                    added += 1

            pitcher_existing = input.opp_pitcher_existing() if "opp_pitcher_existing" in input else ""
            pitcher_new_name = input.opp_pitcher_new_name() if "opp_pitcher_new_name" in input else ""
            pitcher_new_jersey = input.opp_pitcher_new_jersey() if "opp_pitcher_new_jersey" in input else ""
            game.opponent_starting_pitcher_id = _resolve(pitcher_existing, pitcher_new_name, pitcher_new_jersey)
            # Oct 2026 (Ryker): pick their starter's hand here too; saved to
            # the player (blank keeps what's on file).
            pitcher_throws = input.opp_pitcher_throws() if "opp_pitcher_throws" in input else ""
            if game.opponent_starting_pitcher_id and pitcher_throws in ("R", "L"):
                sp = db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id == game.opponent_starting_pitcher_id).first()
                if sp is not None:
                    sp.throws = pitcher_throws
                    if not sp.position:
                        sp.position = "P"

            db.commit()
            missing = [p for p in defense_positions.FIELD_POSITIONS if p not in used_field]
            msg = f"Saved {opp_team.team_name}'s lineup ({added} batters)."
            if missing:
                msg += " Still need a player at " + ", ".join(missing) + " before the first pitch."
            ui.notification_show(msg, type="message" if not missing else "warning", duration=10)
            _bump_refresh()
        finally:
            db.close()

    @render.ui
    def opponent_lineup_display():
        _refresh_tick()
        if not _access_ok():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            game = db.query(Game).options(joinedload(Game.opponent_team), joinedload(Game.opponent_starting_pitcher)).filter(Game.game_id == game_id).first()
            if game is None or game.is_intrasquad:
                return None
            slots = (
                db.query(OpponentLineupSlot).options(joinedload(OpponentLineupSlot.opponent_player),
                                                     selectinload(OpponentLineupSlot.substitutions), selectinload(OpponentLineupSlot.position_switches))
                .filter(OpponentLineupSlot.game_id == game_id).order_by(OpponentLineupSlot.batting_order).all()
            )
            if not slots:
                return None
            # Oct 31 2026: show who's in each spot NOW (after any substitutions).
            occ_ids = {s.opponent_lineup_slot_id: get_current_opp_slot_occupant_id(s) for s in slots}
            occ = {op.opponent_player_id: op for op in db.query(OpponentPlayer).filter(
                OpponentPlayer.opponent_player_id.in_([v for v in occ_ids.values() if v])).all()}
            pos_names = {pos.position_id: pos.position_name for pos in db.query(Position).all()}
            rows = []
            for s in slots:
                op = occ.get(occ_ids[s.opponent_lineup_slot_id])
                subbed = occ_ids[s.opponent_lineup_slot_id] != s.opponent_player_id
                rows.append({"#": s.batting_order,
                             "Player": (op.player_name if op else "—") + (" (sub)" if subbed else ""),
                             "Pos": pos_names.get(get_current_opp_slot_position_id(s), "—"),
                             "Bats": (op.bats if op and op.bats else "—")})
            children = [ui.h5(f"{game.opponent_team.team_name if game.opponent_team else 'Opponent'}'s lineup", class_="gbo-section-title"), ui_helpers.render_dict_table(rows)]
            if game.opponent_starting_pitcher:
                sp = game.opponent_starting_pitcher
                children.append(ui.p(f"Their starting pitcher: {sp.player_name}" + (f" ({sp.throws}HP)" if sp.throws else " (hand not set)"), class_="text-muted small"))
            return ui.div(*children)
        finally:
            db.close()

    # -------------------------------------------------------------------
    # Live Tracking
    # -------------------------------------------------------------------

    @render.ui
    def live_tracking_body():
        _refresh_tick()
        if not _access_ok():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            game = db.query(Game).filter(Game.game_id == game_id).first()
            if game is None:
                return None
            status = game.status
        finally:
            db.close()

        mode = input.step_mode() if "step_mode" in input else "full"
        if _can_edit() and status == "In Progress" and mode in ("steps", "paper"):
            return _step_mode_body(mode)
        if _can_edit() and status == "In Progress":
            # Static headers/dividers live here (not inside the individual
            # reactive blocks below) purely for visual grouping -- matches
            # the original's four bordered st.container()s (Game State/
            # Who's Up/Pitch Details/Result), and keeps every block's own
            # logic untouched by the grouping. class_="gbo-section-title"
            # is the same section-header treatment used throughout the
            # rest of the app (bullpen_tracking.py, idp.py, etc.), so this
            # page reads as consistent with everything else instead of a
            # denser, un-sectioned wall of widgets.
            return ui.div(
                _mode_switch("full"),
                ui.output_ui("live_game_dashboard"),
                ui.output_ui("half_inning_review"),
                ui.hr(),
                ui.output_ui("game_state_display"),
                ui.output_ui("base_diamond"),
                ui.output_ui("runner_events_panel"),
                ui.output_ui("forced_half_inning_end_panel"),
                ui.hr(),
                ui.h5("Who's Up", class_="gbo-section-title"),
                ui.output_ui("who_is_up_identity_picker"),
                ui.output_ui("who_is_up_three_squad_batter_and_pitcher"),
                ui.output_ui("who_is_up_hand_and_order"),
                ui.output_ui("opponent_scouting_card"),
                ui.output_ui("squad_a_lineup_moves"),
                ui.output_ui("squad_b_lineup_moves"),
                ui.output_ui("squad_c_lineup_moves"),
                ui.output_ui("opponent_lineup_moves"),
                ui.output_ui("defense_status_card"),
                ui.hr(),
                ui.output_ui("live_pitch_sequence_display"),
                ui.hr(),
                ui.output_ui("pitch_type_and_outcome_picker"),
                click_widgets.click_target(output_widget("intended_location_widget"), "intended_x_input", "intended_z_input"),
                ui.output_ui("intended_location_caption"),
                ui.output_ui("pitch_outcome_dependent_fields"),
                click_widgets.click_target(output_widget("batted_ball_location_widget"), "batted_ball_x_input", "batted_ball_y_input", round_ndigits=1),
                ui.output_ui("batted_ball_location_caption"),
                ui.output_ui("result_ab_outcome_picker"),
                ui.output_ui("result_fields_body"),
                ui.hr(),
                ui.output_ui("record_pitch_controls"),
                ui.p("Shortcuts: B ball · C called strike · S swing and miss · F foul · X in play · H hit by pitch · "
                     "1-5 pitch type (1 FB, 2 CB, 3 SL, 4 CH, 5 CT) · Enter records the pitch. "
                     "Caught foul tip = S, not F.",
                     class_="text-muted small gbo-gt-keys"),
                ui.tags.script(_SHORTCUT_JS.replace("__NS__", session.ns("x")[:-1])),
            )
        elif _can_edit() and status == "Scheduled":
            return ui.p('This game hasn\'t started yet -- click "Start game" on the Manage Game tab to begin live tracking.', class_="text-muted")
        elif _can_edit() and status == "Paused":
            return ui.p('This game is paused -- click "Resume game" on the Manage Game tab to continue tracking.', class_="text-muted")
        elif _can_edit():
            return ui.p(f"Live tracking isn't active for a {status.lower()} game.", class_="text-muted")
        else:
            return ui.p("Live tracking status is only shown for edit-enabled roles today.", class_="text-muted")

    def _mode_switch(mode):
        """Live step-by-step / Paper chart (after the fact) / Full form --
        remembered per device (game_tracking_step_display.STEP_JS)."""
        sid = session.ns("step_mode")
        def b(label, val):
            return ui.tags.button(label, type="button", class_="gbo-mode-seg" + (" sel" if mode == val else ""),
                                  onclick=f"gboSetTrackMode('{sid}', '{val}')")
        return ui.div(b("Live steps", "steps"), b("Paper chart", "paper"), b("Full form", "full"), class_="gbo-mode-switch")

    def _step_mode_body(mode):
        """Oct 2026, phones/tablets: one step at a time (game_tracking_step_display).
        Who's Up stays on screen -- the pitch is saved with whoever is picked
        there, same as the full form."""
        def _drawer(title, *kids):
            # Opening a <details> doesn't tell Shiny its outputs became
            # visible; 'shown' does, so they render when opened.
            return ui.tags.details(
                ui.tags.summary(title), ui.div(*kids, class_="gbo-drawer-body"),
                class_="gbo-drawer", ontoggle="if (window.jQuery) jQuery(this).find('.shiny-bound-output').trigger(this.open ? 'shown' : 'hidden');",
            )
        return ui.div(
            _mode_switch(mode),
            ui.p("Entering a game from the Coach Chart and Location Tracker: type each pitch's call, tap what happened, "
                 "and write the result like on the chart (6-3, F7, 1B).", class_="text-muted small") if mode == "paper" else None,
            ui.output_ui("step_status"),
            ui.output_ui("defense_status_card"),
            ui.output_ui("half_inning_review"),
            ui.output_ui("forced_half_inning_end_panel"),
            ui.div(
                ui.output_ui("who_is_up_identity_picker"),
                ui.output_ui("who_is_up_three_squad_batter_and_pitcher"),
                ui.output_ui("who_is_up_hand_and_order"),
                class_="gbo-step-who",
            ),
            ui.output_ui("step_flow"),
            _drawer("Runners -- steals, pickoffs, wild pitches",
                    ui.output_ui("base_diamond"), ui.output_ui("runner_events_panel")),
            _drawer("Lineup changes / scouting",
                    ui.output_ui("opponent_scouting_card"), ui.output_ui("squad_a_lineup_moves"),
                    ui.output_ui("squad_b_lineup_moves"), ui.output_ui("squad_c_lineup_moves"),
                    ui.output_ui("opponent_lineup_moves")),
            _drawer("This at-bat's pitches", ui.output_ui("live_pitch_sequence_display")),
            ui.div(
                ui.input_action_button("undo_last_pitch_btn", "Undo last", class_="btn-outline-danger btn-sm"),
                ui.input_action_button("np_clock_pitcher_btn", "Pitcher clock (+ball)", class_="btn-outline-secondary btn-sm"),
                ui.input_action_button("np_clock_batter_btn", "Batter clock (+strike)", class_="btn-outline-secondary btn-sm"),
                ui.input_action_button("np_ibb_btn", "Intentional walk", class_="btn-outline-secondary btn-sm"),
                class_="gbo-step-extras",
            ),
        )

    # Oct 2026 (TrackMan's "review at natural breaks" habit): after a
    # half-inning ends, list its pitches that are missing something, each
    # with a Fix button that opens it in Pitch Log. Dismissable per half.
    _hi_dismissed = reactive.Value(frozenset())

    def half_inning_gaps(game, pitches):
        """(raw inning, [(pitch, [missing...])]) for the last completed
        half-inning, or (None, [])."""
        if not pitches:
            return None, []
        current = pitches[-1].inning
        last_pitch = pitches[-1]
        ended = bool(last_pitch.ends_plate_appearance and (last_pitch.outs_after or 0) >= 3)
        done = [p.inning for p in pitches if p.inning < current]
        target = current if ended else (max(done) if done else None)
        if target is None:
            return None, []
        rows = []
        for p in pitches:
            if p.inning != target or p.is_pitch is False:
                continue
            miss = []
            if p.pitch_type_id is None:
                miss.append("pitch type")
            if ((not p.is_our_team_batting) or game.is_intrasquad) and p.intended_plate_x is None:
                miss.append("intended spot")
            if p.pitch_outcome == "In Play":
                if not p.batted_ball_type:
                    miss.append("batted-ball type")
                if p.batted_ball_x is None:
                    miss.append("landing spot")
            if miss:
                rows.append((p, miss))
        return target, rows

    @render.ui
    def half_inning_review():
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches = ctx[0], ctx[1]
            target, rows = half_inning_gaps(game, pitches)
            if target is None or not rows or (game_id, target) in _hi_dismissed():
                return None
            last_in_half = next(p for p in reversed(pitches) if p.inning == target)
            label = _inning_display(target, game, {"is_our_batting": last_in_half.is_our_team_batting})
            fix_id = session.ns("hi_fix")
            items = []
            for p, miss in rows:
                who = f"{p.our_player.first_name} {p.our_player.last_name}" if p.our_player else ""
                items.append(ui.tags.li(
                    f"#{p.pitch_sequence} {p.pitch_outcome or ''}{(' — ' + who) if who else ''}: missing {', '.join(miss)} ",
                    ui.tags.a("Fix", href="#", class_="gbo-recent-link",
                              onclick=f"Shiny.setInputValue('{fix_id}', {p.game_pitch_id}, {{priority: 'event'}}); return false;"),
                ))
            return ui.div(
                ui.div(ui.strong(f"{label}: {len(rows)} pitch{'es' if len(rows) != 1 else ''} to check"),
                       ui.input_action_link("hi_dismiss", "Dismiss", class_="small ms-3"),
                       style="display:flex;align-items:baseline;"),
                ui.tags.ul(*items, class_="small mb-0"),
                class_="gbo-hi-review",
            )
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.hi_fix)
    def _on_hi_fix():
        gid = _active_game_id()
        if gid is not None and input.hi_fix():
            _open_pitch_edit(gid, int(input.hi_fix()))

    @reactive.effect
    @reactive.event(input.hi_dismiss)
    def _on_hi_dismiss():
        gid = _active_game_id()
        if gid is None:
            return
        db = get_session()
        try:
            ctx = _load_tracking_context(db, gid)
            target = half_inning_gaps(ctx[0], ctx[1])[0] if ctx else None
        finally:
            db.close()
        if target is not None:
            _hi_dismissed.set(_hi_dismissed() | {(gid, target)})

    @render.ui
    def live_game_dashboard():
        """Milestone 1 -- see module docstring. A console-style summary
        at the top of Live Tracking: score/inning/outs/count plus the
        current pitcher's and current batter's in-game line, reusing
        game_stats.py's existing aggregation functions rather than
        computing new stats. Depends on _pa_tick (not _refresh_tick),
        same reasoning as the rest of this cluster."""
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None

            if game.uses_three_squad_intrasquad:
                half_label = f"{TEAM_LABEL[suggest_current_batting_squad(pitches, state)]} batting"
                score_value = f"{game.our_score}-{game.opponent_score}-{game.squad_c_score} (A-B-C)"
            else:
                half_label = "Batting" if state["is_our_batting"] else "Pitching"
                score_value = f"{game.our_score}-{game.opponent_score}"
            # Oct 2026, Ryker: trimmed to what a charter needs -- strike %,
            # K/BB and the current hitter's game line were too much while
            # tracking. One row: score, inning, outs, count, pitch count.
            cards = [
                {"label": "Score", "value": score_value},
                {"label": "Inning", "value": f"{_inning_display(state['inning'], game, state)} — {half_label}"},
                {"label": "Outs", "value": str(state["outs"])},
                {"label": "Count", "value": f"{state['balls']}-{state['strikes']}"},
            ]
            pitcher_id = _resolve_current_pitcher_id_for_stats(game, state)
            if pitcher_id is not None:
                p = db.query(Player).filter(Player.player_id == pitcher_id).first()
                if p is not None:
                    n = sum(1 for gp in get_pitching_pitches(db, pitcher_id, game_id=game_id) if gp.is_pitch is not False)
                    cards.append({"label": f"P — {p.first_name} {p.last_name}", "value": f"{n} pitches"})
            children = [ui.h5("Live Game Dashboard", class_="gbo-section-title"), ui_helpers.render_kpi_cards(cards)]
            return ui.div(*children)
        finally:
            db.close()

    @render.ui
    def game_state_display():
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None
            half_label = f"{TEAM_LABEL[suggest_current_batting_squad(pitches, state)]} batting" if game.uses_three_squad_intrasquad else ("We're batting" if state["is_our_batting"] else "We're pitching")
            children = [
                ui.h5(f"{_inning_display(state['inning'], game, state)} — {half_label}", class_="gbo-section-title"),
                ui_helpers.render_kpi_cards([
                    {"label": "Outs", "value": str(state["outs"])},
                    {"label": "Count", "value": f"{state['balls']}-{state['strikes']}"},
                    {"label": "Runners", "value": bases_display(state["bases"])},
                ]),
            ]
            if state["outs"] >= 3:
                children.append(ui.p("3 outs reached but the inning hasn't advanced yet -- this shouldn't normally happen; check the last pitch logged.", class_="text-warning small"))
            return ui.div(*children)
        finally:
            db.close()

    # -------------------------------------------------------------------
    # Runner events (steal / caught stealing / pickoff / wild pitch /
    # passed ball / balk) -- see GameRunnerEvent's docstring in
    # models.py. Two-stage render chain (runner_events_panel defines
    # runner_event_type_select/runner_event_from_base_select ->
    # runner_event_fields reads them to build the to-base picker and
    # optional runner picker) -- same "never read an input from the
    # block that defines it" rule this whole file already follows for
    # pitch_type_and_outcome_picker -> pitch_outcome_dependent_fields,
    # etc. runner_event_fields is nested inside runner_events_panel's
    # own output via ui.output_ui(), the same nesting technique this
    # module's docstring documents (bullpen_tracking.py precedent).
    # -------------------------------------------------------------------

    def _diamond_roster(db, game, pitches, squad_a_slots, squad_b_slots, squad_c_slots, state):
        """Runner choices for the batting side: [("our:12", "First Last"), ...]."""
        if game.uses_three_squad_intrasquad:
            slots = {"A": squad_a_slots, "B": squad_b_slots, "C": squad_c_slots}.get(suggest_current_batting_squad(pitches, state))
        else:
            slots = squad_a_slots if state["is_our_batting"] else (squad_b_slots if game.is_intrasquad else None)
        if slots:
            ids = [get_current_slot_occupant_id(sl) for sl in slots]
            by_id = {p.player_id: p for p in db.query(Player).filter(Player.player_id.in_([i for i in ids if i])).all()}
            return [(f"our:{pid}", f"{by_id[pid].first_name} {by_id[pid].last_name}") for pid in ids if pid in by_id]
        if not state["is_our_batting"] and not game.is_intrasquad and game.opponent_team:
            return [(f"opp:{op.opponent_player_id}", op.player_name) for op in game.opponent_team.roster]
        return []

    @render.ui
    def base_diamond():
        """Oct 2026, Ryker: see the bases and drag a runner to log how he
        moved (steal, wild pitch, error, caught stealing...)."""
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None
            roster = _diamond_roster(db, game, pitches, squad_a_slots, squad_b_slots, squad_c_slots, state)
            names = dict(roster)
            known = runners_on_base(pitches, game.runner_events,
                                    confirmed=load_confirmed(db, [p.game_pitch_id for p in pitches if p.runs_scored_on_play]))
            bases = {}
            for b in (1, 2, 3):
                if state["bases"][b - 1] != "1":
                    bases[b] = None
                    continue
                who = known.get(b)
                key = f"{who[0]}:{who[1]}" if who else ""
                label = names.get(key)
                if label is None and who and who[0] == "our":
                    pl = db.query(Player).filter(Player.player_id == who[1]).first()
                    label = f"{pl.first_name} {pl.last_name}" if pl else None
                    if label:
                        roster.append((key, label))
                short = (label.split()[-1] if label else "Runner")
                bases[b] = {"name": short, "who": key if label else ""}
            cfg = {
                "bases": bases, "input": session.ns("diamond_moves"),
                "advance_causes": RUNNER_ADVANCE_TYPES, "out_causes": list(RUNNER_EVENT_OUT_TYPES),
                "roster": [{"v": v, "label": lab} for v, lab in roster],
            }
            dom_id = session.ns("gbo_diamond")
            return ui.div(
                ui.div(
                    ui.div(class_="gbo-dia-field"),
                    *[ui.div(class_=f"gbo-dia-base gbo-dia-drop gbo-dia-b{b}", **{"data-base": str(b)}) for b in (1, 2, 3)],
                    ui.div(ui.span("Home"), class_="gbo-dia-base gbo-dia-drop gbo-dia-b4", **{"data-base": "4"}),
                    ui.div("Out", class_="gbo-dia-out gbo-dia-drop", **{"data-base": "out"}),
                    class_="gbo-dia",
                ),
                ui.div(class_="gbo-dia-msg small text-warning"),
                ui.div(class_="gbo-dia-moves"),
                ui.div(
                    ui.tags.button("Save", type="button", class_="btn btn-primary btn-sm gbo-dia-confirm"),
                    ui.tags.button("Clear", type="button", class_="btn btn-outline-secondary btn-sm gbo-dia-clear"),
                    class_="gbo-dia-bar", style="display:none",
                ),
                ui.p("Drag a runner to the base he reached, Home, or Out, then pick what caused it. "
                     "Drag every runner that moved on the play, then save them together.",
                     class_="text-muted small mb-0") if "1" in state["bases"] else
                ui.p("Bases empty.", class_="text-muted small mb-0"),
                ui.tags.script(_DIAMOND_JS + f"\nwindow.gboDiamondInit(document.getElementById('{dom_id}'));"),
                id=dom_id, class_="gbo-dia-wrap", **{"data-config": json.dumps(cfg)},
            )
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.diamond_moves)
    def _save_diamond_moves():
        """Saves the queued drag-and-drop moves as GameRunnerEvent rows, in
        order, after checking each one against the bases as they stand."""
        payload = input.diamond_moves() or {}
        moves = payload.get("moves") or []
        game_id = _active_game_id()
        if game_id is None or not moves or not _can_edit():
            return
        db = get_session()
        try:
            ctx = _load_tracking_context(db, game_id)
            if ctx is None:
                return
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return
            bases = [c == "1" for c in state["bases"]]
            anchor = pitches[-1].pitch_sequence if pitches else 0
            batting_squad = suggest_current_batting_squad(pitches, state) if game.uses_three_squad_intrasquad else None
            rows, runs = [], 0
            for m in moves:
                frm = int(m.get("from") or 0)
                to = m.get("to")
                cause = m.get("cause")
                is_out = to == "out"
                if frm not in (1, 2, 3) or not bases[frm - 1]:
                    ui.notification_show(f"No runner on {frm} -- nothing saved.", type="error", duration=8)
                    return
                if is_out:
                    if cause not in RUNNER_EVENT_OUT_TYPES:
                        cause = RUNNER_EVENT_OUT_TYPES[0]
                    to_base = None
                else:
                    to_base = int(to)
                    if cause not in RUNNER_ADVANCE_TYPES:
                        cause = RUNNER_ADVANCE_TYPES[0]
                    if to_base <= frm or to_base > 4 or (to_base < 4 and bases[to_base - 1]):
                        ui.notification_show("A runner move doesn't fit the bases -- nothing saved.", type="error", duration=8)
                        return
                bases[frm - 1] = False
                if to_base and to_base < 4:
                    bases[to_base - 1] = True
                if to_base == 4:
                    runs += 1
                our_pid = opp_pid = None
                kind, _, rid = (m.get("who") or "").partition(":")
                if rid.isdigit():
                    if kind == "our":
                        our_pid = int(rid)
                    elif kind == "opp":
                        opp_pid = int(rid)
                rows.append(dict(event_type=cause, from_base=frm, to_base=to_base, is_out=is_out,
                                 our_player_id=our_pid, opponent_player_id=opp_pid))
            now = datetime.utcnow()
            for i, r in enumerate(rows):
                db.add(GameRunnerEvent(
                    game_id=game_id, pitch_sequence_after=anchor,
                    is_our_team_batting=state["is_our_batting"], batting_squad=batting_squad,
                    created_by_user_id=app_state.user_id(), created_at=now + timedelta(microseconds=i), **r,
                ))
            if runs:
                if batting_squad == "A":
                    game.our_score += runs
                elif batting_squad == "B":
                    game.opponent_score += runs
                elif batting_squad == "C":
                    game.squad_c_score += runs
                elif state["is_our_batting"]:
                    game.our_score += runs
                else:
                    game.opponent_score += runs
            db.commit()
            ui.notification_show(f"Saved {len(rows)} runner move{'s' if len(rows) != 1 else ''}.", type="message", duration=6)
        except Exception:
            db.rollback()
            import traceback
            traceback.print_exc()
            ui.notification_show("Couldn't save those runner moves -- nothing was changed.", type="error", duration=10)
            return
        finally:
            db.close()
        _bump_pa()
        _bump_refresh()

    @render.ui
    def runner_events_panel():
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None

            anchor = pitches[-1].pitch_sequence if pitches else 0
            # joinedload our_player/opponent_player -- these used to be
            # looked up with one extra db.query(Player)/db.query(
            # OpponentPlayer) PER pending event (re-run on every reactive
            # tick this panel re-renders, i.e. every pitch); a runner's
            # name is a fixed 1:1 relationship already declared on the
            # model, so it's cheaper to fetch in the same query.
            pending = (
                db.query(GameRunnerEvent)
                .options(joinedload(GameRunnerEvent.our_player), joinedload(GameRunnerEvent.opponent_player))
                .filter(GameRunnerEvent.game_id == game_id, GameRunnerEvent.pitch_sequence_after == anchor)
                .order_by(GameRunnerEvent.created_at)
                .all()
            )

            base_label = {1: "1st", 2: "2nd", 3: "3rd"}
            children = [ui.h5("Runner events since last pitch", class_="gbo-section-title")]
            if pending:
                for ev in pending:
                    who = None
                    if ev.our_player_id:
                        p = ev.our_player
                        who = f"{p.first_name} {p.last_name} — " if p else None
                    elif ev.opponent_player_id:
                        op = ev.opponent_player
                        who = f"{op.player_name} — " if op else None
                    outcome = "out" if ev.is_out else {2: "2nd", 3: "3rd", 4: "home"}.get(ev.to_base, "?")
                    children.append(ui.p(f"{ev.event_type}: {who or ''}{base_label.get(ev.from_base, '?')} → {outcome}", class_="text-muted small"))
            else:
                children.append(ui.p(
                    "None yet -- log a steal, caught stealing, pickoff, wild pitch, passed ball, or balk here before recording the next pitch.",
                    class_="text-muted small",
                ))

            # state["bases"] already reflects any pending events (folded
            # in by compute_current_state), so this list shrinks/grows
            # live as events are recorded/undone -- a double steal's
            # SECOND event correctly offers the runner's new base, not
            # the pre-event one.
            occupied_bases = [i + 1 for i, c in enumerate(state["bases"]) if c == "1"]
            if not occupied_bases:
                children.append(ui.p("No runners on base right now.", class_="text-muted small"))
            elif not _runner_event_form_open():
                # Collapsed by default -- the full Event/Runner-on/Advances-to
                # form only takes up space on the page once someone actually
                # asks for it. Reopened by _open_runner_event_form below, and
                # closed again by _record_runner_event/_undo_last_runner_event/
                # _close_runner_event_form so it doesn't linger after use.
                # (Ryker, 2026-08-26: "make it a dropdown to where they can
                # click a runner event and then select it" instead of the
                # form always being visible.)
                children.append(ui.input_action_button("open_runner_event_form_btn", "+ Log a runner event", class_="btn-outline-light btn-sm mt-1"))
            else:
                from_choices = {str(b): base_label[b] for b in occupied_bases}
                children.append(ui.layout_columns(
                    ui.input_select("runner_event_type_select", "Event", choices=RUNNER_EVENT_TYPES),
                    ui.input_select("runner_event_from_base_select", "Runner on", choices=from_choices),
                    col_widths=[7, 5],
                ))
                children.append(ui.output_ui("runner_event_fields"))
                children.append(ui.input_action_link("close_runner_event_form_btn", "Cancel", class_="text-muted small d-block mt-1"))

            if pending:
                children.append(ui.input_action_button("undo_last_runner_event_btn", "Undo last runner event", class_="btn-outline-danger btn-sm mt-1"))

            return ui.div(*children)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.open_runner_event_form_btn)
    def _open_runner_event_form():
        _runner_event_form_open.set(True)

    @reactive.effect
    @reactive.event(input.close_runner_event_form_btn)
    def _close_runner_event_form():
        _runner_event_form_open.set(False)

    @render.ui
    def runner_event_fields():
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        req("runner_event_from_base_select" in input)
        req("runner_event_type_select" in input)
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None

            event_type = input.runner_event_type_select()
            from_base_val = int(input.runner_event_from_base_select())
            is_out_type = event_type in RUNNER_EVENT_OUT_TYPES
            base_label = {1: "1st", 2: "2nd", 3: "3rd"}

            fields = []
            if is_out_type:
                fields.append(ui.p(f"Recorded as an out at {base_label.get(from_base_val, '?')}.", class_="text-muted small"))
            else:
                to_choices = {str(b): ("Home" if b == 4 else base_label[b]) for b in (2, 3, 4) if b > from_base_val}
                fields.append(ui.input_select("runner_event_to_base_select", "Advances to", choices=to_choices))

            # Optional runner identity -- same "always overridable, don't
            # force a pick you don't have" pattern as who_is_up_identity_picker.
            if game.uses_three_squad_intrasquad:
                slots = {"A": squad_a_slots, "B": squad_b_slots, "C": squad_c_slots}.get(suggest_current_batting_squad(pitches, state))
            else:
                slots = squad_a_slots if state["is_our_batting"] else (squad_b_slots if game.is_intrasquad else None)
            if slots:
                ids = [get_current_slot_occupant_id(s) for s in slots]
                players_by_id = {p.player_id: p for p in db.query(Player).filter(Player.player_id.in_(ids)).all()}
                choices = {"": "-- Unspecified --"}
                choices.update({str(pid): f"{players_by_id[pid].first_name} {players_by_id[pid].last_name}" for pid in ids if pid in players_by_id})
                fields.append(ui.input_select("runner_event_our_player_select", "Runner (optional)", choices=choices))
            elif not state["is_our_batting"] and not game.is_intrasquad:
                opp_roster = game.opponent_team.roster if game.opponent_team else []
                if opp_roster:
                    choices = {"": "-- Unspecified --"}
                    choices.update({str(p.opponent_player_id): p.player_name for p in opp_roster})
                    fields.append(ui.input_select("runner_event_opponent_player_select", "Runner (optional)", choices=choices))

            fields.append(ui.input_action_button("record_runner_event_btn", "Log runner event", class_="btn-outline-light btn-sm mt-1"))
            return ui.div(*fields)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.record_runner_event_btn)
    def _record_runner_event():
        game_id = _active_game_id()
        if game_id is None:
            return
        req("runner_event_from_base_select" in input)
        req("runner_event_type_select" in input)
        db = get_session()
        try:
            ctx = _load_tracking_context(db, game_id)
            if ctx is None:
                return
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx

            event_type = input.runner_event_type_select()
            from_base = int(input.runner_event_from_base_select())
            is_out = event_type in RUNNER_EVENT_OUT_TYPES
            to_base = None
            if not is_out:
                if "runner_event_to_base_select" not in input or not input.runner_event_to_base_select():
                    ui.notification_show("Pick where the runner advances to.", type="error", duration=8)
                    return
                to_base = int(input.runner_event_to_base_select())

            our_player_id = None
            opponent_player_id = None
            if "runner_event_our_player_select" in input and input.runner_event_our_player_select():
                our_player_id = int(input.runner_event_our_player_select())
            elif "runner_event_opponent_player_select" in input and input.runner_event_opponent_player_select():
                opponent_player_id = int(input.runner_event_opponent_player_select())

            anchor = pitches[-1].pitch_sequence if pitches else 0
            batting_squad = suggest_current_batting_squad(pitches, state) if game.uses_three_squad_intrasquad else None
            db.add(GameRunnerEvent(
                game_id=game_id, pitch_sequence_after=anchor,
                is_our_team_batting=state["is_our_batting"],
                batting_squad=batting_squad,
                event_type=event_type, from_base=from_base, to_base=to_base, is_out=is_out,
                our_player_id=our_player_id, opponent_player_id=opponent_player_id,
                created_by_user_id=app_state.user_id(),
            ))
            if to_base == 4:
                if batting_squad == "A":
                    game.our_score += 1
                elif batting_squad == "B":
                    game.opponent_score += 1
                elif batting_squad == "C":
                    game.squad_c_score += 1
                elif state["is_our_batting"]:
                    game.our_score += 1
                else:
                    game.opponent_score += 1
            db.commit()
            ui.notification_show(f"{event_type} recorded.", type="message", duration=6)
            _runner_event_form_open.set(False)  # collapse back down -- see runner_events_panel
            _bump_pa()
            _bump_refresh()
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.undo_last_runner_event_btn)
    def _undo_last_runner_event():
        game_id = _active_game_id()
        if game_id is None:
            return
        db = get_session()
        try:
            last_event = (
                db.query(GameRunnerEvent)
                .filter(GameRunnerEvent.game_id == game_id)
                .order_by(GameRunnerEvent.created_at.desc())
                .first()
            )
            if last_event is None:
                return
            if last_event.to_base == 4:
                game = db.query(Game).filter(Game.game_id == game_id).first()
                if game is not None:
                    if last_event.batting_squad == "A":
                        game.our_score = max(0, game.our_score - 1)
                    elif last_event.batting_squad == "B":
                        game.opponent_score = max(0, game.opponent_score - 1)
                    elif last_event.batting_squad == "C":
                        game.squad_c_score = max(0, game.squad_c_score - 1)
                    elif last_event.is_our_team_batting:
                        game.our_score = max(0, game.our_score - 1)
                    else:
                        game.opponent_score = max(0, game.opponent_score - 1)
            db.delete(last_event)
            db.commit()
            ui.notification_show("Last runner event undone.", type="message", duration=6)
            _runner_event_form_open.set(False)  # collapse back down -- see runner_events_panel
            _bump_pa()
            _bump_refresh()
        finally:
            db.close()

    # Intrasquad-only manual override: a pitcher's outing (and the
    # current half-inning) sometimes has to end on a pitch count before
    # 3 real outs are recorded (Ryker, Sept 2026: "some innings may be
    # ended due to pitch counts... i need to be able to click something
    # that ends that inning where it was and moves on to the next" --
    # the Kurt Kassner example: his outing ended on a pitch count with
    # runners on, and the team just moved to the next pitcher/lineup).
    # See models.GameForcedHalfInningEnd, and compute_current_state()/
    # replay_game() above for how this is folded into state either way.
    @render.ui
    def forced_half_inning_end_panel():
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            # Oct 31 2026: available for every game, not just intrasquads
            # (Ryker: end an inning vs Crowder for their pitcher's pitch count).
            if game.status != "In Progress":
                return None

            runs_pending = state["bases"].count("1")
            last_pitch = pitches[-1] if pitches else None
            pitcher = None
            if last_pitch is not None:
                pitcher_id = (
                    last_pitch.our_player_id if not last_pitch.is_our_team_batting
                    else last_pitch.opponent_our_player_id
                )
                if pitcher_id is not None:
                    pitcher = db.query(Player).filter(Player.player_id == pitcher_id).first()

            children = [ui.h5("Pitch count / early end / extra work", class_="gbo-section-title")]

            if not _forced_end_form_open():
                children.append(ui.input_action_button(
                    "open_forced_end_form_btn", "End half-inning now",
                    class_="btn-outline-warning btn-sm mt-1",
                ))
            else:
                who = f"{pitcher.first_name} {pitcher.last_name}" if pitcher else None
                if runs_pending:
                    charge = f"charged to {who}'s ERA" if who else "not charged to anyone's ERA (no pitcher on file for this half)"
                    run_note = f"{runs_pending} runner(s) currently on base -- count as scored ({charge})?"
                else:
                    run_note = "No runners on base -- the half-inning just ends here, no runs charged."
                children.append(ui.p(run_note, class_="text-muted small"))
                if runs_pending:
                    children.append(ui.input_checkbox(
                        "forced_end_count_runners_chk",
                        "Count runner(s) currently on base as scored",
                        value=True,
                    ))
                # Sept 2026, Ryker: this "same team continues" override
                # (skip flipping who's up, just reset outs/bases and
                # advance the inning -- see models.GameForcedHalfInningEnd's
                # same_side_continues docstring) used to be exposed only
                # for three-squad games. Two-squad intrasquad games need
                # it too -- e.g. a pitcher cruises to 3 quick outs and the
                # coach wants him to keep going against the same lineup
                # for more work/reps, rather than being forced to switch
                # to the other squad. compute_current_state()/replay_game()
                # already handle same_side_continues generically for any
                # intrasquad game (never checked uses_three_squad_intrasquad
                # themselves) -- only this panel's buttons were gated to
                # three-squad. Same reasoning Ryker gave when this was
                # discussed: make this call BEFORE (or right as) the 3rd
                # out lands, same workflow as the existing pitch-count
                # override -- not an after-the-fact undo of an already-
                # posted 3-out rollover, which would double-count the
                # inning (see compute_current_state's per-pitch auto-
                # rollover already firing from outs_after >= 3 before this
                # panel's own forced-end rollover runs on top of it).
                children.append(ui.input_action_button("confirm_forced_end_btn", "Confirm -- new team is up", class_="btn-warning btn-sm mt-1"))
                if game.is_intrasquad:  # "same team continues" only makes sense in intrasquads
                    children.append(ui.p(
                        "Use \"new team is up\" for a genuine half-inning end. Use \"same team "
                        f"continues\" instead when {who or 'this pitcher'} is being kept in -- a pitch "
                        "count, or just staying in for extra work against the same lineup -- so the SAME "
                        "squad keeps batting/pitching. Make this call before (or right as) the 3rd out "
                        "lands, not after it's already posted -- that keeps who's-pitching/who's-batting "
                        "straight for every pitch after this one.",
                        class_="text-muted small mt-1",
                    ))
                    children.append(ui.input_action_button("confirm_forced_end_same_side_btn", "Confirm -- same team continues", class_="btn-warning btn-sm mt-1"))
                children.append(ui.input_action_link("cancel_forced_end_btn", "Cancel", class_="text-muted small d-block mt-1"))

            return ui.div(*children)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.open_forced_end_form_btn)
    def _open_forced_end_form():
        _forced_end_form_open.set(True)

    @reactive.effect
    @reactive.event(input.cancel_forced_end_btn)
    def _cancel_forced_end_form():
        _forced_end_form_open.set(False)

    def _do_confirm_forced_end(same_side_continues):
        game_id = _active_game_id()
        if game_id is None:
            return
        db = get_session()
        try:
            ctx = _load_tracking_context(db, game_id)
            if ctx is None:
                return
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return
            if same_side_continues and not game.is_intrasquad:
                return

            runs_scored = state["bases"].count("1")
            if runs_scored and "forced_end_count_runners_chk" in input and not input.forced_end_count_runners_chk():
                runs_scored = 0
            last_pitch = pitches[-1] if pitches else None
            credited_player_id = None
            if last_pitch is not None:
                credited_player_id = (
                    last_pitch.our_player_id if not last_pitch.is_our_team_batting
                    else last_pitch.opponent_our_player_id
                )
            anchor = last_pitch.pitch_sequence if last_pitch else 0
            batting_squad = suggest_current_batting_squad(pitches, state) if game.uses_three_squad_intrasquad else None

            db.add(GameForcedHalfInningEnd(
                game_id=game_id, pitch_sequence_after=anchor,
                inning=state["inning"], is_our_team_batting=state["is_our_batting"],
                batting_squad=batting_squad, runs_scored=runs_scored,
                credited_player_id=credited_player_id,
                same_side_continues=same_side_continues,
                created_by_user_id=app_state.user_id(),
            ))
            if runs_scored:
                if batting_squad == "A":
                    game.our_score += runs_scored
                elif batting_squad == "B":
                    game.opponent_score += runs_scored
                elif batting_squad == "C":
                    game.squad_c_score += runs_scored
                elif state["is_our_batting"]:
                    game.our_score += runs_scored
                else:
                    game.opponent_score += runs_scored
            db.commit()
            if same_side_continues:
                ui.notification_show("Half-inning ended -- same team continues pitching to a fresh lineup.", type="message", duration=6)
            else:
                ui.notification_show("Half-inning ended -- moving on to the next pitcher/lineup.", type="message", duration=6)
            _forced_end_form_open.set(False)
            _runner_event_form_open.set(False)  # a stale open runner-event form no longer applies to the new half
            _bump_pa()
            _bump_refresh()
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.confirm_forced_end_btn)
    def _confirm_forced_end():
        _do_confirm_forced_end(False)

    @reactive.effect
    @reactive.event(input.confirm_forced_end_same_side_btn)
    def _confirm_forced_end_same_side():
        _do_confirm_forced_end(True)

    @render.ui
    def who_is_up_identity_picker():
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None

            if not state["new_pa"]:
                if game.uses_three_squad_intrasquad:
                    cur_id = state.get("current_our_player") if state["is_our_batting"] else state.get("current_opp_our_player")
                    p = db.query(Player).filter(Player.player_id == cur_id).first() if cur_id else None
                    if p:
                        squad = suggest_current_batting_squad(pitches, state)
                        return ui.p(f"At bat: {p.first_name} {p.last_name} ({TEAM_LABEL[squad]})", class_="text-muted small")
                    return None
                if state["is_our_batting"]:
                    cur_id = state.get("current_our_player")
                    p = db.query(Player).filter(Player.player_id == cur_id).first() if cur_id else None
                    if p:
                        return ui.p(f"At bat: {p.first_name} {p.last_name}", class_="text-muted small")
                return None

            # Three-squad intrasquad games get their own, separate "who's
            # up" flow -- a live "team up to bat" picker instead of the
            # automatic two-way is_our_batting split below (which still
            # drives outs/bases/inning under the hood, unchanged, but no
            # longer maps onto "which of our three squads is up"). The
            # batter/pitcher selects themselves are rendered by a SEPARATE
            # output (who_is_up_three_squad_batter_and_pitcher) that reads
            # this select's live value -- this file's own "never read a
            # client input from the same render block that defines it"
            # rule (see module docstring).
            if game.uses_three_squad_intrasquad:
                suggested_squad = suggest_current_batting_squad(pitches, state)
                squad_choices = dict(TEAM_LABEL)
                return ui.div(
                    ui.p("New plate appearance -- which team is up? (auto-suggested from the rotation, override if needed)", class_="text-muted small"),
                    ui.input_select("batting_squad_select", "Team up to bat", choices=squad_choices, selected=suggested_squad),
                )

            children = [ui.p("New plate appearance -- who's up? (auto-suggested from the lineup order, override if needed)", class_="text-muted small")]

            if state["is_our_batting"]:
                if squad_a_slots:
                    lineup_ids = [get_current_slot_occupant_id(s) for s in squad_a_slots]
                else:
                    lineup_ids = [p.player_id for p in db.query(Player).filter(Player.active.is_(True), Player.is_pitcher.is_(False)).order_by(Player.last_name, Player.first_name).all()]
                players_by_id = {p.player_id: p for p in db.query(Player).filter(Player.player_id.in_(lineup_ids)).all()}
                choices = {str(pid): f"{players_by_id[pid].first_name} {players_by_id[pid].last_name}" for pid in lineup_ids if pid in players_by_id}
                suggested = suggest_next_our_batter(game, squad_a_slots) if squad_a_slots else None
                selected = str(suggested) if suggested is not None and str(suggested) in choices else None
                children.append(ui.input_select("our_batter_select", "Our batter", choices=choices, selected=selected))

                if game.is_intrasquad:
                    pitcher_candidates = db.query(Player).filter(Player.active.is_(True), Player.is_pitcher.is_(True)).order_by(Player.last_name, Player.first_name).all()
                    if not pitcher_candidates:
                        children.append(ui.p("No active players are marked as pitchers yet -- flag at least one on the Players page.", class_="text-warning small"))
                    else:
                        pitcher_choices = {str(p.player_id): f"{p.first_name} {p.last_name}" for p in pitcher_candidates}
                        suggested_pitcher = get_current_squad_b_pitcher_id(game)
                        pitcher_selected = str(suggested_pitcher) if suggested_pitcher is not None and str(suggested_pitcher) in pitcher_choices else None
                        # Sept 2026, Ryker: squad B isn't really an
                        # "opponent" in an intrasquad game, and it's
                        # not always Away either (intrasquad_away_squad
                        # is a pick, not a fixed A=Home mapping -- see
                        # _squad_display) -- label matches the
                        # "Starting pitcher (Home/Away)" wording already
                        # used elsewhere for this same squad instead of
                        # hardcoding "Opposing ... (Away)".
                        children.append(ui.input_select("opp_pitcher_select", f"{_squad_display(game, 'B')} pitcher", choices=pitcher_choices, selected=pitcher_selected))
            else:
                if game.is_intrasquad:
                    if squad_b_slots:
                        squad_b_ids = [get_current_slot_occupant_id(s) for s in squad_b_slots]
                    else:
                        squad_b_ids = [p.player_id for p in db.query(Player).filter(Player.active.is_(True)).order_by(Player.last_name, Player.first_name).all()]
                    players_by_id = {p.player_id: p for p in db.query(Player).filter(Player.player_id.in_(squad_b_ids)).all()}
                    choices = {str(pid): f"{players_by_id[pid].first_name} {players_by_id[pid].last_name}" for pid in squad_b_ids if pid in players_by_id}
                    suggested = suggest_next_squad_b_batter(game, squad_b_slots) if squad_b_slots else None
                    selected = str(suggested) if suggested is not None and str(suggested) in choices else None
                    # Same fix as opp_pitcher_select above -- squad B
                    # isn't an "opponent" here and isn't always Away.
                    children.append(ui.input_select("opp_our_batter_select", f"{_squad_display(game, 'B')} batter", choices=choices, selected=selected))
                else:
                    opp_roster = game.opponent_team.roster if game.opponent_team else []
                    if opp_roster:
                        choices = {"": "-- Not on roster / unknown --"}
                        choices.update({str(p.opponent_player_id): p.player_name + (f" (#{p.jersey_number})" if p.jersey_number else "") for p in opp_roster})
                        suggested = suggest_next_opponent_lineup_player(game, opponent_lineup_slots) if opponent_lineup_slots else None
                        selected = str(suggested) if suggested is not None and str(suggested) in choices else ""
                        children.append(ui.input_select("opp_roster_player_select", "Opposing batter (optional -- pick from roster)", choices=choices, selected=selected))

            return ui.div(*children)
        finally:
            db.close()

    @render.ui
    def who_is_up_three_squad_batter_and_pitcher():
        """Three-squad intrasquad games only -- the dependent half of
        who_is_up_identity_picker's split above: reads batting_squad_select
        (defined there) to render the batter dropdown scoped to that
        squad's saved roster (with a suggested next batter, still
        overridable, same as every other squad's picker) plus a free-pick
        pitcher dropdown (from anyone active marked as a pitcher -- no
        formal pitching-change history for any of the three squads in
        this mode, same "always picked live" pattern Squad B already
        uses) and that pitcher's throwing hand, defaulted from his
        profile. This is the one place three-squad games capture both
        halves of a plate appearance's identity."""
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress" or not game.uses_three_squad_intrasquad or not state["new_pa"]:
                return None
            req("batting_squad_select" in input)
            squad = input.batting_squad_select()
            slots_by_squad = {"A": squad_a_slots, "B": squad_b_slots, "C": squad_c_slots}
            slots = slots_by_squad.get(squad, [])
            if slots:
                lineup_ids = [get_current_slot_occupant_id(s) for s in slots]
            else:
                lineup_ids = [p.player_id for p in db.query(Player).filter(Player.active.is_(True), Player.is_pitcher.is_(False)).order_by(Player.last_name, Player.first_name).all()]
            players_by_id = {p.player_id: p for p in db.query(Player).filter(Player.player_id.in_(lineup_ids)).all()}
            choices = {str(pid): f"{players_by_id[pid].first_name} {players_by_id[pid].last_name}" for pid in lineup_ids if pid in players_by_id}
            suggested = suggest_next_squad_batter(game, squad, slots) if slots else None
            selected = str(suggested) if suggested is not None and str(suggested) in choices else None
            children = [ui.input_select("three_squad_batter_select", f"{TEAM_LABEL[squad]} batter", choices=choices, selected=selected)]

            pitcher_candidates = db.query(Player).filter(Player.active.is_(True), Player.is_pitcher.is_(True)).order_by(Player.last_name, Player.first_name).all()
            if not pitcher_candidates:
                children.append(ui.p("No active players are marked as pitchers yet -- flag at least one on the Players page.", class_="text-warning small"))
            else:
                pitcher_choices = {str(p.player_id): f"{p.first_name} {p.last_name}" for p in pitcher_candidates}
                suggested_pitcher_id = get_current_three_squad_pitcher_id(game)
                pitcher_selected = str(suggested_pitcher_id) if suggested_pitcher_id is not None and str(suggested_pitcher_id) in pitcher_choices else None
                children.append(ui.input_select("three_squad_pitcher_select", "Pitcher (free pick -- from either fielding squad)", choices=pitcher_choices, selected=pitcher_selected))
                # No manual hand pick here (Ryker, Sept 2026: "i
                # shouldn't even need to select pitchers throwing hand,
                # why is that there?") -- the pitcher is always a known
                # roster player in a three-squad game (free-picked from
                # either fielding squad, never an external opponent),
                # so his hand is always looked up fresh from his own
                # Player.throws at record time instead (see
                # _do_record_pitch's three-squad branch). This also
                # used to be the actual source of the "every hitter
                # this pitcher faced shows his own hand" bug -- this
                # radio's value was being saved onto opponent_hand,
                # which reports read expecting the BATTER's hand, not
                # the pitcher's (see get_batter_hands in game_stats.py
                # for the report-side half of that fix).
            return ui.div(*children)
        finally:
            db.close()

    @render.ui
    def who_is_up_hand_and_order():
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None
            if game.uses_three_squad_intrasquad:
                # Fully covered by who_is_up_three_squad_batter_and_pitcher
                # instead (batter + free-pick pitcher + pitcher's hand, all
                # in one place) -- this function's is_our_batting-keyed
                # split doesn't map onto three rotating squads, and no
                # squad has formal pitching-change history in this mode
                # anyway (same as Squad B today), so the "Currently
                # pitching" + pitching-change UI further down doesn't apply.
                return None

            children = []
            if state["new_pa"]:
                if state["is_our_batting"]:
                    # Sept 2026 (Ryker: "why is opposing pitcher's
                    # throwing hand still a click? i thought we got
                    # rid of that") -- for intrasquad games the
                    # opposing pitcher is always a known roster
                    # Player, so no manual radio here at all, same
                    # fix already applied to three-squad games
                    # above (see that branch's own comment). His
                    # hand is looked up fresh from Player.throws at
                    # record time instead (_do_record_pitch). Real
                    # external opponents still get the manual radio
                    # since we usually don't have a reliable
                    # Player.throws for them.
                    if not game.is_intrasquad:
                        # Oct 2026 (Advance Scouting): record WHICH of their
                        # pitchers is throwing, so scouting reports can split
                        # by pitcher. Defaults to whoever threw to us last in
                        # this game, else their listed starter. Hand follows
                        # the picked pitcher when his throws is on file.
                        default_pid, default_hand = _their_current_pitcher(db, game, pitches)
                        if game.opponent_team_id:
                            roster = (db.query(OpponentPlayer).filter(OpponentPlayer.team_id == game.opponent_team_id)
                                      .order_by(OpponentPlayer.player_name).all())
                            choices = {"": "Unknown"}
                            choices.update({str(op.opponent_player_id): f"{op.player_name}" + (f" #{op.jersey_number}" if op.jersey_number else "")
                                            + (f" ({op.throws}HP)" if op.throws else "") for op in roster})
                            children.append(ui.input_select("opp_their_pitcher_select", "Their pitcher", choices=choices,
                                                            selected=str(default_pid) if default_pid else ""))
                            children.append(ui.input_text("opp_new_pitcher_name", None, placeholder="...or new pitcher's name (adds him to their roster)"))
                        children.append(ui.input_radio_buttons("opp_pitcher_hand_radio", "Opposing pitcher's hand", choices=["R", "L"],
                                                               selected=default_hand or "R", inline=True))
                else:
                    # Sept 2026 (Ryker: "why does opposing batter's
                    # hand show up ... it should not be there" for an
                    # intrasquad game) -- same fix already applied to
                    # the opposing pitcher's hand above: for intrasquad
                    # games the opposing batter is always a known
                    # roster Player (opp_our_batter_select), so no
                    # manual radio at all. His hand is looked up fresh
                    # from Player.bats at record time instead
                    # (_do_record_pitch). Real external opponents still
                    # get the manual radio since we usually don't have
                    # a reliable OpponentPlayer.bats for them.
                    if not game.is_intrasquad:
                        # Oct 2026 (Ryker): hand defaults from the batter's
                        # saved bats (set in opponent lineup setup); a switch
                        # hitter defaults to the side opposite our current
                        # pitcher. Always overridable here.
                        default_hand = "R"
                        hand_note = None
                        batter_id = None
                        if "opp_roster_player_select" in input:
                            batter_id = int(input.opp_roster_player_select()) if input.opp_roster_player_select() else None
                        elif opponent_lineup_slots:
                            batter_id = suggest_next_opponent_lineup_player(game, opponent_lineup_slots)
                        if batter_id is not None:
                            rp = db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id == batter_id).first()
                            if rp and rp.bats in ("R", "L"):
                                default_hand = rp.bats
                            elif rp and rp.bats == "S":
                                cur_pid = get_current_pitcher_id(game)
                                cur_p = db.query(Player).filter(Player.player_id == cur_pid).first() if cur_pid else None
                                default_hand = "R" if (cur_p and cur_p.throws == "L") else "L"
                                hand_note = "Switch hitter -- defaulted to the side opposite our pitcher."
                        children.append(ui.input_radio_buttons("opp_batter_hand_radio", "Opposing batter's hand", choices=["R", "L"], selected=default_hand, inline=True))
                        if hand_note:
                            children.append(ui.p(hand_note, class_="text-muted small"))
                        children.append(ui.input_numeric("opp_batting_order_input", "Opponent's batting order #",
                                                         value=suggest_next_opponent_order(game, opponent_lineup_slots, batter_id),
                                                         min=1, max=OPP_LINEUP_MAX_SLOTS, step=1))

            if not state["is_our_batting"]:
                current_pitcher_id = get_current_pitcher_id(game)
                p = db.query(Player).filter(Player.player_id == current_pitcher_id).first() if current_pitcher_id else None
                if p:
                    children.append(ui.p(f"Currently pitching: {p.first_name} {p.last_name}", class_="fw-bold"))
                else:
                    children.append(ui.p("No pitcher set yet -- set a starting pitcher on the Lineup & Setup tab, or make a pitching change below.", class_="text-warning small"))

                pitcher_candidates = db.query(Player).filter(Player.active.is_(True), Player.is_pitcher.is_(True)).order_by(Player.last_name, Player.first_name).all()
                pitcher_choices = {str(pp.player_id): f"{pp.first_name} {pp.last_name}" for pp in pitcher_candidates}
                children.append(ui.accordion(
                    ui.accordion_panel(
                        "Make a pitching change",
                        ui.input_select("new_pitcher_select", "New pitcher", choices=pitcher_choices),
                        ui.input_action_button("confirm_pitching_change_btn", "Confirm pitching change", class_="btn-sm btn-primary"),
                    ),
                    open=False, id=None,
                ))

            return ui.div(*children) if children else None
        finally:
            db.close()

    @render.ui
    def opponent_scouting_card():
        """Milestone 3 -- opponent scouting / pitch-calling (see module
        docstring). Shown in Live Tracking whenever we're pitching to a
        known opposing batter (identified via
        _resolve_current_opponent_batter_id): that hitter's line
        against us and a per-pitch-type usage/effectiveness breakdown,
        so the coach can see what's worked against him without leaving
        the tracking screen. This surfaces the DATA -- reusing
        game_stats.py's existing compute_pitching_line/
        compute_pitch_type_breakdown unchanged, no new stats logic --
        rather than an automated "throw this pitch" recommendation,
        which is an explicitly later, out-of-scope phase (see the
        original spec's Phase 5 "Advanced Intelligence", deferred)."""
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None
            opponent_batter_id = _resolve_current_opponent_batter_id(game, state)
            if opponent_batter_id is None:
                return None
            opp_player = db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id == opponent_batter_id).first()
            if opp_player is None:
                return None

            history = get_pitches_thrown_to_opponent_batter(db, opponent_batter_id)
            if not history:
                return ui.div(
                    ui.h6(f"Scouting — {opp_player.player_name}", class_="gbo-section-title"),
                    ui.p("No pitch history against this hitter yet -- this card fills in once we've faced him before.", class_="text-muted small"),
                )

            line = compute_pitching_line(history)
            oba = line["OBA (opponent AVG)"]
            children = [
                ui.h6(f"Scouting — {opp_player.player_name}", class_="gbo-section-title"),
                ui_helpers.render_kpi_cards([
                    {"label": "PA vs. us", "value": str(line["Batters Faced"])},
                    {"label": "OBA", "value": f"{oba:.3f}" if oba is not None else "—"},
                    {"label": "K", "value": str(line["K"])},
                    {"label": "BB", "value": str(line["BB"])},
                    {"label": "Whiffs", "value": str(sum(1 for p in history if p.pitch_outcome == "Swing and Miss"))},
                ]),
            ]

            breakdown = compute_pitch_type_breakdown(history)
            per_type_rows = [row for row in breakdown if row["Pitch Type"] != "Total"]
            if per_type_rows:
                table_rows = [
                    {
                        "Pitch Type": row["Pitch Type"],
                        "Thrown": row["Total Pitches"],
                        "Usage %": row["Pitch Usage %"],
                        "Strike %": row["Strike %"],
                        "Whiff %": row["Whiff %"],
                        "SwStr %": row["SwStr %"],
                        "CSW %": row["CSW %"],
                        "Chase %": row["Chase %"],
                    }
                    for row in sorted(per_type_rows, key=lambda r: (r["CSW %"] if r["CSW %"] is not None else -1), reverse=True)
                ]
                children.append(ui_helpers.render_dict_table(table_rows))
                children.append(ui.p(
                    "Sorted by CSW% (called strikes + whiffs), highest first -- what's generated the most strikes "
                    "against this hitter so far. Small sample sizes (low \"Thrown\" counts) are noisy; check the "
                    "count before trusting a single pitch type's row.",
                    class_="text-muted small",
                ))
            return ui.div(*children)
        finally:
            db.close()

    @render.ui
    def live_pitch_sequence_display():
        """Milestone 1 -- see module docstring. Shows only the pitches
        of the current, still-open plate appearance (via
        _current_pa_pitches), so the coach can see this at-bat's
        sequence without scrolling to the full Pitch Log. Depends on
        _pa_tick, not _refresh_tick, same as the rest of this cluster."""
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None
            current_pa_pitches = _current_pa_pitches(pitches, state)
            if not current_pa_pitches:
                return ui.div(ui.h6("This At-Bat", class_="gbo-section-title"), ui.p("New plate appearance -- no pitches yet.", class_="text-muted small"))
            pitch_type_names = {pt.pitch_type_id: pt.type_name for pt in db.query(PitchType).all()}
            rows = [
                {
                    "#": p.pa_pitch_number,
                    "Pitch": pitch_type_names.get(p.pitch_type_id, "—"),
                    "Count": f"{p.balls_before}-{p.strikes_before}",
                    "Outcome": p.pitch_outcome or "—",
                }
                for p in current_pa_pitches
            ]
            return ui.div(ui.h6("This At-Bat", class_="gbo-section-title"), ui_helpers.render_dict_table(rows))
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.confirm_pitching_change_btn)
    def _confirm_pitching_change():
        game_id = _active_game_id()
        if game_id is None:
            return
        req("new_pitcher_select" in input)
        if not input.new_pitcher_select():
            return
        db = get_session()
        try:
            ctx = _load_tracking_context(db, game_id)
            if ctx is None:
                return
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            new_pitcher_id = int(input.new_pitcher_select())
            db.add(PitchingChange(game_id=game_id, player_id=new_pitcher_id, inning=state["inning"], outs_at_entry=state["outs"], pitch_sequence_at_entry=len(pitches)))
            db.commit()
            pitcher = db.query(Player).filter(Player.player_id == new_pitcher_id).first()
            ui.notification_show(f"{pitcher.first_name} {pitcher.last_name} is now pitching.", type="message", duration=8)
            _bump_pa()
            _bump_refresh()
        finally:
            db.close()

    def _register_lineup_moves(squad, prefix):
        """Milestone 4 -- see module docstring. Live, in-game batting
        substitutions and mid-order slot additions, registered per squad
        (called for both squads below, same one-set-of-functions-
        registered-twice pattern _register_squad_lineup already uses).
        Lives entirely in Live Tracking, not duplicated into Lineup &
        Setup, since these are live events tied to the current
        inning/outs -- same reasoning _confirm_pitching_change follows,
        reading _load_tracking_context's own state rather than
        re-deriving it."""

        @output(id=f"{prefix}_moves")
        @render.ui
        def _moves_ui():
            _pa_tick()
            if not _access_ok() or not _can_edit():
                return None
            game_id = _active_game_id()
            if game_id is None:
                return None
            db = get_session()
            try:
                game = db.query(Game).filter(Game.game_id == game_id).first()
                if game is None or game.status != "In Progress" or (squad == "B" and not game.is_intrasquad):
                    return None
                # Oct 2026: squad C (three-squad intrasquads) had no live
                # substitution panel at all -- registered below now, but
                # only shown when this game actually has a third squad.
                if squad == "C" and not game.uses_three_squad_intrasquad:
                    return None
                slots = (
                    db.query(GameLineupSlot)
                    .options(joinedload(GameLineupSlot.substitutions))
                    .filter(GameLineupSlot.game_id == game_id, GameLineupSlot.squad == squad)
                    .order_by(GameLineupSlot.batting_order).all()
                )
                if not slots:
                    return None  # no saved lineup for this squad yet -- nothing to substitute into

                occupant_ids = {s.lineup_slot_id: get_current_slot_occupant_id(s) for s in slots}
                players_by_id = {
                    p.player_id: p for p in db.query(Player).filter(
                        Player.player_id.in_([pid for pid in occupant_ids.values() if pid])
                    ).all()
                }
                slot_choices = {}
                for s in slots:
                    occ = players_by_id.get(occupant_ids[s.lineup_slot_id])
                    label = f"#{s.batting_order} — {occ.first_name} {occ.last_name}" if occ else f"#{s.batting_order} — —"
                    slot_choices[str(s.lineup_slot_id)] = label

                occupied_ids = _currently_occupied_player_ids(game, squad)
                eligible = db.query(Player).filter(Player.active.is_(True)).order_by(Player.last_name, Player.first_name).all()
                eligible_choices = {"": "-- Select --"}
                eligible_choices.update({str(p.player_id): f"{p.first_name} {p.last_name}" for p in eligible if p.player_id not in occupied_ids})

                # Lineup slots need the real, specific fielding position (so
                # e.g. a 2B and a SS can both be in the lineup at once without
                # tripping the "no duplicate position" exclusion below) --
                # exclude the grouped INF/OF entries added for the Players
                # page's Primary/Secondary Position picker, which are for a
                # player's profile only and were never meant to be a
                # selectable defensive assignment for an actual game.
                positions = db.query(Position).filter(Position.position_name.notin_(["INF", "OF"])).order_by(Position.display_order).all()
                sub_position_choices = {"": "No change"}
                sub_position_choices.update({str(pos.position_id): pos.position_name for pos in positions})
                add_position_choices = {"": "-- Position --"}
                add_position_choices.update({str(pos.position_id): pos.position_name for pos in positions})

                max_order = max((s.batting_order for s in slots), default=0)
                order_choices = {str(i): str(i) for i in range(1, max_order + 2)}

                # Label every squad in an intrasquad (previously only B
                # got a suffix, so in a three-squad game the A panel was
                # unlabeled next to B's and C's).
                title_suffix = f" ({_squad_display(game, squad)})" if game.is_intrasquad else ""

                return ui.accordion(
                    ui.accordion_panel(
                        f"Substitute into a slot{title_suffix}",
                        ui.input_select(f"{prefix}_sub_slot_select", "Slot", choices=slot_choices),
                        ui.input_select(f"{prefix}_sub_player_select", "Incoming player", choices=eligible_choices),
                        ui.input_select(f"{prefix}_sub_position_select", "New position (optional)", choices=sub_position_choices),
                        ui.input_action_button(f"{prefix}_confirm_sub_btn", "Confirm substitution", class_="btn-sm btn-primary"),
                    ),
                    ui.accordion_panel(
                        f"Add a batting slot{title_suffix}",
                        ui.input_select(f"{prefix}_add_player_select", "Incoming player", choices=eligible_choices),
                        ui.input_select(f"{prefix}_add_order_select", "Batting order position", choices=order_choices, selected=str(max_order + 1)),
                        ui.input_select(f"{prefix}_add_position_select", "Position (optional)", choices=add_position_choices),
                        ui.input_action_button(f"{prefix}_confirm_add_btn", "Add to lineup", class_="btn-sm btn-primary"),
                    ),
                    ui.accordion_panel(
                        f"Move a player to a new position{title_suffix}",
                        ui.p("For a player already in the game (no sub). For a swap, move both players.", class_="text-muted small"),
                        ui.input_select(f"{prefix}_switch_slot_select", "Player", choices=slot_choices),
                        ui.input_select(f"{prefix}_switch_position_select", "New position", choices=add_position_choices),
                        ui.input_action_button(f"{prefix}_confirm_switch_btn", "Move him", class_="btn-sm btn-primary"),
                    ),
                    open=False, id=None,
                )
            finally:
                db.close()

        @reactive.effect
        @reactive.event(input[f"{prefix}_confirm_sub_btn"])
        def _confirm_sub():
            game_id = _active_game_id()
            if game_id is None:
                return
            req(f"{prefix}_sub_slot_select" in input)
            slot_raw = input[f"{prefix}_sub_slot_select"]()
            player_raw = input[f"{prefix}_sub_player_select"]()
            if not slot_raw or not player_raw:
                ui.notification_show("Pick both a slot and an incoming player.", type="error", duration=8)
                return
            db = get_session()
            try:
                ctx = _load_tracking_context(db, game_id)
                if ctx is None:
                    return
                game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
                slot = db.query(GameLineupSlot).filter(GameLineupSlot.lineup_slot_id == int(slot_raw), GameLineupSlot.game_id == game_id).first()
                if slot is None:
                    return
                position_raw = input[f"{prefix}_sub_position_select"]() if f"{prefix}_sub_position_select" in input else ""
                db.add(LineupSubstitution(
                    game_id=game_id, lineup_slot_id=slot.lineup_slot_id, player_id=int(player_raw),
                    inning=state["inning"], outs_at_entry=state["outs"], pitch_sequence_at_entry=len(pitches),
                    new_position_id=int(position_raw) if position_raw else None,
                ))
                db.commit()
                player = db.query(Player).filter(Player.player_id == int(player_raw)).first()
                ui.notification_show(f"{player.first_name} {player.last_name} is now in the #{slot.batting_order} spot.", type="message", duration=8)
                _bump_pa()
                _bump_refresh()
            finally:
                db.close()

        @reactive.effect
        @reactive.event(input[f"{prefix}_confirm_add_btn"])
        def _confirm_add():
            game_id = _active_game_id()
            if game_id is None:
                return
            req(f"{prefix}_add_player_select" in input)
            player_raw = input[f"{prefix}_add_player_select"]()
            order_raw = input[f"{prefix}_add_order_select"]() if f"{prefix}_add_order_select" in input else ""
            if not player_raw or not order_raw:
                ui.notification_show("Pick both an incoming player and a batting-order position.", type="error", duration=8)
                return
            db = get_session()
            try:
                game = db.query(Game).filter(Game.game_id == game_id).first()
                if game is None:
                    return
                position_raw = input[f"{prefix}_add_position_select"]() if f"{prefix}_add_position_select" in input else ""
                _insert_lineup_slot_at(
                    db, game_id, squad, int(order_raw), int(player_raw),
                    int(position_raw) if position_raw else None,
                )
                db.commit()
                player = db.query(Player).filter(Player.player_id == int(player_raw)).first()
                ui.notification_show(f"{player.first_name} {player.last_name} added to the lineup at #{order_raw}.", type="message", duration=8)
                _bump_pa()
                _bump_refresh()
            finally:
                db.close()

        @reactive.effect
        @reactive.event(input[f"{prefix}_confirm_switch_btn"])
        def _confirm_switch():
            game_id = _active_game_id()
            if game_id is None:
                return
            req(f"{prefix}_switch_slot_select" in input)
            slot_raw = input[f"{prefix}_switch_slot_select"]()
            pos_raw = input[f"{prefix}_switch_position_select"]() if f"{prefix}_switch_position_select" in input else ""
            if not slot_raw or not pos_raw:
                ui.notification_show("Pick the player and his new position.", type="error", duration=8)
                return
            db = get_session()
            try:
                ctx = _load_tracking_context(db, game_id)
                if ctx is None:
                    return
                game, pitches, _a, _b, _opp, state, _c = ctx
                slot = (db.query(GameLineupSlot).options(selectinload(GameLineupSlot.substitutions), selectinload(GameLineupSlot.position_switches))
                        .filter(GameLineupSlot.lineup_slot_id == int(slot_raw), GameLineupSlot.game_id == game_id).first())
                if slot is None:
                    return
                if defense_positions.slot_state_at(slot, len(pitches) + 1)[1] == int(pos_raw):
                    ui.notification_show("He's already at that position -- nothing changed.", type="warning", duration=6)
                    return
                db.add(DefensivePositionSwitch(
                    game_id=game_id, lineup_slot_id=slot.lineup_slot_id, new_position_id=int(pos_raw),
                    inning=state["inning"], outs_at_entry=state["outs"], pitch_sequence_at_entry=len(pitches),
                    created_by_user_id=app_state.user_id(),
                ))
                db.commit()
                pos = db.query(Position).filter(Position.position_id == int(pos_raw)).first()
                ui.notification_show(f"#{slot.batting_order} is now at {pos.position_name if pos else 'the new position'}.", type="message", duration=8)
                _bump_pa()
                _bump_refresh()
            except Exception:
                db.rollback()
                import traceback
                traceback.print_exc()
                ui.notification_show("Couldn't save that position change -- nothing was saved.", type="error", duration=10)
            finally:
                db.close()

    _register_lineup_moves("A", "squad_a_lineup")
    _register_lineup_moves("B", "squad_b_lineup")
    _register_lineup_moves("C", "squad_c_lineup")

    # -------------------------------------------------------------------
    # Opponent lineup changes (Oct 31 2026, Ryker -- Crowder 18-inning day:
    # "need to be able to make substitutions for opposing team, not just
    # us"). Live Tracking only, external games with a saved opponent
    # lineup. Two actions:
    #   1. Substitute one spot (roster pick or a typed new name, which is
    #      added to their roster).
    #   2. New lineup from here: re-enter their whole order (blank row =
    #      no change) and, by default, go back to the top -- the next
    #      batter is their #1 (OpponentLineupRestart).
    # Earlier at-bats keep whoever actually batted (stored per pitch).
    # -------------------------------------------------------------------
    OPP_NEW_LINEUP_ROWS_EXTRA = 2

    OPP_BATS_CHOICES = {"R": "R", "L": "L", "S": "Switch"}

    def _game_positions(db):
        """Specific game positions only (no INF/OF profile groupings)."""
        return db.query(Position).filter(Position.position_name.notin_(["INF", "OF"])).order_by(Position.display_order).all()

    def _resolve_opp_batter(db, game, raw_select, raw_name, bats=None):
        """Opponent player id from a roster pick or a typed new name (added
        to their roster, matched case-insensitively first). None = blank.
        bats ('R'/'L'/'S', Oct 31 2026): saved on a new player, and filled in
        on an existing one whose hand isn't on file yet."""
        name = (raw_name or "").strip()
        bats = bats if bats in ("R", "L", "S") else None
        if name:
            existing = (db.query(OpponentPlayer)
                        .filter(OpponentPlayer.team_id == game.opponent_team_id,
                                func.lower(OpponentPlayer.player_name) == name.lower()).first())
            if existing is not None:
                if bats and not existing.bats:
                    existing.bats = bats
                return existing.opponent_player_id
            op = OpponentPlayer(team_id=game.opponent_team_id, player_name=name, bats=bats)
            db.add(op)
            db.flush()
            return op.opponent_player_id
        return int(raw_select) if raw_select else None

    @render.ui
    def opponent_lineup_moves():
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            game = db.query(Game).options(joinedload(Game.opponent_team)).filter(Game.game_id == game_id).first()
            if game is None or game.status != "In Progress" or game.is_intrasquad or not game.opponent_team_id:
                return None
            slots = (db.query(OpponentLineupSlot).options(selectinload(OpponentLineupSlot.substitutions), selectinload(OpponentLineupSlot.position_switches))
                     .filter(OpponentLineupSlot.game_id == game_id).order_by(OpponentLineupSlot.batting_order).all())
            team = game.opponent_team.team_name if game.opponent_team else "Opponent"
            roster = (db.query(OpponentPlayer).filter(OpponentPlayer.team_id == game.opponent_team_id)
                      .order_by(OpponentPlayer.player_name).all())
            names = {op.opponent_player_id: op.player_name + (f" #{op.jersey_number}" if op.jersey_number else "") for op in roster}
            occupants = {s.opponent_lineup_slot_id: get_current_opp_slot_occupant_id(s) for s in slots}
            game_positions = _game_positions(db)
            same_pos_choices = {"": "Same position as before"}
            same_pos_choices.update({str(pos.position_id): pos.position_name for pos in game_positions})
            pick_pos_choices = {"": "-- Position --"}
            pick_pos_choices.update({str(pos.position_id): pos.position_name for pos in game_positions})

            panels = []
            if slots:
                slot_choices = {str(s.opponent_lineup_slot_id): f"#{s.batting_order} — {names.get(occupants[s.opponent_lineup_slot_id], '—')}"
                                for s in slots}
                in_lineup = set(occupants.values())
                incoming = {"": "-- Select --"}
                incoming.update({str(pid): n for pid, n in names.items() if pid not in in_lineup})
                panels.append(ui.accordion_panel(
                    f"Substitute for {team}",
                    ui.input_select("opp_sub_slot_select", "Spot", choices=slot_choices),
                    ui.input_select("opp_sub_player_select", "Incoming player", choices=incoming),
                    ui.input_text("opp_sub_new_name", None, placeholder="...or new player's name (adds him to their roster)"),
                    ui.input_radio_buttons("opp_sub_new_bats", "New player bats", choices=OPP_BATS_CHOICES, selected="R", inline=True),
                    ui.input_select("opp_sub_position_select", "Position", choices=same_pos_choices),
                    ui.input_action_button("opp_confirm_sub_btn", "Confirm substitution", class_="btn-sm btn-primary"),
                ))
                panels.append(ui.accordion_panel(
                    f"Move a {team} player to a new position",
                    ui.p("For a player already in the game (no sub). For a swap, move both players.", class_="text-muted small"),
                    ui.input_select("opp_switch_slot_select", "Player", choices=slot_choices),
                    ui.input_select("opp_switch_position_select", "New position", choices=pick_pos_choices),
                    ui.input_action_button("opp_confirm_switch_btn", "Move him", class_="btn-sm btn-primary"),
                ))

            n_rows = max([9] + [s.batting_order for s in slots]) + OPP_NEW_LINEUP_ROWS_EXTRA
            by_order = {s.batting_order: s for s in slots}
            all_choices = {"": "-- No change / empty --"}
            all_choices.update({str(pid): n for pid, n in names.items()})
            rows = []
            for order in range(1, n_rows + 1):
                s = by_order.get(order)
                cur = occupants.get(s.opponent_lineup_slot_id) if s else None
                rows.append(ui.div(
                    ui.input_select(f"opp_nl_select_{order}", f"#{order}", choices=all_choices,
                                    selected=str(cur) if cur else ""),
                    ui.input_text(f"opp_nl_name_{order}", None, placeholder="...or new name"),
                    ui.input_radio_buttons(f"opp_nl_bats_{order}", "New player bats", choices=OPP_BATS_CHOICES, selected="R", inline=True),
                    ui.input_select(f"opp_nl_pos_{order}", "Position", choices=same_pos_choices),
                    class_="mb-2",
                ))
            panels.append(ui.accordion_panel(
                f"New {team} lineup from here",
                ui.p("Each spot starts on who's in it now -- change only the spots that changed. "
                     "Leave a spot on \"No change / empty\" to keep it as is (or leave an extra spot unused).",
                     class_="text-muted small"),
                *rows,
                ui.input_checkbox("opp_nl_restart_chk", "They went back to the top -- next batter is their #1", value=True),
                ui.input_action_button("opp_confirm_new_lineup_btn", "Save new lineup", class_="btn-sm btn-primary"),
            ))
            return ui.div(ui.h5(f"{team} lineup changes", class_="gbo-section-title"),
                          ui.accordion(*panels, open=False, id=None))
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.opp_confirm_sub_btn)
    def _opp_confirm_sub():
        game_id = _active_game_id()
        if game_id is None:
            return
        req("opp_sub_slot_select" in input)
        slot_raw = input.opp_sub_slot_select()
        db = get_session()
        try:
            ctx = _load_tracking_context(db, game_id)
            if ctx is None:
                return
            game, pitches, _a, _b, opponent_lineup_slots, state, _c = ctx
            slot = next((s for s in opponent_lineup_slots if str(s.opponent_lineup_slot_id) == str(slot_raw)), None)
            new_id = _resolve_opp_batter(db, game, input.opp_sub_player_select() if "opp_sub_player_select" in input else "",
                                         input.opp_sub_new_name() if "opp_sub_new_name" in input else "",
                                         input.opp_sub_new_bats() if "opp_sub_new_bats" in input else None)
            if slot is None or new_id is None:
                ui.notification_show("Pick the spot and the incoming player (or type his name).", type="error", duration=8)
                return
            if new_id == get_current_opp_slot_occupant_id(slot):
                ui.notification_show("He's already in that spot -- nothing changed.", type="warning", duration=6)
                return
            sub_pos_raw = input.opp_sub_position_select() if "opp_sub_position_select" in input else ""
            db.add(OpponentLineupSubstitution(
                game_id=game_id, opponent_lineup_slot_id=slot.opponent_lineup_slot_id, opponent_player_id=new_id,
                inning=state["inning"], outs_at_entry=state["outs"], pitch_sequence_at_entry=len(pitches),
                created_by_user_id=app_state.user_id(),
                new_position_id=int(sub_pos_raw) if sub_pos_raw else None,
            ))
            db.commit()
            op = db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id == new_id).first()
            ui.notification_show(f"{op.player_name if op else 'New player'} is now in their #{slot.batting_order} spot.", type="message", duration=8)
            _bump_pa()
            _bump_refresh()
        except Exception:
            db.rollback()
            import traceback
            traceback.print_exc()
            ui.notification_show("Couldn't save that substitution -- nothing was saved.", type="error", duration=10)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.opp_confirm_new_lineup_btn)
    def _opp_confirm_new_lineup():
        game_id = _active_game_id()
        if game_id is None:
            return
        db = get_session()
        try:
            ctx = _load_tracking_context(db, game_id)
            if ctx is None:
                return
            game, pitches, _a, _b, opponent_lineup_slots, state, _c = ctx
            if game.is_intrasquad or not game.opponent_team_id:
                return
            by_order = {s.batting_order: s for s in opponent_lineup_slots}
            n_rows = max([9] + list(by_order)) + OPP_NEW_LINEUP_ROWS_EXTRA
            picks = {}
            pos_picks = {}
            for order in range(1, n_rows + 1):
                pos_raw = input[f"opp_nl_pos_{order}"]() if f"opp_nl_pos_{order}" in input else ""
                if pos_raw:
                    pos_picks[order] = int(pos_raw)
                sel = input[f"opp_nl_select_{order}"]() if f"opp_nl_select_{order}" in input else ""
                name = input[f"opp_nl_name_{order}"]() if f"opp_nl_name_{order}" in input else ""
                bats = input[f"opp_nl_bats_{order}"]() if f"opp_nl_bats_{order}" in input else None
                pid = _resolve_opp_batter(db, game, sel, name, bats if (name or "").strip() else None)
                if pid is not None:
                    picks[order] = pid
            dupes = [pid for pid in set(picks.values()) if list(picks.values()).count(pid) > 1]
            if dupes:
                db.rollback()
                ui.notification_show("The same player is in two spots -- fix that and save again.", type="error", duration=10)
                return
            anchor = len(pitches)
            changed = 0
            for order, pid in sorted(picks.items()):
                slot = by_order.get(order)
                new_pos = pos_picks.get(order)
                if slot is None:
                    db.add(OpponentLineupSlot(game_id=game_id, batting_order=order, opponent_player_id=pid, starting_position_id=new_pos))
                    changed += 1
                elif get_current_opp_slot_occupant_id(slot) != pid:
                    db.add(OpponentLineupSubstitution(
                        game_id=game_id, opponent_lineup_slot_id=slot.opponent_lineup_slot_id, opponent_player_id=pid,
                        inning=state["inning"], outs_at_entry=state["outs"], pitch_sequence_at_entry=anchor,
                        created_by_user_id=app_state.user_id(), new_position_id=new_pos,
                    ))
                    changed += 1
                elif new_pos is not None and get_current_opp_slot_position_id(slot) != new_pos:
                    # Dec 21 2026: same player, new position -- a position switch.
                    db.add(DefensivePositionSwitch(
                        game_id=game_id, opponent_lineup_slot_id=slot.opponent_lineup_slot_id, new_position_id=new_pos,
                        inning=state["inning"], outs_at_entry=state["outs"], pitch_sequence_at_entry=anchor,
                        created_by_user_id=app_state.user_id(),
                    ))
                    changed += 1
            restart = "opp_nl_restart_chk" in input and input.opp_nl_restart_chk()
            if restart:
                db.add(OpponentLineupRestart(game_id=game_id, pitch_sequence_at_entry=anchor, inning=state["inning"],
                                             created_by_user_id=app_state.user_id()))
            if not changed and not restart:
                db.rollback()
                ui.notification_show("Nothing changed.", type="warning", duration=6)
                return
            db.commit()
            msg = f"Their lineup is updated ({changed} spot{'s' if changed != 1 else ''} changed)."
            if restart:
                msg += " Next batter is their #1."
            ui.notification_show(msg, type="message", duration=8)
            _bump_pa()
            _bump_refresh()
        except Exception:
            db.rollback()
            import traceback
            traceback.print_exc()
            ui.notification_show("Couldn't save their new lineup -- nothing was saved.", type="error", duration=10)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.opp_confirm_switch_btn)
    def _opp_confirm_switch():
        """Dec 21 2026: an opponent player already in the game moves positions (no sub)."""
        game_id = _active_game_id()
        if game_id is None:
            return
        req("opp_switch_slot_select" in input)
        slot_raw = input.opp_switch_slot_select()
        pos_raw = input.opp_switch_position_select() if "opp_switch_position_select" in input else ""
        if not slot_raw or not pos_raw:
            ui.notification_show("Pick the player and his new position.", type="error", duration=8)
            return
        db = get_session()
        try:
            ctx = _load_tracking_context(db, game_id)
            if ctx is None:
                return
            game, pitches, _a, _b, opponent_lineup_slots, state, _c = ctx
            slot = next((s for s in opponent_lineup_slots if str(s.opponent_lineup_slot_id) == str(slot_raw)), None)
            if slot is None:
                return
            if defense_positions.slot_state_at(slot, len(pitches) + 1)[1] == int(pos_raw):
                ui.notification_show("He's already at that position -- nothing changed.", type="warning", duration=6)
                return
            db.add(DefensivePositionSwitch(
                game_id=game_id, opponent_lineup_slot_id=slot.opponent_lineup_slot_id, new_position_id=int(pos_raw),
                inning=state["inning"], outs_at_entry=state["outs"], pitch_sequence_at_entry=len(pitches),
                created_by_user_id=app_state.user_id(),
            ))
            db.commit()
            pos = db.query(Position).filter(Position.position_id == int(pos_raw)).first()
            ui.notification_show(f"Their #{slot.batting_order} is now at {pos.position_name if pos else 'the new position'}.", type="message", duration=8)
            _bump_pa()
            _bump_refresh()
        except Exception:
            db.rollback()
            import traceback
            traceback.print_exc()
            ui.notification_show("Couldn't save that position change -- nothing was saved.", type="error", duration=10)
        finally:
            db.close()

    @render.ui
    def defense_status_card():
        """Dec 21 2026 (Ryker): who is at each position for the team in the
        field right now, and what's missing before the next pitch."""
        _pa_tick()
        _refresh_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _load_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, _c = ctx
            if game.status != "In Progress" or game.uses_three_squad_intrasquad:
                return None
            names = {pos.position_id: pos.position_name for pos in db.query(Position).all()}
            if game.is_intrasquad:
                squad = "B" if state["is_our_batting"] else "A"
                slots, label, ours = (squad_b_slots if squad == "B" else squad_a_slots), _squad_display(game, squad), True
            elif state["is_our_batting"]:
                slots, ours = opponent_lineup_slots, False
                label = game.opponent_team.team_name if game.opponent_team else (game.opponent_name or "Opponent")
            else:
                slots, label, ours = squad_a_slots, "Pitt State", True
            res = defense_positions.defense_at(slots, names, len(pitches) + 1)
            ids = list(res["by_position"].values())
            if ours:
                who = {p.player_id: p.last_name for p in db.query(Player).filter(Player.player_id.in_(ids)).all()} if ids else {}
            else:
                who = {op.opponent_player_id: op.player_name for op in db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id.in_(ids)).all()} if ids else {}
            cells = " · ".join(f"{p}: {who.get(res['by_position'][p], '?')}" if p in res["by_position"] else f"{p}: —"
                               for p in defense_positions.FIELD_POSITIONS)
            problem = defense_positions.problem_text(res, label) if slots else f"{label} has no lineup saved."
            children = [ui.p(f"In the field: {label}", class_="fw-bold mb-1"), ui.p(cells, class_="small mb-1")]
            moves = sorted(game.position_switches, key=lambda w: (w.pitch_sequence_at_entry, w.created_at or datetime.min))
            if moves:
                slot_by_id = {sl.lineup_slot_id: sl for sl in (squad_a_slots + squad_b_slots + (_c or []))}
                opp_by_id = {sl.opponent_lineup_slot_id: sl for sl in opponent_lineup_slots}
                choices = {}
                for w in moves:
                    if w.lineup_slot_id:
                        sl = slot_by_id.get(w.lineup_slot_id)
                        who = (f"{_squad_display(game, sl.squad)} #{sl.batting_order}" if game.is_intrasquad else f"PSU #{sl.batting_order}") if sl else "PSU"
                    else:
                        sl = opp_by_id.get(w.opponent_lineup_slot_id)
                        who = f"Their #{sl.batting_order}" if sl else "Their player"
                    choices[str(w.position_switch_id)] = f"{who} to {names.get(w.new_position_id, '?')} (inning {w.inning}, after pitch {w.pitch_sequence_at_entry})"
                children.append(ui.tags.details(
                    ui.tags.summary("Delete a position move entered by mistake", class_="small"),
                    ui.input_select("delete_position_move_select", None, choices=choices, selected=str(moves[-1].position_switch_id)),
                    ui.input_action_button("delete_position_move_btn", "Delete this move", class_="btn-sm btn-outline-danger"),
                    class_="mt-1",
                ))
            if problem:
                warn_only = game.is_intrasquad or (("step_mode" in input) and input.step_mode() == "paper")
                children.append(ui.p(problem + (" Pitches still save, but positions aren't tracked until it's fixed." if warn_only
                                                else " Pitches can't be recorded until it's fixed."),
                                     class_="text-warning small mb-0" if warn_only else "text-danger small mb-0"))
            return ui.div(*children, class_="mt-2 mb-2")
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.delete_position_move_btn)
    def _delete_position_move():
        """Dec 21 2026: remove a position move entered by mistake."""
        game_id = _active_game_id()
        raw = input.delete_position_move_select() if "delete_position_move_select" in input else ""
        if game_id is None or not raw:
            return
        db = get_session()
        try:
            row = db.query(DefensivePositionSwitch).filter(
                DefensivePositionSwitch.position_switch_id == int(raw), DefensivePositionSwitch.game_id == game_id).first()
            if row is None:
                return
            db.delete(row)
            db.commit()
            ui.notification_show("Deleted that position move.", type="message", duration=6)
            _bump_pa()
            _bump_refresh()
        except Exception:
            db.rollback()
            import traceback
            traceback.print_exc()
            ui.notification_show("Couldn't delete that move -- nothing was changed.", type="error", duration=10)
        finally:
            db.close()

    def _resolve_actual_pitcher_id(game, state):
        """Whoever is ACTUALLY pitching this plate appearance, across
        every mode this page supports -- Squad A's own formal pitching
        staff (get_current_pitcher_id), Squad B's free pick, or a
        three-squad game's free pick. Used to scope the pitch-type
        dropdown to that real pitcher's real arsenal (the pitch-code
        decoder, _apply_pitch_code below, no longer needs this -- it
        only ever resolves location now, never pitch type).
        Previously only Squad A's own pitcher got this treatment here;
        an intrasquad opposing pitcher (Squad B, or three-squad free
        pick) saw every pitch type unfiltered -- this folds that in too."""
        if game.uses_three_squad_intrasquad:
            if not state["new_pa"]:
                cur_our, cur_opp = state.get("current_our_player"), state.get("current_opp_our_player")
                return cur_opp if state["is_our_batting"] else cur_our
            if "three_squad_pitcher_select" in input and input.three_squad_pitcher_select():
                return int(input.three_squad_pitcher_select())
            return None
        if not state["is_our_batting"]:
            return get_current_pitcher_id(game)
        if game.is_intrasquad:
            if not state["new_pa"]:
                return state.get("current_opp_our_player")
            if "opp_pitcher_select" in input and input.opp_pitcher_select():
                return int(input.opp_pitcher_select())
            return get_current_squad_b_pitcher_id(game)
        return None

    @render.ui
    def pitch_type_and_outcome_picker():
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None

            pitch_types = db.query(PitchType).order_by(PitchType.pitch_type_id).all()
            current_pitcher_id = _resolve_actual_pitcher_id(game, state)
            arsenal_names = get_arsenal_pitch_type_names(db, current_pitcher_id, pitch_types) if current_pitcher_id else [pt.type_name for pt in pitch_types]
            pitch_type_choices = {name: name for name in arsenal_names}

            # Oct 2026: number-key shortcut map (Ryker's pitch digits, same as
            # his Level-Pitch-Zone calls) -> this pitcher's first matching type.
            digit_map = {}
            for name in arsenal_names:
                d = PITCH_DIGIT.get(name)
                if d and str(d) not in digit_map:
                    digit_map[str(d)] = name
            children = [
                ui.h5("Pitch Details", class_="gbo-section-title"),
                ui.input_select("pitch_type_select", "Pitch type", choices=pitch_type_choices),
                ui.tags.div(id=session.ns("gt_digit_map"), style="display:none", **{"data-map": json.dumps(digit_map)}),
            ]

            # Intended location is only meaningful when the pitcher throwing
            # THIS pitch is someone we coach and can know the intent of --
            # that's true when we're pitching (always), and ALSO true when
            # we're batting in an intrasquad game (the "opposing" pitcher is
            # still one of our own roster players, is_intrasquad's whole
            # point -- see Game/GamePitch docstrings). A real external
            # opponent's pitcher's intent is never known, so it's never
            # captured -- only their pitch type (above) and, via Video
            # Review, their actual location (see that section below) are.
            show_intended = (not state["is_our_batting"]) or game.is_intrasquad
            if show_intended:
                # Ryker's shorthand pitch code (Sep 2026, revised Sep 2026) --
                # type Level-Zone (e.g. "14") and hit Apply instead of
                # clicking the zone graphic. _apply_pitch_code below
                # decodes it into the same intended_x_input/
                # intended_z_input the click widget and manual entry
                # already write into, so nothing downstream (record_pitch,
                # execution scoring, etc.) needs to know this path even
                # exists -- the click graphic still works too, and updates
                # to show where the code landed. Location only -- pitch
                # type is never touched by the code, always picked from
                # the dropdown above (see the module-level note in
                # strike_zone.py's Pitch code shorthand section for why
                # an earlier version that also guessed pitch type from
                # the code was dropped).
                children.append(ui.p(
                    'Pitch code (Level-Zone, e.g. "14") -- or click the zone / type coordinates below.',
                    class_="text-muted small",
                ))
                children.append(ui.layout_columns(
                    ui.input_text("pitch_code_input", None, placeholder="e.g. 14"),
                    ui.input_action_button("apply_pitch_code_btn", "Apply code", class_="btn-outline-light btn-sm"),
                    col_widths=[8, 4],
                ))
                children.append(ui.p(
                    "Level: 1=dirt/below zone, 2=knees/bottom, 3=middle, 4=top & above. "
                    "Zone: 1=chalk/off the plate (in to a righty, off to a lefty), 2=inner, 3=middle, "
                    "4=inner (away to a righty, in to a lefty), 5=chalk/off the plate (away to a righty, in to a lefty). "
                    "Sets location only -- pick the pitch type above yourself.",
                    class_="text-muted small",
                ))
                children.append(ui.p(
                    "Intended location -- click the zone below to place where the pitch was supposed to go, "
                    "or type coordinates directly.",
                    class_="text-muted small",
                ))
                children.append(ui.layout_columns(
                    ui.input_numeric("intended_x_input", "Intended plate side (ft, 0 = center, negative = 3B side)", value=None, min=strike_zone.X_MIN, max=strike_zone.X_MAX, step=0.1),
                    ui.input_numeric("intended_z_input", "Intended plate height (ft off the ground)", value=None, min=strike_zone.Z_MIN, max=strike_zone.Z_MAX, step=0.1),
                ))

            children.append(ui.input_select("pitch_outcome_select", "Pitch outcome", choices=PITCH_OUTCOMES))
            return ui.div(*children)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.apply_pitch_code_btn)
    def _apply_pitch_code():
        """Decodes pitch_code_input (Ryker's Level-Zone shorthand, see
        strike_zone.py's own module-level note) and pushes the result
        into intended_x_input/intended_z_input via ui.update_*, the same
        two widgets the click graphic and manual entry already drive --
        so this is purely an alternate, faster way to fill in the exact
        same fields, not a separate data path. Location only -- never
        touches pitch_type_select, which the coach always picks
        themselves (see the module-level note in strike_zone.py for why
        an earlier version that also guessed pitch type from a third
        digit was dropped: that digit resolved against the pitcher's
        arsenal-list position rather than a fixed pitch type, so e.g.
        "2" didn't reliably mean the same pitch for every pitcher)."""
        game_id = _active_game_id()
        if game_id is None:
            return
        raw = (input.pitch_code_input() or "").strip() if "pitch_code_input" in input else ""
        try:
            level, zone = strike_zone.parse_pitch_code(raw)
            x, z = strike_zone.decode_pitch_code(level, zone)
        except ValueError as e:
            ui.notification_show(str(e), type="error", duration=8)
            return
        ui.update_numeric("intended_x_input", value=round(x, 3))
        ui.update_numeric("intended_z_input", value=round(z, 3))
        ui.notification_show(f'Applied "{raw}": location set. Pick the pitch type above.', type="message", duration=5)

    @render_plotly
    def intended_location_widget():
        """Real click-to-place intended pitch location, replacing the
        numeric-entry + static-preview-image workaround (see module
        docstring's Milestone 2 note). Clicking anywhere in the zone
        writes the clicked point into intended_x_input/intended_z_input
        via the click_widgets.click_target() wrapper at this widget's
        output_widget(...) call site (see live_tracking_body) -- those
        two numeric inputs stay the actual source of truth (still
        directly typeable for fine correction), so _do_record_pitch and
        everything else downstream is completely unchanged."""
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None or ctx[0].status != "In Progress":
                return None
            # See pitch_type_and_outcome_picker's show_intended for why this
            # isn't simply "not is_our_batting" -- intrasquad batting also
            # shows intended location, since the opposing pitcher is ours too.
            if not ((not ctx[5]["is_our_batting"]) or ctx[0].is_intrasquad):
                return None
        finally:
            db.close()
        req("intended_x_input" in input)
        x, z = input.intended_x_input(), input.intended_z_input()
        return _build_clickable_widget(strike_zone.build_zone_selector_figure(marker_x=x, marker_z=z))

    @render.ui
    def intended_location_caption():
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None or ctx[0].status != "In Progress":
                return None
            if not ((not ctx[5]["is_our_batting"]) or ctx[0].is_intrasquad):
                return None
        finally:
            db.close()
        req("intended_x_input" in input)
        x, z = input.intended_x_input(), input.intended_z_input()
        if x is None or z is None:
            # Oct 2026: starts empty -- an untouched (0, 2.5) used to be saved
            # as a real middle-middle target and counted in command stats.
            return ui.p("Intended: not set — click the zone above, enter a pitch code, or type coordinates.",
                        class_="text-muted small text-center")
        return ui.p(
            f"Intended: {x:+.2f} ft, {z:.2f} ft high — click the zone above, or type coordinates directly.",
            class_="text-muted small text-center",
        )

    @render.ui
    def pitch_outcome_dependent_fields():
        if not _access_ok() or not _can_edit():
            return None
        if _active_game_id() is None:
            return None
        req("pitch_outcome_select" in input)
        outcome = input.pitch_outcome_select()
        children = []
        # Manual escape hatch: force the Result/AB-outcome section to
        # show up below even when this outcome alone wouldn't naturally
        # end the at-bat by the ball/strike count -- e.g. confirming a
        # walk, or flagging a "Ball" that was actually a hit-by-pitch.
        # Hidden for In Play/HBP since those already always end the PA
        # on their own; showing it there would do nothing.
        if outcome not in ("In Play", "HBP"):
            children.append(ui.input_checkbox("force_end_pa_checkbox", "This pitch ends the at-bat (e.g. walk, hit-by-pitch)"))
        if outcome in ("In Play", "Foul", "Swing and Miss"):
            children.append(ui.input_select("contact_quality_select", "Contact quality (optional)", choices=["-- N/A --"] + CONTACT_QUALITY_OPTIONS))
            children.append(ui.input_checkbox("is_sword_checkbox", "Sword (ugly, off-balance swing)"))
        if outcome == "In Play":
            children.append(ui.input_select("batted_ball_type_select", "Batted ball type (optional)", choices=["-- N/A --", "Ground Ball", "Line Drive", "Fly Ball", "Pop Up"]))
            children.append(ui.p(
                "Where did it land? Click the field below, or type coordinates directly.",
                class_="text-muted small",
            ))
            children.append(ui.layout_columns(
                ui.input_numeric("batted_ball_x_input", "Feet right of the CF line (negative = left field side)", value=None, min=field_location.X_MIN, max=field_location.X_MAX, step=5.0),
                ui.input_numeric("batted_ball_y_input", "Feet from home plate toward the outfield", value=None, min=field_location.Y_MIN, max=field_location.Y_MAX, step=5.0),
            ))
        if not children:
            return None
        return ui.div(*children)

    @render_plotly
    def batted_ball_location_widget():
        """Real click-to-place batted-ball landing spot -- see
        intended_location_widget above for the pattern (this is the
        same approach applied to field_location's field selector);
        clicks write into batted_ball_x_input/batted_ball_y_input."""
        if not _access_ok() or not _can_edit():
            return None
        if _active_game_id() is None:
            return None
        req("pitch_outcome_select" in input)
        if input.pitch_outcome_select() != "In Play":
            return None
        req("batted_ball_x_input" in input)
        x, y = input.batted_ball_x_input(), input.batted_ball_y_input()
        return _build_clickable_widget(field_location.build_field_selector_figure(marker_x=x, marker_y=y))

    @render.ui
    def batted_ball_location_caption():
        if not _access_ok() or not _can_edit():
            return None
        if _active_game_id() is None:
            return None
        req("pitch_outcome_select" in input)
        if input.pitch_outcome_select() != "In Play":
            return None
        req("batted_ball_x_input" in input)
        x, y = input.batted_ball_x_input(), input.batted_ball_y_input()
        if x is None or y is None:
            return ui.p("Landed: not set — click the field above, or type coordinates.",
                        class_="text-muted small text-center")
        dist = field_location.distance_from_plate(x, y)
        return ui.p(
            f"Landed: {x:+.0f} ft, {y:.0f} ft deep ({dist:.0f} ft from home) — click the field above, or type coordinates directly.",
            class_="text-muted small text-center",
        )

    @render.ui
    def result_ab_outcome_picker():
        # Oct 2026: also redraw after every recorded pitch. Without this, a
        # pitch whose outcome was the same as the last one (Ball -> Ball
        # for ball four) never redrew this section, and the save read the
        # PREVIOUS at-bat's leftover result/outs/bases (a walk was saved as
        # the last batter's groundout).
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        req("pitch_outcome_select" in input)
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None
            outcome = input.pitch_outcome_select()
            force_end_pa = input.force_end_pa_checkbox() if "force_end_pa_checkbox" in input else False
            ends_pa, new_balls, new_strikes = _ends_plate_appearance(state, outcome, force=force_end_pa)
            if not ends_pa:
                return None
            # Called Strike is a strikeout LOOKING, Swing and Miss is
            # swinging -- default to the right one instead of always
            # "K", same "suggested, not forced" pattern as everything
            # else in this picker (coach can still override).
            strikeout_default = "K (Looking)" if outcome == "Called Strike" else "K"
            if new_balls >= 4:
                default_ab = "BB"
            elif new_strikes >= 3:
                default_ab = strikeout_default
            elif outcome == "HBP":
                default_ab = "HBP"
            elif outcome == "In Play":
                default_ab = "1B"
            else:
                # Only reachable via the force-end-the-at-bat override --
                # the count alone doesn't suggest anything, so leave it
                # unselected rather than default to a guess (e.g. a
                # forced "Ball" is often actually a hit-by-pitch the
                # coach is flagging manually -- don't assume "1B").
                default_ab = None
            choices = {name: name for name in AB_OUTCOMES}
            if default_ab is None:
                # Oct 2026: a Shiny select with nothing selected shows its
                # first option, so a forced at-bat end defaulted to "K".
                choices = {"": "-- pick the result --", **choices}
            return ui.div(
                ui.h5("Result", class_="gbo-section-title"),
                ui.input_select("ab_outcome_select", "AB outcome", choices=choices, selected=default_ab if default_ab in AB_OUTCOMES else ""),
                ui.p("Confirm or adjust the result -- suggested from the AB outcome, but real plays vary.", class_="text-muted small"),
            )
        finally:
            db.close()

    @render.ui
    def result_fields_body():
        _pa_tick()  # Oct 2026: see result_ab_outcome_picker
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        req("pitch_outcome_select" in input)
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return None
            outcome = input.pitch_outcome_select()
            force_end_pa = input.force_end_pa_checkbox() if "force_end_pa_checkbox" in input else False
            ends_pa, new_balls, new_strikes = _ends_plate_appearance(state, outcome, force=force_end_pa)
            if not ends_pa:
                return None
            req("ab_outcome_select" in input)
            ab_outcome = input.ab_outcome_select()
            if ab_outcome == "No Result":
                # No editable fields for this one -- it's a no-op by
                # definition (see AB_OUTCOMES comment above).
                return ui.p(
                    "No Result -- this at-bat won't be charged to either side. "
                    "Outs, baserunners, and score stay exactly as they were "
                    "before this pitch.",
                    class_="text-muted small",
                )
            suggested_outs, suggested_bases, suggested_runs = suggest_after_state(ab_outcome, state["bases"], state["outs"])
            return ui.div(
                ui.layout_columns(
                    ui.input_numeric("final_outs_input", "Outs after", value=min(suggested_outs, 3), min=0, max=3, step=1),
                    # Oct 2026: tap the bases instead of typing "101".
                    ui.div(
                        ui.input_checkbox_group(
                            "final_bases_toggle", "Runners on after the play",
                            choices={"1": "1st", "2": "2nd", "3": "3rd"},
                            selected=[str(i + 1) for i, c in enumerate(suggested_bases) if c == "1"], inline=True,
                        ),
                        class_="gbo-base-toggle",
                    ),
                    ui.input_numeric("final_runs_input", "Runs scored on play", value=suggested_runs, min=0, max=4, step=1),
                ),
                # Manual earned/unearned tagging (Ryker, Aug 31 2026) --
                # defaults to 0 (all earned, the common case); bump this
                # up only when an error caused a run that wouldn't have
                # scored on clean defense. See
                # models.GamePitch.unearned_runs_on_play for the full
                # reasoning on why this is manual, not auto-derived.
                ui.input_numeric("unearned_runs_input", "Of those, unearned (error-caused)", value=0, min=0, max=4, step=1),
                ui.output_ui("run_scorer_fields"),
            )
        finally:
            db.close()

    @render.ui
    def run_scorer_fields():
        """Nov 2026, Ryker: who scored on this play, for the R stat. One
        picker per run, filled in with GBO's guess (lead runners first, then
        the batter -- see run_scorers.py); the coach only touches it when
        the guess is wrong."""
        if not _access_ok() or not _can_edit():
            return None
        if "final_runs_input" not in input:
            return None
        runs = input.final_runs_input()
        if not runs or runs < 1:
            return None
        runs = min(int(runs), RUN_SCORER_MAX)
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            ctx = _render_tracking_context(db, game_id)
            if ctx is None:
                return None
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            roster = _diamond_roster(db, game, pitches, squad_a_slots, squad_b_slots, squad_c_slots, state)
            names = dict(roster)
            confirmed = load_confirmed(db, [p.game_pitch_id for p in pitches if p.runs_scored_on_play])
            known = runners_on_base(pitches, game.runner_events, confirmed=confirmed)
            on_base = {b: known.get(b) for b in (1, 2, 3) if state["bases"][b - 1] == "1"}

            def key_of(who):
                return f"{who[0]}:{who[1]}" if who else ""

            def label_of(who):
                k = key_of(who)
                if k in names:
                    return names[k]
                if who and who[0] == "our":
                    pl = db.query(Player).filter(Player.player_id == who[1]).first()
                    return f"{pl.first_name} {pl.last_name}" if pl else None
                return None

            base_word = {1: "1st", 2: "2nd", 3: "3rd"}
            choices, used = {}, set()
            for b in sorted(on_base, reverse=True):
                who = on_base[b]
                k = key_of(who) or f"base:{b}"
                choices[k] = f"{label_of(who) or 'Runner'} (on {base_word[b]})"
                used.add(k)
            choices["batter"] = "The batter"
            for k, lab in roster:
                if k not in used:
                    choices[k] = lab
            choices["none"] = "Not sure"

            # GBO's guess: lead runners first, then the batter (run_scorers.predicted_scorers)
            lead = sorted(on_base, reverse=True)
            guess = [key_of(on_base[b]) or f"base:{b}" for b in lead[:runs]]
            if runs > len(lead):
                guess.append("batter")
            pickers = [
                ui.input_select(f"run_scorer_{i + 1}", f"Run {i + 1} scored by", choices=choices,
                                selected=guess[i] if i < len(guess) and guess[i] in choices else "none")
                for i in range(runs)
            ]
            return ui.div(
                ui.layout_columns(*pickers),
                ui.p("Who scored -- filled in from who was on base. Fix it only if it's wrong.", class_="text-muted small"),
            )
        finally:
            db.close()

    def _read_run_scorers(runs, new_pitch, on_base):
        """[identity, ...] from the run-scorer pickers, or None if they
        aren't on screen. Returns "dup" if one player is picked twice."""
        if not runs or "run_scorer_1" not in input:
            return None
        out = []
        for i in range(min(runs, RUN_SCORER_MAX)):
            fid = f"run_scorer_{i + 1}"
            raw = input[fid]() if fid in input else "none"
            if raw == "batter":
                who = _batter_of(new_pitch)
            elif raw and raw.startswith("base:"):
                who = on_base.get(int(raw[5:]))
            elif raw and ":" in raw:
                side, pid = raw.split(":", 1)
                who = (side, int(pid))
            else:
                who = None
            out.append(who)
        named = [w for w in out if w is not None]
        if len(named) != len(set(named)):
            return "dup"
        return out

    @render.ui
    def record_pitch_controls():
        # Depends on _pa_tick (not just _active_game_id) so the Undo
        # button's enabled/disabled state and the "Last recorded" note
        # stay current as pitches are recorded/undone.
        _pa_tick()
        if not _access_ok() or not _can_edit():
            return None
        game_id = _active_game_id()
        if game_id is None:
            return None
        db = get_session()
        try:
            game = db.query(Game).filter(Game.game_id == game_id).first()
            if game is None or game.status != "In Progress":
                return None
            last_pitch = (
                db.query(GamePitch)
                .filter(GamePitch.game_id == game_id)
                .order_by(GamePitch.pitch_sequence.desc())
                .first()
            )
        finally:
            db.close()
        children = [
            ui.input_text("pitch_notes_input", "Notes (optional)"),
            ui.layout_columns(
                ui.input_action_button("record_pitch_btn", "Record pitch", class_="btn-primary mt-2 w-100"),
                ui.input_action_button(
                    "undo_last_pitch_btn", "Undo last",
                    class_="btn-outline-danger mt-2 w-100", disabled=(last_pitch is None),
                ),
                col_widths=[8, 4],
            ),
        ]
        # Oct 2026, Ryker: no-pitch events -- change the count / end the at-bat
        # without adding to the pitch count.
        children.append(ui.div(
            ui.input_action_button("np_clock_pitcher_btn", "Pitcher clock violation (+ball)", class_="btn-outline-secondary btn-sm"),
            ui.input_action_button("np_clock_batter_btn", "Batter clock violation (+strike)", class_="btn-outline-secondary btn-sm"),
            ui.input_action_button("np_ibb_btn", "Intentional walk", class_="btn-outline-secondary btn-sm"),
            class_="d-flex flex-wrap gap-2 mt-2",
        ))
        if last_pitch is not None:
            outcome_label = last_pitch.ab_outcome or last_pitch.pitch_outcome or "—"
            children.append(ui.p(f"Last recorded: pitch #{last_pitch.pitch_sequence} ({outcome_label}).", class_="text-muted small"))
        return ui.div(*children)

    _last_click_at = {"record": 0.0, "undo": 0.0}

    def _too_soon(kind, gap=1.0):
        """Oct 2026: the old _is_submitting flag never caught a double-click
        -- Shiny runs one handler at a time, so the flag was already back to
        False when the second click was processed, and a double-click saved
        two pitches (or undid two). A real second pitch can't come within a
        second of the first, so a click that close is dropped."""
        now = time.monotonic()
        if now - _last_click_at[kind] < gap:
            return True
        _last_click_at[kind] = now
        return False

    @reactive.effect
    @reactive.event(input.undo_last_pitch_btn)
    def _undo_last_pitch():
        """Undo the most recent thing logged on Live Tracking.

        Oct 2026 rewrite: Undo used to delete only the last GamePitch. A
        runner event or forced half-inning end logged AFTER that pitch was
        left behind, and because the next pitch reuses the deleted pitch's
        number, it re-attached after the wrong pitch (phantom runs, wrong
        bases, an inning flipping early). Now Undo takes back the latest
        action first -- a runner event or forced end after the last pitch,
        else the pitch itself -- detaches any Rapsodo reading / video clip
        matched to a deleted pitch (same FK fix as Pitch Log's delete), and
        recomputes the score from the whole game with replay_game."""
        if _too_soon("undo"):
            return
        game_id = _active_game_id()
        if game_id is None:
            return
        db = get_session()
        try:
            game = db.query(Game).filter(Game.game_id == game_id).first()
            if game is None:
                return
            last_pitch = (
                db.query(GamePitch)
                .filter(GamePitch.game_id == game_id)
                .order_by(GamePitch.pitch_sequence.desc())
                .first()
            )
            anchor = last_pitch.pitch_sequence if last_pitch is not None else 0
            kept_note = ""
            after = (
                [("event", e.created_at, e) for e in db.query(GameRunnerEvent).filter(
                    GameRunnerEvent.game_id == game_id, GameRunnerEvent.pitch_sequence_after == anchor)]
                + [("forced", f.created_at, f) for f in db.query(GameForcedHalfInningEnd).filter(
                    GameForcedHalfInningEnd.game_id == game_id, GameForcedHalfInningEnd.pitch_sequence_after == anchor)]
            )
            if after:
                kind, _ts, row = max(after, key=lambda t: t[1] or 0)
                label = (f"runner event ({row.event_type})" if kind == "event"
                         else "forced half-inning end")
                db.delete(row)
            elif last_pitch is not None:
                label = f"pitch #{last_pitch.pitch_sequence} ({last_pitch.ab_outcome or last_pitch.pitch_outcome or '—'})"
                pid = last_pitch.game_pitch_id
                db.query(RapsodoPitch).filter(RapsodoPitch.game_pitch_id == pid).update({"game_pitch_id": None})
                db.query(GameVideoClip).filter(GameVideoClip.matched_game_pitch_id == pid).update({"matched_game_pitch_id": None})
                db.delete(last_pitch)
                db.flush()
                # Dec 21 2026: subs, pitching changes and position moves made
                # after this pitch still apply to the pitch that replaces it.
                kept_note = pitch_anchors.kept_text(pitch_anchors.close_gap(db, game_id, anchor))
            else:
                ui.notification_show("Nothing to undo yet in this game.", type="warning", duration=6)
                return
            db.flush()
            result = replay_game(
                db.query(GamePitch).filter(GamePitch.game_id == game_id).all(),
                db.query(GameRunnerEvent).filter(GameRunnerEvent.game_id == game_id).all(),
                build_re_lookup(db),
                db.query(GameForcedHalfInningEnd).filter(GameForcedHalfInningEnd.game_id == game_id).all(),
                game=game,
            )
            game.our_score = result["our_score"]
            game.opponent_score = result["opponent_score"]
            game.squad_c_score = result["squad_c_score"]
            db.commit()
            ui.notification_show(f"Undid {label}.{kept_note}", type="message", duration=10 if kept_note else 8)
        except Exception:
            db.rollback()
            import traceback
            traceback.print_exc()
            ui.notification_show("Couldn't undo -- nothing was changed. Please try again.", type="error", duration=10)
            return
        finally:
            db.close()
        _runner_event_form_open.set(False)
        _bump_pa()
        _bump_refresh()

    def _resolve_their_pitcher(db, game, hand):
        """Their pitcher from the "Their pitcher" picker / new-name box
        (Oct 2026, Advance Scouting). A typed new name is added to their
        roster (position P, the picked hand). None = unknown."""
        if not game.opponent_team_id:
            return None
        new_name = (input.opp_new_pitcher_name() or "").strip() if "opp_new_pitcher_name" in input else ""
        if new_name:
            existing = (db.query(OpponentPlayer)
                        .filter(OpponentPlayer.team_id == game.opponent_team_id,
                                func.lower(OpponentPlayer.player_name) == new_name.lower()).first())
            if existing is not None:
                return existing.opponent_player_id
            op = OpponentPlayer(team_id=game.opponent_team_id, player_name=new_name, throws=hand, position="P")
            db.add(op)
            db.flush()
            return op.opponent_player_id
        raw = input.opp_their_pitcher_select() if "opp_their_pitcher_select" in input else ""
        return int(raw) if raw else None

    @reactive.effect
    @reactive.event(input.opp_their_pitcher_select, ignore_init=True)
    def _sync_their_pitcher_hand():
        """Oct 2026: when a different opposing pitcher is picked, move the
        hand radio to his hand on file (still changeable before saving)."""
        raw = input.opp_their_pitcher_select()
        if not raw:
            return
        db = get_session()
        try:
            op = db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id == int(raw)).first()
            if op is not None and op.throws in ("R", "L"):
                ui.update_radio_buttons("opp_pitcher_hand_radio", selected=op.throws)
        finally:
            db.close()

    def _do_record_pitch(non_pitch=None, step=None):
        """non_pitch: one of NON_PITCH_OUTCOMES (clock violation / intentional
        walk) -- saved like a pitch for the count, but is_pitch=False and with
        no pitch type, location or batted ball.

        step: Oct 2026 step-by-step (phone/tablet) mode -- a dict holding the
        pitch instead of the full form's inputs: code, ptype, outcome, cq,
        bbt, x, y, ab, outs, bases ("101"), runs, unearned. Batter/pitcher
        still come from the Who's Up pickers, same as the full form.
        Returns True once the pitch is saved."""
        game_id = _active_game_id()
        if game_id is None:
            return
        db = get_session()
        try:
            ctx = _load_tracking_context(db, game_id)
            if ctx is None:
                return
            game, pitches, squad_a_slots, squad_b_slots, opponent_lineup_slots, state, squad_c_slots = ctx
            if game.status != "In Progress":
                return
            # Dec 21 2026 (Ryker): every pitch needs all eight field positions.
            _def_problem = fielding_defense_problem(db, game, state, squad_a_slots, squad_b_slots,
                                                    opponent_lineup_slots, len(pitches) + 1)
            if _def_problem:
                # Ryker: block live real games; only warn for intrasquads and paper-chart entry.
                _warn_only = game.is_intrasquad or (("step_mode" in input) and input.step_mode() == "paper")
                if _warn_only:
                    ui.notification_show(_def_problem + " The pitch is saved, but positions aren't being tracked.",
                                         type="warning", duration=6)
                else:
                    ui.notification_show(_def_problem + (" Fix it in the lineup changes under Who's Up, then record the pitch."
                                                         if "no lineup saved" not in _def_problem else ""),
                                         type="error", duration=12)
                    return

            our_player_choice = opp_hand_choice = opp_batting_order_choice = opp_player_choice = opp_our_player_choice = None
            batting_squad = None
            if game.uses_three_squad_intrasquad:
                # Three-squad intrasquad games -- see the module-level
                # note above suggest_current_batting_squad for the
                # "our_player_id/opponent_our_player_id role flips with
                # is_our_team_batting's parity" convention this reuses.
                # batting_squad ('A'/'B'/'C') is recorded separately and
                # is what actually identifies which real squad was up.
                batting_squad = suggest_current_batting_squad(pitches, state)
                if state["new_pa"]:
                    req("batting_squad_select" in input)
                    batting_squad = input.batting_squad_select()  # coach's live pick -- may override the rotation-suggested default just computed above
                    if "three_squad_batter_select" not in input or not input.three_squad_batter_select():
                        ui.notification_show("Select who's batting first.", type="error", duration=8)
                        return
                    batter_id = int(input.three_squad_batter_select())
                    if "three_squad_pitcher_select" not in input or not input.three_squad_pitcher_select():
                        ui.notification_show("Select the pitcher first.", type="error", duration=8)
                        return
                    pitcher_id = int(input.three_squad_pitcher_select())
                    # Always the pitcher's own roster hand -- see the
                    # comment on three_squad_pitcher_select's render
                    # above for why there's no manual radio for this
                    # anymore.
                    pitcher_for_hand = db.query(Player).filter(Player.player_id == pitcher_id).first()
                    opp_hand_choice = pitcher_for_hand.throws if pitcher_for_hand and pitcher_for_hand.throws else "R"
                    if state["is_our_batting"]:
                        our_player_choice, opp_our_player_choice = batter_id, pitcher_id
                    else:
                        our_player_choice, opp_our_player_choice = pitcher_id, batter_id
                else:
                    our_player_choice = state.get("current_our_player")
                    opp_hand_choice = state.get("current_opp_hand")
                    opp_our_player_choice = state.get("current_opp_our_player")
                    if our_player_choice is None:
                        ui.notification_show("Couldn't determine who's up -- try refreshing the page.", type="error", duration=8)
                        return
            elif state["new_pa"]:
                if state["is_our_batting"]:
                    if "our_batter_select" not in input or not input.our_batter_select():
                        ui.notification_show("Select who's batting first.", type="error", duration=8)
                        return
                    our_player_choice = int(input.our_batter_select())
                    if game.is_intrasquad and "opp_pitcher_select" in input and input.opp_pitcher_select():
                        opp_our_player_choice = int(input.opp_pitcher_select())
                        # Always the pitcher's own roster hand for
                        # intrasquad games -- no radio is rendered
                        # for this case anymore, see
                        # who_is_up_hand_and_order above.
                        pitcher_for_hand = db.query(Player).filter(Player.player_id == opp_our_player_choice).first()
                        opp_hand_choice = pitcher_for_hand.throws if pitcher_for_hand and pitcher_for_hand.throws else "R"
                    else:
                        opp_hand_choice = input.opp_pitcher_hand_radio() if "opp_pitcher_hand_radio" in input else "R"
                        # Oct 2026 (Advance Scouting): their pitcher, if picked/typed.
                        opp_player_choice = _resolve_their_pitcher(db, game, opp_hand_choice)
                        # Oct 2026 (Ryker: opposing pitcher hand has to be
                        # selectable) -- the radio is what gets recorded,
                        # never overridden by what's on file; picking a hand
                        # also saves it to that pitcher (fills a blank or
                        # corrects a wrong one). The radio already defaults
                        # to his hand on file (_sync_their_pitcher_hand).
                        if opp_player_choice is not None and opp_hand_choice in ("R", "L"):
                            picked = db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id == opp_player_choice).first()
                            if picked is not None and picked.throws != opp_hand_choice:
                                picked.throws = opp_hand_choice
                else:
                    our_player_choice = get_current_pitcher_id(game)
                    if our_player_choice is None:
                        ui.notification_show("Select who's pitching first.", type="error", duration=8)
                        return
                    if game.is_intrasquad:
                        if "opp_our_batter_select" not in input or not input.opp_our_batter_select():
                            ui.notification_show(f"Select the {_squad_display(game, 'B')} batter first.", type="error", duration=8)
                            return
                        opp_our_player_choice = int(input.opp_our_batter_select())
                        # Always the batter's own roster hand for
                        # intrasquad games -- no radio is rendered for
                        # this case anymore, see who_is_up_hand_and_order
                        # above (same fix already applied to the
                        # opposing pitcher's hand above).
                        batter_for_hand = db.query(Player).filter(Player.player_id == opp_our_player_choice).first()
                        opp_hand_choice = batter_for_hand.bats if batter_for_hand and batter_for_hand.bats else "R"
                    else:
                        if "opp_roster_player_select" in input and input.opp_roster_player_select():
                            opp_player_choice = int(input.opp_roster_player_select())
                        opp_batting_order_choice = int(input.opp_batting_order_input()) if "opp_batting_order_input" in input else None
                        opp_hand_choice = input.opp_batter_hand_radio() if "opp_batter_hand_radio" in input else "R"
            else:
                our_player_choice = state.get("current_our_player")
                opp_hand_choice = state.get("current_opp_hand")
                opp_batting_order_choice = state.get("current_opp_order")
                opp_player_choice = state.get("current_opp_player")
                opp_our_player_choice = state.get("current_opp_our_player")
                if not state["is_our_batting"]:
                    # Oct 2026: a pitching change in the middle of an at-bat
                    # -- the next pitch belongs to the new pitcher (the
                    # pitch-type list already followed him; the save didn't).
                    current_pitcher = get_current_pitcher_id(game)
                    if current_pitcher is not None:
                        our_player_choice = current_pitcher
                if our_player_choice is None:
                    ui.notification_show("Couldn't determine who's up -- try refreshing the page.", type="error", duration=8)
                    return

            # Milestone 4 -- which GameLineupSlot the batter currently
            # occupies, so "who's up next" can look this up directly
            # instead of re-matching by identity. Only meaningful when
            # the batter is one of our own roster players in a saved
            # lineup (Squad A batting, intrasquad Squad B batting, or any
            # squad batting in three-squad mode) -- None for a true
            # external-opponent batter, where there's no GameLineupSlot
            # to reference.
            batting_slot_id = None
            if game.uses_three_squad_intrasquad:
                slots_by_squad = {"A": squad_a_slots, "B": squad_b_slots, "C": squad_c_slots}
                batter_id_for_slot = our_player_choice if state["is_our_batting"] else opp_our_player_choice
                batting_slot_id = _resolve_current_batting_slot(slots_by_squad.get(batting_squad, []), batter_id_for_slot)
            elif state["is_our_batting"]:
                batting_slot_id = _resolve_current_batting_slot(squad_a_slots, our_player_choice)
            elif game.is_intrasquad:
                batting_slot_id = _resolve_current_batting_slot(squad_b_slots, opp_our_player_choice)

            if non_pitch:
                pitch_type_id = None
            elif step is not None:
                pitch_type_id = (db.query(PitchType.pitch_type_id).filter(PitchType.type_name == step.get("ptype")).scalar()
                                 if step.get("ptype") else None)
            else:
                req("pitch_type_select" in input)
                pitch_type_name = input.pitch_type_select()
                pitch_types = db.query(PitchType).all()
                pitch_type_id = next((pt.pitch_type_id for pt in pitch_types if pt.type_name == pitch_type_name), None)

            intended_x = intended_z = None
            if step is not None:
                if not non_pitch and ((not state["is_our_batting"]) or game.is_intrasquad) and step.get("code"):
                    try:
                        intended_x, intended_z = strike_zone.decode_pitch_code(*strike_zone.parse_pitch_code(step["code"]))
                    except ValueError as e:
                        ui.notification_show(str(e), type="error", duration=8)
                        return
            elif not non_pitch and ((not state["is_our_batting"]) or game.is_intrasquad) and "intended_x_input" in input:
                intended_x, intended_z = input.intended_x_input(), input.intended_z_input()
                if intended_x is None or intended_z is None:
                    intended_x = intended_z = None   # half-typed = not set

            # Actual location isn't captured live here either -- same as
            # the original, filled in afterward from game video via
            # Video Review. As of this change, EVERY pitch eventually gets
            # an actual location this way, not just ones we threw -- see
            # the Video Review section below.
            actual_x = actual_z = None

            if non_pitch:
                outcome, force_end_pa = non_pitch, False
            elif step is not None:
                outcome, force_end_pa = step["outcome"], False
            else:
                req("pitch_outcome_select" in input)
                outcome = input.pitch_outcome_select()
                force_end_pa = input.force_end_pa_checkbox() if "force_end_pa_checkbox" in input else False
            ends_pa, new_balls, new_strikes = _ends_plate_appearance(state, outcome, force=force_end_pa)

            cq = None
            is_sword = False
            if step is not None:
                cq = step.get("cq") if outcome in ("In Play", "Foul", "Swing and Miss") else None
                is_sword = bool(step.get("sword")) and outcome == "Swing and Miss"
            elif outcome in ("In Play", "Foul", "Swing and Miss") and "contact_quality_select" in input:
                raw_cq = input.contact_quality_select()
                cq = raw_cq if raw_cq and raw_cq != "-- N/A --" else None
                is_sword = input.is_sword_checkbox() if "is_sword_checkbox" in input else False

            bbt = None
            batted_x = batted_y = None
            if step is not None:
                if outcome == "In Play":
                    bbt = step.get("bbt")
                    if step.get("x") is not None and step.get("y") is not None:
                        batted_x, batted_y = float(step["x"]), float(step["y"])
            elif outcome == "In Play" and "batted_ball_type_select" in input:
                raw_bbt = input.batted_ball_type_select()
                bbt = raw_bbt if raw_bbt and raw_bbt != "-- N/A --" else None
                if "batted_ball_x_input" in input:
                    batted_x, batted_y = input.batted_ball_x_input(), input.batted_ball_y_input()
                    if batted_x is None or batted_y is None:
                        batted_x = batted_y = None

            ab_outcome = final_outs = final_bases = final_runs = None
            unearned_runs = 0
            if ends_pa and non_pitch:
                # Automatic result: IBB, or the walk / strikeout a violation caused.
                ab_outcome = "IBB" if non_pitch == IBB_OUTCOME else ("BB" if new_balls >= 4 else "K")
                final_outs, final_bases, final_runs = suggest_after_state(ab_outcome, state["bases"], state["outs"])
                final_outs = min(final_outs, 3)
            elif ends_pa and step is not None:
                ab_outcome = step.get("ab")
                if not ab_outcome:
                    ui.notification_show("Pick the AB outcome before saving.", type="error", duration=8)
                    return
                if ab_outcome == "No Result":
                    final_outs, final_bases, final_runs = state["outs"], state["bases"], 0
                else:
                    final_outs, final_runs = int(step["outs"]), int(step["runs"])
                    unearned_runs = int(step.get("unearned") or 0)
                    final_bases = step["bases"]
                    problem = check_after_state(state["outs"], state["bases"], final_outs, final_runs, unearned_runs)
                    if problem:
                        ui.notification_show(problem + " -- not saved.", type="error", duration=10)
                        return
                    if unearned_runs > final_runs:
                        ui.notification_show("Unearned runs can't be more than runs scored -- not saved.", type="error", duration=8)
                        return
            elif ends_pa:
                if "ab_outcome_select" not in input:
                    ui.notification_show("Confirm the AB result before recording this pitch.", type="error", duration=8)
                    return
                ab_outcome = input.ab_outcome_select()
                if not ab_outcome:
                    ui.notification_show("Pick the AB outcome before recording this pitch.", type="error", duration=8)
                    return
                if ab_outcome == "No Result":
                    # result_fields_body doesn't render the outs/bases/
                    # runs inputs for this outcome (it's a no-op by
                    # definition) -- force them to exactly the pre-pitch
                    # state instead of reading fields that don't exist.
                    final_outs = state["outs"]
                    final_bases = state["bases"]
                    final_runs = 0
                else:
                    # Oct 2026: a cleared number box used to crash the
                    # session (int(None)); check every field instead.
                    raw_outs = input.final_outs_input() if "final_outs_input" in input else None
                    raw_runs = input.final_runs_input() if "final_runs_input" in input else None
                    raw_unearned = input.unearned_runs_input() if "unearned_runs_input" in input else 0
                    if raw_outs is None or raw_runs is None or raw_unearned is None:
                        ui.notification_show("Outs after, runs and unearned runs can't be blank -- pitch not recorded.",
                                             type="error", duration=8)
                        return
                    final_outs, final_runs, unearned_runs = int(raw_outs), int(raw_runs), int(raw_unearned)
                    on = set(input.final_bases_toggle() or ()) if "final_bases_toggle" in input else set()
                    final_bases = "".join("1" if str(b) in on else "0" for b in (1, 2, 3))
                    problem = check_after_state(state["outs"], state["bases"], final_outs, final_runs, unearned_runs)
                    if problem:
                        ui.notification_show(problem + " -- pitch not recorded.", type="error", duration=10)
                        return
                    if unearned_runs > final_runs:
                        ui.notification_show(
                            "Unearned runs can't exceed runs scored on the play -- pitch not recorded.",
                            type="error", duration=8,
                        )
                        return

            if step is not None:
                notes = (step.get("notes") or "").strip()
            else:
                notes = ((input.pitch_notes_input() or "").strip() if "pitch_notes_input" in input else "")

            next_seq = (max((p.pitch_sequence for p in pitches), default=0)) + 1
            re_lookup = build_re_lookup(db)
            re_before, re_after, run_value = compute_re_and_rv(
                re_lookup, state["outs"], state["bases"], state["balls"], state["strikes"],
                ends_pa, final_outs if ends_pa else None, final_bases if ends_pa else None,
                final_runs if ends_pa else 0, new_balls=new_balls, new_strikes=new_strikes,
            )

            new_pitch = GamePitch(
                game_id=game_id,
                pitch_sequence=next_seq,
                inning=state["inning"],
                is_our_team_batting=state["is_our_batting"],
                our_player_id=our_player_choice,
                opponent_hand=opp_hand_choice,
                opponent_batting_order=opp_batting_order_choice if not state["is_our_batting"] else None,
                # Their batter when we pitch; THEIR PITCHER when we bat
                # (Oct 2026, Advance Scouting) -- intrasquad batting stays None.
                opponent_player_id=opp_player_choice if (not state["is_our_batting"] or not game.is_intrasquad) else None,
                opponent_our_player_id=opp_our_player_choice,
                batting_slot_id=batting_slot_id,
                batting_squad=batting_squad,
                pa_pitch_number=state["pa_pitch_number"],
                balls_before=state["balls"],
                strikes_before=state["strikes"],
                outs_before=state["outs"],
                bases_before=state["bases"],
                pitch_type_id=pitch_type_id,
                intended_zone=strike_zone.derive_old_zone(intended_x, intended_z),
                pitch_zone=strike_zone.derive_old_zone(actual_x, actual_z),
                actual_plate_x=actual_x,
                actual_plate_z=actual_z,
                location_source="manual" if actual_x is not None and actual_z is not None else None,
                intended_plate_x=intended_x,
                intended_plate_z=intended_z,
                pitch_outcome=outcome,
                contact_quality=cq,
                is_sword=is_sword,
                batted_ball_type=bbt,
                batted_ball_x=batted_x,
                batted_ball_y=batted_y,
                ends_plate_appearance=ends_pa,
                ab_outcome=ab_outcome,
                outs_after=final_outs if ends_pa else None,
                bases_after=final_bases if ends_pa else None,
                runs_scored_on_play=final_runs if ends_pa else 0,
                unearned_runs_on_play=unearned_runs if ends_pa else 0,
                re_before=re_before,
                re_after=re_after,
                run_value=run_value,
                notes=notes or None,
                is_pitch=non_pitch is None,
            )
            # Nov 2026: who scored (run_scorer_fields). Only from the regular
            # form; step mode / automatic results fall back to inference.
            scorer_picks = None
            if ends_pa and final_runs and step is None and not non_pitch:
                conf_prev = load_confirmed(db, [p.game_pitch_id for p in pitches if p.runs_scored_on_play])
                known_now = runners_on_base(pitches, game.runner_events, confirmed=conf_prev)
                on_base_now = {b: known_now.get(b) for b in (1, 2, 3) if state["bases"][b - 1] == "1"}
                scorer_picks = _read_run_scorers(final_runs, new_pitch, on_base_now)
                if scorer_picks == "dup":
                    ui.notification_show("The same player is picked to score twice -- pitch not recorded.",
                                         type="error", duration=8)
                    return
            db.add(new_pitch)
            if scorer_picks and len(scorer_picks) == final_runs:
                db.flush()
                for i, who in enumerate(scorer_picks):
                    db.add(GamePlayRunScorer(
                        game_pitch_id=new_pitch.game_pitch_id, slot=i + 1,
                        our_player_id=who[1] if who and who[0] == "our" else None,
                        opponent_player_id=who[1] if who and who[0] == "opp" else None,
                    ))
            if ends_pa and final_runs:
                if batting_squad == "A":
                    game.our_score += final_runs
                elif batting_squad == "B":
                    game.opponent_score += final_runs
                elif batting_squad == "C":
                    game.squad_c_score += final_runs
                elif state["is_our_batting"]:
                    game.our_score += final_runs
                else:
                    game.opponent_score += final_runs
            db.commit()

            ui.notification_show(f"{non_pitch} recorded." + (f" ({ab_outcome})" if non_pitch and ab_outcome else "")
                                 if non_pitch else "Pitch recorded.", type="message", duration=6)
            _runner_event_form_open.set(False)  # fresh pitch -- collapse the runner-event form back down, see runner_events_panel
            _bump_pa()
            _bump_refresh()
            return True
        finally:
            db.close()

    def _record_non_pitch(kind):
        if _too_soon("record"):
            return
        try:
            _do_record_pitch(non_pitch=kind)
        except Exception:
            import traceback
            traceback.print_exc()
            ui.notification_show("Couldn't record that -- nothing was saved.", type="error", duration=10)

    @reactive.effect
    @reactive.event(input.np_clock_pitcher_btn)
    def _np_clock_pitcher():
        _record_non_pitch(CLOCK_BALL)

    @reactive.effect
    @reactive.event(input.np_clock_batter_btn)
    def _np_clock_batter():
        _record_non_pitch(CLOCK_STRIKE)

    @reactive.effect
    @reactive.event(input.np_ibb_btn)
    def _np_ibb():
        _record_non_pitch(IBB_OUTCOME)

    @reactive.effect
    @reactive.event(input.record_pitch_btn)
    def _record_pitch():
        """Duplicate-submission guard -- see module docstring. Wraps
        _do_record_pitch (the real logic, unchanged from the original
        port) with a session-scoped busy flag so a second click that
        arrives while the first is still being written is dropped
        rather than inserting a second pitch, instead of running
        _do_record_pitch directly off the button event."""
        if _is_submitting() or _too_soon("record"):
            return
        _is_submitting.set(True)
        try:
            _do_record_pitch()
        except Exception:
            # Never let one bad pitch take the whole session down mid-game.
            import traceback
            traceback.print_exc()
            ui.notification_show("Couldn't record that pitch -- nothing was saved. Check the fields and try again.",
                                 type="error", duration=10)
        finally:
            _is_submitting.set(False)

    # -------------------------------------------------------------------
    # Video Review
    # -------------------------------------------------------------------
    # Extracted to game_tracking_video_display.py (Tier 2 split, 2026-09
    # -- see that file's module docstring). _vr_current_pitch_id and
    # _registered_clip_match_ids moved with it (used nowhere else in this
    # server function). Registered here, once, synchronously, same
    # pattern as register_game_tracking_manage above.
    game_tracking_video_display.register_game_tracking_video(
        input, output, session, _refresh_tick, _active_game_id, _access_ok, _can_edit, _bump_refresh,
    )

    # -------------------------------------------------------------------
    # Pitch Log
    # -------------------------------------------------------------------
    # Extracted to game_tracking_pitch_log_display.py (Tier 2 split,
    # 2026-09 -- see that file's module docstring for why
    # _registered_pitch_row_ids/_gt_editing_pitch_id/
    # _gt_pending_delete_pitch_id/_pitch_log_limit/_gt_pl_pending_preview
    # stay defined here (below) rather than moving with the functions --
    # _sync_active_game_id above still resets them on game change).
    # AB_OUTCOMES/build_re_lookup/replay_game are threaded in the same
    # way PITCH_OUTCOMES/CONTACT_QUALITY_OPTIONS already were, for the
    # same circular-import reason. Registered here, once, synchronously,
    # same pattern as the other extracted sections.
    game_tracking_pitch_log_display.register_game_tracking_pitch_log(
        input, output, session, app_state,
        _refresh_tick, _active_game_id, _access_ok, _can_edit, _bump_pa, _bump_refresh,
        _registered_pitch_row_ids, _gt_editing_pitch_id, _gt_pending_delete_pitch_id, _pitch_log_limit,
        _gt_pl_pending_preview, _gt_pl_pending_forced_end,
        _gt_pl_adding_runner_event_pitch_id, _gt_pl_pending_runner_add,
        _gt_pl_inserting_pitch_id, _gt_pl_pending_insert,
        PITCH_OUTCOMES, CONTACT_QUALITY_OPTIONS, AB_OUTCOMES,
        RUNNER_EVENT_TYPES, RUNNER_EVENT_OUT_TYPES,
        build_re_lookup, replay_game, _insert_missed_pitch_at,
        compute_current_state, _ends_plate_appearance, suggest_after_state, get_arsenal_pitch_type_names,
    )

    # -------------------------------------------------------------------
    # Runner Events Log
    # -------------------------------------------------------------------
    # Extracted to game_tracking_runner_events_display.py, mirroring the
    # Pitch Log split above (same reasons: _registered_runner_event_row_ids/
    # _gt_re_editing_event_id/_gt_re_pending_preview stay defined here so
    # _sync_active_game_id can keep resetting them on game change).
    game_tracking_runner_events_display.register_game_tracking_runner_events(
        input, output, session,
        _refresh_tick, _active_game_id, _access_ok, _can_edit, _bump_pa, _bump_refresh,
        _registered_runner_event_row_ids, _gt_re_editing_event_id, _gt_re_pending_preview,
        build_re_lookup, replay_game,
        RUNNER_EVENT_TYPES, RUNNER_EVENT_OUT_TYPES,
    )

    # -------------------------------------------------------------------
    # Manage Game
    # -------------------------------------------------------------------
    # Extracted to game_tracking_manage_display.py (Tier 2 split, 2026-09
    # -- see that file's module docstring). Registered here, once,
    # synchronously, exactly like bullpen_dashboard_display.register_
    # bullpen_dashboard is registered from bullpen_dashboard_server --
    # this still runs inside game_tracking_server's own namespaced
    # session context, so manage_game_body/game_status_controls/
    # game_delete_section auto-register to the same output ids
    # game_tracking_ui already expects (ui.output_ui("game_tabs") ->
    # manage_game_body -> those two), unchanged.
    game_tracking_manage_display.register_game_tracking_manage(
        input, output, session, _refresh_tick, _active_game_id, _bump_refresh, _access_ok, _can_edit,
    )

    # Step-by-step Live Tracking for phones/tablets (Oct 2026) -- same
    # registration pattern; it saves through _do_record_pitch(step=...).
    def _record_step(step):
        if _too_soon("record"):
            return False
        try:
            return bool(_do_record_pitch(step=step))
        except Exception:
            import traceback
            traceback.print_exc()
            ui.notification_show("Couldn't save that pitch -- nothing was saved.", type="error", duration=10)
            return False

    from types import SimpleNamespace as _NS
    game_tracking_step_display.register_step_mode(input, output, session, _NS(
        active_game_id=_active_game_id, pa_tick=_pa_tick, can_edit=_can_edit, access_ok=_access_ok,
        load_ctx=_load_tracking_context, record=_record_step,
        resolve_pitcher=_resolve_actual_pitcher_id, stats_pitcher=_resolve_current_pitcher_id_for_stats,
        arsenal=get_arsenal_pitch_type_names, inning_display=_inning_display,
        ends_pa=_ends_plate_appearance, suggest=suggest_after_state,
    ))
