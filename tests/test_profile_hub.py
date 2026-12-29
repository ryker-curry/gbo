"""Player Profile hub (profile_links / deep_link) and the simplified staff sidebar."""

from shiny import reactive

import deep_link
import nav
import profile_links

STAFF = [("Head Coach", None), ("Coach", "Pitching"), ("Coach", "Hitting"), ("Strength Coach", None),
         ("Athletic Trainer", None), ("Sports Scientist", None), ("Data Analyst", None), ("Video Coordinator", None)]


def _keys(role, spec=None):
    return [p.key for s in nav.build_nav_sections(role, spec, False) for p in s.pages]


def test_admin_gets_short_sidebar():
    # Dec 29 2026, Ryker: Administrator too; the rest sits in More tools.
    core = nav.simple_sidebar_groups("Administrator")
    shown = [k for _g, keys in core for k in keys]
    allowed = set(_keys("Administrator", None))
    assert set(shown) <= allowed and len(shown) == len(set(shown)) <= 13
    assert len(allowed - set(shown)) > 0


def test_stats_only_sidebar_tailored_by_coach(monkeypatch):
    monkeypatch.setenv("GBO_STATS_ONLY", "on")
    flat = lambda spec, role="Coach": {k for _g, ks in nav.simple_sidebar_groups(role, spec) for k in ks}
    assert "pitcher_profile" in flat("Pitching") and "hitter_profile" not in flat("Pitching")
    assert "hitter_profile" in flat("Hitting") and "pitcher_profile" not in flat("Hitting")
    for role, spec in STAFF:
        shown, allowed = flat(spec, role), set(_keys(role, spec))
        assert {"roster", "player_profile"} & allowed <= shown and len(shown & allowed) <= 9, (role, spec)
    # Dec 2026: players get their own sidebar (nav.PLAYER_SIDEBAR) -- see
    # tests/test_player_landing.py.


def test_every_other_staff_role_is_short(monkeypatch):
    # Full sidebar (stats-only mode off) -- stats-only hides these pages on purpose.
    monkeypatch.setenv("GBO_STATS_ONLY", "off")
    for role, spec in STAFF:
        core = nav.simple_sidebar_groups(role)
        assert core is not None, role
        allowed = set(_keys(role, spec))
        shown = {k for _g, keys in core for k in keys if k in allowed}
        assert "dashboard" in shown and 4 <= len(shown) <= 13, (role, shown)
        assert len(allowed - shown) > 0  # the rest goes to More tools, nothing lost


def test_coach_sidebar_matches_plan(monkeypatch):
    # Full sidebar (stats-only mode off) -- stats-only hides these pages on purpose.
    monkeypatch.setenv("GBO_STATS_ONLY", "off")
    core = dict(nav.simple_sidebar_groups("Coach"))
    assert "game_tracking" not in {k for keys in core.values() for k in keys}  # Ryker: More tools
    assert core["Players"] == ["roster", "player_profile"]


def test_full_mode_sidebar_tailored_and_setup_admin_only(monkeypatch):
    # Dec 29 2026, Ryker: same tailoring once stats-only mode is off.
    monkeypatch.setenv("GBO_STATS_ONLY", "off")
    flat = lambda spec: {k for _g, ks in nav.simple_sidebar_groups("Coach", spec) for k in ks}
    assert {"pitcher_profile", "idp"} <= flat("Pitching") and "hitter_profile" not in flat("Pitching")
    assert {"hitter_profile", "idp"} <= flat("Hitting") and "pitcher_profile" not in flat("Hitting")
    for role, spec in STAFF:
        assert "players" not in _keys(role, spec), role
    assert "players" in _keys("Administrator")


def test_profile_link_pages_exist_for_coaches(monkeypatch):
    # Full sidebar (stats-only mode off) -- stats-only hides these pages on purpose.
    monkeypatch.setenv("GBO_STATS_ONLY", "off")
    titles = {p.title for s in nav.build_nav_sections("Coach", "Pitching", False) for p in s.pages}
    for _bid, _label, title, _need in profile_links.ALL_LINKS:
        assert title in titles, title


def test_pending_take_only_matches_choices():
    p = deep_link.Pending.__new__(deep_link.Pending)
    p.values = {"pid": 7, "game_id": 23}
    p.tick = reactive.value(0)
    with reactive.isolate():
        assert p.take("pid", {"3": "a"}) is None      # not a choice yet -- kept
        assert p.take("pid", {"7": "b"}) == "7"       # taken
        assert p.take("pid", {"7": "b"}) is None      # only once
        assert p.take("game_id") == "23"
