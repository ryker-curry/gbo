"""Keep pitch numbers and everything anchored to them in step when a pitch is
removed (Dec 21 2026, Ryker).

Runner events, forced half-inning ends, pitching changes, lineup and opponent
substitutions, opponent lineup restarts and position moves all say "this
happened right after pitch N". When pitch N is deleted (Pitch Log) or undone
(Live Tracking), close_gap renumbers every later pitch down by one and moves
every anchor at N or later down by one, so the game keeps numbers 1..n with no
gaps and every change still applies to the same pitches as before. Anything
anchored right after the removed pitch now sits right after the pitch before
it, so it still applies to the next pitch recorded.
"""
from models import (
    GamePitch, GameRunnerEvent, GameForcedHalfInningEnd, PitchingChange, LineupSubstitution,
    OpponentLineupSubstitution, OpponentLineupRestart, DefensivePositionSwitch,
)

ANCHORS = (
    (GameRunnerEvent, "pitch_sequence_after"),
    (GameForcedHalfInningEnd, "pitch_sequence_after"),
    (PitchingChange, "pitch_sequence_at_entry"),
    (LineupSubstitution, "pitch_sequence_at_entry"),
    (OpponentLineupSubstitution, "pitch_sequence_at_entry"),
    (OpponentLineupRestart, "pitch_sequence_at_entry"),
    (DefensivePositionSwitch, "pitch_sequence_at_entry"),
)


def close_gap(db, game_id, removed_seq):
    """Call after the pitch numbered removed_seq is deleted (before commit)."""
    later = (db.query(GamePitch)
             .filter(GamePitch.game_id == game_id, GamePitch.pitch_sequence > removed_seq)
             .order_by(GamePitch.pitch_sequence.asc()).all())
    for p in later:
        p.pitch_sequence -= 1
        db.flush()
    for model, col_name in ANCHORS:
        col = getattr(model, col_name)
        for row in db.query(model).filter(model.game_id == game_id, col >= removed_seq).all():
            setattr(row, col_name, max(getattr(row, col_name) - 1, 0))
    db.flush()
