"""Dec 2026 Coach Dashboard: next game, team snapshot, who's hot / cold,
opponent D2 lines, and coaches landing on it in stats-only mode."""
from datetime import date, timedelta
from types import SimpleNamespace as N

from analytics import coach_dashboard as cd


def test_opponent_names_match_d2_lines():
    for gbo_name, d2_name in [("Metro State", "MSU Denver"), ("Colorado - Colorado Springs", "UCCS"),
                              ("Minnesota State - Mankato", "Minnesota State"), ("Truman State", "Truman"),
                              ("Southeastern Oklahoma", "Southeastern Oklahoma State"), ("Augustana (S.D.)", "Augustana"),
                              ("Arkansas - Fort Smith", "Arkansas-Fort Smith"), ("Washburn", "Washburn")]:
        name, line = cd.opponent_d2_line(gbo_name)
        assert name == d2_name and line["OPS"] is not None
    assert cd.opponent_d2_line("Crowder Roughriders") == (None, None)   # JUCO, not D2
    assert cd.opponent_d2_line("") == (None, None)


def test_psu_d2_line_matches_published_team_stats():
    psu = cd.d2_team_lines()["Pittsburg State"]
    assert (psu["OBP"], psu["SLG"], psu["ERA"], psu["WHIP"]) == (0.479, 0.582, 4.68, 1.39)


def _row(gap):
    return {"player_id": 1, "gap": gap}


def test_hot_cold_thresholds_and_direction():
    hot, cold = cd.split_hot_cold([_row(0.060), _row(0.039), _row(-0.050), _row(-0.010)], "hitter")
    assert [r["gap"] for r in hot] == [0.060] and [r["gap"] for r in cold] == [-0.050]
    # pitchers: LOWER FIP is hot
    hot, cold = cd.split_hot_cold([_row(-1.10), _row(0.80), _row(0.50)], "pitcher")
    assert [r["gap"] for r in hot] == [-1.10] and [r["gap"] for r in cold] == [0.80]
    many = [_row(0.05 + i / 1000) for i in range(10)]
    assert len(cd.split_hot_cold(many, "hitter")[0]) == cd.MAX_PER_LIST


def test_last_n_games_are_his_own_most_recent():
    d0 = date(2026, 3, 1)
    ps = [N(game_id=g, game=N(game_date=d0 + timedelta(days=g))) for g in range(1, 9)]
    assert cd._last_n_game_ids(ps) == {4, 5, 6, 7, 8}


def test_dashboard_on_seeded_season(db):
    seasons = cd.dashboard_seasons(db)
    assert seasons, "seed has finished games"
    sid = seasons[0][0]
    snap = cd.team_snapshot(db, sid)
    assert snap["w"] + snap["l"] + snap["t"] == snap["games"]
    from models import Player
    ids = [p.player_id for p in db.query(Player).all()]
    hc = cd.hot_cold(db, sid, ids)
    assert set(hc) == {"hitters", "pitchers", "qualified"}
    for hot, cold in (hc["hitters"], hc["pitchers"]):
        assert len(hot) <= cd.MAX_PER_LIST and len(cold) <= cd.MAX_PER_LIST
    cd.next_game(db)   # no crash with or without a scheduled game


def test_display_renders(db):
    import coach_dashboard_display as cdd
    sid, name = cd.dashboard_seasons(db)[0]
    from models import Player
    players = db.query(Player).all()
    names = {p.player_id: p.first_name for p in players}
    for focus in ("both", "pitching", "hitting"):
        str(cdd.team_snapshot_card(cd.team_snapshot(db, sid), name, focus))
        str(cdd.hot_cold_card(cd.hot_cold(db, sid, list(names)), names, name, focus))
    ng = {"game_id": 1, "date": date(2027, 1, 29), "opponent": "Metro State", "home": None, "status": "Scheduled",
          "opponent_team_id": 20, "intrasquad": False, "d2_name": "MSU Denver",
          "d2_line": cd.d2_team_lines()["MSU Denver"], "then": [{"opponent": "Adams State", "date": date(2027, 1, 30), "home": None}],
          "days_away": 43}
    html = str(cdd.next_game_card(ng, "dash_scout"))
    assert "MSU Denver 2026 season" in html and "Adams State" in html and "Scouting report" in html
    assert "No games on the schedule" in str(cdd.next_game_card(None))


def test_coaches_land_on_dashboard_in_stats_only(monkeypatch):
    import stats_only
    monkeypatch.setenv("GBO_STATS_ONLY", "on")
    for role in ("Head Coach", "Coach"):
        assert "dashboard" in stats_only.allowed_pages(role)
        assert stats_only.sidebar_groups(role)[0] == ("Home", ["dashboard"])
    for role in ("Strength Coach", "Athletic Trainer", "Sports Scientist"):
        assert "dashboard" not in stats_only.allowed_pages(role)
    assert "dashboard" in stats_only.allowed_pages("Player")   # Dec 20 2026: player home
