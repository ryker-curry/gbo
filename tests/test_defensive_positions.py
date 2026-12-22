"""Dec 21 2026: who is at every position on every pitch (defense_positions +
game_tracking.fielding_defense_problem), checked against a real SQLAlchemy
session on SQLite so the new relationships and columns are exercised too."""
from datetime import datetime, timedelta, date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models as m  # noqa: E402  (paths set in conftest.py)
import defense_positions as dp  # noqa: E402
from modules import game_tracking as gt  # noqa: E402

POS = ["RHP", "LHP", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH", "UTL", "INF", "OF"]


@pytest.fixture()
def db():
    eng = create_engine("sqlite://")
    tables = [m.Base.metadata.tables[t] for t in (
        "positions", "games", "game_lineup_slots", "lineup_substitutions", "opponent_lineup_slots",
        "opponent_lineup_substitutions", "defensive_position_switches", "opponent_players", "opponent_teams",
        "players", "users", "opponent_lineup_restarts", "pitching_changes") if t in m.Base.metadata.tables]
    try:
        m.Base.metadata.create_all(eng, tables=tables)
    except Exception:
        m.Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    for i, n in enumerate(POS, 1):
        s.add(m.Position(position_id=i, position_name=n, display_order=i))
    s.commit()
    yield s
    s.close()


def pid(name):
    return POS.index(name) + 1


def _game(db, **kw):
    g = m.Game(game_id=kw.pop("game_id", 1), game_date=date(2027, 2, 12), status="In Progress", created_by_user_id=1, **kw)
    db.add(g)
    db.flush()
    return g


def _our_lineup(db, game, squad="A", start_player=1):
    order = ["C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH"]
    slots = []
    for i, p in enumerate(order, 1):
        s = m.GameLineupSlot(game_id=game.game_id, squad=squad, batting_order=i,
                             player_id=start_player + i - 1, starting_position_id=pid(p))
        db.add(s)
        slots.append(s)
    db.flush()
    return slots


def _names(db):
    return {p.position_id: p.position_name for p in db.query(m.Position).all()}


def test_full_lineup_ok_and_dh_ignored(db):
    g = _game(db)
    slots = _our_lineup(db, g)
    r = dp.defense_at(slots, _names(db), 1)
    assert r["ok"] and r["by_position"]["C"] == 1 and "DH" not in r["by_position"]


def test_switch_applies_after_its_anchor_only(db):
    g = _game(db)
    slots = _our_lineup(db, g)
    t = datetime(2027, 2, 12, 13, 0)
    # after pitch 40: C (player 1) and 1B (player 2) swap
    db.add(m.DefensivePositionSwitch(game_id=1, lineup_slot_id=slots[0].lineup_slot_id, new_position_id=pid("1B"),
                                     inning=5, outs_at_entry=0, pitch_sequence_at_entry=40, created_at=t))
    db.add(m.DefensivePositionSwitch(game_id=1, lineup_slot_id=slots[1].lineup_slot_id, new_position_id=pid("C"),
                                     inning=5, outs_at_entry=0, pitch_sequence_at_entry=40, created_at=t + timedelta(seconds=5)))
    db.commit()
    db.expire_all()
    slots = db.query(m.GameLineupSlot).order_by(m.GameLineupSlot.batting_order).all()
    assert dp.defense_at(slots, _names(db), 40)["by_position"]["C"] == 1
    assert dp.defense_at(slots, _names(db), 41)["by_position"]["C"] == 2
    assert gt.get_current_slot_position_id(slots[0]) == pid("1B")


def test_half_done_swap_is_flagged(db):
    g = _game(db)
    slots = _our_lineup(db, g)
    db.add(m.DefensivePositionSwitch(game_id=1, lineup_slot_id=slots[0].lineup_slot_id, new_position_id=pid("1B"),
                                     inning=5, outs_at_entry=0, pitch_sequence_at_entry=40, created_at=datetime(2027, 1, 1)))
    db.commit()
    db.expire_all()
    slots = db.query(m.GameLineupSlot).order_by(m.GameLineupSlot.batting_order).all()
    r = dp.defense_at(slots, _names(db), 41)
    assert r["missing"] == ["C"] and r["duplicates"] == {"1B": [1, 2]}
    assert "no one at C" in dp.problem_text(r, "Pitt State")


def test_sub_keeps_or_changes_position_then_switch_order(db):
    g = _game(db)
    slots = _our_lineup(db, g)
    t = datetime(2027, 2, 12, 13, 0)
    # pinch runner 50 for the DH, then he goes to LF while LF (6) moves to... RF? (RF 8 to bench via sub)
    db.add(m.LineupSubstitution(game_id=1, lineup_slot_id=slots[2].lineup_slot_id, player_id=50, inning=6, outs_at_entry=1,
                                pitch_sequence_at_entry=60, created_at=t))  # 2B sub, same position
    db.add(m.LineupSubstitution(game_id=1, lineup_slot_id=slots[0].lineup_slot_id, player_id=51, inning=7, outs_at_entry=0,
                                pitch_sequence_at_entry=70, created_at=t, new_position_id=pid("C")))
    db.commit()
    db.expire_all()
    slots = db.query(m.GameLineupSlot).order_by(m.GameLineupSlot.batting_order).all()
    r = dp.defense_at(slots, _names(db), 71)
    assert r["ok"] and r["by_position"]["2B"] == 50 and r["by_position"]["C"] == 51
    assert dp.defense_at(slots, _names(db), 60)["by_position"]["2B"] == 3


def _state(is_our_batting):
    return {"is_our_batting": is_our_batting, "inning": 1, "outs": 0}


def test_fielding_problem_external_game_both_sides(db):
    team = m.OpponentTeam(team_id=1, team_name="Metro State", created_by_user_id=1)
    db.add(team)
    g = _game(db, is_intrasquad=False, opponent_team_id=1)
    ours = _our_lineup(db, g)
    # we're in the field: full PSU lineup -> no problem
    assert gt.fielding_defense_problem(db, g, _state(False), ours, [], [], 1) is None
    # we're batting: opponent has no lineup -> blocked
    msg = gt.fielding_defense_problem(db, g, _state(True), ours, [], [], 1)
    assert msg and "Metro State has no lineup saved" in msg
    # opponent lineup with no catcher -> blocked naming C
    opp = []
    for i, p in enumerate(["1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH", None], 1):
        db.add(m.OpponentPlayer(opponent_player_id=100 + i, team_id=1, player_name=f"Opp {i}"))
        s = m.OpponentLineupSlot(game_id=1, batting_order=i, opponent_player_id=100 + i,
                                 starting_position_id=pid(p) if p else None)
        db.add(s)
        opp.append(s)
    db.commit()
    msg = gt.fielding_defense_problem(db, g, _state(True), ours, [], opp, 1)
    assert msg and "no one at C" in msg
    # their #9 moves to C -> ok
    db.add(m.DefensivePositionSwitch(game_id=1, opponent_lineup_slot_id=opp[8].opponent_lineup_slot_id,
                                     new_position_id=pid("C"), inning=1, outs_at_entry=0, pitch_sequence_at_entry=0,
                                     created_at=datetime(2027, 1, 1)))
    db.commit()
    db.expire_all()
    opp = db.query(m.OpponentLineupSlot).order_by(m.OpponentLineupSlot.batting_order).all()
    assert gt.fielding_defense_problem(db, g, _state(True), ours, [], opp, 1) is None
    assert gt.get_current_opp_slot_position_id(opp[8]) == pid("C")


def test_intrasquad_checks_the_squad_in_the_field(db):
    g = _game(db, is_intrasquad=True)
    a = _our_lineup(db, g, "A", 1)
    b = _our_lineup(db, g, "B", 20)
    db.commit()
    assert gt.fielding_defense_problem(db, g, _state(True), a, b, [], 1) is None
    b[0].starting_position_id = None  # B's catcher missing; B is in the field when A bats
    db.commit()
    assert "no one at C" in gt.fielding_defense_problem(db, g, _state(True), a, b, [], 1)
    assert gt.fielding_defense_problem(db, g, _state(False), a, b, [], 1) is None


def test_three_squad_not_checked(db):
    g = _game(db, is_intrasquad=True, uses_three_squad_intrasquad=True)
    assert gt.fielding_defense_problem(db, g, _state(True), [], [], [], 1) is None
