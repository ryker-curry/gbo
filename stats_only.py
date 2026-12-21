"""
GBO -- Stats-only mode (Dec 2026, Ryker: "players and coaches just see
stats until the player development model is complete").

While this is on, every role except Administrator sees only the stats side
of GBO:
  * Pages: STAFF_PAGES / PLAYER_PAGES below. Development pages (Dashboard,
    Assessments, IDP, schedules, routines, arm care, recovery, exit
    reports, player/athlete types, compensation) and every data-entry or
    import page are hidden -- nav.build_nav_sections() filters them out,
    and a page missing from the nav is never rendered, so this is the
    access gate too (same mechanism as scout_mode.SCOUT_PAGES).
  * Player Profile keeps only its stats tabs (PROFILE_TABS) -- no hero
    card, no Assessments / Mobility / VALD / Development / Recovery /
    Compensation.
  * Roster drops the Flag / category / last-test columns.
  * Research Project shows the study overview only -- no data checklist,
    analysis, inflection points or dataset download (no testing numbers).
  * Weekly Report leaves out the goals section.

Administrator always keeps everything. The guest demo and the Scout login
have their own page rules and are not affected.

Turn it off (everything comes back exactly as before) by setting the
environment variable GBO_STATS_ONLY to "off" on Posit Connect; on by
default.
"""

import os

# Staff roles (everyone except Administrator) -- nav keys they may keep.
STAFF_PAGES = [
    "how_to_read",
    "roster", "player_profile",
    "analytics", "pitching_leaderboard", "hitting_leaderboard",
    "pitcher_profile", "hitter_profile", "arsenal_comparison",
    "team_game_report", "pitcher_game_report", "pitcher_meeting_report",
    "hitter_game_report", "hitter_meeting_report", "weekly_report",
    "advance_scouting", "opponent_pitchers", "pitch_cards", "scoring_chances", "running_game",
    "bullpen_dashboard",
    "bp_score",   # Dec 10 2026, Ryker: BP Score open to coaches
    "research_project",
]

# Player role.
PLAYER_PAGES = [
    "dashboard",  # Dec 20 2026: stats-only player home (last outing, season vs D2, next game, recent work)
    "how_to_read",
    "player_profile", "player_game_stats",
    "pitcher_profile", "hitter_profile",
    "pitcher_game_report", "pitcher_meeting_report",
    "hitter_game_report", "hitter_meeting_report", "weekly_report",
    "player_bullpens", "player_video",
    "advance_scouting",
    "pitching_leaderboard", "hitting_leaderboard",
    "bp_score",   # Dec 10 2026: My BP (his own focus, scores, swings)
]

# Sidebar groups while stats-only is on (first page = landing page).
STAFF_SIDEBAR = [
    ("Stats", ["analytics", "pitching_leaderboard", "hitting_leaderboard"]),
    ("Players", ["roster", "player_profile", "pitcher_profile", "hitter_profile", "arsenal_comparison", "bp_score"]),
    ("Games", ["team_game_report", "pitcher_game_report", "pitcher_meeting_report",
               "hitter_game_report", "hitter_meeting_report", "weekly_report", "bullpen_dashboard"]),
    ("Scouting", ["advance_scouting", "opponent_pitchers", "pitch_cards", "scoring_chances", "running_game"]),
    ("Help", ["research_project", "how_to_read"]),
]
PLAYER_SIDEBAR = [
    # Dec 20 2026, Ryker: players land on their Home dashboard (was My Profile).
    ("Home", ["dashboard"]),
    ("My Stats", ["player_profile", "pitcher_profile", "hitter_profile", "player_game_stats", "bp_score"]),
    ("Games", ["pitcher_game_report", "pitcher_meeting_report", "hitter_game_report",
               "hitter_meeting_report", "weekly_report", "player_bullpens", "player_video"]),
    ("Scouting", ["advance_scouting"]),
    ("Leaderboards", ["pitching_leaderboard", "hitting_leaderboard"]),
    ("Help", ["how_to_read"]),
]

# Player Profile tabs that stay (nav_panel titles in modules/player_profile.py).
PROFILE_TABS = ["Overview", "Pitching", "Hitting", "Development", "Career"]   # Dec 2026 tab names; Development = video only here


def enabled():
    return os.environ.get("GBO_STATS_ONLY", "on").strip().lower() not in ("off", "0", "false", "no", "disabled")


def _demo_or_scout():
    try:
        import database
        if database.in_guest_demo():
            return True
    except Exception:
        pass
    try:
        import scout_mode
        return scout_mode.is_scout()
    except Exception:
        return False


def applies(role_name):
    """True when this session should get the stats-only view."""
    return bool(role_name) and role_name != "Administrator" and enabled() and not _demo_or_scout()


# Dec 2026, Ryker: Head Coach and Coach get the new Coach Dashboard (next
# game, team snapshot, who's hot / cold -- stats only) and land on it.
# Other staff roles still don't see the Dashboard while this is on.
COACH_ROLES = ("Head Coach", "Coach")
COACH_HOME = ("Home", ["dashboard"])


def allowed_pages(role_name):
    if role_name == "Player":
        return set(PLAYER_PAGES)
    if role_name in COACH_ROLES:
        return set(STAFF_PAGES) | {"dashboard"}
    return set(STAFF_PAGES)


def sidebar_groups(role_name):
    if role_name == "Player":
        return PLAYER_SIDEBAR
    if role_name in COACH_ROLES:
        return [COACH_HOME] + STAFF_SIDEBAR
    return STAFF_SIDEBAR
