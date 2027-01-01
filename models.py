"""
GBO — Data models (Milestone 1).

Sections:
  1. Lookup tables
  2. Organization / Team / User / Player core
  3. Assessments (normalized: assessment session -> individual test results)
  4. Individual Development Plan (IDP)
  5. Individual Sessions
  6. Future-module stubs (Training, Recovery, Video, Reports, Research, Scouting)
     -- these exist only so the schema never needs a breaking migration later.
     They are NOT wired into the app for the Aug 17 MVP.

Design standards followed throughout:
  - snake_case naming
  - every table has a primary key
  - foreign keys define every relationship (no free-text links)
  - lookup tables over free text for any fixed-value field
  - created_at / updated_at on every substantive record
"""

from datetime import datetime, date

from sqlalchemy import (
    Column, Integer, String, Text, Boolean, Date, DateTime,
    ForeignKey, Numeric, UniqueConstraint, JSON, Float, Time, SmallInteger
)
from sqlalchemy import text as sql_text
from sqlalchemy.orm import relationship, deferred

from database import Base


# ---------------------------------------------------------------------------
# 1. LOOKUP TABLES
# ---------------------------------------------------------------------------

class Role(Base):
    """The finalized MVP roles and what each is allowed to touch (8
    originally; "Video Coordinator" added 2026-08-26 -- see game_tracking.py,
    analytics.py, pitcher_game_report.py, hitter_game_report.py,
    opponent_teams.py, video_import.py, and nav.py for where it's
    special-cased).

    permission_scope is a short machine-readable tag the app layer uses to
    decide read/edit access per module. It is enforced in application code
    (every query filters by it) -- this table is the single source of truth
    for what each role's tag means, not a substitute for query-level checks.
    """
    __tablename__ = "roles"

    role_id = Column(Integer, primary_key=True)
    role_name = Column(String(50), unique=True, nullable=False)
    description = Column(Text, nullable=False)
    can_edit_assessments = Column(Boolean, default=False, nullable=False)
    can_edit_idp = Column(Boolean, default=False, nullable=False)
    can_edit_sessions = Column(Boolean, default=False, nullable=False)
    can_view_all_players = Column(Boolean, default=False, nullable=False)
    is_admin = Column(Boolean, default=False, nullable=False)

    users = relationship("User", back_populates="role")


class AssessmentCategory(Base):
    """The 11 real assessment buckets, per Ryker's Master Player Profile
    Data Dictionary: Anthropometrics, Body Composition, Mobility & ROM,
    Arm Health, Upper Body Strength, Lower Body Strength, Jump
    Power, Rotational Power, Speed, Baseball Performance (all universal),
    plus Pitcher-Specific (position-specific).

    Individual test names within each bucket are populated as Ryker's
    protocol document fills in -- AssessmentTestType is where those go
    without touching this table.
    """
    __tablename__ = "assessment_categories"

    category_id = Column(Integer, primary_key=True)
    category_name = Column(String(100), unique=True, nullable=False)
    is_universal = Column(Boolean, default=True, nullable=False)  # False = position-specific (e.g. Pitcher-Specific)
    display_order = Column(Integer, default=0, nullable=False)

    test_types = relationship("AssessmentTestType", back_populates="category")
    assessments = relationship("Assessment", back_populates="category")


class AssessmentTestType(Base):
    """An individual test/metric within a category (e.g. 'Shoulder IR ROM').

    STUB: rows here are placeholders until Ryker's protocol document is
    reviewed. The table structure (test belongs to a category, has a unit)
    is final; the actual test rows are not populated yet.
    """
    __tablename__ = "assessment_test_types"

    test_type_id = Column(Integer, primary_key=True)
    category_id = Column(Integer, ForeignKey("assessment_categories.category_id"), nullable=False)
    test_name = Column(String(150), nullable=False)
    unit = Column(String(30), nullable=True)  # e.g. 'degrees', 'kg', 'seconds', 'mph'
    display_order = Column(Integer, default=0, nullable=False)

    category = relationship("AssessmentCategory", back_populates="test_types")
    results = relationship("AssessmentResult", back_populates="test_type")


class IDPStatus(Base):
    """Lookup for IDP goal / action step status.

    PLACEHOLDER DEFAULTS (Not Started / In Progress / Completed / On Hold) --
    not yet confirmed with Ryker. Flag this for review before Aug 7-10 build.
    """
    __tablename__ = "idp_statuses"

    status_id = Column(Integer, primary_key=True)
    status_name = Column(String(50), unique=True, nullable=False)
    display_order = Column(Integer, default=0, nullable=False)


class SessionType(Base):
    """Lookup for Individual Session type -- mirrors the future Training
    module's categories (Arm Care, Conditioning, Hitting Drills,
    Throwing, Plyos, General) so nothing gets rebuilt when Training ships.
    """
    __tablename__ = "session_types"

    session_type_id = Column(Integer, primary_key=True)
    type_name = Column(String(100), unique=True, nullable=False)
    display_order = Column(Integer, default=0, nullable=False)

    sessions = relationship("TrainingSession", back_populates="session_type")


class PlayerStatus(Base):
    """Lookup for player status (Active, Injured, Redshirt, etc.) per
    Ryker's Player Information sheet.

    PLACEHOLDER DEFAULTS -- confirm the exact status list with Ryker.
    """
    __tablename__ = "player_statuses"

    status_id = Column(Integer, primary_key=True)
    status_name = Column(String(50), unique=True, nullable=False)
    display_order = Column(Integer, default=0, nullable=False)


class PlayerClass(Base):
    """Lookup for academic class (Freshman, Sophomore, Junior, Senior,
    Graduate) per Ryker's Player Information sheet."""
    __tablename__ = "player_classes"

    class_id = Column(Integer, primary_key=True)
    class_name = Column(String(50), unique=True, nullable=False)
    display_order = Column(Integer, default=0, nullable=False)


class Position(Base):
    """Lookup for defensive position (Pitcher, Catcher, First Base, etc.)
    -- dropdown instead of free text, per Ryker's preference to minimize
    typing."""
    __tablename__ = "positions"

    position_id = Column(Integer, primary_key=True)
    position_name = Column(String(50), unique=True, nullable=False)
    display_order = Column(Integer, default=0, nullable=False)


class PitchType(Base):
    """Lookup for pitch type (4-Seam Fastball, Slider, etc.) -- a dropdown
    field on a Pitcher-Specific assessment record, not a numeric test
    value, since it's categorical rather than measured."""
    __tablename__ = "pitch_types"

    pitch_type_id = Column(Integer, primary_key=True)
    type_name = Column(String(50), unique=True, nullable=False)
    display_order = Column(Integer, default=0, nullable=False)


# ---------------------------------------------------------------------------
# 2. ORGANIZATION / TEAM / USER / PLAYER CORE
# ---------------------------------------------------------------------------

class Organization(Base):
    __tablename__ = "organizations"

    organization_id = Column(Integer, primary_key=True)
    organization_name = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    teams = relationship("Team", back_populates="organization")
    users = relationship("User", back_populates="organization")


class Team(Base):
    """Game/roster team -- distinct from player identity, per earlier
    architecture decision (Teams module is for game tracking)."""
    __tablename__ = "teams"

    team_id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.organization_id"), nullable=False)
    team_name = Column(String(100), nullable=False)
    season_year = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    organization = relationship("Organization", back_populates="teams")
    players = relationship("Player", back_populates="team")


class Player(Base):
    __tablename__ = "players"

    @property
    def name_last_first(self):
        """'Last, First' for pickers and tables -- except the anonymized guest
        demo (demo_real.py), whose players are first_name='Player',
        last_name='7', which reads as 'Player 7' instead of '7, Player'."""
        if self.first_name == "Player" and str(self.last_name or "").isdigit():
            return f"Player {self.last_name}"
        return f"{self.last_name}, {self.first_name}"

    player_id = Column(Integer, primary_key=True)
    team_id = Column(Integer, ForeignKey("teams.team_id"), nullable=False)
    first_name = Column(String(80), nullable=False)
    last_name = Column(String(80), nullable=False)
    position_id = Column(Integer, ForeignKey("positions.position_id"), nullable=True)
    secondary_position_id = Column(Integer, ForeignKey("positions.position_id"), nullable=True)
    is_pitcher = Column(Boolean, default=False, nullable=False)  # drives which assessment tier applies
    jersey_number = Column(Integer, nullable=True)
    throws = Column(String(1), nullable=True)  # 'R' or 'L'
    bats = Column(String(1), nullable=True)  # 'R', 'L', or 'S' (switch)
    class_id = Column(Integer, ForeignKey("player_classes.class_id"), nullable=True)
    graduation_year = Column(Integer, nullable=True)
    dominant_hand = Column(String(1), nullable=True)  # 'R' or 'L'
    dominant_leg = Column(String(1), nullable=True)  # 'R' or 'L'
    hometown = Column(String(150), nullable=True)
    previous_school = Column(String(150), nullable=True)  # high school, or JUCO/transfer school for players who transferred in
    height_in = Column(Numeric(5, 2), nullable=True)  # current height, inches
    weight_lb = Column(Numeric(5, 1), nullable=True)  # current weight, lb
    status_id = Column(Integer, ForeignKey("player_statuses.status_id"), nullable=True)
    photo_url = Column(String(500), nullable=True)
    date_of_birth = Column(Date, nullable=True)
    email = Column(String(150), nullable=True)
    # Movement Flag inputs (bucket_system.compute_movement_flag) -- staff-set
    # on the player profile, not derived from any test data. poor_mover is
    # just the label used to number an already-Red flag (6+ ROM deficits);
    # current_injury is a hard override that forces Red regardless of
    # deficit count, since an active injury/surgical recovery matters more
    # than any ROM number. See compute_movement_flag's docstring.
    poor_mover = Column(Boolean, default=False, nullable=False)
    current_injury = Column(Boolean, default=False, nullable=False)
    injury_note = Column(Text, nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    team = relationship("Team", back_populates="players")
    player_position = relationship("Position", foreign_keys=[position_id])
    player_secondary_position = relationship("Position", foreign_keys=[secondary_position_id])
    player_class = relationship("PlayerClass")
    status = relationship("PlayerStatus")
    user_account = relationship("User", back_populates="player", uselist=False)
    assessments = relationship("Assessment", back_populates="player")
    idp_goals = relationship("IDPGoal", back_populates="player")
    sessions = relationship("TrainingSession", back_populates="player")
    staff_assignments = relationship("StaffPlayerAssignment", back_populates="player")


class User(Base):
    """One row per login-capable person (staff or player).

    auth_subject_id stores the Supabase Auth user ID (a UUID) for the
    matching account -- this is what ties a GBO login to a role and
    (for players) a player record. GBO accounts are separate from Pitt
    State Microsoft accounts (switched from planned Microsoft Entra login
    because Entra requires Pitt State Azure/IT admin access to set up).
    """
    __tablename__ = "users"

    user_id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey("organizations.organization_id"), nullable=False)
    auth_subject_id = Column(String(255), unique=True, nullable=True)  # populated on first login
    email = Column(String(150), unique=True, nullable=False)
    first_name = Column(String(80), nullable=False)
    last_name = Column(String(80), nullable=False)
    role_id = Column(Integer, ForeignKey("roles.role_id"), nullable=False)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=True)  # set only for Player role
    coach_specialty = Column(String(20), nullable=True)  # "Pitching" / "Hitting" / "Both" -- only meaningful for role=Coach, filters which Training Routines they see
    photo_url = Column(String(500), nullable=True)  # staff profile photo, same pattern as Player.photo_url
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    organization = relationship("Organization", back_populates="users")
    role = relationship("Role", back_populates="users")
    player = relationship("Player", back_populates="user_account")
    staff_assignments = relationship("StaffPlayerAssignment", back_populates="staff_user")


class StaffPlayerAssignment(Base):
    """Which staff user is assigned to which player -- drives the Coach
    role's 'assigned players only' access filter."""
    __tablename__ = "staff_player_assignments"

    assignment_id = Column(Integer, primary_key=True)
    staff_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("staff_user_id", "player_id", name="uq_staff_player"),)

    staff_user = relationship("User", back_populates="staff_assignments")
    player = relationship("Player", back_populates="staff_assignments")


# ---------------------------------------------------------------------------
# 3. ASSESSMENTS (normalized: session -> individual results)
# ---------------------------------------------------------------------------

class Assessment(Base):
    """One assessment 'session' for a player in a given category on a given
    date (e.g. Player X's Strength assessment on 2026-08-05).

    Individual test values for that session live in AssessmentResult, not
    as columns here -- this is what lets new tests get added later without
    a schema migration.
    """
    __tablename__ = "assessments"

    assessment_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    category_id = Column(Integer, ForeignKey("assessment_categories.category_id"), nullable=False)
    assessment_date = Column(Date, default=date.today, nullable=False)
    entered_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)  # only used for Pitcher-Specific category
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    player = relationship("Player", back_populates="assessments")
    category = relationship("AssessmentCategory", back_populates="assessments")
    entered_by = relationship("User")
    pitch_type = relationship("PitchType")
    results = relationship("AssessmentResult", back_populates="assessment", cascade="all, delete-orphan")
    idp_goals = relationship("IDPGoal", back_populates="source_assessment")
    videos = relationship("Video", back_populates="assessment")


class AssessmentResult(Base):
    """One individual test value within an assessment session."""
    __tablename__ = "assessment_results"

    result_id = Column(Integer, primary_key=True)
    assessment_id = Column(Integer, ForeignKey("assessments.assessment_id"), nullable=False)
    test_type_id = Column(Integer, ForeignKey("assessment_test_types.test_type_id"), nullable=False)
    value = Column(Numeric(10, 3), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    assessment = relationship("Assessment", back_populates="results")
    test_type = relationship("AssessmentTestType", back_populates="results")


# ---------------------------------------------------------------------------
# 4. INDIVIDUAL DEVELOPMENT PLAN (IDP)
# ---------------------------------------------------------------------------

class IDPGoal(Base):
    """A development goal, typed by assessment category and linked back to
    the specific assessment record that motivated it (per Ryker's decision:
    goals are tied to assessment buckets and link to assessment records,
    not freeform).

    Optional structured target (added when Ryker felt goals were too
    vague as pure free text): a specific test within the category,
    baseline value, target value, and target date -- turns "improve
    shoulder mobility" into a measurable "85° -> 95° by Sept 1".

    Integrated Insights (spec Section 27) extension: for Pitcher-Specific
    goals whose target_test_type has a Rapsodo Bullpen Analytics
    equivalent (see analytics/rapsodo_goal_metrics.py -- most of them do,
    since PITCHER_SPECIFIC_TESTS in seed_lookups.py was originally written
    against Rapsodo's own vocabulary), baseline/current values are
    computed live from RapsodoPitch instead of AssessmentResult, since
    that's where pitch data actually lands now that the legacy
    Assessment-based Rapsodo import has been retired. Two new optional
    fields support this without disturbing the existing
    source_assessment_id/target_test_type_id pair used by every other
    category:
      - target_pitch_type_id: Rapsodo metrics vary a lot by pitch type
        (a fastball-velocity goal and a changeup-velocity goal are not
        the same number), so a Rapsodo-linked goal can optionally scope
        itself to one pitch type. Left null, it averages across every
        pitch type thrown.
      - source_bullpen_id: the bullpen session that motivated the goal,
        the Rapsodo-data equivalent of source_assessment_id. Optional,
        same "not freeform" spirit -- a real session, not typed-in text.
    """
    __tablename__ = "idp_goals"

    goal_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    category_id = Column(Integer, ForeignKey("assessment_categories.category_id"), nullable=False)
    source_assessment_id = Column(Integer, ForeignKey("assessments.assessment_id"), nullable=True)
    target_test_type_id = Column(Integer, ForeignKey("assessment_test_types.test_type_id"), nullable=True)
    target_pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)
    source_bullpen_id = Column(Integer, ForeignKey("bullpen_sessions.bullpen_id"), nullable=True)
    baseline_value = Column(Numeric(10, 3), nullable=True)
    target_value = Column(Numeric(10, 3), nullable=True)
    target_date = Column(Date, nullable=True)
    description = Column(Text, nullable=False)
    status_id = Column(Integer, ForeignKey("idp_statuses.status_id"), nullable=False)
    # Oct 2026: game-stat goals (analytics/game_goals.py) -- game_metric is a
    # GAME_METRICS key (e.g. "h_chase"), metric_window "last5"/"last10"/
    # "season". NULL = a classic assessment/Rapsodo goal.
    # (python3 -m migrations.migrate_idp_game_goals)
    # deferred() so every existing IDPGoal query keeps working even before
    # the migration runs -- the columns are only read when game-goal code
    # touches them (and that code catches the error and says to migrate).
    game_metric = deferred(Column(String(40), nullable=True))
    metric_window = deferred(Column(String(12), nullable=True))
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    player = relationship("Player", back_populates="idp_goals")
    category = relationship("AssessmentCategory")
    source_assessment = relationship("Assessment", back_populates="idp_goals")
    target_test_type = relationship("AssessmentTestType")
    target_pitch_type = relationship("PitchType")
    source_bullpen = relationship("BullpenSession", back_populates="idp_goals")
    status = relationship("IDPStatus")
    created_by = relationship("User")
    action_steps = relationship("IDPActionStep", back_populates="goal", cascade="all, delete-orphan")
    progress_notes = relationship("IDPProgressNote", back_populates="goal", cascade="all, delete-orphan")
    linked_sessions = relationship("TrainingSession", back_populates="goal")
    linked_assignments = relationship("PlayerAssignment", back_populates="goal")


class IDPActionStep(Base):
    __tablename__ = "idp_action_steps"

    step_id = Column(Integer, primary_key=True)
    goal_id = Column(Integer, ForeignKey("idp_goals.goal_id"), nullable=False)
    description = Column(Text, nullable=False)
    status_id = Column(Integer, ForeignKey("idp_statuses.status_id"), nullable=False)
    due_date = Column(Date, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    goal = relationship("IDPGoal", back_populates="action_steps")
    status = relationship("IDPStatus")


class IDPProgressNote(Base):
    __tablename__ = "idp_progress_notes"

    note_id = Column(Integer, primary_key=True)
    goal_id = Column(Integer, ForeignKey("idp_goals.goal_id"), nullable=False)
    note_text = Column(Text, nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    goal = relationship("IDPGoal", back_populates="progress_notes")
    created_by = relationship("User")


# ---------------------------------------------------------------------------
# 5. INDIVIDUAL SESSIONS
# ---------------------------------------------------------------------------

class TrainingSession(Base):
    """Renamed from IndividualSession -- 'Individual' wrongly implied
    1-on-1 only, but these logs cover group work too (arm care,
    conditioning, drills done with multiple players)."""
    __tablename__ = "training_sessions"

    session_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    coach_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    session_type_id = Column(Integer, ForeignKey("session_types.session_type_id"), nullable=False)
    goal_id = Column(Integer, ForeignKey("idp_goals.goal_id"), nullable=True)  # optional: this session prescribed toward a specific IDP goal
    session_date = Column(Date, default=date.today, nullable=False)
    notes = Column(Text, nullable=True)
    player_feedback = Column(Text, nullable=True)
    next_steps = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player", back_populates="sessions")
    coach = relationship("User")
    session_type = relationship("SessionType", back_populates="sessions")
    goal = relationship("IDPGoal", back_populates="linked_sessions")


class TeamEventType(Base):
    """Lookup for team-wide schedule event type (Lift, Practice, Game,
    Other)."""
    __tablename__ = "team_event_types"

    event_type_id = Column(Integer, primary_key=True)
    type_name = Column(String(50), unique=True, nullable=False)
    display_order = Column(Integer, default=0, nullable=False)


class TeamScheduleEvent(Base):
    """A planned team-wide event (lift day, practice, game, etc.).
    Team-wide rather than per-player, since these are set for the whole
    team (e.g. 'Monday: Squat Day') rather than individualized. Tracks
    completion (was it actually done) -- this replaced the separate
    Training Sessions log for team-wide work.

    Renamed/generalized from ScheduledLift once Ryker asked for practice
    schedule alongside the lift schedule -- same underlying concept, just
    typed by event_type instead of being lift-specific."""
    __tablename__ = "team_schedule_events"

    schedule_id = Column(Integer, primary_key=True)
    team_id = Column(Integer, ForeignKey("teams.team_id"), nullable=False)
    event_type_id = Column(Integer, ForeignKey("team_event_types.event_type_id"), nullable=False)
    routine_id = Column(Integer, ForeignKey("training_routines.routine_id"), nullable=True)  # optional: the actual workout content for this scheduled event (e.g. a Lift day)
    pitchers_only = Column(Boolean, nullable=True)  # None = whole team, True = pitchers only, False = position players only -- lets pitchers and position players have separate lifts on the same day
    scheduled_date = Column(Date, nullable=False)
    title = Column(String(150), nullable=False)  # e.g. "Squat Day", "Upper Body"
    notes = Column(Text, nullable=True)
    completed = Column(Boolean, default=False, nullable=False)
    completed_notes = Column(Text, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    team = relationship("Team")
    routine = relationship("TrainingRoutine")
    event_type = relationship("TeamEventType")
    created_by = relationship("User")


class PlayerAssignment(Base):
    """A prescribed, forward-looking task for a specific player (e.g.
    'today: throwing program', 'today: arm care') -- assigned ahead of
    time by a coach or Athletic Trainer. Also tracks completion (was it
    actually done, and how did it go) -- this replaced the separate
    Training Sessions log, which duplicated planning already captured
    here. Reuses the SessionType lookup (Arm Care, Mobility, Conditioning,
    Lifting, Hitting Drills, Throwing, Plyos, General) so assignment
    types match logged session types exactly."""
    __tablename__ = "player_assignments"

    assignment_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    session_type_id = Column(Integer, ForeignKey("session_types.session_type_id"), nullable=False)
    routine_id = Column(Integer, ForeignKey("training_routines.routine_id"), nullable=True)  # optional: a specific saved routine from the library
    bullpen_type_id = Column(Integer, ForeignKey("bullpen_types.bullpen_type_id"), nullable=True)  # optional: for Type=Bullpen assignments, which kind of bullpen
    bullpen_script_id = Column(Integer, ForeignKey("bullpen_scripts.script_id"), nullable=True)  # optional: a specific pre-planned script for this bullpen assignment
    goal_id = Column(Integer, ForeignKey("idp_goals.goal_id"), nullable=True)  # optional: this assignment is prescribed toward a specific IDP goal
    scheduled_date = Column(Date, nullable=False)
    notes = Column(Text, nullable=True)
    assigned_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    completed = Column(Boolean, default=False, nullable=False)
    completed_notes = Column(Text, nullable=True)  # what actually happened, coach's note
    player_feedback = Column(Text, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player")
    session_type = relationship("SessionType")
    routine = relationship("TrainingRoutine")
    bullpen_type = relationship("BullpenType")
    bullpen_script = relationship("BullpenScript")
    goal = relationship("IDPGoal", back_populates="linked_assignments")
    assigned_by = relationship("User")


class ATAppointment(Base):
    """A scheduled appointment between a player and a specific Athletic
    Trainer -- real date + time, not just a note."""
    __tablename__ = "at_appointments"

    appointment_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    athletic_trainer_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    appointment_date = Column(Date, nullable=False)
    appointment_time = Column(String(10), nullable=True)  # simple "HH:MM" string, e.g. "14:30" -- avoids timezone complexity for MVP
    reason = Column(String(200), nullable=True)
    notes = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player")
    athletic_trainer = relationship("User", foreign_keys=[athletic_trainer_user_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])


# ---------------------------------------------------------------------------
# 6. FUTURE-MODULE STUBS
#    Table shells only -- no app logic wired to these for the Aug 17 MVP.
#    Purpose: reserve the schema so later builds don't require migrations
#    that touch MVP tables.
# ---------------------------------------------------------------------------

class TrainingRoutine(Base):
    """A named, reusable routine (e.g. 'Standard Post-Throw Recovery') a
    coach builds once and assigns to players repeatedly via
    PlayerAssignment, instead of retyping the same notes every time.
    Promoted out of stub status when Ryker asked for structured arm care
    routines with sets/reps."""
    __tablename__ = "training_routines"

    routine_id = Column(Integer, primary_key=True)
    session_type_id = Column(Integer, ForeignKey("session_types.session_type_id"), nullable=False)
    routine_name = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    session_type = relationship("SessionType")
    created_by = relationship("User")
    exercises = relationship("RoutineExercise", back_populates="routine", cascade="all, delete-orphan", order_by="RoutineExercise.display_order")


class RoutineExercise(Base):
    """One structured step within a TrainingRoutine (exercise name, sets,
    reps, optional notes)."""
    __tablename__ = "routine_exercises"

    exercise_id = Column(Integer, primary_key=True)
    routine_id = Column(Integer, ForeignKey("training_routines.routine_id"), nullable=False)
    exercise_name = Column(String(150), nullable=False)
    sets = Column(Integer, nullable=True)
    reps = Column(String(30), nullable=True)  # string, not int -- allows "10", "AMRAP", "30 sec", etc.
    notes = Column(Text, nullable=True)
    video_url = Column(String(500), nullable=True)  # optional demo clip for this specific exercise
    display_order = Column(Integer, default=0, nullable=False)

    routine = relationship("TrainingRoutine", back_populates="exercises")


class RecoveryTest(Base):
    """STUB -- future in-season Recovery module (repeated force-plate
    testing). Structure intentionally mirrors Assessment/AssessmentResult
    since the scope decision (full VALD panel vs. quick daily subset) is
    still open."""
    __tablename__ = "recovery_tests"

    recovery_test_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    test_date = Column(Date, default=date.today, nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Video(Base):
    """Video clips, optionally linked to a specific Assessment record --
    e.g. the exact pitch a Rapsodo entry came from, so the numbers and
    footage can be viewed side by side. Promoted out of stub status when
    Ryker asked for Rapsodo-data-to-video matching."""
    __tablename__ = "videos"

    video_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    assessment_id = Column(Integer, ForeignKey("assessments.assessment_id"), nullable=True)
    video_url = Column(String(500), nullable=True)
    description = Column(Text, nullable=True)
    recorded_date = Column(Date, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    # Dec 2026, clips imported from Google Drive (migrate_drive_video): the
    # bullpen session the clip belongs to, and the Drive file it came from.
    bullpen_id = Column(Integer, ForeignKey("bullpen_sessions.bullpen_id", ondelete="SET NULL"), nullable=True)
    drive_file_id = Column(String(100), nullable=True, unique=True)
    # Which pitch of the bullpen the clip shows (migrate_clip_labels). Labels
    # only -- a labeled clip is not a logged pitch and never counts as one.
    pitch_number = Column(Integer, nullable=True)
    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id", ondelete="SET NULL"), nullable=True)
    starred = Column(Boolean, default=False, server_default=sql_text("false"), nullable=False)  # worth coming back to (migrate_bullpen_feedback)

    player = relationship("Player")
    assessment = relationship("Assessment", back_populates="videos")
    pitch_type = relationship("PitchType")


class PitchBodyCompare(Base):
    """A pitcher's body on one pitch next to his main fastball, from the AWRE
    side camera (gbo-tracker project; loaded by scripts/import_body_compare).
    payload: {"lefty", "stats": {measure: {diff, q, status, n, games, agree}},
    "fb" / "alt": 37 frames x 17 joints x (x, y), tenths of an inch from the
    planted front foot, release = frame 30}. Staff only."""
    __tablename__ = "pitch_body_compare"
    __table_args__ = (UniqueConstraint("player_id", "pitch_type_id", name="uq_pitch_body_compare"),)

    pitch_body_compare_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=False)
    fastball_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=False)
    n_fastball = Column(Integer, nullable=False)
    n_pitch = Column(Integer, nullable=False)
    games = Column(Integer, nullable=False)
    first_date = Column(Date, nullable=False)
    last_date = Column(Date, nullable=False)
    payload = Column(JSON, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    pitch_type = relationship("PitchType", foreign_keys=[pitch_type_id])
    fastball_type = relationship("PitchType", foreign_keys=[fastball_type_id])


class BullpenFeedback(Base):
    """A note on one clip (video_id) or a whole bullpen (bullpen_id), from a
    pitching coach or the pitcher himself. Both can read every note here, so
    it's never a place for staff-only comments. Removed = active False."""
    __tablename__ = "bullpen_feedback"

    bullpen_feedback_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    bullpen_id = Column(Integer, ForeignKey("bullpen_sessions.bullpen_id", ondelete="CASCADE"), nullable=True)
    video_id = Column(Integer, ForeignKey("videos.video_id", ondelete="CASCADE"), nullable=True)
    author_user_id = Column(Integer, ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)
    note_text = Column(Text, nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    author = relationship("User")
    bullpen = relationship("BullpenSession")
    video = relationship("Video")


class BullpenReport(Base):
    """Whether a bullpen's report is finished (the pitcher can open it), and the
    coach's notes on it. The pitcher reads both notes. Numbers are worked out
    live in services/bullpen_report.py."""
    __tablename__ = "bullpen_reports"

    bullpen_id = Column(Integer, ForeignKey("bullpen_sessions.bullpen_id", ondelete="CASCADE"), primary_key=True)
    finished_at = Column(DateTime, nullable=True)
    finished_by_user_id = Column(Integer, ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)
    went_well = Column(Text, nullable=True)
    next_focus = Column(Text, nullable=True)
    notes_by_user_id = Column(Integer, ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class DriveVideoFile(Base):
    """One Google Drive video GBO has dealt with. status: imported /
    needs_review (no clear pitcher or date in the name) / ignored. Written by
    the drive-video-sync Edge Function and Video Import's review list."""
    __tablename__ = "drive_video_files"

    drive_file_id = Column(String(100), primary_key=True)
    file_name = Column(Text, nullable=False)
    folder_path = Column(Text, nullable=True)
    status = Column(String(20), nullable=False)
    reason = Column(Text, nullable=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="SET NULL"), nullable=True)
    recorded_date = Column(Date, nullable=True)
    video_id = Column(Integer, ForeignKey("videos.video_id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class DriveVideoSync(Base):
    """Single row (sync_id 1): when Drive was last checked and how it went."""
    __tablename__ = "drive_video_sync"

    sync_id = Column(Integer, primary_key=True)
    last_checked_at = Column(DateTime, nullable=True)
    ok = Column(Boolean, nullable=True)
    message = Column(Text, nullable=True)
    last_imported_at = Column(DateTime, nullable=True)


class Report(Base):
    """STUB -- future Reports module."""
    __tablename__ = "reports"

    report_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=True)
    report_title = Column(String(200), nullable=False)
    generated_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class ResearchProject(Base):
    """STUB -- future Research module (Master's research tracking)."""
    __tablename__ = "research_projects"

    research_project_id = Column(Integer, primary_key=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class ScoutingReport(Base):
    """STUB -- future Scouting / Game Operations module."""
    __tablename__ = "scouting_reports"

    scouting_report_id = Column(Integer, primary_key=True)
    opponent_name = Column(String(150), nullable=True)
    game_date = Column(Date, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class BullpenType(Base):
    """Lookup for bullpen session type. Replaced (migrate_rapsodo_bullpen.py)
    from the original 5 values (High Intent Velo, Pitch Design, Execution
    Focused, Touch and Feel, Short Box) with the Rapsodo Bullpen Analytics
    spec's 8-value list: Standard Bullpen, Pitch Design, Command, Velocity,
    Recovery, Live AB, Assessment, Other. Existing BullpenSession rows are
    remapped onto the closest new name by the same migration -- see that
    file for the exact old->new mapping and rationale."""
    __tablename__ = "bullpen_types"

    bullpen_type_id = Column(Integer, primary_key=True)
    type_name = Column(String(50), unique=True, nullable=False)
    display_order = Column(Integer, default=0, nullable=False)


class BullpenSession(Base):
    """One bullpen outing for a pitcher on a given date -- the tracking
    sheet header. Individual pitches live in BullpenPitch (manual zone-tap
    tracking, being phased out) or RapsodoPitch (Rapsodo-imported data,
    the primary path going forward) -- a session can have either or both,
    since a bullpen might be tracked live with no device, imported from
    Rapsodo with no live tap tracking, or (during the transition) both.

    source_assignment_id optionally links back to the PlayerAssignment
    that prescribed this bullpen (Type=Bullpen), so starting a session
    from that assignment carries over its date/type automatically, and
    the assignment can be marked completed once the bullpen is tracked.

    video_url is session-level video (Rapsodo Bullpen Analytics spec
    Section 16) -- the whole bullpen's footage, distinct from any
    pitch-level clips on BullpenPitch.video_url or the future
    pitch-level sync in BullpenPitchVideo."""
    __tablename__ = "bullpen_sessions"

    bullpen_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    bullpen_type_id = Column(Integer, ForeignKey("bullpen_types.bullpen_type_id"), nullable=False)
    source_assignment_id = Column(Integer, ForeignKey("player_assignments.assignment_id"), nullable=True)
    session_date = Column(Date, default=date.today, nullable=False)
    overall_notes = Column(Text, nullable=True)
    video_url = Column(String(500), nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player")
    bullpen_type = relationship("BullpenType")
    source_assignment = relationship("PlayerAssignment")
    created_by = relationship("User")
    pitches = relationship("BullpenPitch", back_populates="bullpen", cascade="all, delete-orphan", order_by="BullpenPitch.pitch_number")
    rapsodo_imports = relationship("RapsodoImport", back_populates="bullpen")
    rapsodo_pitches = relationship("RapsodoPitch", back_populates="bullpen", cascade="all, delete-orphan", order_by="RapsodoPitch.pitch_number")
    idp_goals = relationship("IDPGoal", back_populates="source_bullpen")
    command_pitches = relationship("CommandPitch", back_populates="bullpen", cascade="all, delete-orphan", order_by="CommandPitch.pitch_number")


class BullpenPitch(Base):
    """One pitch within a bullpen session. target_zone is entered live by
    the coach during the bullpen (manual 3x3 grid tap -- fast, no device
    needed in the moment). linked_assessment_id optionally points at the
    matching Rapsodo-imported pitch (once that CSV is imported after the
    session), from which the actual zone and hit/miss are computed from
    real Plate Height/Plate Side coordinates rather than a second manual
    entry."""
    __tablename__ = "bullpen_pitches"

    bullpen_pitch_id = Column(Integer, primary_key=True)
    bullpen_id = Column(Integer, ForeignKey("bullpen_sessions.bullpen_id"), nullable=False)
    pitch_number = Column(Integer, nullable=False)
    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)
    target_zone = Column(Integer, nullable=True)  # 1-9, catcher's-eye view: 1-2-3 top row, 4-5-6 middle, 7-8-9 bottom, left-to-right
    linked_assessment_id = Column(Integer, ForeignKey("assessments.assessment_id"), nullable=True)
    notes = Column(Text, nullable=True)
    video_url = Column(String(500), nullable=True)  # optional clip for this specific pitch (release/mechanics review) -- one per pitch, no multi-angle

    bullpen = relationship("BullpenSession", back_populates="pitches")
    pitch_type = relationship("PitchType")
    linked_assessment = relationship("Assessment")


class BullpenScript(Base):
    """A reusable, pre-planned bullpen sequence -- build once (e.g. "25-pitch
    Execution Ladder"), then load it when starting a real BullpenSession to
    pre-create the whole planned pitch sequence at once (Ryker's chosen
    workflow: script the whole thing upfront, link each pitch to Rapsodo
    after it's thrown, rather than picking each pitch live one at a time)."""
    __tablename__ = "bullpen_scripts"

    script_id = Column(Integer, primary_key=True)
    script_name = Column(String(150), nullable=False)
    bullpen_type_id = Column(Integer, ForeignKey("bullpen_types.bullpen_type_id"), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    bullpen_type = relationship("BullpenType")
    created_by = relationship("User")
    pitches = relationship("BullpenScriptPitch", back_populates="script", cascade="all, delete-orphan", order_by="BullpenScriptPitch.pitch_number")


class BullpenScriptPitch(Base):
    """One planned pitch within a BullpenScript -- pitch type + intended
    zone, in order. Copied into real BullpenPitch rows when the script is
    loaded to start an actual session."""
    __tablename__ = "bullpen_script_pitches"

    script_pitch_id = Column(Integer, primary_key=True)
    script_id = Column(Integer, ForeignKey("bullpen_scripts.script_id"), nullable=False)
    pitch_number = Column(Integer, nullable=False)
    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)
    target_zone = Column(Integer, nullable=True)  # 0 = Bury, 1-9 = in-zone grid, same convention as BullpenPitch
    notes = Column(Text, nullable=True)

    script = relationship("BullpenScript", back_populates="pitches")
    pitch_type = relationship("PitchType")


# ---------------------------------------------------------------------------
# RAPSODO BULLPEN ANALYTICS
#
# Rapsodo-native pitch storage, replacing the old pattern of importing
# pitches as Assessment/AssessmentResult rows (see pages/import_rapsodo.py --
# kept working for now, but no longer the destination for new imports).
# Three layers per the architecture review (GBO_Rapsodo_Module_Architecture_
# Review.md): raw (exactly as exported), derived (GBO-calculated, kept in
# separate columns so it's always clear what came from the device), and a
# raw_extra JSON catch-all for fields with no dedicated column yet.
#
# Column comments reference the actual CSV header text seen in the real
# export reviewed (a Rapsodo "Pitching" report) -- nothing here is a
# guessed/invented field name.
# ---------------------------------------------------------------------------

class RapsodoImport(Base):
    """One uploaded Rapsodo export file -- the audit/dedup log Section 21
    of the spec calls for. file_hash (sha256 of the raw file bytes) is the
    actual duplicate-import guard -- re-uploading the same file for the
    same player is rejected before anything is inserted, closing the known
    limitation flagged in the old import_rapsodo.py docstring ("re-
    importing the same file twice will create duplicates").

    Scoped to one player per import, matching the real export format
    reviewed (a single "Player ID:"/"Player Name:" header, no per-row
    player column) -- this is a per-pitcher, per-outing device export, not
    a multi-player team file."""
    __tablename__ = "rapsodo_imports"
    __table_args__ = (UniqueConstraint("player_id", "file_hash", name="uq_rapsodo_import_player_hash"),)

    import_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    bullpen_id = Column(Integer, ForeignKey("bullpen_sessions.bullpen_id"), nullable=True)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=True)  # set instead of bullpen_id when this file was imported against an intrasquad game outing rather than a bullpen session -- mutually exclusive with bullpen_id, never both set
    original_filename = Column(String(255), nullable=False)
    file_hash = Column(String(64), nullable=False)  # sha256 hex digest of the raw uploaded bytes
    uploaded_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    uploaded_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    row_count = Column(Integer, nullable=False)  # total data rows found in the file
    imported_row_count = Column(Integer, default=0, nullable=False)
    rejected_row_count = Column(Integer, default=0, nullable=False)
    status = Column(String(20), nullable=False)  # "success" / "partial" / "failed"
    error_summary = Column(Text, nullable=True)  # human-readable reasons for any rejected rows / failure

    player = relationship("Player")
    bullpen = relationship("BullpenSession", back_populates="rapsodo_imports")
    game = relationship("Game")
    uploaded_by = relationship("User")
    pitches = relationship("RapsodoPitch", back_populates="import_record")


class RapsodoPitch(Base):
    """One pitch from a Rapsodo bullpen export.

    pitch_number is chronological within the session, assigned by GBO from
    the parsed pitch Date/timestamp -- NOT copied from the file's own "No"
    column. The real export reviewed lists pitches most-recent-first (No=1
    had the latest timestamp, No=13 the earliest) -- using "No" directly
    would silently invert true throwing order everywhere it matters: the
    Pitch Number Range filter, the individual-pitch table, and (for a
    combined multi-session view) the chronological ordering by pitch_date.

    rapsodo_unique_id (CSV "Unique ID", e.g. "1502926@1786212209") plus the
    player_id unique constraint below is a second, DB-level dedup guard on
    top of RapsodoImport.file_hash.
    """
    __tablename__ = "rapsodo_pitches"
    __table_args__ = (UniqueConstraint("player_id", "rapsodo_unique_id", name="uq_rapsodo_pitch_player_unique_id"),)

    rapsodo_pitch_id = Column(Integer, primary_key=True)
    bullpen_id = Column(Integer, ForeignKey("bullpen_sessions.bullpen_id"), nullable=True)  # nullable Aug 2026: an intrasquad-game import (see RapsodoImport.game_id) has no bullpen session at all -- one or the other is set, matching the import it came from
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    import_id = Column(Integer, ForeignKey("rapsodo_imports.import_id"), nullable=False)
    pitch_number = Column(Integer, nullable=False)  # chronological within the session -- see docstring above
    game_pitch_id = Column(Integer, ForeignKey("game_pitches.game_pitch_id"), nullable=True)  # set once this reading has been matched to the specific live-charted pitch it came from (intrasquad-game imports only) -- see services/rapsodo_import.py's matching logic

    # --- Raw layer: exactly as imported, never overwritten by recalculation ---
    rapsodo_pitch_id_raw = Column(String(50), nullable=True)  # CSV "Pitch ID"
    rapsodo_unique_id = Column(String(100), nullable=True)  # CSV "Unique ID"
    pitch_date = Column(DateTime, nullable=True)  # parsed CSV "Date"
    raw_pitch_type = Column(String(50), nullable=True)  # CSV "Pitch Type", pre-normalization ("-" if Rapsodo couldn't classify it)
    is_strike = Column(Boolean, nullable=True)  # CSV "Is Strike" (Y/N)
    strike_zone_side = Column(Numeric(7, 3), nullable=True)  # CSV "Strike Zone Side", inches, zone-relative
    strike_zone_height = Column(Numeric(7, 3), nullable=True)  # CSV "Strike Zone Height", inches
    velocity = Column(Numeric(6, 2), nullable=True)  # CSV "Velocity", mph
    total_spin = Column(Numeric(7, 2), nullable=True)  # CSV "Total Spin", rpm
    true_spin = Column(Numeric(7, 2), nullable=True)  # CSV "True Spin (release)", rpm
    spin_efficiency = Column(Numeric(6, 2), nullable=True)  # CSV "Spin Efficiency (release)", %
    spin_direction_clock = Column(String(10), nullable=True)  # CSV "Spin Direction", clock format e.g. "12:18"
    spin_confidence = Column(Numeric(5, 3), nullable=True)  # CSV "Spin Confidence"
    vb_trajectory = Column(Numeric(6, 2), nullable=True)  # CSV "VB (trajectory)", in
    hb_trajectory = Column(Numeric(6, 2), nullable=True)  # CSV "HB (trajectory)", in
    ssw_vb = Column(Numeric(6, 2), nullable=True)  # CSV "SSW VB" -- seam-shifted-wake component, often blank
    ssw_hb = Column(Numeric(6, 2), nullable=True)  # CSV "SSW HB"
    vb_spin = Column(Numeric(6, 2), nullable=True)  # CSV "VB (spin)" -- spin-induced vertical break, in (this is what Section 7's Movement Chart / IVB uses)
    hb_spin = Column(Numeric(6, 2), nullable=True)  # CSV "HB (spin)" -- spin-induced horizontal break, in
    horizontal_angle = Column(Numeric(6, 2), nullable=True)  # CSV "Horizontal Angle" -- appears to be release-point launch angle, pending confirmation before trajectory-engine use (see architecture review)
    release_angle = Column(Numeric(6, 2), nullable=True)  # CSV "Release Angle" -- same caveat as above
    release_height = Column(Numeric(6, 3), nullable=True)  # CSV "Release Height", ft
    release_side = Column(Numeric(6, 3), nullable=True)  # CSV "Release Side", ft
    gyro_degree = Column(Numeric(6, 2), nullable=True)  # CSV "Gyro Degree (deg)"
    device_serial_number = Column(String(50), nullable=True)  # CSV "Device Serial Number"
    horizontal_approach_angle = Column(Numeric(6, 2), nullable=True)  # CSV "Horizontal Approach Angle" -- at plate crossing
    vertical_approach_angle = Column(Numeric(6, 2), nullable=True)  # CSV "Vertical Approach Angle"
    rapsodo_session_name = Column(String(150), nullable=True)  # CSV "Session Name" -- the device's own session label, NOT GBO's BullpenSession
    intent_type = Column(String(50), nullable=True)  # CSV "Intent Type" -- blank/"-" in every real export seen so far
    release_extension = Column(Numeric(6, 3), nullable=True)  # CSV "Release Extension (ft)"
    raw_extra = Column(JSON, nullable=True)  # catch-all: "No" (file row order), "SO - *" sensor-orientation fields, and any future unmapped column

    # --- Derived layer: GBO-calculated, kept separate from raw values ---
    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)  # normalized via pitch_type_config.py
    spin_axis_degrees = Column(Numeric(5, 1), nullable=True)  # converted from spin_direction_clock, see rapsodo_conventions.py
    plate_x_ft = Column(Numeric(6, 3), nullable=True)  # converted from strike_zone_side (GBO plate-center-at-0 convention, matches strike_zone.py)
    plate_z_ft = Column(Numeric(6, 3), nullable=True)  # converted from strike_zone_height (0 = ground)
    perceived_velocity = Column(Numeric(6, 2), nullable=True)  # extension-adjusted formula -- deferred indefinitely per Ryker's Phase 4 call (no agreed-on reference baseline), still NULL
    # deferred() Oct 2026 (Supabase egress fix): ~1.5 KB of JSON per pitch that every
    # RapsodoPitch query was shipping. Nothing reads it anymore -- Tunneling+, its
    # only consumer, was removed (Oct 2026) and new imports no longer fill it.
    trajectory_json = deferred(Column(JSON, nullable=True))  # gravity+drag flight-path model (pitch_trajectory.py), computed at import time. Originally shipped as a Phase 4 rendered chart, then removed per Ryker's call after reviewing it live -- "didn't read as useful" -- leaving this column briefly dormant (rows dated before the Sept 2026 restore may be NULL or hold values from that brief earlier window). RESTORED Sept 2026 as backend-only data for pitch-tunneling analytics (analytics/pitch_grading.py) -- see pitch_trajectory.py's docstring for the full history. No chart reads this; it's an analytics input only.

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    bullpen = relationship("BullpenSession", back_populates="rapsodo_pitches")
    player = relationship("Player")
    import_record = relationship("RapsodoImport", back_populates="pitches")
    pitch_type = relationship("PitchType")
    pitch_videos = relationship("BullpenPitchVideo", back_populates="pitch", cascade="all, delete-orphan")
    game_pitch = relationship("GamePitch")


class BullpenPitchVideo(Base):
    """Pitch-level video timestamp -- maps one RapsodoPitch to an offset
    into a bullpen video, so a player/coach can jump straight to that
    pitch's delivery (Rapsodo Bullpen Analytics spec Section 16's
    long-term architecture). Table created now (Phase 1) since it's purely
    additive with no dependency on anything undecided, but not wired into
    any UI until Phase 5 -- pitch-level sync needs its own scrubbing/
    tagging UI, not something to half-build alongside the importer."""
    __tablename__ = "bullpen_pitch_videos"

    bullpen_pitch_video_id = Column(Integer, primary_key=True)
    rapsodo_pitch_id = Column(Integer, ForeignKey("rapsodo_pitches.rapsodo_pitch_id"), nullable=False)
    video_url = Column(String(500), nullable=False)
    timestamp_seconds = Column(Numeric(8, 2), nullable=True)  # offset into the video where this pitch's delivery starts
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    pitch = relationship("RapsodoPitch", back_populates="pitch_videos")


class HitterSessionType(Base):
    """Lookup for hitter-tracking session type (Live ABs, Batting
    Practice, Intersquad, Scrimmage, Game)."""
    __tablename__ = "hitter_session_types"

    session_type_id = Column(Integer, primary_key=True)
    type_name = Column(String(50), unique=True, nullable=False)
    display_order = Column(Integer, default=0, nullable=False)


class HitterTrackingSession(Base):
    """A hitter-tracking session (BP round, live AB work, scrimmage
    at-bats) -- a grouping container. Unlike bullpens, the pitcher can
    vary swing to swing within one session (facing multiple live arms,
    or a BP arm plus some live look reps), so pitcher info lives on
    each individual HitterSwing, not on the session itself."""
    __tablename__ = "hitter_tracking_sessions"

    session_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)  # the hitter
    session_type_id = Column(Integer, ForeignKey("hitter_session_types.session_type_id"), nullable=False)
    session_date = Column(Date, default=date.today, nullable=False)
    label = Column(String(150), nullable=True)  # optional further detail, e.g. "Round 2" on top of the type
    overall_notes = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player", foreign_keys=[player_id])
    session_type = relationship("HitterSessionType")
    created_by = relationship("User")
    swings = relationship("HitterSwing", back_populates="session", cascade="all, delete-orphan", order_by="HitterSwing.swing_number")


class HitterSwing(Base):
    """One swing within a HitterTrackingSession -- pitch type, intended
    location (what the pitcher was aiming for) vs. pitch_zone (the
    ACTUAL location it ended up at -- both same 1-9 + 0=Bury convention
    as pitcher zone tracking, only set when linked to a roster pitcher,
    since intent only makes sense for our own guys), pitcher hand,
    optional link to a specific roster pitcher (so a pitcher's own
    execution-accuracy and "where hitters struggle against me" heatmaps
    can both be built from the same data), contact quality, and where
    the ball was hit."""
    __tablename__ = "hitter_swings"

    swing_id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("hitter_tracking_sessions.session_id"), nullable=False)
    swing_number = Column(Integer, nullable=False)
    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)
    intended_zone = Column(Integer, nullable=True)  # what the pitcher was aiming for -- only meaningful when pitcher_player_id is set (our own guy)
    pitch_zone = Column(Integer, nullable=True)  # 0 = Bury, 1-9 = in-zone grid -- where it ACTUALLY ended up, same convention as BullpenPitch
    pitcher_hand = Column(String(1), nullable=True)  # 'R' or 'L' -- always capturable even if the pitcher isn't a roster player (BP arm, machine, opponent)
    pitcher_player_id = Column(Integer, ForeignKey("players.player_id"), nullable=True)  # optional: only set if it's one of our own roster pitchers
    contact_quality = Column(String(20), nullable=True)  # "Barreled/Squared Up" / "Solid" / "Weak" / "Jammed" / "Off the End" / "Clipped" / "Miss"
    hit_location = Column(String(20), nullable=True)  # field spray direction -- not applicable for Miss
    notes = Column(Text, nullable=True)
    video_url = Column(String(500), nullable=True)  # optional clip for this specific swing -- one per swing, no multi-angle, same as BullpenPitch

    session = relationship("HitterTrackingSession", back_populates="swings")
    pitch_type = relationship("PitchType")
    pitcher_player = relationship("Player", foreign_keys=[pitcher_player_id])


class OpponentTeam(Base):
    """A reusable opponent team -- create once, select from a list for
    every future game against them instead of re-typing the name (and,
    once a roster is built out, picking real opposing players by name
    instead of just entering hand + batting order each time)."""
    __tablename__ = "opponent_teams"

    team_id = Column(Integer, primary_key=True)
    team_name = Column(String(150), unique=True, nullable=False)
    # Dec 2026, Ryker: team colors for the scouting-report pitcher figure (hex, e.g. "#006747").
    primary_color = Column(String(7), nullable=True)   # cap / socks / piping
    uniform_color = Column(String(7), nullable=True)   # jersey + pants; blank = road gray
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    created_by = relationship("User")
    roster = relationship("OpponentPlayer", back_populates="team", cascade="all, delete-orphan", order_by="OpponentPlayer.player_name")


class OpponentPlayer(Base):
    """One player on an opponent team's roster -- name, and whatever's
    known about them (jersey #, bats/throws, position). Optional --
    Game Tracking still works with just hand + batting order typed in
    if a team's roster isn't built out yet."""
    __tablename__ = "opponent_players"

    opponent_player_id = Column(Integer, primary_key=True)
    team_id = Column(Integer, ForeignKey("opponent_teams.team_id"), nullable=False)
    player_name = Column(String(150), nullable=False)
    jersey_number = Column(String(10), nullable=True)
    bats = Column(String(1), nullable=True)  # 'R' / 'L' / 'S' (switch)
    throws = Column(String(1), nullable=True)  # 'R' / 'L' -- relevant if this player pitches
    height_in = Column(Numeric(5, 2), nullable=True)  # Dec 2026: listed height, inches (sizes the report figure)
    position = Column(String(50), nullable=True)
    notes = Column(Text, nullable=True)

    team = relationship("OpponentTeam", back_populates="roster")


class Season(Base):
    """A season a Game belongs to (e.g. "Fall 2026", "Spring 2027") --
    lets fall/practice games stay separate from real spring regular-
    season stats once games are actually aggregated into a stats page.
    is_official distinguishes "counts toward real record" (spring
    regular season) from practice/exhibition play (fall ball,
    intrasquad scrimmages) -- created as needed by coaches, not a
    fixed pre-seeded list, since season names/dates are program-
    specific."""
    __tablename__ = "seasons"

    season_id = Column(Integer, primary_key=True)
    season_name = Column(String(100), unique=True, nullable=False)
    is_official = Column(Boolean, default=True, nullable=False)
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    created_by = relationship("User")
    games = relationship("Game", back_populates="season")


class Umpire(Base):
    """Home plate umpires (lookup table). SmartPark doesn't record who the
    plate umpire is, so it's picked per game -- feeds umpire scorecards
    and umpire-adjusted catcher framing (analytics/umpire_scorecard.py,
    analytics/catcher_framing.py). Table created by
    migrations/migrate_umpires.py."""
    __tablename__ = "umpires"

    umpire_id = Column(Integer, primary_key=True)
    full_name = Column(String(120), nullable=False, unique=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class Game(Base):
    """A tracked game -- opponent, date, home/away. Both our hitting
    (our batters facing the opposing pitcher) and our pitching (our
    pitcher facing the opposing batters) get tracked here, in the same
    GamePitch table -- see that model for how the two sides share one
    schema via is_our_team_batting rather than needing two separate
    tracking systems (same "one entry point" reasoning already applied
    to Hitter Tracking's intended-zone field).

    opponent_team_id links to a reusable OpponentTeam (create once,
    pick from a list for future games). opponent_name stays as a
    nullable legacy field -- games created before opponent teams
    existed still display correctly from it; new games use the team
    link instead.

    is_intrasquad: when True, the "opponent" side of every pitch in
    this game is actually one of OUR OWN roster players (Squad A vs
    Squad B), not an external opponent -- see GamePitch.
    opponent_our_player_id for how that's captured so both squads'
    stats stay attributed to real player profiles, not lost to a
    generic hand/order entry or a disconnected OpponentPlayer.

    season_id: which Season this game counts toward (e.g. "Fall 2026"
    vs "Spring 2027") -- keeps fall/practice stats separate from real
    spring regular-season stats once games get aggregated. Nullable
    for backward compatibility with games created before seasons
    existed.

    opponent_starting_pitcher_id: their starting pitcher, from the
    linked OpponentTeam's roster -- only meaningful for external games
    with a real OpponentTeam linked (not intrasquad, not a one-off
    typed name)."""
    __tablename__ = "games"

    game_id = Column(Integer, primary_key=True)
    season_id = Column(Integer, ForeignKey("seasons.season_id"), nullable=True)
    opponent_team_id = Column(Integer, ForeignKey("opponent_teams.team_id"), nullable=True)
    opponent_name = Column(String(150), nullable=True)
    is_intrasquad = Column(Boolean, default=False, nullable=False)
    game_date = Column(Date, default=date.today, nullable=False)
    is_home = Column(Boolean, nullable=True)  # True=home, False=away, None=unspecified (e.g. neutral site)
    # Two-squad intrasquad games only ('A' or 'B'): which squad is Away
    # (bats first, top of the inning -- matching real baseball; the
    # other squad is Home). NULL for every other game (external,
    # three-squad, or a two-squad intrasquad game created before this
    # column existed) -- game_tracking.py's _squad_display/
    # compute_current_state both treat NULL the same as 'A', matching
    # the fixed default this column replaces (Ryker, Sep 2026: first
    # asked for Home/Away labels, then caught that Home was batting
    # first when it should be Away, then asked to be able to pick which
    # squad is which instead of a fixed mapping). Settable when
    # creating the game, or later on Manage Game while status is still
    # "Scheduled" -- locked once the game starts, since pitches already
    # recorded encode the batting order this column would otherwise
    # silently contradict.
    intrasquad_away_squad = Column(String(1), nullable=True)
    our_score = Column(Integer, default=0, nullable=False)
    opponent_score = Column(Integer, default=0, nullable=False)
    status = Column(String(20), default="Scheduled", nullable=False)  # "Scheduled" / "In Progress" / "Paused" / "Final" / "Cancelled"
    starting_pitcher_id = Column(Integer, ForeignKey("players.player_id"), nullable=True)
    # Squad A's starting pitcher (starting_pitcher_id above) has always
    # been formally tracked -- Squad A's ongoing "who's pitching" is
    # derived from PitchingChange, falling back to this field (see
    # get_current_pitcher_id() in modules/game_tracking.py). Squad B
    # never had an equivalent: its pitcher was picked live, every
    # single plate appearance, with nothing saved. This column adds
    # just the STARTING pick for Squad B (mirroring starting_pitcher_id)
    # -- added via migrations/migrate_squad_b_starting_pitcher.py, not
    # backed by a parallel PitchingChange-style table, so Squad B still
    # has no formal "pitching change" history the way Squad A does.
    # Live tracking uses this as a smarter DEFAULT for the per-PA
    # opposing-pitcher picker (falling back further to whichever Squad B
    # pitcher most recently appeared in this game's pitches once any
    # have been recorded) -- always overridable, same as every other
    # auto-suggested default on this page.
    squad_b_starting_pitcher_id = Column(Integer, ForeignKey("players.player_id"), nullable=True)
    opponent_starting_pitcher_id = Column(Integer, ForeignKey("opponent_players.opponent_player_id"), nullable=True)
    # Three-team intrasquad mode (Sep 2026, Ryker: squads of 7-8 with a
    # lot of position players, three lineups rotating -- one team bats
    # while the other two share the field, then rotates). Deliberately
    # ADDITIVE, not a replacement for the existing Squad A vs Squad B
    # two-sided flow: every existing intrasquad game keeps using
    # is_our_team_batting's plain True/False alternation untouched
    # (see compute_current_state() in game_tracking.py), because at
    # any single pitch there is still only ever exactly one batting
    # team and one pitching team on record -- the third, waiting team
    # has zero footprint on a pitch row, especially since this app
    # doesn't track fielding stats at all. uses_three_squad_intrasquad
    # just unlocks a THIRD roster (Squad C, via GameLineupSlot's
    # already-arbitrary squad column) and a live "which team is up"
    # picker in place of the automatic two-way flip; GamePitch/
    # GameRunnerEvent.batting_squad ('A'/'B'/'C') records which of the
    # three that was, so the right one of three score totals gets
    # credited. False (the default) for every other game, including
    # ordinary two-squad intrasquad games, which are entirely
    # unaffected by this column's existence.
    uses_three_squad_intrasquad = Column(Boolean, default=False, nullable=False)
    # Squad C's running total, mirroring our_score/opponent_score --
    # only meaningful when uses_three_squad_intrasquad is True. Squad
    # A's total stays in our_score, Squad B's in opponent_score (same
    # columns two-squad games already use), so this is purely additive.
    squad_c_score = Column(Integer, default=0, nullable=False)
    # Squad C's starting pitcher pick, mirroring squad_b_starting_pitcher_id
    # -- same "smarter default, always overridable" role, no formal
    # PitchingChange-style history for Squad C either.
    squad_c_starting_pitcher_id = Column(Integer, ForeignKey("players.player_id"), nullable=True)
    notes = Column(Text, nullable=True)
    # Home plate umpire (nullable -- entered per game; added via
    # migrations/migrate_umpires.py).
    home_plate_umpire_id = Column(Integer, ForeignKey("umpires.umpire_id"), nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    created_by = relationship("User")
    home_plate_umpire = relationship("Umpire")
    season = relationship("Season", back_populates="games")
    opponent_team = relationship("OpponentTeam")
    lineup_slots = relationship("GameLineupSlot", back_populates="game", cascade="all, delete-orphan", order_by="GameLineupSlot.batting_order")
    starting_pitcher = relationship("Player", foreign_keys=[starting_pitcher_id])
    squad_b_starting_pitcher = relationship("Player", foreign_keys=[squad_b_starting_pitcher_id])
    squad_c_starting_pitcher = relationship("Player", foreign_keys=[squad_c_starting_pitcher_id])
    opponent_lineup_slots = relationship("OpponentLineupSlot", back_populates="game", cascade="all, delete-orphan", order_by="OpponentLineupSlot.batting_order")
    opponent_lineup_restarts = relationship("OpponentLineupRestart", back_populates="game", cascade="all, delete-orphan", order_by="OpponentLineupRestart.pitch_sequence_at_entry")
    position_switches = relationship("DefensivePositionSwitch", back_populates="game", cascade="all, delete-orphan", order_by="DefensivePositionSwitch.pitch_sequence_at_entry")
    opponent_starting_pitcher = relationship("OpponentPlayer", foreign_keys=[opponent_starting_pitcher_id])
    pitches = relationship("GamePitch", back_populates="game", cascade="all, delete-orphan", order_by="GamePitch.pitch_sequence")
    pitching_changes = relationship("PitchingChange", back_populates="game", cascade="all, delete-orphan", order_by="PitchingChange.pitch_sequence_at_entry")
    lineup_substitutions = relationship("LineupSubstitution", back_populates="game", cascade="all, delete-orphan", order_by="LineupSubstitution.pitch_sequence_at_entry")
    video_clips = relationship("GameVideoClip", back_populates="game", cascade="all, delete-orphan", order_by="GameVideoClip.uploaded_at")
    runner_events = relationship("GameRunnerEvent", back_populates="game", cascade="all, delete-orphan", order_by="GameRunnerEvent.pitch_sequence_after")
    forced_half_inning_ends = relationship("GameForcedHalfInningEnd", back_populates="game", cascade="all, delete-orphan", order_by="GameForcedHalfInningEnd.pitch_sequence_after")


class GameLineupSlot(Base):
    """One batting-order slot for a lineup in a given game -- who
    STARTED hitting where, and their starting defensive position.
    Pitching changes aren't tracked as a separate list in this first
    version -- who pitched is simply whatever's on the GamePitch
    records (pitcher_player_id), derived rather than pre-declared.

    squad: 'A' (default) or 'B'. For every external game this is always
    'A' -- the "OUR lineup" this table was originally built for. For
    intrasquad games (Squad A vs Squad B, both sides drawn from our own
    roster), the same table now also holds Squad B's batting order,
    distinguished by this column, so both squads get a real saved
    lineup instead of only Squad A having one and Squad B being picked
    ad hoc every at-bat. Squad B's PITCHING staff (starting
    pitcher/pitching changes) is intentionally NOT covered by this --
    that stays a per-at-bat pick, same as before this column existed.

    player_id/starting_position_id are this slot's ORIGINAL occupant --
    kept immutable once saved, same as PitchingChange never rewrites
    Game.starting_pitcher_id. Who's CURRENTLY in this slot (after any
    in-game substitutions) is derived, not stored here -- see
    LineupSubstitution below and game_tracking.py's
    get_current_slot_occupant_id()/get_current_slot_position_id(), the
    batting-side equivalent of get_current_pitcher_id() for pitching.

    batting_order can be renumbered in place when a new slot is
    inserted mid-order (game_tracking.py's _insert_lineup_slot_at --
    every existing slot at or after the insertion point shifts +1).
    This is safe: every foreign key that references a slot
    (LineupSubstitution.lineup_slot_id, GamePitch.batting_slot_id)
    points at lineup_slot_id, this row's stable primary key, never at
    the batting_order value -- so renumbering never invalidates a past
    pitch's or substitution's slot reference, it only changes what
    order number that slot currently displays as."""
    __tablename__ = "game_lineup_slots"

    lineup_slot_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=False)
    squad = Column(String(1), nullable=False, default="A")  # 'A' or 'B' -- see class docstring
    batting_order = Column(Integer, nullable=False)  # 1-9 (or more -- extra slots can be inserted anywhere mid-game, see class docstring)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    starting_position_id = Column(Integer, ForeignKey("positions.position_id"), nullable=True)

    game = relationship("Game", back_populates="lineup_slots")
    player = relationship("Player")
    starting_position = relationship("Position")
    substitutions = relationship("LineupSubstitution", back_populates="lineup_slot", cascade="all, delete-orphan", order_by="LineupSubstitution.pitch_sequence_at_entry")
    position_switches = relationship("DefensivePositionSwitch", back_populates="lineup_slot", cascade="all, delete-orphan",
                                     foreign_keys="DefensivePositionSwitch.lineup_slot_id", order_by="DefensivePositionSwitch.pitch_sequence_at_entry")


class OpponentLineupSlot(Base):
    """One batting-order slot for the OPPONENT's lineup in a given game
    -- mirrors GameLineupSlot, but for a real named player from their
    OpponentTeam roster instead of one of ours. Only meaningful for
    external games with a real OpponentTeam linked (not intrasquad,
    not a one-off typed opponent name, and not useful without a team
    roster built out). Optional -- Game Tracking still works with just
    hand + batting order typed in if this isn't set up for a given
    game, same as before this existed."""
    __tablename__ = "opponent_lineup_slots"

    opponent_lineup_slot_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=False)
    batting_order = Column(Integer, nullable=False)  # 1-9
    opponent_player_id = Column(Integer, ForeignKey("opponent_players.opponent_player_id"), nullable=False)
    starting_position_id = Column(Integer, ForeignKey("positions.position_id"), nullable=True)  # Dec 21 2026: their defensive position (spring 2027 on, required before the first pitch)

    game = relationship("Game", back_populates="opponent_lineup_slots")
    opponent_player = relationship("OpponentPlayer")
    # Oct 31 2026: mid-game substitutions into this spot (see OpponentLineupSubstitution).
    substitutions = relationship("OpponentLineupSubstitution", back_populates="slot", cascade="all, delete-orphan",
                                 order_by="OpponentLineupSubstitution.pitch_sequence_at_entry")
    position_switches = relationship("DefensivePositionSwitch", back_populates="opponent_lineup_slot", cascade="all, delete-orphan",
                                     foreign_keys="DefensivePositionSwitch.opponent_lineup_slot_id", order_by="DefensivePositionSwitch.pitch_sequence_at_entry")


class OpponentLineupSubstitution(Base):
    """Oct 31 2026 (Ryker, Crowder 18-inning day): the OPPONENT's version of
    LineupSubstitution -- a player entering one of their batting-order spots
    (OpponentLineupSlot) mid-game. Current occupant of a spot = the most
    recent row here for that spot (by pitch_sequence_at_entry, then
    created_at), else the spot's original OpponentLineupSlot.opponent_player_id.
    See game_tracking.get_current_opp_slot_occupant_id()."""
    __tablename__ = "opponent_lineup_substitutions"

    opponent_sub_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="CASCADE"), nullable=False, index=True)
    opponent_lineup_slot_id = Column(Integer, ForeignKey("opponent_lineup_slots.opponent_lineup_slot_id", ondelete="CASCADE"), nullable=False)
    opponent_player_id = Column(Integer, ForeignKey("opponent_players.opponent_player_id"), nullable=False)
    inning = Column(Integer, nullable=False)
    outs_at_entry = Column(Integer, nullable=False)
    pitch_sequence_at_entry = Column(Integer, nullable=False)  # same convention as LineupSubstitution
    new_position_id = Column(Integer, ForeignKey("positions.position_id"), nullable=True)  # Dec 21 2026: NULL = takes over the spot's current position
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    slot = relationship("OpponentLineupSlot", back_populates="substitutions")
    opponent_player = relationship("OpponentPlayer")


class OpponentLineupRestart(Base):
    """Oct 31 2026: the opponent went back to the TOP of their order (a new
    lineup mid-game) -- the next opponent batter after this anchor is their
    #1 spot, no matter who batted last. Anchored like every other in-game
    event (pitch_sequence_at_entry = last pitch recorded when it happened)."""
    __tablename__ = "opponent_lineup_restarts"

    restart_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="CASCADE"), nullable=False, index=True)
    pitch_sequence_at_entry = Column(Integer, nullable=False)
    inning = Column(Integer, nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    game = relationship("Game", back_populates="opponent_lineup_restarts")


class RunExpectancy(Base):
    """Lookup table for run expectancy by (outs, bases, count) -- 288
    states, keyed more finely than the standard 24-state RE24 matrix
    since it includes the count. Since Dec 15 2026 a D2-wide table built
    from 2026 play-by-play of 3,677 D2 games across 11 conferences
    (scripts/build_d2_run_env.py -> migrations/migrate_run_expectancy_d2wide.py;
    was MIAA 2023-2026). Same games as game_stats.WOBA_WEIGHTS.
    Used to compute RE Before/RE After/Run Value on each GamePitch."""
    __tablename__ = "run_expectancy"

    re_id = Column(Integer, primary_key=True)
    outs = Column(Integer, nullable=False)
    bases = Column(String(3), nullable=False)  # e.g. "010" = runner on 2nd only
    count = Column(String(3), nullable=False)  # e.g. "0-0", "3-2"
    re_value = Column(Numeric(6, 3), nullable=False)


class PitchingChange(Base):
    """A formal record of a pitcher entering a game -- who, and when
    (inning/outs/pitch sequence at entry). The "current pitcher" for
    live tracking is derived from the MOST RECENT PitchingChange for
    the game (falling back to Game.starting_pitcher_id if none exist
    yet) -- the coach doesn't re-select the pitcher every plate
    appearance, only when an actual change happens."""
    __tablename__ = "pitching_changes"

    pitching_change_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=False)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    inning = Column(Integer, nullable=False)
    outs_at_entry = Column(Integer, nullable=False)
    pitch_sequence_at_entry = Column(Integer, nullable=False)  # the game's overall pitch # at the moment this pitcher entered -- used to order changes
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    game = relationship("Game", back_populates="pitching_changes")
    player = relationship("Player")


class LineupSubstitution(Base):
    """A formal record of a player entering an EXISTING batting-order
    slot (GameLineupSlot), replacing whoever currently occupies it --
    who, and when (inning/outs/pitch sequence at entry). Analogous to
    PitchingChange above, but scoped to ONE lineup slot rather than the
    whole team, since batting has many simultaneous "current occupants"
    (one per batting-order slot) instead of a single pitcher role.

    The "current occupant" of a given slot is derived from the MOST
    RECENT LineupSubstitution for that slot (falling back to
    GameLineupSlot.player_id -- the slot's original starter -- if none
    exist yet), the exact same "most-recent-wins, fall back to the
    starting field" idea PitchingChange already uses -- see
    game_tracking.py's get_current_slot_occupant_id(), the batting-side
    equivalent of get_current_pitcher_id().

    Adding a brand-new slot that wasn't part of the original lineup
    (an "extra hitter" cycling into a scrimmage) is a DIFFERENT
    operation from this table -- see GameLineupSlot's docstring and
    game_tracking.py's _insert_lineup_slot_at(); this table only covers
    swapping who's IN an existing slot.

    new_position_id optionally records that the incoming player takes
    over a different defensive position than the slot's previous
    occupant, going forward. This is informational only -- who's
    nominally playing where -- and is NOT used for any fielding-stat
    attribution (putouts/assists/errors by fielder remain a separate,
    out-of-scope future phase; this app doesn't track those at all
    yet)."""
    __tablename__ = "lineup_substitutions"

    lineup_substitution_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=False)
    lineup_slot_id = Column(Integer, ForeignKey("game_lineup_slots.lineup_slot_id"), nullable=False)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    inning = Column(Integer, nullable=False)
    outs_at_entry = Column(Integer, nullable=False)
    pitch_sequence_at_entry = Column(Integer, nullable=False)  # overall game pitch # at entry -- orders changes within the slot, same convention as PitchingChange.pitch_sequence_at_entry
    new_position_id = Column(Integer, ForeignKey("positions.position_id"), nullable=True)  # NULL = position unchanged from whoever/whatever was there before
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    game = relationship("Game", back_populates="lineup_substitutions")
    lineup_slot = relationship("GameLineupSlot", back_populates="substitutions")
    player = relationship("Player")
    new_position = relationship("Position")


class DefensivePositionSwitch(Base):
    """Dec 21 2026 (Ryker): a player ALREADY in the game moves to a
    different defensive position with no substitution (e.g. the catcher
    moves to 1B). For either team: exactly one of lineup_slot_id (ours,
    any squad) or opponent_lineup_slot_id (theirs) is set. Anchored like
    every other in-game event: pitch_sequence_at_entry = the game's pitch
    count when it happened, so it applies to pitches AFTER that number.
    Together with the lineups and substitutions this gives who is at every
    position on every pitch -- see shiny_app/defense_positions.py."""
    __tablename__ = "defensive_position_switches"

    position_switch_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="CASCADE"), nullable=False, index=True)
    lineup_slot_id = Column(Integer, ForeignKey("game_lineup_slots.lineup_slot_id", ondelete="CASCADE"), nullable=True)
    opponent_lineup_slot_id = Column(Integer, ForeignKey("opponent_lineup_slots.opponent_lineup_slot_id", ondelete="CASCADE"), nullable=True)
    new_position_id = Column(Integer, ForeignKey("positions.position_id"), nullable=False)
    inning = Column(Integer, nullable=False)
    outs_at_entry = Column(Integer, nullable=False)
    pitch_sequence_at_entry = Column(Integer, nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    game = relationship("Game", back_populates="position_switches")
    lineup_slot = relationship("GameLineupSlot", back_populates="position_switches", foreign_keys=[lineup_slot_id])
    opponent_lineup_slot = relationship("OpponentLineupSlot", back_populates="position_switches", foreign_keys=[opponent_lineup_slot_id])
    new_position = relationship("Position")


class PlayerPitchArsenal(Base):
    """Which pitch types a given pitcher actually throws -- filters the
    pitch-type dropdown during live tracking to just their real
    arsenal. Optional: a pitcher with no arsenal configured yet still
    sees the full pitch type list (doesn't block data entry)."""
    __tablename__ = "player_pitch_arsenal"
    __table_args__ = (UniqueConstraint("player_id", "pitch_type_id", name="uq_player_pitch_arsenal"),)

    arsenal_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    is_primary = Column(Boolean, default=False, nullable=False)

    player = relationship("Player")
    pitch_type = relationship("PitchType")


class GamePitch(Base):
    """One pitch within a tracked game -- the fundamental unit, same as
    Ryker's own tracking sheet (one row per pitch). Covers BOTH sides
    of the ball via is_our_team_batting:
      - True: our_player_id is the BATTER (from our lineup), the
        opponent is the pitcher we don't have in our roster (hand only).
      - False: our_player_id is the PITCHER (ours), the opponent is the
        batter we don't have in our roster (hand + their batting order
        position only, matching Ryker's sheet's "Batting Order" column
        used for opponent lineup tracking when we're pitching).

    Base/out state (outs_before/after, bases_before/after as a simple
    3-char string like "010" matching Ryker's own sheet -- 1st/2nd/3rd,
    1=occupied) is entered by the coach per pitch, with sensible
    defaults suggested by the AB outcome but always overridable --
    deliberately not a fully automated rules engine (errors, odd
    advances, etc. are exactly the cases that need human judgment).

    Run Expectancy / Run Value are NOT computed in this first version
    -- deferred to the advanced-stats follow-up phase, once a standard
    RE24-style matrix is decided on."""
    __tablename__ = "game_pitches"

    game_pitch_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=False)
    pitch_sequence = Column(Integer, nullable=False)  # overall pitch # for the game, in order

    inning = Column(Integer, nullable=False)
    is_our_team_batting = Column(Boolean, nullable=False)

    our_player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)  # batter if is_our_team_batting, else pitcher
    opponent_hand = Column(String(1), nullable=True)  # 'R' / 'L' -- the OTHER side's hand (pitcher's hand if we're batting, batter's hand if we're pitching). Auto-filled if opponent_player_id is set and that player has a hand on file, but always independently editable.
    opponent_batting_order = Column(Integer, nullable=True)  # only meaningful when is_our_team_batting is False -- their lineup slot
    opponent_player_id = Column(Integer, ForeignKey("opponent_players.opponent_player_id"), nullable=True)  # optional: a specific named player from the opponent's roster, if their team roster is built out
    opponent_our_player_id = Column(Integer, ForeignKey("players.player_id"), nullable=True)  # intrasquad games only: the OTHER side is actually one of our own roster players (Squad A vs Squad B) -- keeps their stats attributed to their real profile instead of a generic hand/order entry
    # Which GameLineupSlot the batter currently occupies, at the moment
    # this pitch was recorded -- set only when a real batter (our
    # Squad A, or our Squad B in an intrasquad game) is at the plate;
    # NULL for pitches where we're pitching, and NULL when batting
    # against a genuine external opponent (their batters aren't backed
    # by a GameLineupSlot at all). Lets game_tracking.py's
    # suggest_next_our_batter/suggest_next_squad_b_batter look up "the
    # next slot after this one" directly, instead of re-matching by
    # player identity -- which stays robust even if a player is
    # substituted out and later re-enters the same slot. See
    # LineupSubstitution and _resolve_current_batting_slot().
    batting_slot_id = Column(Integer, ForeignKey("game_lineup_slots.lineup_slot_id"), nullable=True)
    # Three-team intrasquad mode only (Game.uses_three_squad_intrasquad)
    # -- 'A'/'B'/'C', which of the three squads was actually batting on
    # this pitch. is_our_team_batting still gets set too (True when the
    # named batting_squad's players are the ones in our_player_id,
    # False otherwise) so every existing query/report that reads that
    # boolean keeps working unchanged; batting_squad is purely additive,
    # letting _do_record_pitch credit the right one of THREE score
    # totals instead of just our_score/opponent_score. NULL for every
    # ordinary (non-three-squad) game.
    batting_squad = Column(String(1), nullable=True)

    pa_pitch_number = Column(Integer, nullable=True)  # pitch # within this specific plate appearance
    balls_before = Column(Integer, nullable=True)
    strikes_before = Column(Integer, nullable=True)
    outs_before = Column(Integer, nullable=True)
    bases_before = Column(String(3), nullable=True)  # e.g. "010" = runner on 2nd only

    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)
    intended_zone = Column(Integer, nullable=True)  # 0=Bury, 1-9 grid -- DERIVED from intended_plate_x/z below, kept so existing execution-accuracy calculations elsewhere in the app (game_stats.py, etc.) keep working unchanged
    pitch_zone = Column(Integer, nullable=True)  # actual location, same convention -- DERIVED from actual_plate_x/z below
    # Precise pitch location, replacing manual zone-button entry per
    # Ryker's architecture doc (click the exact spot instead of picking
    # a coarse 1-9 zone). Feet, matching Statcast/Trackman convention:
    # plate_x = 0 at the center of the plate, negative = 3B/left side as
    # drawn on the graphic; plate_z = 0 at the ground. intended_* is
    # only set when we're pitching (we don't know an opposing pitcher's
    # intent when we're batting). intended_zone/pitch_zone above are
    # auto-derived from these via strike_zone.derive_old_zone() at save
    # time -- never entered separately, so the two can't drift.
    actual_plate_x = Column(Numeric(5, 3), nullable=True)
    actual_plate_z = Column(Numeric(5, 3), nullable=True)
    # Where actual_plate_x/z came from: 'rapsodo' / 'smartpark' / 'video' /
    # 'manual' (NULL = unknown). Zone Whiff % counts only the season's
    # tracking system -- strike_zone.ZONE_SOURCE_BY_SEASON (Nov 2026).
    # migrations/migrate_location_source.py.
    location_source = Column(String(20), nullable=True)
    intended_plate_x = Column(Numeric(5, 3), nullable=True)
    intended_plate_z = Column(Numeric(5, 3), nullable=True)
    pitch_outcome = Column(String(30), nullable=True)  # "Ball" / "Called Strike" / "Swing and Miss" / "Foul" / "In Play" / "HBP"
    contact_quality = Column(String(20), nullable=True)  # "Barreled/Squared Up" / "Solid" / "Weak" / "Jammed" / "Off the End" / "Clipped" / "Miss" / "Bunt" -- same categories as Hitter Tracking, plus "Bunt" which is Game-Tracking-only (scored as weak contact in rate/score stats)
    # Only meaningful when pitch_outcome == "In Play". Swing/take itself
    # isn't a separate field -- it's already fully derivable from
    # pitch_outcome (Swing and Miss/Foul/In Play = swung; Ball/Called
    # Strike/HBP = didn't), so storing it again here would just be
    # redundant data that could drift out of sync. batted_ball_x/y are
    # raw field coordinates (see field_location.py) -- Pull/Straight/
    # Oppo is deliberately NOT computed/stored here, since that
    # classification depends on batter handedness (varies by scenario:
    # our batter, an intrasquad opponent, an external roster player, or
    # hand-only) and belongs in analysis code, not entry.
    batted_ball_type = Column(String(20), nullable=True)  # "Ground Ball" / "Line Drive" / "Fly Ball" / "Pop Up"
    # Dec 14 2026 (Ryker): measured batted ball from SmartPark. When exit_velo
    # is set, contact_quality holds the Statcast category and batted_ball_type
    # comes from launch angle (batted_ball.py); NULL = charted (clicked) ball.
    # migrations/migrate_measured_batted_ball.py
    exit_velo = Column(Numeric(5, 1), nullable=True)  # mph
    launch_angle = Column(Numeric(5, 1), nullable=True)  # deg
    batted_ball_x = Column(Numeric(6, 1), nullable=True)  # feet, right of the CF line
    batted_ball_y = Column(Numeric(6, 1), nullable=True)  # feet, from home plate toward the outfield

    # "Sword" -- broadcast slang for an ugly, off-balance checked swing
    # (per Ryker's definition). Not derivable from pitch_outcome/contact
    # quality -- it's a judgment call the coach makes live, so it's its
    # own flag rather than a computed value. Only meaningful on a pitch
    # that was actually swung at (Swing and Miss/Foul/In Play); left
    # False on takes.
    is_sword = Column(Boolean, default=False, nullable=False)
    # Oct 2026: False for a pitch clock violation or an intentional walk --
    # it moves the count / ends the at-bat but no pitch was thrown, so it
    # never counts toward pitch totals, strike % or pitch charts.
    # (migrations/migrate_non_pitch_events.py)
    is_pitch = Column(Boolean, default=True, server_default="true", nullable=False)

    ends_plate_appearance = Column(Boolean, default=False, nullable=False)
    ab_outcome = Column(String(30), nullable=True)  # only set when ends_plate_appearance -- "K", "K (Looking)", "BB", "1B", "2B", "3B", "HR", "HBP", "E", "FC", "Sac Bunt", "Sac Fly", "Groundout", "Flyout", "Lineout", etc.

    outs_after = Column(Integer, nullable=True)
    bases_after = Column(String(3), nullable=True)
    runs_scored_on_play = Column(Integer, default=0, nullable=False)
    # Of runs_scored_on_play, how many were UNEARNED -- manual per-play
    # tagging (Ryker's explicit call, Aug 31 2026, over trying to derive
    # this automatically: real earned-run scoring means reconstructing
    # the inning as if no error had happened, a genuine judgment call
    # even for human official scorers, not something derivable from
    # pitch-by-pitch data alone -- same "deliberately not a fully
    # automated rules engine" philosophy as this class's own docstring
    # above already states for base/out state). Defaults to 0, i.e. "all
    # earned" -- the common case -- and the coach bumps it up live only
    # when an error (ab_outcome == "E" on this or an earlier pitch of
    # the inning, a dropped third strike, etc.) caused a run that
    # wouldn't have scored on clean defense. Always <= runs_scored_on_play
    # (enforced at entry in game_tracking.py, not at the DB level).
    # earned_runs_on_play property below is the derived complement.
    unearned_runs_on_play = Column(Integer, default=0, nullable=False)

    # Run Expectancy / Run Value -- computed from RunExpectancy at save
    # time using Ryker's own table: re_before = lookup(outs_before,
    # bases_before, count_before). re_after = lookup(outs_after,
    # bases_after, "0-0") if this pitch ended the PA (0 if the inning
    # ended too), otherwise lookup(outs_before, bases_before, the new
    # count) since only the count changed. run_value = (re_after +
    # runs_scored_on_play) - re_before. Null if the state fell outside
    # the table (e.g. a count that doesn't appear in it).
    re_before = Column(Numeric(6, 3), nullable=True)
    re_after = Column(Numeric(6, 3), nullable=True)
    run_value = Column(Numeric(6, 3), nullable=True)

    notes = Column(Text, nullable=True)
    video_url = Column(String(500), nullable=True)  # optional clip for this specific pitch, same "pitch-videos" bucket

    game = relationship("Game", back_populates="pitches", foreign_keys=[game_id])
    our_player = relationship("Player", foreign_keys=[our_player_id])
    opponent_our_player = relationship("Player", foreign_keys=[opponent_our_player_id])
    pitch_type = relationship("PitchType")
    opponent_player = relationship("OpponentPlayer")
    batting_slot = relationship("GameLineupSlot", foreign_keys=[batting_slot_id])

    @property
    def earned_runs_on_play(self):
        """Derived complement of unearned_runs_on_play -- never stored
        separately so the two can't drift. Clamped at 0 as a defensive
        floor only (unearned_runs_on_play should never legitimately
        exceed runs_scored_on_play; game_tracking.py's entry form
        enforces that at save time)."""
        return max(0, (self.runs_scored_on_play or 0) - (self.unearned_runs_on_play or 0))


class GameRunnerEvent(Base):
    """A base-running event that happens BETWEEN two pitches to the same
    batter -- a stolen base, caught stealing, pickoff, wild pitch,
    passed ball, or balk (Aug 2026, Ryker: "we need to be able to put
    if a guy steals a base, gets picked off etc.").

    GamePitch.bases_before/outs_before only ever change on a pitch that
    ENDS the plate appearance (see game_tracking.py's result_fields_body
    -- the "Bases after" field only shows up then); compute_current_state()
    otherwise just carries outs_before/bases_before straight forward
    from the previous pitch. That left literally no way to record
    something that happens MID-plate-appearance -- a runner stealing
    second on ball two, say. This table is the fix: a small,
    separately-recorded event, ordered by pitch_sequence_after (the
    pitch_sequence of the last GamePitch actually recorded when this
    happened -- 0 if it happened before the game's first pitch), the
    same "small event table keyed by pitch_sequence_at_entry" pattern
    PitchingChange/LineupSubstitution already use in this exact file.
    compute_current_state() folds every event matching the current gap
    on top of the pitch-derived state, including rolling to the next
    half-inning if an event's out pushes the count to 3 -- see that
    function's docstring in game_tracking.py.

    from_base/to_base: 1/2/3 for a base, 4 for home (the runner scored).
    to_base is NULL when is_out is True (Caught Stealing/Picked Off --
    Wild Pitch/Passed Ball/Balk/Stolen Base/Defensive Indifference/
    Throwing Error always advance, never out). Throwing Error (added
    Sept 2026, Ryker: "like if a catcher throws it into center field
    and then he goes from second to third") covers any defensive
    misplay -- catcher, pitcher, or otherwise -- that lets a runner
    take an extra base with no out recorded; whether the run it later
    leads to counts as earned is tagged separately and manually via
    GamePitch.unearned_runs_on_play, same as any other error, since
    this event only records the base-state change itself.
    Runs scored via to_base == 4 are added to Game.our_score/
    opponent_score at the moment the event is recorded (mirroring how
    record_pitch() bumps the score for a live-ball run), NOT re-derived
    every render -- compute_current_state()'s fold-forward only touches
    bases/outs, never the score total.

    our_player_id/opponent_player_id: OPTIONAL identification of the
    runner -- same "always overridable, don't force a pick you don't
    have" philosophy as GamePitch.opponent_player_id. A coach can log
    "runner on 2nd stole 3rd" without naming who if the opponent roster
    isn't built out; both may be left NULL to just tag the base-state
    change itself. Deliberately NOT a fully automated rules engine (no
    attempt to track which specific player occupies which base across
    the whole game) -- same human-judgment principle GamePitch's own
    docstring states for base/out entry generally."""
    __tablename__ = "game_runner_events"

    runner_event_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=False)
    pitch_sequence_after = Column(Integer, nullable=False)  # the pitch_sequence of the last actual pitch recorded before this event; 0 if none yet this game
    is_our_team_batting = Column(Boolean, nullable=False)  # which side had the runner -- same convention as GamePitch.is_our_team_batting, stored (not just used transiently) so an undo can reverse a scored run against the right side's total without re-deriving it
    batting_squad = Column(String(1), nullable=True)  # three-team intrasquad mode only -- 'A'/'B'/'C', mirroring GamePitch.batting_squad, so a run scored via to_base==4 credits the right one of three score totals (and undo reverses the right one). NULL for every ordinary game.
    event_type = Column(String(30), nullable=False)  # "Stolen Base" / "Caught Stealing" / "Picked Off" / "Wild Pitch" / "Passed Ball" / "Balk" / "Defensive Indifference" / "Throwing Error"
    from_base = Column(Integer, nullable=False)  # 1, 2, or 3
    to_base = Column(Integer, nullable=True)  # 2, 3, or 4 (home) -- NULL when is_out
    is_out = Column(Boolean, default=False, nullable=False)
    our_player_id = Column(Integer, ForeignKey("players.player_id"), nullable=True)  # the runner, if a real Player (Squad A or intrasquad Squad B)
    opponent_player_id = Column(Integer, ForeignKey("opponent_players.opponent_player_id"), nullable=True)  # the runner, if a named external-opponent player
    notes = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    game = relationship("Game", back_populates="runner_events")
    our_player = relationship("Player")
    opponent_player = relationship("OpponentPlayer")
    created_by = relationship("User")


class GameForcedHalfInningEnd(Base):
    """A coach's manual override that ends the CURRENT half-inning right
    where it stands, regardless of the actual out count -- built for
    intrasquad pitch-count limits (Ryker, Sept 2026: "i also need the
    ability to end the inning during intrasquads even if 3 outs haven't
    been achieved because some innings may be ended due to pitch
    counts... i need to be able to click something that ends that
    inning where it was and moves on to the next", with a real example:
    Kurt Kassner's outing ended on a pitch count with runners on base,
    and the team just moved on to the next pitcher/lineup without
    recording the extra outs that would have been needed to end the
    half-inning normally).

    Anchored by pitch_sequence_after (the pitch_sequence of the last
    GamePitch actually recorded when this happened -- 0 if before the
    game's first pitch), the same convention PitchingChange/
    LineupSubstitution/GameRunnerEvent already use in this file.
    compute_current_state()/replay_game() (game_tracking.py) fold this
    in at that anchor the same way a runner event supplying the 3rd out
    already does: outs are forced to 3, bases reset to "000", inning
    increments, and is_our_team_batting flips -- regardless of what the
    real out count was.

    runs_scored: every runner left on base at the moment this fires
    gets swept home (Ryker: "if there are runners on base when the half
    inning ends those runs score and count towards era") -- always ALL
    runners on base at the anchor, computed once at creation time, not
    re-derived later. Added to Game.our_score/opponent_score/
    squad_c_score the same way GameRunnerEvent's to_base==4 already is
    (see replay_game()/the live "End half-inning now" handler), and
    ALSO counted as EARNED runs against credited_player_id for that
    pitcher's ERA (see game_stats.get_forced_half_inning_end_runs() and
    compute_pitching_line()'s extra_earned_runs parameter) -- these
    runs were never recorded on any GamePitch row (the half-inning
    ended before another pitch or PA-ending play could record them
    there), so they can't flow through runs_scored_on_play/
    earned_runs_on_play like a normal play's runs do; this table is
    their only record. Always treated as fully earned -- Ryker's own
    framing ("count towards era") didn't distinguish earned/unearned,
    unlike GamePitch.unearned_runs_on_play's manual per-play tagging.

    credited_player_id: the pitcher being charged -- always the Player
    who threw the anchor pitch (the GamePitch at pitch_sequence_after's
    own our_player_id), since this feature is scoped to intrasquad
    games only, where the pitcher being pulled for a pitch count is
    always one of our own roster players, never an OpponentPlayer.

    batting_squad: same three-squad-game meaning as GamePitch.
    batting_squad -- which score column runs_scored credits. NULL for
    an ordinary two-squad intrasquad game (falls back to
    is_our_team_batting, same 5-way branch every other scoring site in
    game_tracking.py already uses)."""
    __tablename__ = "game_forced_half_inning_ends"

    forced_end_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=False)
    pitch_sequence_after = Column(Integer, nullable=False)  # the pitch_sequence of the last actual pitch recorded before this fired; 0 if none yet this game
    inning = Column(Integer, nullable=False)  # the inning of the half being ended
    is_our_team_batting = Column(Boolean, nullable=False)  # which side was batting in the half being ended
    batting_squad = Column(String(1), nullable=True)  # three-team intrasquad mode only -- 'A'/'B'/'C', mirroring GamePitch.batting_squad. NULL for every ordinary game.
    runs_scored = Column(Integer, nullable=False, default=0)  # every runner on base at the anchor, swept home
    credited_player_id = Column(Integer, ForeignKey("players.player_id"), nullable=True)  # the pitcher charged with runs_scored for ERA purposes
    # True: the SAME side keeps pitching/batting after this fires (e.g. a
    # three-squad pitch-count rotation to a fresh lineup/pitcher -- the
    # ORIGINAL Kurt Kassner scenario this whole table was built for, Sept
    # 2026) -- is_our_team_batting is NOT flipped by replay_game/
    # compute_current_state when this is set; only outs/bases reset and
    # inning still advances. False (default -- every row created before
    # this field existed) is the original behavior: a genuine half-inning
    # end, the other side comes up next. Flipping unconditionally when the
    # same side actually continues corrupts which id column (our_player_id/
    # opponent_our_player_id) reads as "batter" vs. "pitcher" for every
    # pitch after the anchor, without the ids themselves being reassigned
    # -- see the game #14 incident this field was added to fix. Only
    # meaningful for uses_three_squad_intrasquad games.
    same_side_continues = Column(Boolean, nullable=False, default=False)
    notes = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    game = relationship("Game", back_populates="forced_half_inning_ends")
    credited_player = relationship("Player")
    created_by = relationship("User")


class CollegeSeasonStat(Base):
    """One college season from before (or outside) GBO's own charting --
    Nov 2026, Ryker: pull each player's previous seasons (Pitt State
    spring seasons, JUCO, other 4-years) from the schools' websites and
    show them as a College Career section on Player Profile. Fall ball
    stays GBO-charted only.

    side = "batting" or "pitching". For pitching rows h/r/bb/so/hr/hbp are
    ALLOWED. Every stat is nullable: many seasons were only published in
    part (a bio line, a news story), and a blank means "not published",
    never zero. college_career.py decides which rows are complete enough
    to count toward the career totals. ip_outs = innings x 3."""
    __tablename__ = "college_season_stats"
    __table_args__ = (UniqueConstraint("player_id", "side", "season_year", "school", name="uq_college_season_stat"),)

    college_season_stat_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False, index=True)
    side = Column(String(10), nullable=False)
    season_year = Column(Integer, nullable=False)
    school = Column(String(120), nullable=False)
    level = Column(String(20), nullable=True)  # NCAA D1/D2, NJCAA D1/D2/D3, NAIA, CCCAA, Other
    g = Column(Integer); gs = Column(Integer)
    ab = Column(Integer); r = Column(Integer); h = Column(Integer); doubles = Column(Integer); triples = Column(Integer)
    hr = Column(Integer); rbi = Column(Integer); bb = Column(Integer); hbp = Column(Integer); so = Column(Integer)
    gdp = Column(Integer); sf = Column(Integer); sh = Column(Integer); sb = Column(Integer); cs = Column(Integer); ibb = Column(Integer)
    w = Column(Integer); l = Column(Integer); cg = Column(Integer); sho = Column(Integer); sv = Column(Integer)
    ip_outs = Column(Integer); er = Column(Integer); wp = Column(Integer); bk = Column(Integer); bf = Column(Integer)
    source_url = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class RapsodoHistory(Base):
    """A Rapsodo pitch from before GBO's own imports (Nov 2026, Ryker:
    Career Development tab on Player Profile). Sources: "rapsodo_account"
    (Ryker's own Rapsodo Cloud history, Oct 2022 on) and "drive_fall_2025"
    (the fall 2025 intrasquad export in the team Drive, Raw Rapsodo.xlsx).

    Deliberately NOT in rapsodo_pitches: about 50 analytics read that table,
    several over every pitch a player has (ratings, pitch class, fastball
    shape, release comps), and old seasons would quietly move those numbers.
    Only career_development.py reads this table. Loaded by
    scripts/import_career_history.py, which skips any pitch already in
    rapsodo_pitches (same Rapsodo unique id).

    Same conventions as RapsodoPitch: release_side / hb are in Rapsodo's
    pitcher-body frame (+ = the pitcher's right), IVB = vb_spin, HB =
    hb_trajectory (analytics/bullpen_metrics.py). release_extension in feet
    (the Drive export was in meters and is converted on import)."""
    __tablename__ = "rapsodo_history"
    __table_args__ = (UniqueConstraint("player_id", "source", "source_uid", name="uq_rapsodo_history_source"),)

    rapsodo_history_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False, index=True)
    source = Column(String(40), nullable=False)
    source_uid = Column(String(100), nullable=False)  # Rapsodo "Unique ID" (player@epoch)
    pitch_date = Column(DateTime, nullable=False)  # local (Central) time
    session_key = Column(String(100), nullable=True)
    session_type = Column(String(40), nullable=True)  # Rapsodo session type (Live, High Intent, Rehab...)
    raw_pitch_type = Column(String(50), nullable=True)
    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)
    velocity = Column(Numeric(6, 2)); total_spin = Column(Numeric(7, 2)); true_spin = Column(Numeric(7, 2))
    spin_efficiency = Column(Numeric(6, 2)); spin_confidence = Column(Numeric(5, 3)); gyro_degree = Column(Numeric(6, 2))
    spin_axis_degrees = Column(Numeric(5, 1)); vb_spin = Column(Numeric(6, 2)); hb_trajectory = Column(Numeric(6, 2))
    release_height = Column(Numeric(6, 3)); release_side = Column(Numeric(6, 3)); release_extension = Column(Numeric(6, 3))
    is_strike = Column(Boolean, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player")
    pitch_type = relationship("PitchType")


class SeasonPitchSplit(Base):
    """Game numbers for one pitch type (or pitch_label "All pitches") over a
    term, from an outside source -- Nov 2026: spring 2026 from the staff
    game-tracking workbooks. runs_saved_per_100 is positive when good (the
    workbook's per-pitch RV is flipped on import)."""
    __tablename__ = "season_pitch_splits"
    __table_args__ = (UniqueConstraint("player_id", "term", "pitch_label", name="uq_season_pitch_split"),)

    season_pitch_split_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    term = Column(String(20), nullable=False)  # e.g. "Spring 2026"
    pitch_label = Column(String(30), nullable=False)
    pitches = Column(Integer, nullable=False)
    strike_pct = Column(Numeric(5, 1)); called_pct = Column(Numeric(5, 1)); swing_pct = Column(Numeric(5, 1))
    whiff_pct = Column(Numeric(5, 1)); csw_pct = Column(Numeric(5, 1)); putaway_pct = Column(Numeric(5, 1))
    gb_pct = Column(Numeric(5, 1)); runs_saved_per_100 = Column(Numeric(7, 2))
    oba = Column(Numeric(5, 3)); woba = Column(Numeric(5, 3)); hits = Column(Integer); hr = Column(Integer)
    source = Column(String(150), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player")


class SeasonPitchingLine(Base):
    """One pitcher's leaderboard line for a term from an outside source
    (Nov 2026: spring 2026 staff leaderboard). Feeds the staff comparison on
    Career Development -- staff only. runs_saved_per_100 positive = good."""
    __tablename__ = "season_pitching_lines"
    __table_args__ = (UniqueConstraint("player_id", "term", name="uq_season_pitching_line"),)

    season_pitching_line_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    term = Column(String(20), nullable=False)
    ip = Column(Numeric(6, 2)); pitches = Column(Integer)
    strike_pct = Column(Numeric(5, 1)); fps_pct = Column(Numeric(5, 1)); ea_pct = Column(Numeric(5, 1)); k_pct = Column(Numeric(5, 1))
    whiff_pct = Column(Numeric(5, 1)); csw_pct = Column(Numeric(5, 1)); dominance_pct = Column(Numeric(5, 1)); putaway_pct = Column(Numeric(5, 1))
    gb_pct = Column(Numeric(5, 1)); ld_pct = Column(Numeric(5, 1)); fb_pct = Column(Numeric(5, 1))
    oba = Column(Numeric(5, 3)); woba = Column(Numeric(5, 3)); runs_saved_per_100 = Column(Numeric(7, 2))
    era = Column(Numeric(6, 2)); fip = Column(Numeric(6, 2)); whip = Column(Numeric(5, 2)); siera = Column(Numeric(6, 2))
    source = Column(String(150), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player")


class GamePlayRunScorer(Base):
    """Who scored on a PA-ending play, as confirmed (or fixed) by the coach
    in Game Tracking (Nov 2026, Ryker: track runs scored). One row per run,
    slot 1..runs_scored_on_play. Optional -- with no rows, run_scorers.py
    infers the scorers from the base/runner data, and rows whose count no
    longer matches the play's runs_scored_on_play are ignored the same way.
    Both ids NULL = a run whose scorer is unknown."""
    __tablename__ = "game_play_run_scorers"

    run_scorer_id = Column(Integer, primary_key=True)
    game_pitch_id = Column(Integer, ForeignKey("game_pitches.game_pitch_id", ondelete="CASCADE"), nullable=False, index=True)
    slot = Column(Integer, nullable=False)
    our_player_id = Column(Integer, ForeignKey("players.player_id", ondelete="SET NULL"), nullable=True)
    opponent_player_id = Column(Integer, ForeignKey("opponent_players.opponent_player_id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class GameVideoClip(Base):
    """One uploaded video clip for a game -- "upload now, match to the
    actual pitch later" (same pattern already proven on Video Review's
    pitcher bulk-upload against the Assessment/Video tables). Kept as
    its own table rather than writing straight to GamePitch.video_url
    on upload, so an uploaded-but-not-yet-matched clip has somewhere
    to live and survives across sessions until someone matches it --
    matching just copies this row's video_url onto the chosen
    GamePitch and sets matched_game_pitch_id, so GamePitch.video_url
    stays the one source of truth every other page/report reads from.

    Reuses the same "pitch-videos" Storage bucket as everywhere else
    video is uploaded in GBO -- no new bucket needed."""
    __tablename__ = "game_video_clips"

    game_video_clip_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=False)
    video_url = Column(String(500), nullable=False)
    original_filename = Column(String(255), nullable=True)
    uploaded_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    matched_game_pitch_id = Column(Integer, ForeignKey("game_pitches.game_pitch_id"), nullable=True)

    game = relationship("Game", back_populates="video_clips")
    matched_game_pitch = relationship("GamePitch")


# ---------------------------------------------------------------------------
# INTENDED LOCATION & COMMAND TRACKER
#
# GBO's own command-tracking system (inspired by, but not a copy of, any
# third-party intended-zone tracker) -- captures where a pitcher/catcher/
# coach INTENDED a pitch to go alongside where it ACTUALLY crossed the
# plate, as continuous coordinates, so command (intent vs. execution) can
# be measured directly instead of inferred from strike% or a coarse 1-9
# zone. See the architecture doc agreed with Ryker (Aug 2026) for the
# full spec and phased rollout; this is the Phase 1 (MVP) schema only --
# Phase 2 adds no new columns (trend/heatmap/ellipse views are all
# computed from what's already here), Phase 3 (automated Rapsodo
# matching, game-tracking integration) is expected to need further
# additions and is deliberately not designed yet.
#
# Deliberately reuses BullpenSession as the session container (Command
# Tracker sessions are bullpens -- BullpenType already has a "Command"
# value) rather than introducing a second, competing Session table.
# CommandPitch is a NEW table rather than an extension of BullpenPitch:
# BullpenPitch.target_zone is the older, coarse 1-9-zone manual-tracking
# design already noted elsewhere in this file as being phased out in
# favor of continuous coordinates -- bolting continuous x/z onto it would
# extend a table on its way out rather than replace it cleanly. The two
# tables coexist for now; a bullpen session can have BullpenPitch rows,
# RapsodoPitch rows, and/or CommandPitch rows depending on which
# tracking workflows were used on it.
# ---------------------------------------------------------------------------

class CommandPitch(Base):
    """One tracked pitch in the Command Tracker -- intended location vs.
    actual location, plus GBO-derived command metrics computed at save
    time from those two points.

    Coordinates (intended_x/z, actual_x/z) are stored in FEET, matching
    the plate_x/plate_z convention already used everywhere else in GBO
    (strike_zone.py, GamePitch.intended_plate_x/z and actual_plate_x/z):
    x = 0 at the center of the plate, z = 0 at the ground. This is
    deliberately the SAME convention as GamePitch's coordinates (not a
    second, competing one) so a future Phase 3 game-tracking integration
    doesn't need any unit translation, and so a future automated Rapsodo
    actual-location match (Phase 3, see rapsodo_conventions.py's existing
    inches->feet conversion) can populate actual_x/z directly.

    intended_x/z are blank for a pitch thrown with no call (Jan 2027:
    bullpens logged without Rapsodo, where only velo may be recorded).
    spot_score is the 0/1/2 score given by eye (services/bullpen_log.py);
    a pitch has either a spot_score or an actual_x/z, not both. With a
    spot_score, miss_direction is what the person picked, and the inch
    columns stay blank.
    actual_x/z are nullable: Phase 1 enters them manually right after
    intended (see the Command Tracker module's fast-entry workflow), but
    the column allows a pitch to be logged with intent only and its
    actual location filled in later -- the same shape a future automated
    Rapsodo match (Phase 3) will need, without a schema change then.

    horizontal_miss/vertical_miss/miss_distance are stored already
    converted to INCHES (not feet) -- every consumer of these three
    columns (the session scorecard, command-by-pitch-type table, miss-
    bias/miss-direction-distribution reports) only ever wants the inches
    value coaches actually read ("Miss: 4.2 inches"), so the conversion
    happens once at save time rather than at every read site. See
    command_config.py for the target-radius thresholds these and the
    three within_*_target flags are classified against, and
    analytics/command_metrics.py for the actual calculation (miss
    distance, direction -- handedness-aware per Player.throws --  and
    classification), which is intentionally kept separate from this
    model so the math has exactly one implementation.

    source distinguishes how actual_x/z was populated: "manual" (Phase 1,
    a coach/tracker clicked it in) vs. the Phase 3 reserved values
    "rapsodo" / "trackman" / "game_tracking" for future automated
    matching -- external_pitch_id is the corresponding foreign system's
    pitch identifier (e.g. a future match to rapsodo_pitches via its
    rapsodo_unique_id), left NULL for manual entries."""
    __tablename__ = "command_pitches"

    command_pitch_id = Column(Integer, primary_key=True)
    bullpen_id = Column(Integer, ForeignKey("bullpen_sessions.bullpen_id"), nullable=False)
    pitch_number = Column(Integer, nullable=False)  # sequential within the session, same convention as BullpenPitch.pitch_number
    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)
    batter_side = Column(String(1), nullable=True)  # 'R' or 'L' -- who the pitch was aimed against, if simulated/specified; optional in Phase 1
    balls = Column(Integer, nullable=True)  # count context at the time of the pitch, optional in Phase 1
    strikes = Column(Integer, nullable=True)

    intended_x = Column(Numeric(5, 3), nullable=True)  # feet, plate-center-at-0 -- see class docstring for convention
    intended_z = Column(Numeric(5, 3), nullable=True)  # feet, ground-at-0
    actual_x = Column(Numeric(5, 3), nullable=True)
    actual_z = Column(Numeric(5, 3), nullable=True)

    # Derived at save time by analytics/command_metrics.py -- never
    # entered directly, so these can't drift from intended/actual above.
    # Inches, not feet -- see class docstring.
    horizontal_miss = Column(Numeric(6, 2), nullable=True)  # actual_x - intended_x, converted to inches (sign preserved -- see command_metrics for the handedness-aware arm-side/glove-side interpretation)
    vertical_miss = Column(Numeric(6, 2), nullable=True)  # actual_z - intended_z, converted to inches (positive = high)
    miss_distance = Column(Numeric(6, 2), nullable=True)  # Euclidean distance, inches
    miss_direction = Column(String(30), nullable=True)  # e.g. "High Arm Side" -- handedness-aware, see command_metrics.classify_miss_direction

    # Target-radius classification against command_config.py's configured
    # thresholds -- nested (Precision inside Command inside Competitive),
    # all three NULL until actual_x/z (and therefore miss_distance) exist.
    within_precision_target = Column(Boolean, nullable=True)
    within_command_target = Column(Boolean, nullable=True)
    within_competitive_target = Column(Boolean, nullable=True)

    pitch_result = Column(String(30), nullable=True)  # e.g. "Ball" / "Strike" / "In Play" -- free-standing outcome, deliberately NOT used as a command metric (see architecture doc's Section 38 principle: command is intent-vs-actual location, not strike/ball)
    velocity = Column(Numeric(6, 2), nullable=True)  # mph, optional for manual tracking

    spot_score = Column(SmallInteger, nullable=True)  # 0 not close, 1 close, 2 hit the spot
    logged_by_user_id = Column(Integer, ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)

    source = Column(String(20), default="manual", nullable=False)  # "manual" (Phase 1) / "rapsodo" / "trackman" / "game_tracking" (Phase 3, reserved)
    external_pitch_id = Column(String(100), nullable=True)  # foreign system's pitch identifier once Phase 3 automated matching exists; NULL for manual entries

    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    bullpen = relationship("BullpenSession", back_populates="command_pitches")
    pitch_type = relationship("PitchType")


class PitchTypeChange(Base):
    """One pitch relabeled through the Fastball Shape Check (Oct 2026,
    Ryker: "if it fits the other type then we can switch it") -- an
    audit/undo log, one row per switched Rapsodo reading. A switch
    updates RapsodoPitch.pitch_type_id AND (when matched) the linked
    GamePitch.pitch_type_id, so both previous values are kept here for
    Undo. Both FKs are ON DELETE SET NULL (see
    migrations/migrate_pitch_type_changes.py) so this log can never block
    deleting a game, a pitch, or a Rapsodo import -- the FK-blocks-delete
    bug class already hit twice in Sept 2026.

    undone_at: set when a coach undoes the switch (row kept for history,
    never deleted)."""
    __tablename__ = "pitch_type_changes"

    pitch_type_change_id = Column(Integer, primary_key=True)
    rapsodo_pitch_id = Column(Integer, ForeignKey("rapsodo_pitches.rapsodo_pitch_id", ondelete="SET NULL"), nullable=True)
    game_pitch_id = Column(Integer, ForeignKey("game_pitches.game_pitch_id", ondelete="SET NULL"), nullable=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=True)
    from_rapsodo_pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)
    from_game_pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)
    to_pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=False)
    source = Column(String(30), nullable=False, default="shape_check")
    reason = Column(Text, nullable=True)
    changed_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    changed_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    undone_at = Column(DateTime, nullable=True)


class PlayerReportNote(Base):
    """Coach's saved focus points for one Pitcher Meeting Report (Oct
    2026, Ryker: "typed and saved" coach notes that print on the sheet).
    One row per (player, report kind, game or season): kind "game" uses
    game_id, kind "season" uses season_id. Uniqueness is enforced in the
    module (save = update-or-insert), since a plain UNIQUE wouldn't catch
    the NULL side of each pair in Postgres. Both FKs ON DELETE CASCADE --
    notes about a deleted game/season go with it and never block the
    delete (see migrations/migrate_player_report_notes.py)."""
    __tablename__ = "player_report_notes"

    note_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    report_kind = Column(String(10), nullable=False)  # "game" / "season"
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="CASCADE"), nullable=True)
    season_id = Column(Integer, ForeignKey("seasons.season_id", ondelete="CASCADE"), nullable=True)
    notes = Column(Text, nullable=True)
    updated_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class ExitReport(Base):
    """Fall exit meeting plan (Oct 2026, Ryker: a deep-dive report coaches
    go through with each player, ending in what he works on before the
    season). One row per (player, season). priorities = the coach-edited
    top 3: [{"title", "why", "measure" ("g:<GAME_METRICS key>" /
    "t:<test name>" / ""), "target", "retest" (ISO date), "drills",
    "goal_id"}] -- goal_id is the IDP goal that priority created, so
    re-saving updates it instead of making a duplicate. status "draft"
    until a coach saves the plan; players only see it once "saved".
    (python3 -m migrations.migrate_exit_reports)"""
    __tablename__ = "exit_reports"
    __table_args__ = (UniqueConstraint("player_id", "season_id", name="uq_exit_reports_player_season"),)

    exit_report_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    season_id = Column(Integer, ForeignKey("seasons.season_id", ondelete="CASCADE"), nullable=False)
    status = Column(String(12), default="draft", nullable=False)
    priorities = Column(JSON, nullable=True)
    coach_notes = Column(Text, nullable=True)
    met_on = Column(Date, nullable=True)
    saved_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    saved_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class ResearchFBOutcome(Base):
    """Study fastball outcomes for one pitcher and season, as computed for
    the research study and imported from the testing workbook's
    FB VELO&SPIN tab (Oct 2026, Ryker: the study uses these numbers --
    games only, spin confidence 0.8+ -- rather than GBO recomputing them).
    analytics/research_analysis.py prefers these over its own Rapsodo
    numbers when a row exists. One row per (player, season_label).
    (python3 -m migrations.migrate_study_workbook)"""
    __tablename__ = "research_fb_outcomes"
    __table_args__ = (UniqueConstraint("player_id", "season_label", name="uq_research_fb_player_season"),)

    outcome_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    season_label = Column(String(20), nullable=False)
    test_date = Column(Date, nullable=True)
    avg_velo = Column(Numeric(6, 2), nullable=True)
    peak_velo = Column(Numeric(6, 2), nullable=True)
    avg_spin = Column(Numeric(7, 1), nullable=True)
    peak_spin = Column(Numeric(7, 1), nullable=True)
    n_pitches = Column(Integer, nullable=True)
    note = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class ArsenalTarget(Base):
    """A coach's override of one pitch's target shape on the Arsenal Plan
    (Oct 2026, Ryker: REAPER-style recommender -- "a coach can override
    any target"). One row per (player, pitch family); when present it's
    used instead of the rule-based target from analytics/arsenal_plan.py.
    Shape is in the pitcher's own frame: ivb = induced vertical break
    (in), run = + toward his ARM side (in), velo = mph (optional)."""
    __tablename__ = "arsenal_targets"
    __table_args__ = (UniqueConstraint("player_id", "family", name="uq_arsenal_target_player_family"),)

    target_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    family = Column(String(20), nullable=False)  # changeup / slider / sweeper / curveball / cutter / sinker / four_seam
    velo = Column(Numeric(5, 1), nullable=True)
    ivb = Column(Numeric(5, 1), nullable=False)
    run = Column(Numeric(5, 1), nullable=False)
    note = Column(Text, nullable=True)
    updated_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class BodyCompTarget(Base):
    """Team-wide Body Comp target for one measure (Oct 2026, Ryker:
    "percentiles doesn't necessarily make sense" for body comp). Feeds the
    PROPOSED target score (value / target, capped at 100) staff see next to
    the official value / team max score; with no row, bucket_system falls
    back to the roster median. One row
    per test_name (Body Weight, Skeletal Muscle Mass)."""
    __tablename__ = "body_comp_targets"

    target_id = Column(Integer, primary_key=True)
    test_name = Column(String(100), nullable=False, unique=True)
    target_value = Column(Numeric(7, 2), nullable=False)
    updated_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class PitchCard(Base):
    """A saved pre-game Pitch Calling Card for one pitcher in one game (Oct
    2026, Ryker -- analytics/pitch_card.py). data = the card JSON (rows of
    hitters x count groups of Level-Pitch-Zone codes, plus generic vs
    RHH/LHH), including any coach edits; the post-game Card vs Calls
    report compares charted calls to it."""
    __tablename__ = "pitch_cards"
    __table_args__ = (UniqueConstraint("game_id", "pitcher_id", name="uq_pitch_card_game_pitcher"),)

    card_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="CASCADE"), nullable=False)
    pitcher_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    data = Column(JSON, nullable=False)
    updated_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class WeeklyReportNote(Base):
    """Coach's optional note on a pitcher's Weekly Progress Report (Oct
    2026). week_start = the Monday of the week the report covers. Goes
    out with Monday's report either way (Ryker's call)."""
    __tablename__ = "weekly_report_notes"
    __table_args__ = (UniqueConstraint("player_id", "week_start", name="uq_weekly_note_player_week"),)

    note_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    week_start = Column(Date, nullable=False)
    note = Column(Text, nullable=True)
    updated_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class WeeklyReportSend(Base):
    """One row per weekly-report email attempt (scripts/send_weekly_reports.py)
    -- so a re-run never double-sends, and staff can see who got theirs."""
    __tablename__ = "weekly_report_sends"
    __table_args__ = (UniqueConstraint("player_id", "week_start", name="uq_weekly_send_player_week"),)

    send_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    week_start = Column(Date, nullable=False)
    email = Column(String(150), nullable=True)
    status = Column(String(20), nullable=False)  # "sent" / "failed" / "no_email"
    detail = Column(Text, nullable=True)
    sent_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class PitcherAvailability(Base):
    """Arm Care & Availability board entries (Oct 2026, Ryker approved; staff
    only). Two kinds:
      kind="status": a coach override -- status "Available" / "Limited" /
                     "Hold", start_date..end_date (end NULL = until cleared).
                     Always wins over the automatic rest/workload status.
      kind="plan":   a planned outing -- plan_type "Start" / "Relief" /
                     "Bullpen" on planned_date; the board warns if he won't
                     be rested by then.
    cleared=True keeps history instead of deleting."""
    __tablename__ = "pitcher_availability"

    availability_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(10), nullable=False)          # "status" / "plan"
    status = Column(String(12), nullable=True)         # Available / Limited / Hold
    plan_type = Column(String(12), nullable=True)      # Start / Relief / Bullpen
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    planned_date = Column(Date, nullable=True)
    note = Column(Text, nullable=True)
    cleared = Column(Boolean, default=False, nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class TeamReportSend(Base):
    """One row per Team Game Report email attempt (Oct 2026,
    scripts/send_team_game_reports.py) -- one per (game, coach), so the
    hourly job never double-sends."""
    __tablename__ = "team_report_sends"
    __table_args__ = (UniqueConstraint("game_id", "user_id", name="uq_team_report_send_game_user"),)

    send_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False)
    email = Column(String(150), nullable=True)
    status = Column(String(20), nullable=False)  # "sent" / "failed"
    detail = Column(Text, nullable=True)
    sent_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class AdvanceReport(Base):
    """An advance scouting report for a series vs one opponent (Oct 2026).
    Numbers are computed live from our charting (analytics/
    advance_scouting.py); this row holds only what coaches decide: the
    title/date, each of their pitchers' expected role (roles JSON,
    {opponent_player_id: "Fri"/"Closer"/...}), the edited series plan,
    and whether hitters can see it (published). Per-pitcher scouting
    notes live on OpponentPlayer.notes so they carry across reports."""
    __tablename__ = "advance_reports"

    report_id = Column(Integer, primary_key=True)
    opponent_team_id = Column(Integer, ForeignKey("opponent_teams.team_id", ondelete="CASCADE"), nullable=False)
    title = Column(String(200), nullable=False)
    series_date = Column(Date, nullable=True)
    roles = Column(JSON, nullable=True)
    plan_text = Column(Text, nullable=True)
    # Oct 2026: coach-edited one-line plans, {"p:<opponent_player_id>": "...",
    # "h:<opponent_player_id>": "..."} (their pitchers / their hitters).
    # migrations.migrate_advance_lines adds the column.
    lines = Column(JSON, nullable=True)
    published = Column(Boolean, default=False, nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    opponent_team = relationship("OpponentTeam")


class GameBoxScore(Base):
    """Official box score line typed in by staff (Oct 2026, Ryker: "type
    it"), one row per game. Data Health compares it to what the charting
    adds up to, so a missed pitch / wrong result shows up right away.
    Box-score convention: each side's E = errors that side COMMITTED in
    the field; BB / K = that side's hitters' walks / strikeouts."""
    __tablename__ = "game_box_scores"

    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="CASCADE"), primary_key=True)
    our_r = Column(Integer, nullable=True)
    our_h = Column(Integer, nullable=True)
    our_e = Column(Integer, nullable=True)
    our_bb = Column(Integer, nullable=True)
    our_k = Column(Integer, nullable=True)
    opp_r = Column(Integer, nullable=True)
    opp_h = Column(Integer, nullable=True)
    opp_e = Column(Integer, nullable=True)
    opp_bb = Column(Integer, nullable=True)
    opp_k = Column(Integer, nullable=True)
    entered_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class GamePitchingOfficial(Base):
    """Official runs / earned runs charged to one pitcher in one game, from
    the school's box score (Dec 2026, Ryker: "make sure runs and unearned
    runs match up between gbo and pitt state baseball stats"). When a row
    exists, game_stats.game_run_charges() uses it instead of its own replay,
    so R, ER, unearned runs and ERA match the official stats exactly. First
    loaded for spring 2026 (charting sheets never marked earned/unearned).
    migrations/migrate_game_pitching_official.py"""
    __tablename__ = "game_pitching_official"

    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="CASCADE"), primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), primary_key=True)
    runs = Column(Integer, nullable=False)
    earned_runs = Column(Integer, nullable=False)
    ip_outs = Column(Integer, nullable=True)   # innings as outs; used for games with no charted pitches
    # Full official line (used for games with no charted pitches, so season totals match):
    h = Column(Integer, nullable=True)
    bb = Column(Integer, nullable=True)
    so = Column(Integer, nullable=True)
    hbp = Column(Integer, nullable=True)
    ibb = Column(Integer, nullable=True)
    ab = Column(Integer, nullable=True)
    bf = Column(Integer, nullable=True)
    np = Column(Integer, nullable=True)
    wp = Column(Integer, nullable=True)
    bk = Column(Integer, nullable=True)
    hr = Column(Integer, nullable=True)
    source_url = Column(String(300), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class AppError(Base):
    """One row per unhandled error a user hit in the app (Oct 2026, Ryker
    approved error alerts -- see error_log.py). fingerprint groups the same
    bug (error type + the GBO file/line it came from) so the daily summary
    and the burst alert count repeats, not one-offs."""
    __tablename__ = "app_errors"

    error_id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    fingerprint = Column(String(64), nullable=False)
    error_type = Column(String(120), nullable=True)
    message = Column(Text, nullable=True)
    location = Column(String(255), nullable=True)      # gbo file:line in function
    output_name = Column(String(255), nullable=True)   # Shiny output / effect that failed
    page = Column(String(120), nullable=True)          # sidebar page they were on
    user_id = Column(Integer, nullable=True)
    role_name = Column(String(60), nullable=True)
    traceback_text = Column(Text, nullable=True)
    alert_sent = Column(Boolean, default=False, nullable=False)


# ---------------------------------------------------------------------------
# WHOOP pilot (Oct 2026, Ryker: pull players' WHOOP data into GBO for sports
# science -- sleep, HRV, recovery -- and compare it to performance. Pilot is
# one player first; everyone, players included, can see the data).
#
# The WHOOP sign-in and the nightly sync run in Supabase Edge Functions
# (supabase/functions/whoop-oauth-callback, whoop-sync) -- they are the only
# code that writes these tables. The OAuth tokens live in whoop_tokens, which
# has NO ORM model on purpose: the Shiny app never needs them.
# (python3 -m migrations.migrate_whoop)
# ---------------------------------------------------------------------------
from sqlalchemy import BigInteger  # noqa: E402


class WhoopConnectLink(Base):
    """A one-time "Connect WHOOP" link a staff member (or the player) made
    for one player. The player opens it, signs into WHOOP, taps Allow; the
    callback finds the player by this state value. Expires after 7 days."""
    __tablename__ = "whoop_connect_links"

    link_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    state = Column(String(64), nullable=False, unique=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class WhoopConnection(Base):
    """One player's WHOOP account link. status: connected / error /
    disconnected. last_error is the plain-English reason a sync failed
    (e.g. he revoked access in the WHOOP app)."""
    __tablename__ = "whoop_connections"

    connection_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False, unique=True)
    whoop_user_id = Column(BigInteger, nullable=True)
    whoop_name = Column(String(150), nullable=True)
    scopes = Column(Text, nullable=True)
    status = Column(String(20), default="connected", nullable=False)
    last_error = Column(Text, nullable=True)
    connected_at = Column(DateTime, nullable=True)
    last_synced_at = Column(DateTime, nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    player = relationship("Player")


class WhoopDaily(Base):
    """One WHOOP physiological cycle (about one day) for one player: the
    recovery he woke up with, the sleep that produced it, and the strain of
    the day that followed. day_date = the day he woke up (cycle start in his
    local time + 12 h -- a cycle starts when he falls asleep). score_state is
    WHOOP's SCORED / PENDING_SCORE / UNSCORABLE; only SCORED values are used
    in baselines."""
    __tablename__ = "whoop_daily"
    __table_args__ = (UniqueConstraint("player_id", "cycle_id", name="uq_whoop_daily_player_cycle"),)

    whoop_daily_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    cycle_id = Column(BigInteger, nullable=False)
    day_date = Column(Date, nullable=False)
    cycle_start = Column(DateTime, nullable=True)
    cycle_end = Column(DateTime, nullable=True)
    timezone_offset = Column(String(10), nullable=True)
    cycle_score_state = Column(String(20), nullable=True)
    day_strain = Column(Numeric(5, 2), nullable=True)
    kilojoule = Column(Numeric(10, 2), nullable=True)
    avg_hr = Column(Integer, nullable=True)
    max_hr = Column(Integer, nullable=True)
    recovery_score_state = Column(String(20), nullable=True)
    recovery_score = Column(Numeric(5, 1), nullable=True)
    hrv_rmssd_ms = Column(Numeric(7, 2), nullable=True)
    resting_hr = Column(Numeric(5, 1), nullable=True)
    spo2_pct = Column(Numeric(5, 2), nullable=True)
    skin_temp_c = Column(Numeric(5, 2), nullable=True)
    user_calibrating = Column(Boolean, nullable=True)
    sleep_id = Column(String(64), nullable=True)
    sleep_start = Column(DateTime, nullable=True)
    sleep_end = Column(DateTime, nullable=True)
    sleep_score_state = Column(String(20), nullable=True)
    sleep_performance_pct = Column(Numeric(5, 1), nullable=True)
    sleep_consistency_pct = Column(Numeric(5, 1), nullable=True)
    sleep_efficiency_pct = Column(Numeric(5, 1), nullable=True)
    respiratory_rate = Column(Numeric(5, 2), nullable=True)
    total_sleep_min = Column(Numeric(6, 1), nullable=True)
    in_bed_min = Column(Numeric(6, 1), nullable=True)
    light_sleep_min = Column(Numeric(6, 1), nullable=True)
    deep_sleep_min = Column(Numeric(6, 1), nullable=True)
    rem_sleep_min = Column(Numeric(6, 1), nullable=True)
    awake_min = Column(Numeric(6, 1), nullable=True)
    sleep_need_min = Column(Numeric(6, 1), nullable=True)
    disturbances = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class WhoopWorkout(Base):
    """One WHOOP-detected or logged workout. Note: WHOOP strain is heart-rate
    load -- it does NOT capture arm load from throwing (pitch-count ACWR in
    analytics/workload_metrics.py / arm_care.py stays the throwing load)."""
    __tablename__ = "whoop_workouts"

    whoop_workout_id = Column(String(64), primary_key=True)   # WHOOP's v2 UUID
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    day_date = Column(Date, nullable=True)
    start_time = Column(DateTime, nullable=True)
    end_time = Column(DateTime, nullable=True)
    timezone_offset = Column(String(10), nullable=True)
    sport_name = Column(String(80), nullable=True)
    score_state = Column(String(20), nullable=True)
    strain = Column(Numeric(5, 2), nullable=True)
    avg_hr = Column(Integer, nullable=True)
    max_hr = Column(Integer, nullable=True)
    kilojoule = Column(Numeric(10, 2), nullable=True)
    zone_durations = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


# ---------------------------------------------------------------------------
# SmartPark (WIN Reality / Yakkertech) -- Oct 2026, built ahead of install
# ---------------------------------------------------------------------------
# Ryker's call (Oct 27 2026): SmartPark REPLACES manual game charting. One
# uploaded game file builds the game's whole pitch-by-pitch GamePitch record
# (count, outs, result, location, pitch type, batted ball) and keeps every
# tracking reading in smartpark_pitches, linked 1:1 to the GamePitch it made.
# The export format wasn't known yet when this was built -- all column names
# live in services/smartpark_columns.py so the first real file only means
# editing that one mapping file. migrations/migrate_smartpark.py.

class SmartParkImport(Base):
    """One uploaded SmartPark game file -- audit log + duplicate guard."""
    __tablename__ = "smartpark_imports"
    __table_args__ = (UniqueConstraint("file_hash", name="uq_smartpark_import_hash"),)

    import_id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="CASCADE"), nullable=False)
    original_filename = Column(String(255), nullable=False)
    file_hash = Column(String(64), nullable=False)  # sha256 of the raw bytes
    source_game_uid = Column(String(100), nullable=True)  # the file's own GameID, if it has one
    uploaded_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    uploaded_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    row_count = Column(Integer, nullable=False)
    pitch_count = Column(Integer, default=0, nullable=False)  # GamePitch rows built
    status = Column(String(20), nullable=False)  # "success" / "partial"
    warnings = Column(Text, nullable=True)  # plain-English notes for the coach, one per line

    game = relationship("Game")
    uploaded_by = relationship("User")
    pitches = relationship("SmartParkPitch", back_populates="import_record", cascade="all, delete-orphan")


class SmartParkPitch(Base):
    """One SmartPark row (one pitch), raw readings kept as imported. Field
    names follow the TrackMan-style names Yakkertech exports have used;
    anything the mapping doesn't know lands in raw_extra, never dropped."""
    __tablename__ = "smartpark_pitches"

    smartpark_pitch_id = Column(Integer, primary_key=True)
    import_id = Column(Integer, ForeignKey("smartpark_imports.import_id", ondelete="CASCADE"), nullable=False, index=True)
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="CASCADE"), nullable=False, index=True)
    game_pitch_id = Column(Integer, ForeignKey("game_pitches.game_pitch_id", ondelete="SET NULL"), nullable=True, index=True)
    pitcher_player_id = Column(Integer, ForeignKey("players.player_id"), nullable=True, index=True)  # set when the pitcher is ours
    batter_player_id = Column(Integer, ForeignKey("players.player_id"), nullable=True, index=True)  # set when the batter is ours
    pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)

    # --- identity / game state, as in the file ---
    pitch_no = Column(Integer, nullable=True)
    source_pitch_uid = Column(String(100), nullable=True)
    pitch_time = Column(DateTime, nullable=True)
    inning = Column(Integer, nullable=True)  # real inning (1..9), not GBO's half-inning counter
    top_bottom = Column(String(10), nullable=True)
    pa_of_inning = Column(Integer, nullable=True)
    pitch_of_pa = Column(Integer, nullable=True)
    outs = Column(Integer, nullable=True)
    balls = Column(Integer, nullable=True)
    strikes = Column(Integer, nullable=True)
    pitcher_name = Column(String(150), nullable=True)
    pitcher_source_id = Column(String(50), nullable=True)
    pitcher_throws = Column(String(10), nullable=True)
    pitcher_team = Column(String(100), nullable=True)
    batter_name = Column(String(150), nullable=True)
    batter_source_id = Column(String(50), nullable=True)
    batter_side = Column(String(10), nullable=True)
    batter_team = Column(String(100), nullable=True)
    tagged_pitch_type = Column(String(50), nullable=True)
    auto_pitch_type = Column(String(50), nullable=True)
    pitch_call = Column(String(40), nullable=True)
    kor_bb = Column(String(20), nullable=True)
    tagged_hit_type = Column(String(30), nullable=True)
    play_result = Column(String(30), nullable=True)
    outs_on_play = Column(Integer, nullable=True)
    runs_scored = Column(Integer, nullable=True)

    # --- pitch tracking ---
    rel_speed = Column(Float, nullable=True)  # mph
    spin_rate = Column(Float, nullable=True)  # rpm
    spin_axis = Column(Float, nullable=True)  # degrees
    spin_efficiency = Column(Float, nullable=True)  # %
    tilt = Column(String(10), nullable=True)  # clock, e.g. "1:15"
    rel_height = Column(Float, nullable=True)  # ft
    rel_side = Column(Float, nullable=True)  # ft
    extension = Column(Float, nullable=True)  # ft
    vert_rel_angle = Column(Float, nullable=True)
    horz_rel_angle = Column(Float, nullable=True)
    induced_vert_break = Column(Float, nullable=True)  # in
    horz_break = Column(Float, nullable=True)  # in
    vert_break = Column(Float, nullable=True)  # in, gravity included
    plate_loc_height = Column(Float, nullable=True)  # ft, as in the file
    plate_loc_side = Column(Float, nullable=True)  # ft, as in the file
    zone_speed = Column(Float, nullable=True)
    vert_appr_angle = Column(Float, nullable=True)
    horz_appr_angle = Column(Float, nullable=True)

    # --- batted ball / swing ---
    exit_speed = Column(Float, nullable=True)  # mph
    launch_angle = Column(Float, nullable=True)  # deg
    direction = Column(Float, nullable=True)  # spray angle, deg, + = right field
    distance = Column(Float, nullable=True)  # ft
    hit_spin_rate = Column(Float, nullable=True)
    hang_time = Column(Float, nullable=True)
    bat_speed = Column(Float, nullable=True)  # mph

    # --- GBO-derived ---
    plate_x_ft = Column(Float, nullable=True)  # GBO convention (strike_zone.py)
    plate_z_ft = Column(Float, nullable=True)

    raw_extra = Column(JSON, nullable=True)  # every column the mapping didn't recognise
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    import_record = relationship("SmartParkImport", back_populates="pitches")
    game_pitch = relationship("GamePitch")
    pitch_type = relationship("PitchType")


class SmartParkPlayerLink(Base):
    """Remembers which roster player a SmartPark name/ID is, so a coach
    only fixes a name mismatch once (e.g. the file says "Curry, Ry")."""
    __tablename__ = "smartpark_player_links"
    __table_args__ = (UniqueConstraint("source_key", name="uq_smartpark_player_link_key"),)

    link_id = Column(Integer, primary_key=True)
    source_key = Column(String(200), nullable=False)  # "id:<SmartPark player id>" or "name:<normalized name>"
    source_name = Column(String(150), nullable=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player")


# ---------------------------------------------------------------------------
# BP score (Dec 10 2026, Ryker): SmartPark batting-practice files + a daily
# focus per hitter (set by a coach), scored against his own BP baseline.
# Scoring logic: analytics/bp_score.py. Table setup:
#   python3 -m migrations.migrate_bp_score
# ---------------------------------------------------------------------------

class BPFocus(Base):
    """A BP focus (lookup): which metrics a day's score is built from.
    metrics = [{"key": <analytics.bp_score.METRICS key>, "weight": 1.0}, ...].
    Built-ins are seeded by the migration; coaches can add custom ones."""
    __tablename__ = "bp_focuses"
    __table_args__ = (UniqueConstraint("focus_name", name="uq_bp_focus_name"),)

    focus_id = Column(Integer, primary_key=True)
    focus_name = Column(String(80), nullable=False)
    description = Column(Text, nullable=True)
    metrics = Column(JSON, nullable=False)
    is_custom = Column(Boolean, default=False, nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    display_order = Column(Integer, default=100, nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class BPDailyFocus(Base):
    """One hitter's focus for one BP day (coach sets it; player can view)."""
    __tablename__ = "bp_daily_focus"
    __table_args__ = (UniqueConstraint("player_id", "focus_date", name="uq_bp_daily_focus_player_date"),)

    daily_focus_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False, index=True)
    focus_date = Column(Date, nullable=False, index=True)
    focus_id = Column(Integer, ForeignKey("bp_focuses.focus_id"), nullable=False)
    coach_note = Column(Text, nullable=True)
    set_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player")
    focus = relationship("BPFocus")


class BPSession(Base):
    """One uploaded SmartPark BP file (one day, any number of hitters)."""
    __tablename__ = "bp_sessions"
    __table_args__ = (UniqueConstraint("file_hash", name="uq_bp_session_hash"),)

    bp_session_id = Column(Integer, primary_key=True)
    session_date = Column(Date, nullable=False, index=True)
    bp_type = Column(String(20), nullable=False, default="Coach")  # Machine / Coach / Live -- baselines compare same type only
    # Machine setting for the day (Ryker: "whatever setting we set the Hack Attack up for")
    machine_pitch_type_id = Column(Integer, ForeignKey("pitch_types.pitch_type_id"), nullable=True)
    machine_hand = Column(String(1), nullable=True)  # R / L -- which pitcher the machine is set to look like
    machine_speed = Column(Float, nullable=True)  # mph, optional
    # Pregame BP (Ryker): link to that day's game so BP can be lined up with game results.
    is_pregame = Column(Boolean, default=False, nullable=False)
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="SET NULL"), nullable=True, index=True)
    first_pitch_time = Column(Time, nullable=True)  # for "minutes before first pitch"
    # Matchup BP (Ryker): machine set to look like an opposing pitcher; scores who handled him.
    matchup_opponent_player_id = Column(Integer, ForeignKey("opponent_players.opponent_player_id", ondelete="SET NULL"), nullable=True)
    label = Column(String(150), nullable=True)
    original_filename = Column(String(255), nullable=True)
    file_hash = Column(String(64), nullable=False)
    row_count = Column(Integer, default=0, nullable=False)
    warnings = Column(Text, nullable=True)
    uploaded_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    uploaded_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    swings = relationship("BPSwing", back_populates="session", cascade="all, delete-orphan")


class BPGroup(Base):
    """A BP group (Ryker: set at the start of the season, rarely changes). hit_order = 1 hits first."""
    __tablename__ = "bp_groups"
    __table_args__ = (UniqueConstraint("group_name", name="uq_bp_group_name"),)

    bp_group_id = Column(Integer, primary_key=True)
    group_name = Column(String(60), nullable=False)
    hit_order = Column(Integer, default=1, nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class BPGroupMember(Base):
    """A hitter's current BP group (one per hitter). Each BP swing also keeps the group he
    was in that day (BPSwing.bp_group_id), so changing groups later doesn't rewrite history."""
    __tablename__ = "bp_group_members"
    __table_args__ = (UniqueConstraint("player_id", name="uq_bp_group_member_player"),)

    member_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    bp_group_id = Column(Integer, ForeignKey("bp_groups.bp_group_id", ondelete="CASCADE"), nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player")
    group = relationship("BPGroup")


class BPExtraSwings(Base):
    """Swings SmartPark can't see (tee, flips, cage...) for swing workload. Coach or the player enters them."""
    __tablename__ = "bp_extra_swings"

    extra_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False, index=True)
    swing_date = Column(Date, nullable=False, index=True)
    kind = Column(String(20), nullable=False, default="Tee")  # Tee / Flips / Cage / Machine (untracked) / Other
    swings = Column(Integer, nullable=False)
    is_pregame = Column(Boolean, default=False, nullable=False)
    note = Column(String(200), nullable=True)
    entered_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class BPRoundTag(Base):
    """A situational round (Ryker: coach tags rounds after import), e.g. round 3 = runner on 3rd, less than 2 outs.
    situation = a key of analytics.bp_situations.SITUATIONS."""
    __tablename__ = "bp_round_tags"
    __table_args__ = (UniqueConstraint("bp_session_id", "round_no", name="uq_bp_round_tag"),)

    tag_id = Column(Integer, primary_key=True)
    bp_session_id = Column(Integer, ForeignKey("bp_sessions.bp_session_id", ondelete="CASCADE"), nullable=False, index=True)
    round_no = Column(Integer, nullable=False)
    situation = Column(String(30), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class BPSwing(Base):
    """One BP pitch/swing from a SmartPark BP file, readings as imported."""
    __tablename__ = "bp_swings"

    bp_swing_id = Column(Integer, primary_key=True)
    bp_session_id = Column(Integer, ForeignKey("bp_sessions.bp_session_id", ondelete="CASCADE"), nullable=False, index=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=True, index=True)
    batter_name = Column(String(150), nullable=True)
    batter_side = Column(String(1), nullable=True)  # R / L
    swing_no = Column(Integer, nullable=True)  # order within the hitter's day
    round_no = Column(Integer, nullable=True)  # BP round, when the file has one
    pitch_call = Column(String(40), nullable=True)
    rel_speed = Column(Float, nullable=True)
    zone_speed = Column(Float, nullable=True)
    plate_x_ft = Column(Float, nullable=True)  # GBO convention (catcher's view, + = 1B side)
    plate_z_ft = Column(Float, nullable=True)
    exit_speed = Column(Float, nullable=True)
    launch_angle = Column(Float, nullable=True)
    direction = Column(Float, nullable=True)  # + = right field
    distance = Column(Float, nullable=True)
    bat_speed = Column(Float, nullable=True)  # measured (Blast via SmartPark), when present
    attack_angle = Column(Float, nullable=True)  # Blast via SmartPark, when present
    video_url = Column(String(500), nullable=True)  # BP camera clip, once AWRE BP clips are linked
    swing_time = Column(DateTime, nullable=True)  # from the file's date/time, when present
    bp_group_id = Column(Integer, ForeignKey("bp_groups.bp_group_id", ondelete="SET NULL"), nullable=True)  # his group that day
    raw_extra = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    session = relationship("BPSession", back_populates="swings")
    player = relationship("Player")


# ---------------------------------------------------------------------------
# Throwing workload (Nov 2026, Ryker: count every throw, not just pitches --
# catch play, long toss, warm-ups, plyos -- with a 9-day / 28-day ratio and a
# weekly build vs benchmarks; ready for PULSE / Motus sensor exports).
# Table setup: python3 -m migrations.migrate_throwing_workload
# ---------------------------------------------------------------------------

class ThrowLog(Base):
    """Throws that aren't charted pitches. One row per player / day / type.
      source "manual" -- typed in by staff on the Throwing Workload page
      source "pulse" / "motus" / "sensor" -- a sensor export; a day with
                 sensor throws uses the sensor total for that day instead of
                 adding up pitches + logs + assumed throws (the sensor saw
                 every throw).
    throw_type "No throwing" with throws = 0 marks a real rest day so no
    assumed catch play gets added for it."""
    __tablename__ = "throw_logs"

    throw_log_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    log_date = Column(Date, nullable=False)
    throw_type = Column(String(20), nullable=False)
    throws = Column(Integer, nullable=False, default=0)
    high_intent = Column(Integer, nullable=True)          # throws at or near full effort, if known
    source = Column(String(12), nullable=False, default="manual")
    workload = Column(Numeric(10, 2), nullable=True)       # the sensor's own workload / stress number
    peak_torque = Column(Numeric(6, 1), nullable=True)     # sensor peak elbow torque (Nm), if exported
    notes = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player")


class ThrowingAssumption(Base):
    """One row (setting_id = 1): the throws GBO assumes when nobody logged
    them -- warm-up before a bullpen / game outing, and daily catch play."""
    __tablename__ = "throwing_assumptions"

    setting_id = Column(Integer, primary_key=True)
    pen_warmup = Column(Integer, nullable=False, default=25)
    game_warmup = Column(Integer, nullable=False, default=35)
    catch_play = Column(Integer, nullable=False, default=40)
    catch_play_days = Column(String(12), nullable=False, default="practice")   # practice / weekdays / daily / off
    updated_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)


# ---------------------------------------------------------------------------
# VALD testing (Nov 2026, Ryker: put every VALD test on GBO -- display only,
# NOT an assessment: nothing here feeds Assessments, percentiles or the
# Bucket System). Loaded from VALD Hub CSV exports on Import VALD
# (services/vald_import.py); shown on Player Profile's VALD Testing tab.
# Table setup: python3 -m migrations.migrate_vald
# ---------------------------------------------------------------------------

class ValdImport(Base):
    """One uploaded VALD export file."""
    __tablename__ = "vald_imports"

    vald_import_id = Column(Integer, primary_key=True)
    system = Column(String(20), nullable=False)          # ForceDecks / ForceFrame
    file_name = Column(String(200), nullable=True)
    first_test_date = Column(Date, nullable=True)
    last_test_date = Column(Date, nullable=True)
    test_count = Column(Integer, nullable=False, default=0)
    imported_by_user_id = Column(Integer, ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class ValdTest(Base):
    """One VALD test for one player. ForceDecks: one test (e.g. an IMTP).
    ForceFrame: one test + position on one day, both directions and both
    sides merged -- metrics = {"directions": {"IR": {"L": {...}, "R": {...}},
    "ER": {...}}}. ForceDecks metrics = {"values": {VALD column: number},
    "asym": {VALD column: {"value", "side"}}}. test_key makes re-imports
    update instead of duplicate."""
    __tablename__ = "vald_tests"
    __table_args__ = (UniqueConstraint("player_id", "system", "test_key", name="uq_vald_test"),)

    vald_test_id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False, index=True)
    vald_import_id = Column(Integer, ForeignKey("vald_imports.vald_import_id", ondelete="SET NULL"), nullable=True)
    system = Column(String(20), nullable=False)
    test_type = Column(String(100), nullable=False)      # IMTP, CMJ, Shoulder IR/ER, ...
    position = Column(String(150), nullable=True)        # ForceFrame position
    test_key = Column(String(250), nullable=False)
    test_date = Column(Date, nullable=False, index=True)
    tested_at = Column(DateTime, nullable=False)
    body_weight_kg = Column(Numeric(6, 2), nullable=True)
    reps = Column(Integer, nullable=True)
    metrics = Column(JSON, nullable=False, default=dict)
    vald_name = Column(String(150), nullable=True)       # name as spelled in VALD
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    player = relationship("Player")


class ValdNameLink(Base):
    """Remembers which roster player a (misspelled) VALD name is, so staff
    only fix a name once."""
    __tablename__ = "vald_name_links"
    __table_args__ = (UniqueConstraint("vald_name_key", name="uq_vald_name_link_key"),)

    vald_name_link_id = Column(Integer, primary_key=True)
    vald_name_key = Column(String(150), nullable=False)  # normalized (lowercase, letters only)
    vald_name = Column(String(150), nullable=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    player = relationship("Player")


# ---------------------------------------------------------------------------
# Video pitch timing (Nov 2026, Ryker) -- from AWRE game video via gbo-tracker.
# migrations/migrate_video_timing.py creates the table.
# ---------------------------------------------------------------------------

class VideoPitchTiming(Base):
    """One AWRE pitch clip timed from video: hold start (came set), first move,
    release, and the derived hold time / time to release / time to plate.
    Times in *_s are seconds into the AWRE clip; release_epoch is wall-clock
    (for tempo). Windup pitches keep release only (windup first move / hold
    aren't reliable yet, Nov 27 2026 hand-timing check). review_status:
    auto (not checked), flagged (script unsure), confirmed, rejected (left out
    of every stat). is_beta stays TRUE until the accuracy check is extended."""
    __tablename__ = "video_pitch_timing"

    timing_id = Column(Integer, primary_key=True)
    awre_game_id = Column(Integer, nullable=False)
    awre_log_id = Column(BigInteger, nullable=False, unique=True)
    awre_atbat_id = Column(BigInteger, nullable=True)
    awre_share_url = Column(String(300), nullable=True)
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="SET NULL"), nullable=True)
    game_pitch_id = Column(Integer, ForeignKey("game_pitches.game_pitch_id", ondelete="SET NULL"), nullable=True)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=True)
    pitcher_name = Column(String(120), nullable=True)
    pitcher_team = Column(String(120), nullable=True)
    awre_pitcher_id = Column(Integer, nullable=True)
    is_our_pitcher = Column(Boolean, nullable=False, default=False)
    pitcher_throws = Column(String(1), nullable=True)
    game_date = Column(Date, nullable=False)
    opponent_name = Column(String(120), nullable=True)
    inning_number = Column(Integer, nullable=True)
    is_top = Column(Boolean, nullable=True)
    outs_before = Column(Integer, nullable=True)
    balls_before = Column(Integer, nullable=True)
    strikes_before = Column(Integer, nullable=True)
    bases = Column(String(12), nullable=True)
    runners_on = Column(Boolean, nullable=False, default=False)
    delivery = Column(String(10), nullable=True)
    hold_start_s = Column(Numeric(7, 3), nullable=True)
    first_move_s = Column(Numeric(7, 3), nullable=True)
    release_s = Column(Numeric(7, 3), nullable=True)
    hold_time = Column(Numeric(6, 3), nullable=True)
    time_to_release = Column(Numeric(5, 3), nullable=True)
    flight_s = Column(Numeric(5, 3), nullable=True)
    flight_source = Column(String(12), nullable=True)
    time_to_plate = Column(Numeric(5, 3), nullable=True)
    release_epoch = Column(Numeric(14, 3), nullable=True)
    release_epoch_synced = Column(Numeric(14, 3), nullable=True)
    camera = Column(String(20), nullable=True)
    camera_offset = Column(Numeric(5, 3), nullable=True)
    leg_lift = Column(Numeric(5, 2), nullable=True)
    looks = Column(Integer, nullable=True)  # looks at the runner before this pitch (Game Video Timer tag, Dec 18 2026)
    leg_lift_label = Column(String(12), nullable=True)  # hand label 'normal' / 'slide' (Video Timing Review); wins over analytics/leg_lift.py
    flag = Column(String(80), nullable=True)
    review_status = Column(String(12), nullable=False, default="auto")
    reviewed_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    model_version = Column(String(20), nullable=True)
    is_beta = Column(Boolean, nullable=False, default=True)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


# ---------------------------------------------------------------------------
# Catcher throws from AWRE game video (Dec 2026, Ryker: pop time on their
# catchers -- and ours -- for scouting reports; steal attempts AND between-
# inning throwdowns both count). Pop time = transfer (ball in mitt to
# release) + throw (release to ball caught at the bag).
# Table setup: python3 -m migrations.migrate_catcher_throws
# ---------------------------------------------------------------------------

class CatcherThrowTiming(Base):
    """One catcher throw timed from AWRE video (gbo-tracker or the Game Video
    Timer). throw_type: 'steal' (a real attempt), 'throwdown' (between
    innings), 'pickoff' (catcher's back-pick). review_status works like
    video_pitch_timing: auto / flagged / confirmed / rejected (left out)."""
    __tablename__ = "catcher_throw_timing"

    throw_id = Column(Integer, primary_key=True)
    source_uid = Column(String(80), nullable=False, unique=True)   # "<awre game>-<clip or seq>" -- re-imports update
    awre_game_id = Column(Integer, nullable=True)
    awre_log_id = Column(BigInteger, nullable=True)
    awre_share_url = Column(String(300), nullable=True)
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="SET NULL"), nullable=True)
    game_date = Column(Date, nullable=False)
    catcher_name = Column(String(120), nullable=True)
    catcher_team = Column(String(120), nullable=True)
    is_our_catcher = Column(Boolean, nullable=False, default=False)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=True)
    opponent_player_id = Column(Integer, ForeignKey("opponent_players.opponent_player_id", ondelete="SET NULL"), nullable=True)
    throw_type = Column(String(12), nullable=False, default="steal")
    base = Column(Integer, nullable=True)                 # 2 or 3 (1 = back-pick at first)
    inning_number = Column(Integer, nullable=True)
    transfer_s = Column(Numeric(5, 3), nullable=True)
    exch_source = Column(String(8), nullable=True)        # transfer_s: 'model' (scripts/import_exchange_model.py) or 'hand' / NULL
    throw_s = Column(Numeric(5, 3), nullable=True)
    pop_time = Column(Numeric(5, 3), nullable=True)
    result = Column(String(10), nullable=True)            # 'out' / 'safe' / None (throwdown)
    # Dec 12 2026, Ryker: runner clock for the steal replay (migrate_runner_timing.py).
    # A steal / pickoff = time to plate (video_pitch_timing, same AWRE pitch) + pop
    # time here, raced against runner_time (first move -> bag).
    runner_name = Column(String(120), nullable=True)
    runner_team = Column(String(120), nullable=True)
    is_our_runner = Column(Boolean, nullable=False, default=False)
    runner_player_id = Column(Integer, ForeignKey("players.player_id", ondelete="SET NULL"), nullable=True, index=True)
    runner_opponent_player_id = Column(Integer, ForeignKey("opponent_players.opponent_player_id", ondelete="SET NULL"), nullable=True)
    from_base = Column(Integer, nullable=True)            # 1 = stealing 2nd, 2 = stealing 3rd
    runner_first_move_s = Column(Numeric(7, 3), nullable=True)   # seconds into the AWRE clip
    runner_arrival_s = Column(Numeric(7, 3), nullable=True)
    runner_time = Column(Numeric(5, 3), nullable=True)    # first move -> bag
    runner_lead_ft = Column(Numeric(5, 1), nullable=True)            # lead off the bag (Game Video Timer "lead")
    runner_lead_at_release_ft = Column(Numeric(5, 1), nullable=True)  # lead when the pitch was released ("leadrel")
    # where the throw arrived at the bag (side relative to the runner's path, height)
    arrival_side = Column(String(12), nullable=True)      # runner side / on line / away side
    arrival_height = Column(String(12), nullable=True)    # high / chest / tag height / short hop / in dirt
    arrival_x_in = Column(Numeric(5, 1), nullable=True)   # optional measured spot: + = runner side
    arrival_z_in = Column(Numeric(5, 1), nullable=True)   # inches above the bag
    # pitcher pickoffs live here too (thrower = 'pitcher'; pop_time stays empty)
    thrower = Column(String(10), nullable=False, default="catcher")
    pitcher_name = Column(String(120), nullable=True)
    pitcher_team = Column(String(120), nullable=True)
    is_our_pitcher = Column(Boolean, nullable=False, default=False)
    pitcher_player_id = Column(Integer, ForeignKey("players.player_id", ondelete="SET NULL"), nullable=True)
    pitcher_opponent_player_id = Column(Integer, ForeignKey("opponent_players.opponent_player_id", ondelete="SET NULL"), nullable=True)
    move_s = Column(Numeric(5, 3), nullable=True)         # pitcher first move -> release on a pickoff
    pickoff_first_move_s = Column(Numeric(7, 3), nullable=True)   # clip seconds of that first move
    # steal / back-pick: the pitch's clock tagged on the same clip (Game Video Timer)
    pitcher_first_move_s = Column(Numeric(7, 3), nullable=True)
    time_to_plate = Column(Numeric(5, 3), nullable=True)
    source = Column(String(12), nullable=False, default="tracker")   # tracker / manual
    flag = Column(String(80), nullable=True)
    review_status = Column(String(12), nullable=False, default="auto")
    is_beta = Column(Boolean, nullable=False, default=True)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


# ---------------------------------------------------------------------------
# Extra bases taken from box-score play-by-play (Dec 20 2026, Ryker). One row
# per extra-base chance in PSU's games (PSU and opponent runners). Rules:
# analytics/xbt.py; numbers + D2 comparison: analytics/xbt_stats.py.
# Table setup: python3 -m migrations.migrate_xbt
# ---------------------------------------------------------------------------

class XbtChance(Base):
    """chance: S1 (runner on 1st, single), S2 (runner on 2nd, single), D1
    (runner on 1st, double). result: X extra base, H held, O thrown out,
    B blocked by the runner ahead (not a chance), E moved up on an error (not
    a chance). review_status: auto, needs_review (play-by-play unclear; left
    out until staff decide), confirmed (counted as parsed), dropped."""
    __tablename__ = "xbt_chances"
    __table_args__ = (UniqueConstraint("box_score_url", "half_no", "row_no", "runner_name", "chance", name="uq_xbt_play"),)

    xbt_chance_id = Column(Integer, primary_key=True)
    season = Column(Integer, nullable=False)
    game_date = Column(Date, nullable=True)
    box_score_url = Column(String(200), nullable=False)
    half_no = Column(Integer, nullable=False)
    row_no = Column(Integer, nullable=False)
    inning = Column(String(20), nullable=True)
    bat_team = Column(String(120), nullable=True)
    field_team = Column(String(120), nullable=True)
    is_psu_batting = Column(Boolean, nullable=False, default=False)
    runner_name = Column(String(120), nullable=False)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="SET NULL"), nullable=True)
    chance = Column(String(2), nullable=False)
    result = Column(String(1), nullable=False)
    hit_to = Column(String(40), nullable=True)
    flags = Column(String(200), nullable=True)
    play_text = Column(Text, nullable=True)
    review_status = Column(String(14), nullable=False, default="auto")
    reviewed_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


# ---------------------------------------------------------------------------
# Basestealing run value (Dec 31 2026, Ryker; tracker #82). One row per
# runner / team per season for all of D2, from box-score play-by-play. Made by
# gbo-tracker tools/defense/steal_rv.py; a new file replaces that season.
# Import: scripts/import_steal_rv.py. Numbers: analytics/steal_rv.py.
# Table setup: python3 -m migrations.migrate_steal_rv
# ---------------------------------------------------------------------------

class StealRunRunner(Base):
    """opps = plate appearances with a base to steal. steal_runs = runs above
    an average D2 runner. d2_rank only with 60+ opps. Pickoffs (po) aren't in
    att_pct or sb_pct. player_id: PSU players GBO knows."""
    __tablename__ = "steal_run_runners"
    __table_args__ = (UniqueConstraint("season", "team", "runner", name="uq_steal_run_runner"),)

    steal_run_runner_id = Column(Integer, primary_key=True)
    season = Column(Integer, nullable=False)
    team = Column(String(120), nullable=False)
    is_d2 = Column(Boolean, nullable=False, default=True)
    runner = Column(String(120), nullable=False)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="SET NULL"), nullable=True, index=True)
    opps = Column(Integer, nullable=False)
    sb = Column(Integer, nullable=False)
    cs = Column(Integer, nullable=False)
    po = Column(Integer, nullable=False)
    att_pct = Column(Float, nullable=True)
    sb_pct = Column(Float, nullable=True)
    bases_gained = Column(Float, nullable=True)
    steal_runs = Column(Float, nullable=False)
    d2_rank = Column(Integer, nullable=True)


class StealRunTeam(Base):
    """run_ = its own runners; def_ = what its pitchers and catchers allowed
    (def_runs_saved: + = good for the defense)."""
    __tablename__ = "steal_run_teams"
    __table_args__ = (UniqueConstraint("season", "team", name="uq_steal_run_team"),)

    steal_run_team_id = Column(Integer, primary_key=True)
    season = Column(Integer, nullable=False)
    team = Column(String(120), nullable=False)
    is_d2 = Column(Boolean, nullable=False, default=True)
    run_opps = Column(Integer, nullable=False)
    run_sb = Column(Integer, nullable=False)
    run_cs = Column(Integer, nullable=False)
    run_po = Column(Integer, nullable=False)
    run_att_pct = Column(Float, nullable=True)
    run_sb_pct = Column(Float, nullable=True)
    run_steal_runs = Column(Float, nullable=False)
    run_rank = Column(Integer, nullable=True)
    def_opps = Column(Integer, nullable=False)
    def_sb = Column(Integer, nullable=False)
    def_cs = Column(Integer, nullable=False)
    def_po = Column(Integer, nullable=False)
    def_sb_pct = Column(Float, nullable=True)
    def_runs_saved = Column(Float, nullable=False)
    def_rank = Column(Integer, nullable=True)


# ---------------------------------------------------------------------------
# Catcher stance at release from AWRE game video (Dec 31 2026, Ryker; tracker
# #81). One row per pitch, both teams' catchers. Import:
# scripts/import_catcher_stance.py. Numbers: analytics/catcher_stance.py.
# Table setup: python3 -m migrations.migrate_catcher_stance
# ---------------------------------------------------------------------------

class CatcherStance(Base):
    """stance: 'L knee down', 'R knee down', 'L knee down, R knee down',
    'squat', 'L leg out', 'L leg out, R knee down', or NULL (not measured).
    A knee is down when it's under 9 in off the ground at release (Savant's
    rule). player_id / opponent_player_id come from the game's lineup.
    review_flags are about measurements that aren't shown, so they don't hold
    the stance back. detail = the model's other columns, internal only."""
    __tablename__ = "catcher_stance"

    catcher_stance_id = Column(Integer, primary_key=True)
    awre_game_id = Column(Integer, nullable=False)
    awre_log_id = Column(BigInteger, nullable=False, unique=True)
    game_id = Column(Integer, ForeignKey("games.game_id", ondelete="CASCADE"), nullable=False, index=True)
    game_date = Column(Date, nullable=False)
    is_our_catcher = Column(Boolean, nullable=False)
    player_id = Column(Integer, ForeignKey("players.player_id", ondelete="CASCADE"), nullable=True, index=True)
    opponent_player_id = Column(Integer, ForeignKey("opponent_players.opponent_player_id", ondelete="SET NULL"), nullable=True, index=True)
    game_pitch_id = Column(Integer, ForeignKey("game_pitches.game_pitch_id", ondelete="SET NULL"), nullable=True)
    inning_number = Column(Integer, nullable=True)
    is_top = Column(Boolean, nullable=True)
    balls_before = Column(Integer, nullable=True)
    strikes_before = Column(Integer, nullable=True)
    runners_on = Column(Boolean, nullable=True)      # from the pitcher timing of the same AWRE pitch
    pitcher_name = Column(String(120), nullable=True)
    batter_name = Column(String(120), nullable=True)
    batter_side = Column(String(1), nullable=True)
    pitch_result = Column(String(60), nullable=True)
    stance = Column(String(40), nullable=True)
    knee_down = Column(Boolean, nullable=True)
    review_flags = Column(Text, nullable=True)
    review_status = Column(String(12), nullable=False, default="auto")   # auto / rejected (left out)
    detail = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
