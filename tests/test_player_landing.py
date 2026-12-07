"""Players land on My Profile (Dec 2026, Ryker) -- no player Dashboard,
Scouting Reports in their own sidebar group. Both normal and stats-only."""

import nav
import stats_only


def _keys(is_pitcher):
    return [p.key for s in nav.build_nav_sections("Player", None, is_pitcher) for p in s.pages]


def test_no_dashboard_for_players(monkeypatch):
    monkeypatch.setenv("GBO_STATS_ONLY", "off")
    for is_pitcher in (True, False):
        assert "dashboard" not in _keys(is_pitcher)
    assert "dashboard" in [p.key for s in nav.build_nav_sections("Coach", None, False) for p in s.pages]


def test_player_lands_on_profile(monkeypatch):
    for mode in ("off", "on"):
        monkeypatch.setenv("GBO_STATS_ONLY", mode)
        groups = nav.simple_sidebar_groups("Player")
        first_group_keys = groups[0][1]
        assert first_group_keys[0] == "player_profile", (mode, groups[0])
        assert ("Scouting", ["advance_scouting"]) in groups, mode


def test_stats_only_player_sidebar_has_no_scouting_under_leaderboards():
    lead = dict(stats_only.PLAYER_SIDEBAR)["Leaderboards"]
    assert "advance_scouting" not in lead
