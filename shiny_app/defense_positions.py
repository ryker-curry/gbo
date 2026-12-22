"""Who is at every defensive position on every pitch (Dec 21 2026, Ryker).

Built only from what Game Tracking already records, for either team:
  - the lineup's starting positions (GameLineupSlot / OpponentLineupSlot
    .starting_position_id),
  - substitutions (LineupSubstitution / OpponentLineupSubstitution), whose
    new_position_id is the position the incoming player takes (NULL = the
    spot's current position),
  - position switches with no sub (DefensivePositionSwitch).

Every in-game event is anchored at pitch_sequence_at_entry = the game's pitch
count when it happened, so it applies to pitches whose pitch_sequence is
GREATER than that number. The pitcher comes from pitcher tracking, so only
the eight field positions are checked here; DH, extra hitters and a pitcher
batting in the lineup are ignored.
"""

FIELD_POSITIONS = ("C", "1B", "2B", "3B", "SS", "LF", "CF", "RF")


def _slot_events(slot):
    """(entry, created_at, kind, player_id, position_id) for one lineup spot,
    in the order they happened. Works for our slots and theirs."""
    events = []
    for s in (getattr(slot, "substitutions", None) or []):
        pid = getattr(s, "player_id", None)
        if pid is None:
            pid = getattr(s, "opponent_player_id", None)
        events.append((s.pitch_sequence_at_entry, s.created_at, 0, pid, getattr(s, "new_position_id", None)))
    for w in (getattr(slot, "position_switches", None) or []):
        events.append((w.pitch_sequence_at_entry, w.created_at, 1, None, w.new_position_id))
    events.sort(key=lambda e: (e[0], e[1] is None, e[1] or 0, e[2]))
    return events


def slot_state_at(slot, pitch_sequence=None):
    """(player_id, position_id) in this lineup spot for the pitch numbered
    pitch_sequence. None = right now (after every event so far)."""
    player = getattr(slot, "player_id", None)
    if player is None:
        player = getattr(slot, "opponent_player_id", None)
    position = getattr(slot, "starting_position_id", None)
    for entry, _created, kind, pid, pos in _slot_events(slot):
        if pitch_sequence is not None and entry >= pitch_sequence:
            break
        if kind == 0:
            player = pid
        if pos is not None:
            position = pos
    return player, position


def defense_at(slots, position_names, pitch_sequence=None):
    """Who is at each field position for one team.

    slots: that team's lineup spots (one squad for us).
    position_names: {position_id: "C", ...}.
    Returns {"by_position": {"C": player_id, ...}, "missing": [...],
    "duplicates": {"C": [ids], ...}, "ok": bool}."""
    found = {}
    for slot in slots:
        player, pos_id = slot_state_at(slot, pitch_sequence)
        name = position_names.get(pos_id) if pos_id is not None else None
        if name in FIELD_POSITIONS and player is not None:
            found.setdefault(name, []).append(player)
    by_position = {p: ids[0] for p, ids in found.items() if len(ids) == 1}
    duplicates = {p: ids for p, ids in found.items() if len(ids) > 1}
    missing = [p for p in FIELD_POSITIONS if p not in found]
    return {"by_position": by_position, "missing": missing, "duplicates": duplicates,
            "ok": not missing and not duplicates}


def problem_text(result, team_label):
    """Plain-English reason the defense isn't complete, or None."""
    parts = []
    if result["missing"]:
        parts.append("no one at " + ", ".join(result["missing"]))
    if result["duplicates"]:
        parts.append("two players at " + ", ".join(result["duplicates"]))
    if not parts:
        return None
    return f"{team_label}'s defense isn't set: " + "; ".join(parts) + "."
