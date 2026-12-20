"""Sports Scientist dashboard (Dec 20 2026)."""

import datetime as dt
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from analytics import sports_science_dashboard as ssd

TODAY = dt.date(2026, 12, 20)


def test_period_range():
    assert ssd.period_range("Fall 2026") == (dt.date(2026, 8, 1), dt.date(2027, 1, 1))
    assert ssd.period_range("Spring 2027") == (dt.date(2027, 1, 1), dt.date(2027, 8, 1))


@pytest.fixture()
def tiny():
    from tests import seed
    from models import Organization, AssessmentCategory, Player
    engine = create_engine("sqlite://")
    seed._nullable(engine)
    db = sessionmaker(bind=engine)()
    db.add(Organization(organization_id=1, organization_name="PSU"))
    db.add(AssessmentCategory(category_id=1, category_name="Jump Power", is_universal=True, display_order=1))
    db.add(AssessmentCategory(category_id=2, category_name="Pitcher-Specific", is_universal=False, display_order=2))
    db.add(AssessmentCategory(category_id=3, category_name="Baseball Performance", is_universal=True, display_order=3))
    db.add(Player(player_id=1, first_name="Pat", last_name="Arm", active=True, is_pitcher=True))
    db.add(Player(player_id=2, first_name="Hal", last_name="Bat", active=True, is_pitcher=False))
    db.add(Player(player_id=3, first_name="Old", last_name="Guy", active=False, is_pitcher=True))
    db.commit()
    yield db
    db.close()


def _assess(db, pid, cid, d):
    from models import Assessment
    db.add(Assessment(player_id=pid, category_id=cid, assessment_date=d, entered_by_user_id=1))


def test_coverage_by_category_and_missing(tiny):
    from models import ValdTest
    _assess(tiny, 1, 1, dt.date(2026, 9, 10))
    _assess(tiny, 1, 2, dt.date(2026, 9, 10))
    _assess(tiny, 3, 1, dt.date(2026, 9, 10))           # inactive: ignored
    _assess(tiny, 2, 1, dt.date(2026, 3, 1))            # last spring: other period
    tiny.add(ValdTest(player_id=2, system="ForceDecks", test_type="CMJ", test_key="k", test_date=dt.date(2026, 10, 1),
                      tested_at=dt.datetime(2026, 10, 1, 9), metrics={}))
    tiny.commit()
    cov = ssd.testing_coverage(tiny, TODAY)
    assert cov["shown"] == "Fall 2026" and not cov["fallback"] and "days_to_retest" not in cov
    cats = {c["category"]: (c["tested"], c["eligible"]) for c in cov["categories"]}
    assert cats == {"Jump Power": (1, 2), "Pitcher-Specific": (1, 1), "VALD ForceDecks": (1, 2)}
    assert "Baseball Performance" not in cats             # no data -> not listed
    miss = {r["name"]: r["missing"] for r in cov["missing"]}
    assert miss == {"Hal Bat": ["Jump Power"], "Pat Arm": ["VALD ForceDecks"]}


def test_coverage_falls_back_when_new_period_is_empty(tiny):
    _assess(tiny, 1, 1, dt.date(2026, 9, 10))
    tiny.commit()
    cov = ssd.testing_coverage(tiny, dt.date(2027, 1, 5))
    assert cov["current"] == "Spring 2027" and cov["shown"] == "Fall 2026" and cov["fallback"]


def test_coverage_with_no_tests(tiny):
    cov = ssd.testing_coverage(tiny, TODAY)
    assert cov["shown"] is None and cov["categories"] == []


def test_decline_watch_uses_latest_two_periods(monkeypatch, tiny):
    from analytics import athlete_performance as ap
    monkeypatch.setattr(ap, "load_tests", lambda db: ({1: {"Fall 2025": {}, "Spring 2026": {}, "Fall 2026": {}}}, {}))
    seen = {}

    def changes(db, a, b):
        seen["pair"] = (a, b)
        return [{"pid": 1, "active": True}, {"pid": 3, "active": False}], {}
    out = ssd.decline_watch(tiny, changes_fn=changes, watch_fn=lambda rows: [r for r in rows])
    assert seen["pair"] == ("Spring 2026", "Fall 2026") and out["n_compared"] == 1 and len(out["rows"]) == 1


def test_decline_watch_needs_two_periods(monkeypatch, tiny):
    from analytics import athlete_performance as ap
    monkeypatch.setattr(ap, "load_tests", lambda db: ({1: {"Fall 2026": {}}}, {}))
    out = ssd.decline_watch(tiny)
    assert out["from"] is None and out["to"] == "Fall 2026"


def test_readiness_filters_to_people_to_watch(tiny):
    p = lambda i, f: NS(player_id=i, first_name=f, last_name="X")
    board = [
        {"player": p(1, "Ok"), "ready": {"status": "good", "label": "Ready", "health": [], "stale_days": 0, "today": {"recovery": 80}}},
        {"player": p(2, "Low"), "ready": {"status": "flag", "label": "Back off", "health": [], "stale_days": 0,
                                          "today": {"recovery": 20}, "sleep_avg_7d": 6.1}},
        {"player": p(3, "Sick"), "ready": {"status": "good", "label": "Ready", "stale_days": 0, "today": None,
                                           "health": [{"label": "Skin temp", "status": "watch"}]}},
    ]
    work = [{"player": p(1, "Ok"), "ratio": 1.0, "zone": "In range"},
            {"player": p(2, "Low"), "ratio": 1.6, "zone": "Outside", "last7": 700, "chronic_week": 400},
            {"player": p(4, "None")}]
    rd = ssd.readiness(tiny, TODAY, board_fn=lambda db, d: board, workload_fn=lambda db, d: work)
    assert rd["whoop_counts"] == {"good": 2, "flag": 1}
    assert [r["name"] for r in rd["whoop_rows"]] == ["Low X", "Sick X"]
    assert rd["workload_tracked"] == 2 and [r["zone"] for r in rd["workload_rows"]] == ["Outside"]


def test_research_status(tiny):
    prog = {"n_pitchers": 10, "velo": 8, "tested_any": 9, "both_any": 7, "rows": []}
    rows = [{"player_id": 1, "player": NS(first_name="Pat", last_name="Arm"), "gap_vs_team": 2.5,
             "read": "Throws harder than his testing predicts", "predicted": 85.0, "actual": 88.0},
            {"player_id": 2, "player": None, "gap_vs_team": 0.2, "read": "In line with his testing"},
            {"player_id": 4, "player": None, "gap_vs_team": None, "read": "No fall fastball yet"}]
    rs = ssd.research_status(tiny, progress_fn=lambda db: prog, velo_fn=lambda db: (rows, {"n_scored": 2, "band": 1.8}))
    assert rs["velo_scored"] == 2 and [r["name"] for r in rs["velo_outliers"]] == ["Pat Arm"]
    assert rs["last_vald"] is None
    broken = ssd.research_status(tiny, progress_fn=lambda db: prog, velo_fn=lambda db: 1 / 0)
    assert broken["velo_outliers"] == []
