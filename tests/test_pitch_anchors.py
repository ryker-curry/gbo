"""Dec 21 2026: deleting/undoing a pitch closes the gap and keeps anchors in step."""
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models as m
import pitch_anchors


@pytest.fixture()
def db():
    eng = create_engine("sqlite://")
    m.Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()


def _pitch(db, seq):
    p = m.GamePitch(game_id=1, pitch_sequence=seq, inning=1, is_our_team_batting=False, our_player_id=1)
    db.add(p)
    return p


def test_delete_middle_pitch_renumbers_and_moves_anchors(db):
    db.add(m.Game(game_id=1, game_date=date(2027, 2, 12), status="In Progress", created_by_user_id=1))
    ps = [_pitch(db, i) for i in range(1, 7)]
    t = datetime(2027, 1, 1)
    db.add(m.LineupSubstitution(lineup_substitution_id=1, game_id=1, lineup_slot_id=1, player_id=5, inning=1,
                                outs_at_entry=0, pitch_sequence_at_entry=3, created_at=t))   # right after pitch 3 (deleted)
    db.add(m.LineupSubstitution(lineup_substitution_id=2, game_id=1, lineup_slot_id=1, player_id=6, inning=1,
                                outs_at_entry=0, pitch_sequence_at_entry=5, created_at=t))   # after pitch 5
    db.add(m.LineupSubstitution(lineup_substitution_id=3, game_id=1, lineup_slot_id=1, player_id=7, inning=1,
                                outs_at_entry=0, pitch_sequence_at_entry=2, created_at=t))   # before: untouched
    db.add(m.DefensivePositionSwitch(position_switch_id=1, game_id=1, lineup_slot_id=1, new_position_id=2, inning=1,
                                     outs_at_entry=0, pitch_sequence_at_entry=6, created_at=t))
    db.commit()
    db.delete(ps[2])
    db.flush()
    pitch_anchors.close_gap(db, 1, 3)
    db.commit()
    seqs = sorted(p.pitch_sequence for p in db.query(m.GamePitch).all())
    assert seqs == [1, 2, 3, 4, 5]
    subs = {s.lineup_substitution_id: s.pitch_sequence_at_entry for s in db.query(m.LineupSubstitution).all()}
    assert subs == {1: 2, 2: 4, 3: 2}
    assert db.query(m.DefensivePositionSwitch).one().pitch_sequence_at_entry == 5


def test_undo_last_pitch_keeps_move_for_next_pitch(db):
    db.add(m.Game(game_id=1, game_date=date(2027, 2, 12), status="In Progress", created_by_user_id=1))
    ps = [_pitch(db, i) for i in range(1, 11)]
    db.add(m.DefensivePositionSwitch(position_switch_id=1, game_id=1, lineup_slot_id=1, new_position_id=2, inning=3,
                                     outs_at_entry=0, pitch_sequence_at_entry=10, created_at=datetime(2027, 1, 1)))
    db.commit()
    db.delete(ps[9])
    db.flush()
    kept = pitch_anchors.close_gap(db, 1, 10)
    assert kept == ["position move"]
    assert "position move logged after it is kept and now applies" in pitch_anchors.kept_text(kept)
    db.commit()
    # next pitch recorded is #10; the move (now after #9) applies to it
    assert db.query(m.DefensivePositionSwitch).one().pitch_sequence_at_entry == 9
