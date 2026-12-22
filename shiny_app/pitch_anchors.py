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
    (GameRunnerEvent, "pitch_sequence_after", "runner event"),
    (GameForcedHalfInningEnd, "pitch_sequence_after", "forced half-inning end"),
    (PitchingChange, "pitch_sequence_at_entry", "pitching change"),
    (LineupSubstitution, "pitch_sequence_at_entry", "substitution"),
    (OpponentLineupSubstitution, "pitch_sequence_at_entry", "opponent substitution"),
    (OpponentLineupRestart, "pitch_sequence_at_entry", "opponent new lineup"),
    (DefensivePositionSwitch, "pitch_sequence_at_entry", "position move"),
)


def close_gap(db, game_id, removed_seq):
    """Call after the pitch numbered removed_seq is deleted (before commit).
    Returns what was logged right after the removed pitch (e.g. ["pitching
    change"]) -- those now apply to the next pitch, so callers can say so."""
    later = (db.query(GamePitch)
             .filter(GamePitch.game_id == game_id, GamePitch.pitch_sequence > removed_seq)
             .order_by(GamePitch.pitch_sequence.asc()).all())
    for p in later:
        p.pitch_sequence -= 1
        db.flush()
    kept = []
    for model, col_name, label in ANCHORS:
        col = getattr(model, col_name)
        for row in db.query(model).filter(model.game_id == game_id, col >= removed_seq).all():
            if getattr(row, col_name) == removed_seq:
                kept.append(label)
            setattr(row, col_name, max(getattr(row, col_name) - 1, 0))
    db.flush()
    return kept


def kept_text(kept):
    """' The pitching change logged after it is kept and applies to the next pitch.' or ''."""
    if not kept:
        return ""
    names = sorted(set(kept))
    things = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    one = len(kept) == 1
    return f" The {things} logged after it {'is' if one else 'are'} kept and now {'applies' if one else 'apply'} to the next pitch."
