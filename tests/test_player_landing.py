"""Players land on their Dashboard (Dec 20 2026, Ryker; was My Profile
earlier in Dec 2026). Scouting Reports in their own sidebar group. Both
normal and stats-only."""

import nav
import stats_only


def _keys(is_pitcher):
    return [p.key for s in nav.build_nav_sections("Player", None, is_pitcher) for p in s.pages]


def test_players_have_dashboard(monkeypatch):
    for mode in ("off", "on"):
        monkeypatch.setenv("GBO_STATS_ONLY", mode)
        for is_pitcher in (True, False):
            assert "dashboard" in _keys(is_pitcher), mode
    monkeypatch.setenv("GBO_STATS_ONLY", "off")
    assert "dashboard" in [p.key for s in nav.build_nav_sections("Coach", None, False) for p in s.pages]


def test_player_lands_on_dashboard(monkeypatch):
    for mode in ("off", "on"):
        monkeypatch.setenv("GBO_STATS_ONLY", mode)
        groups = nav.simple_sidebar_groups("Player")
        assert groups[0] == ("Home", ["dashboard"]), (mode, groups[0])
        assert ("Scouting", ["advance_scouting"]) in groups, mode


def test_stats_only_player_sidebar_has_no_scouting_under_leaderboards():
    lead = dict(stats_only.PLAYER_SIDEBAR)["Leaderboards"]
    assert "advance_scouting" not in lead
