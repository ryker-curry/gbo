"""Admin dashboard (Dec 20 2026): freshness flags, quality queue, version check."""

import datetime as dt
import io
import json
import urllib.error

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from analytics import admin_dashboard as adm

TODAY = dt.date(2026, 10, 10)


# ---- on the shared fake season (read-only) ------------------------------------

def test_runs_on_fake_season(db):
    items = adm.freshness(db, TODAY)
    assert [i["key"] for i in items] == ["charting", "smartpark", "rapsodo", "vald", "whoop", "clips"]
    by = {i["key"]: i for i in items}
    assert by["charting"]["status"] == "ok"            # every seeded game is charted + Final
    assert by["smartpark"]["status"] == "info"         # never imported -> no flags yet
    assert by["clips"]["status"] == "watch"            # charted games, no clips
    rows = adm.quality_queue(db, TODAY)
    assert all(r["severity"] in adm.STATUS_ORDER for r in rows)
    assert not any("couldn't run" in r["item"] for r in rows), rows


# ---- event rules on a tiny private database --------------------------------------

@pytest.fixture()
def tiny():
    from tests import seed
    from models import Organization, Role, User, Season
    engine = create_engine("sqlite://")
    seed._nullable(engine)
    db = sessionmaker(bind=engine)()
    db.add(Organization(organization_id=1, organization_name="PSU"))
    db.add(Season(season_id=1, season_name="Fall", start_date=dt.date(2026, 9, 1), end_date=dt.date(2026, 11, 30)))
    db.add(Role(role_id=1, role_name="Administrator"))
    db.add(Role(role_id=2, role_name="Player"))
    db.add(User(user_id=1, organization_id=1, email="a@x.com", first_name="Ad", last_name="Min", role_id=1, active=True))
    db.commit()
    yield db
    db.close()


def _game(db, gid, d, status="Final", home=True, intrasquad=False):
    from models import Game
    db.add(Game(game_id=gid, season_id=1, opponent_name="Washburn", is_intrasquad=intrasquad, is_home=home,
                game_date=d, status=status, created_by_user_id=1))


def _pitch(db, gid, n=1):
    from models import GamePitch
    for i in range(n):
        db.add(GamePitch(game_id=gid, pitch_sequence=i + 1, inning=1, is_our_team_batting=False))


def test_final_game_without_pitches_is_overdue(tiny):
    _game(tiny, 1, TODAY - dt.timedelta(days=3))
    _game(tiny, 2, TODAY, status="Scheduled")                # today: still in its grace day
    _game(tiny, 3, TODAY - dt.timedelta(days=60))            # outside the window: quiet
    tiny.commit()
    by = {i["key"]: i for i in adm.freshness(tiny, TODAY)}
    assert by["charting"]["status"] == "overdue"
    assert "1 Final game" in by["charting"]["detail"]


def test_charted_but_not_final_is_watch(tiny):
    _game(tiny, 1, TODAY - dt.timedelta(days=2), status="In Progress")
    _pitch(tiny, 1, 3)
    tiny.commit()
    assert {i["key"]: i for i in adm.freshness(tiny, TODAY)}["charting"]["status"] == "watch"


def test_smartpark_flags_home_games_only_after_it_goes_live(tiny):
    from models import SmartParkImport
    _game(tiny, 1, TODAY - dt.timedelta(days=20))            # before SmartPark: not flagged
    _game(tiny, 2, TODAY - dt.timedelta(days=10))            # first SmartPark game
    _game(tiny, 3, TODAY - dt.timedelta(days=4))             # home, missing -> flag
    _game(tiny, 4, TODAY - dt.timedelta(days=3), home=False) # away: never flagged
    tiny.add(SmartParkImport(game_id=2, original_filename="sp.csv", file_hash="x", uploaded_by_user_id=1,
                             uploaded_at=dt.datetime(2026, 10, 1), row_count=10, status="success"))
    tiny.commit()
    sp = {i["key"]: i for i in adm.freshness(tiny, TODAY)}["smartpark"]
    assert sp["status"] == "overdue" and sp["detail"].startswith("1 home game")


def test_whoop_stale_connection(tiny):
    from models import Player, WhoopConnection
    tiny.add(Player(player_id=1, first_name="Pat", last_name="Arm", active=True, is_pitcher=True))
    tiny.add(WhoopConnection(player_id=1, status="connected", active=True,
                             last_synced_at=dt.datetime.utcnow() - dt.timedelta(days=5)))
    tiny.commit()
    w = {i["key"]: i for i in adm.freshness(tiny, TODAY)}["whoop"]
    assert w["status"] == "overdue" and "1 of 10" in w["detail"] and "Pat Arm" in w["detail"]


def test_roster_issues(tiny):
    from models import Player, PlayerPitchArsenal, User
    tiny.add(Player(player_id=1, first_name="Sam", last_name="Lee", active=True, is_pitcher=True))
    tiny.add(Player(player_id=2, first_name="sam", last_name="Lee ", active=True, is_pitcher=False))
    tiny.add(Player(player_id=3, first_name="Arm", last_name="Ok", active=True, is_pitcher=True))
    tiny.add(PlayerPitchArsenal(player_id=3, pitch_type_id=1, active=True))
    tiny.add(User(user_id=2, organization_id=1, email="p@x.com", first_name="No", last_name="Link", role_id=2, active=True))
    tiny.commit()
    items = [r["item"] for r in adm.roster_issues(tiny)]
    assert any(i.startswith("Possible duplicate: Sam Lee") for i in items)
    assert "1 pitcher with no pitch arsenal" in items
    assert "1 player account not linked to a player" in items


def test_imports_and_errors(tiny):
    from models import AppError, RapsodoImport
    tiny.add(RapsodoImport(player_id=None, original_filename="pen.csv", file_hash="h", uploaded_by_user_id=1,
                           uploaded_at=dt.datetime(2026, 10, 5), row_count=40, rejected_row_count=6,
                           imported_row_count=34, status="partial", error_summary="Row 3: no pitch type\nRow 9: ..."))
    for _ in range(5):
        tiny.add(AppError(created_at=dt.datetime(2026, 10, 8), fingerprint="abc", error_type="KeyError",
                          message="'velo'", page="Pitcher Deep Dive", location="x.py:f:10"))
    tiny.commit()
    imp = adm.import_issues(tiny, TODAY)
    assert imp[0]["severity"] == "watch" and "6 of 40 rows rejected -- Row 3" in imp[0]["detail"]
    err = adm.error_issues(tiny, TODAY)
    assert err[0]["severity"] == "overdue" and "(5x)" in err[0]["item"]


def test_game_issues_uses_data_health(tiny):
    from types import SimpleNamespace as NS
    g = NS(game_id=7, game_date=TODAY, is_intrasquad=False, is_home=True, opponent_team=None, opponent_name="Emporia")
    fake = lambda db, d0, d1: [
        {"game": g, "grade": "red", "score": 71.0, "checks": [
            {"key": "location", "label": "Pitches with no location", "missing": 30, "weight": 3.0},
            {"key": "final", "label": "Game not marked Final", "missing": 1, "weight": 1.0}]},
        {"game": g, "grade": "green", "score": 99.0, "checks": []}]
    rows = adm.game_issues(tiny, TODAY, check_range=fake)
    assert len(rows) == 1 and rows[0]["severity"] == "overdue" and rows[0]["game_id"] == 7
    assert rows[0]["detail"].startswith("Pitches with no location (30)")


# ---- version check ---------------------------------------------------------------------

INFO = {"parent": "abc123", "committed_at": "2026-12-20T14:00:00Z"}


def test_version_up_to_date_and_behind():
    adm._cache.update(at=0.0, key=None, value=None)
    assert adm.version_status(INFO, fetch=lambda p: {"ahead_by": 1, "commits": [{}]})["status"] == "ok"
    v = adm.version_status(INFO, fetch=lambda p: {"ahead_by": 4, "commits": [
        {"commit": {"message": "Fix replay\n\nmore", "committer": {"date": "2026-12-21T10:00:00Z"}}}]})
    assert v["status"] == "overdue" and v["headline"].startswith("Redeploy needed: 3 newer commits")
    assert '"Fix replay" (2026-12-21)' in v["detail"]


def test_version_not_pushed_and_offline():
    def not_found(p):
        raise urllib.error.HTTPError("u", 404, "nf", {}, io.BytesIO())
    assert adm.version_status(INFO, fetch=not_found)["headline"] == "This version isn't on GitHub"

    def offline(p):
        raise OSError("no network")
    assert adm.version_status(INFO, fetch=offline)["status"] == "info"


def test_no_stamp(tmp_path):
    assert adm.read_build_info(str(tmp_path / "missing.json")) is None
    p = tmp_path / "b.json"
    p.write_text(json.dumps(INFO))
    assert adm.read_build_info(str(p))["parent"] == "abc123"
    assert adm.version_status({}, fetch=lambda p: {})["headline"] == "No build stamp yet"
