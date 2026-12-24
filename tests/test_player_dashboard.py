"""Player dashboard (Dec 20 2026)."""

import datetime as dt
from types import SimpleNamespace as NS

from analytics import player_dashboard as pdash

TODAY = dt.date(2026, 10, 10)


def test_fmt_drops_leading_zero_on_averages():
    assert pdash._fmt("{:.3f}", 0.25) == ".250"
    assert pdash._fmt("{:.3f}", 1.05) == "1.050"
    assert pdash._fmt("{:.2f}", 3.5) == "3.50"
    assert pdash._fmt("{:.1f}%", None) == "—"


def test_trend_needs_a_real_change_and_respects_direction():
    specs = [("ERA", "{:.2f}", True, 0.75), ("K%", "{:.1f}%", False, 3.0)]
    rows = pdash._season_rows({"ERA": 4.0, "K%": 20.0}, {"ERA": 3.0, "K%": 21.0}, True, {"ERA": 55}, specs)
    assert rows[0]["trend"] == "up" and rows[0]["d2_pct"] == 55       # ERA down 1.0 = better
    assert rows[1]["trend"] is None                                    # +1.0 K% is noise
    rows = pdash._season_rows({"ERA": 4.0}, {"ERA": 5.0}, False, {}, specs[:1])
    assert rows[0]["trend"] is None and rows[0]["last5"] == "—"        # recent sample too small


def test_builds_for_pitcher_and_hitter(db):
    from models import Player
    p = pdash.build(db, db.get(Player, 1), today=TODAY)
    assert p["side"] == "pitching" and p["last"]["side"] == "pitching"
    assert dict(p["last"]["stats"])["FB velo"] != "—"
    assert p["season"]["games"] == 5 and all(r["last5"] == "—" for r in p["season"]["rows"])   # only 5 games
    assert [b["pitches"] for b in p["work"]["bullpens"]]
    h = pdash.build(db, db.get(Player, 11), today=TODAY)
    assert h["side"] == "hitting" and h["season"]["games"] == 7 and h["last"]["pas"]
    assert h["season"]["rows"][0]["value"].startswith(".")
    # asking for a side he doesn't have falls back to his own
    assert pdash.build(db, db.get(Player, 11), side="pitching", today=TODAY)["side"] == "hitting"


def test_two_way_player_gets_both_sides(monkeypatch, db):
    import analytics.player_report as pr
    import analytics.hitter_report as hr
    monkeypatch.setattr(pr, "pitcher_games", lambda db, pid, season_id=None: [1])
    monkeypatch.setattr(hr, "hitter_games", lambda db, pid, season_id=None: [1])
    assert pdash.sides(db, NS(player_id=99, is_pitcher=True)) == ["pitching", "hitting"]
    monkeypatch.setattr(hr, "hitter_games", lambda db, pid, season_id=None: [])
    assert pdash.sides(db, NS(player_id=99, is_pitcher=True)) == ["pitching"]


def test_next_game_shows_published_report_only(monkeypatch, db):
    import analytics.coach_dashboard as cd
    from models import AdvanceReport
    monkeypatch.setattr(cd, "next_game", lambda db, today=None: {"opponent_team_id": 1, "intrasquad": False,
                                                                  "opponent": "Washburn"})
    assert pdash.next_game(db)["report"] is None
    db.add(AdvanceReport(report_id=900, opponent_team_id=1, title="Washburn series", published=False))
    db.flush()
    assert pdash.next_game(db)["report"] is None
    db.get(AdvanceReport, 900).published = True
    db.flush()
    assert pdash.next_game(db)["report"]["title"] == "Washburn series"
    db.rollback()


def test_player_nav_lands_on_dashboard():
    import nav
    import stats_only
    for pitcher in (True, False):
        keys = [p.key for s in nav.build_nav_sections("Player", None, pitcher) for p in s.pages]
        assert "dashboard" in keys
    assert stats_only.PLAYER_SIDEBAR[0] == ("Home", ["dashboard"])
    assert nav.PLAYER_SIDEBAR[0] == ("Home", ["dashboard"])


def test_pitchers_get_scouting_reports(monkeypatch):
    import nav
    for mode in ("off", "on"):
        monkeypatch.setenv("GBO_STATS_ONLY", mode)
        for pitcher in (True, False):
            keys = [p.key for s in nav.build_nav_sections("Player", None, pitcher) for p in s.pages]
            assert "advance_scouting" in keys, (mode, pitcher)


def test_next_game_skips_an_old_series_report(monkeypatch, db):
    """Dec 24 2026: a report on the same opponent from an old series isn't 'up'."""
    import analytics.coach_dashboard as cd
    from models import AdvanceReport
    game_day = dt.date(2027, 3, 5)
    monkeypatch.setattr(cd, "next_game", lambda db, today=None: {"opponent_team_id": 1, "intrasquad": False,
                                                                  "opponent": "Washburn", "date": game_day})
    db.add(AdvanceReport(report_id=901, opponent_team_id=1, title="Last spring", published=True,
                         series_date=dt.date(2026, 3, 6)))
    db.add(AdvanceReport(report_id=902, opponent_team_id=1, title="Undated, old", published=True,
                         created_at=dt.datetime(2026, 4, 1), updated_at=dt.datetime(2026, 4, 1)))
    db.flush()
    assert pdash.next_game(db, today=dt.date(2027, 3, 1))["report"] is None
    db.add(AdvanceReport(report_id=903, opponent_team_id=1, title="This series", published=True,
                         series_date=dt.date(2027, 3, 5)))
    db.flush()
    assert pdash.next_game(db, today=dt.date(2027, 3, 1))["report"]["title"] == "This series"
    db.rollback()
