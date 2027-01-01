"""Logging a bullpen by hand (services/bullpen_log.py): in-memory SQLite."""
import datetime as dt
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models as m
import strike_zone
from services import bullpen_hub as hub, bullpen_log as blog

DAY = dt.date(2027, 1, 1)
COACH, PITCHER, OTHER = 10, 11, 12


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    m.Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, autoflush=False)()
    s.add_all([
        m.Player(player_id=1, team_id=1, first_name="A", last_name="One", is_pitcher=True, active=True, throws="R"),
        m.Player(player_id=2, team_id=1, first_name="B", last_name="Two", is_pitcher=True, active=True, throws="L"),
        *[m.PitchType(pitch_type_id=i, type_name=n, display_order=i) for i, n in
          enumerate(("4-Seam Fastball", "2-Seam Fastball", "Cutter", "Slider", "Changeup"), 1)],
        *[m.PlayerPitchArsenal(player_id=1, pitch_type_id=i, active=True) for i in (1, 2, 4)],
        m.BullpenType(bullpen_type_id=1, type_name="Standard Bullpen", display_order=1),
        *[m.User(user_id=u, organization_id=1, email=str(u), first_name="U", last_name=str(u), role_id=1, active=True, player_id=p)
          for u, p in ((COACH, None), (PITCHER, 1), (OTHER, 2))],
        m.BullpenSession(bullpen_id=1, player_id=1, bullpen_type_id=1, session_date=DAY, created_by_user_id=COACH),
        m.BullpenSession(bullpen_id=2, player_id=2, bullpen_type_id=1, session_date=DAY, created_by_user_id=COACH),
    ])
    s.commit()
    yield s
    s.close()


def pen(db, n=1):
    return db.get(m.BullpenSession, n)


def add(db, user=COACH, n=1, **kw):
    return blog.add_pitch(db, pen(db, n), user, **{"pitch_type": "4-Seam Fastball", "call": "24", "score": 2, **kw})


def test_every_call_round_trips():
    for level in strike_zone.LEVEL_TO_PLATE_Z:
        for zone in strike_zone.ZONE_TO_PLATE_X:
            x, z = strike_zone.decode_pitch_code(level, zone)
            assert blog.call_code(NS(intended_x=round(x, 3), intended_z=round(z, 3))) == f"{level}{zone}"
    assert blog.parse_call("214") == (2, 1, 4) and blog.parse_call(" 24 ") == (2, None, 4) and blog.parse_call("") is None


@pytest.mark.parametrize("bad", ["2", "54", "26", "264", "2144", "ab", "0", "20", "२४"])
def test_bad_calls(bad):
    with pytest.raises(blog.LogError):
        blog.parse_call(bad)


def test_old_script_zones_match_the_grid():
    for zone in range(10):
        level, _d, col = blog.parse_call(blog.code_for_old_zone(zone))
        assert strike_zone.derive_old_zone(*strike_zone.decode_pitch_code(level, col)) == zone if zone else level == 1


def test_sides_flip_for_a_lefty():
    assert "arm side" in blog.call_text(2, 1, "R") and "glove side" in blog.call_text(2, 1, "L")


def test_middle_digit_picks_the_pitch(db):
    assert add(db, call="234").pitch_type.type_name == "Slider"
    assert add(db, call="214", pitch_type="Slider").pitch_type.type_name == "4-Seam Fastball"
    assert add(db, call="214", pitch_type="2-Seam Fastball").pitch_type.type_name == "2-Seam Fastball"   # also a 1
    with pytest.raises(blog.LogError, match="arsenal"):
        add(db, call="254")


def test_scored_pitch(db):
    p = add(db, score=1, velo="88.4", miss=("Low", "Arm Side"))
    assert (p.spot_score, float(p.velocity), p.miss_direction) == (1, 88.4, "Low Arm Side")
    assert p.actual_x is None and p.miss_distance is None      # a score by eye never becomes inches
    assert add(db, score=2, miss=("Low", None)).miss_direction is None
    assert blog.result_text(p) == "1, close, Low Arm Side"


def test_marked_spot(db):
    p = add(db, score=None, spot=(1.5, 1.0))
    assert p.spot_score is None and float(p.miss_distance) > 0 and p.miss_direction == "Low Glove Side"


def test_velo_only_and_bad_input(db):
    p = add(db, call="", score=None, velo=90)
    assert p.intended_x is None and float(p.velocity) == 90
    for bad in ({"call": "", "score": 2}, {"velo": "fast"}, {"velo": "884"}, {"velo": "nan"}, {"score": 3},
                {"score": None, "spot": (1.0, None)}, {"score": 1, "miss": ("Left", None)}, {"pitch_type": "Knuckleball"}):
        with pytest.raises(blog.LogError):
            add(db, **bad)
    assert db.query(m.CommandPitch).count() == 1


def test_edit_and_delete(db):
    a, b, c = (add(db, velo=v) for v in (88, 89, 90))
    blog.edit_pitch(db, b, pitch_type="Slider", call="13", velo="80", score=0, miss=(None, "Glove Side"))
    assert (b.pitch_type.type_name, blog.call_code(b), b.spot_score, b.miss_direction, b.pitch_number) == ("Slider", "13", 0, "Glove Side", 2)
    blog.delete_pitch(db, a)
    assert [(p.pitch_number, float(p.velocity)) for p in db.query(m.CommandPitch).order_by(m.CommandPitch.pitch_number)] == [(1, 80), (2, 90)]
    assert add(db).pitch_number == 3


def test_who_can_log(db):
    def ok(n, user, staff, own):
        return blog.can_log(db, pen(db, n), user, staff, own)
    assert ok(1, PITCHER, False, 1) and ok(1, COACH, True, None)
    assert not ok(2, PITCHER, False, 1)          # someone else's bullpen
    assert not ok(1, COACH, False, None)         # read-only staff
    add(db, user=PITCHER)
    assert ok(1, PITCHER, False, 1)
    p = add(db, user=COACH)
    assert not ok(1, PITCHER, False, 1)          # a coach is charting it
    assert not blog.can_change(db, p, PITCHER, False, 1)
    assert blog.own_open_bullpens(db, 1, PITCHER, DAY) == []


def test_remove_own_only_while_empty(db):
    bid = blog.start_own_bullpen(db, 1, PITCHER, 1, DAY)
    assert blog.can_remove_own(db, pen(db, bid), PITCHER) and not blog.can_remove_own(db, pen(db), PITCHER)
    add(db, user=PITCHER, n=bid)
    assert not blog.can_remove_own(db, pen(db, bid), PITCHER)


def test_summary_and_trend(db):
    for score, velo, miss in ((2, 88, None), (2, 90, None), (1, 89, ("Low", None)), (0, None, ("Low", None))):
        add(db, score=score, velo=velo, miss=miss)
    a = blog.summary(db.query(m.CommandPitch).all())["all"]
    assert (a["hits"], a["scored"], a["hit_pct"], a["exec_score"]) == (2, 4, None, None)     # under 5 shows a dash
    assert a["velo"] == 89 and a["velo_max"] == 90 and a["miss"] == "Low (2 of 2)"
    add(db, score=2, velo=91)
    a = blog.summary(db.query(m.CommandPitch).all())["all"]
    assert a["hit_pct"] == 60 and (a["points"], a["possible"], a["exec_score"]) == (7, 10, 70)
    rows = hub.sessions(db, 1)
    assert rows[0]["hit"] == 60 and rows[0]["exec_score"] == 70 and rows[0]["miss"] is None and rows[0]["velo_source"] == "Radar"
    assert hub.progress_points(rows, "4-Seam Fastball", "exec_score") == [(DAY, 70.0, 5, None)]
    assert hub.progress_options(rows) == {"4-Seam Fastball": ["velo", "velo_max", "hit", "exec_score"]}


def test_execution_score_gives_half_credit():
    def score(*scores):
        return blog.spot_stats([NS(spot_score=x) for x in scores])
    full = score(*[2] * 10, *[1] * 10, *[0] * 5)
    assert (full["points"], full["possible"], full["exec_score"], full["hit_pct"]) == (30, 50, 60, 40)
    assert score(*[2] * 10, *[1] * 10, *[0] * 5, None, None) == full      # unscored pitches don't count against him
    assert score(*[2] * 5)["exec_score"] == 100 and score(*[1] * 5)["exec_score"] == 50 and score(*[0] * 5)["exec_score"] == 0
    assert score(2, 2, 2, 2)["exec_score"] is None
