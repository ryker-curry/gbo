"""
GBO -- logging a bullpen by hand (Jan 2027, Ryker: track bullpens without
Rapsodo, and keep Command Tracker and Bullpen Tracking together).

Every hand-logged pitch is a CommandPitch: pitch type, the call (Level-Zone
code, same as Game Tracking), velo, a 0/1/2 spot score with an optional miss
direction, and, if someone marks it, where the ball crossed the plate.

The 0/1/2 spot score is its own number. Command Execution % is graded in
inches from a marked spot, so the two are never averaged together.

No Shiny here. Callers decide which pitchers the user may see; can_log()
and can_change() decide what he may write.
"""

import re

from sqlalchemy.orm import joinedload
from sqlalchemy.orm.exc import DetachedInstanceError

import strike_zone
from analytics import command_metrics
from analytics.pitch_card import PITCH_DIGIT
from models import (BullpenFeedback, BullpenPitch, BullpenSession, CommandPitch, PitchType, PlayerPitchArsenal,
                    RapsodoPitch, Video)

SCORES = {2: "Hit spot", 1: "Close", 0: "Not close"}
MIN_RATE = 5   # GBO-wide rule: averages and rates show a dash under 5 chances
VELO_RANGE = (30, 110)
LEVELS = {1: "in the dirt", 2: "knees", 3: "middle height", 4: "up"}
DIGIT_NAMES = {1: "fastball", 2: "curveball", 3: "slider", 4: "changeup or splitter", 5: "cutter"}
VERTICAL = (command_metrics.HIGH_LABEL, command_metrics.LOW_LABEL)


class LogError(ValueError):
    """Message is written for the person logging."""


# --- the call -------------------------------------------------------------

def side_labels(throws):
    """(3B-side label, 1B-side label). Zone 1 is always the 3B side of the plate."""
    if throws == "R":
        return command_metrics.ARM_SIDE_LABEL, command_metrics.GLOVE_SIDE_LABEL
    if throws == "L":
        return command_metrics.GLOVE_SIDE_LABEL, command_metrics.ARM_SIDE_LABEL
    return command_metrics.LEFT_LABEL, command_metrics.RIGHT_LABEL


def parse_call(raw):
    """'24' -> (2, None, 4); '214' -> (2, 1, 4); blank -> None."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"[0-9]{2,3}", raw):
        raise LogError('A call is 2 digits (level, zone) like 24, or 3 (level, pitch, zone) like 214.')
    level, zone = int(raw[0]), int(raw[-1])
    digit = int(raw[1]) if len(raw) == 3 else None
    if level not in strike_zone.LEVEL_TO_PLATE_Z:
        raise LogError("The first digit is the level, 1 to 4.")
    if digit is not None and digit not in DIGIT_NAMES:
        raise LogError("The middle digit is the pitch, 1 to 5.")
    if zone not in strike_zone.ZONE_TO_PLATE_X:
        raise LogError("The last digit is the zone, 1 to 5.")
    return level, digit, zone


def call_text(level, zone, throws):
    first, last = (s.lower() for s in side_labels(throws))
    where = {1: f"off the plate, {first}", 2: f"{first} third", 3: "middle third", 4: f"{last} third", 5: f"off the plate, {last}"}
    return f"{LEVELS[level]}, {where[zone]}"


def type_for_call(digit, current, his_types):
    """The pitch type a 3-digit call means for this pitcher. The pitch already
    picked wins if it fits the digit (a 2-seam is a 1 too)."""
    if digit is None or PITCH_DIGIT.get(current) == digit:
        return current
    match = next((t for t in his_types if PITCH_DIGIT.get(t) == digit), None)
    if match is None:
        raise LogError(f"{digit} is a {DIGIT_NAMES[digit]}, and that isn't in his arsenal. Pick the pitch type and leave out the middle digit.")
    return match


def call_code(pitch):
    """The Level-Zone code for a saved pitch, or None if it had no call."""
    if pitch.intended_x is None or pitch.intended_z is None:
        return None
    level, zone = strike_zone.call_cell(float(pitch.intended_x), float(pitch.intended_z))
    return f"{level}{zone}"


def full_call(pitch):
    """The call as the staff says it, Level-Pitch-Zone: 214. Just Level-Zone if
    the pitch type has no number."""
    code = call_code(pitch)
    digit = PITCH_DIGIT.get(command_metrics.pitch_type_label(pitch))
    return f"{code[0]}{digit}{code[1]}" if code and digit else code


def miss_of(pitch):
    """Which way a pitch missed, or None. On a scored pitch the saved direction
    is only what someone picked; without one it comes from the marked spot."""
    if pitch.spot_score is None:
        return pitch.miss_direction
    if pitch.spot_score == 2:
        return None
    if pitch.miss_direction or pitch.horizontal_miss is None:
        return pitch.miss_direction
    try:
        throws = _throws(pitch.bullpen)
    except DetachedInstanceError:   # loaded without its bullpen: better no direction than a wrong side
        return None
    said = command_metrics.classify_miss_direction(pitch.horizontal_miss, pitch.vertical_miss, throws)
    return None if said == command_metrics.ON_TARGET_LABEL else said


def code_for_old_zone(zone):
    """A planned script pitch's 1-9 zone (0 = bury) as a Level-Zone code."""
    if zone is None:
        return None
    return "13" if zone == 0 else f"{4 - (zone - 1) // 3}{(zone - 1) % 3 + 2}"


def arsenal(db, player_id):
    """This pitcher's pitch types, or every type if none are set up."""
    types = db.query(PitchType).order_by(PitchType.display_order, PitchType.pitch_type_id).all()
    his = {a.pitch_type_id for a in db.query(PlayerPitchArsenal).filter(
        PlayerPitchArsenal.player_id == player_id, PlayerPitchArsenal.active.is_(True))}
    return [t.type_name for t in types if t.pitch_type_id in his] or [t.type_name for t in types]


# --- who may write --------------------------------------------------------

def can_log(db, bullpen, user_id, staff_can_edit, own_player_id):
    """Staff with edit rights, or the pitcher in his own bullpen as long as
    nobody else logged pitches in it."""
    if bullpen is None:
        return False
    if staff_can_edit:
        return True
    if own_player_id is None or user_id is None or bullpen.player_id != own_player_id:
        return False
    owners = {u for (u,) in db.query(CommandPitch.logged_by_user_id).filter(CommandPitch.bullpen_id == bullpen.bullpen_id).distinct()}
    return not (owners - {user_id})


def can_change(db, pitch, user_id, staff_can_edit, own_player_id):
    return pitch is not None and can_log(db, pitch.bullpen, user_id, staff_can_edit, own_player_id)


def own_open_bullpens(db, player_id, user_id, since):
    """His bullpens since a date that he can still log in, newest first."""
    rows = (db.query(BullpenSession).options(joinedload(BullpenSession.bullpen_type))
            .filter(BullpenSession.player_id == player_id, BullpenSession.session_date >= since)
            .order_by(BullpenSession.session_date.desc(), BullpenSession.bullpen_id.desc()).all())
    taken = {b for b, u in db.query(CommandPitch.bullpen_id, CommandPitch.logged_by_user_id)
             .filter(CommandPitch.bullpen_id.in_([b.bullpen_id for b in rows])).distinct() if u != user_id}
    return [b for b in rows if b.bullpen_id not in taken]


# --- saving ---------------------------------------------------------------

def _velo(raw):
    raw = str(raw if raw is not None else "").strip()
    if not raw:
        return None
    try:
        v = float(raw)
    except ValueError:
        raise LogError("Velo should be a number, like 88.4.")
    if not VELO_RANGE[0] <= v <= VELO_RANGE[1]:   # also catches nan
        raise LogError(f"Velo should be between {VELO_RANGE[0]} and {VELO_RANGE[1]} mph.")
    return round(v, 1)


def _spot(xz):
    """(x, z) of a marked spot, or None when it wasn't marked."""
    if xz is None or (xz[0] is None and xz[1] is None):
        return None
    if xz[0] is None or xz[1] is None:
        raise LogError("Mark the actual spot by tapping the zone.")
    x, z = float(xz[0]), float(xz[1])
    if not (-9 < x < 9 and -3 < z < 9):
        raise LogError("That spot is too far off the plate. Tap the zone to mark it.")
    return x, z


def _fields(db, throws, pitch_type, his_types, call, velo, score, miss, spot, notes, keep=None):
    """Checked column values for one pitch. keep: the pitch being edited, so an
    unchanged call keeps the exact point it was clicked at."""
    parsed = parse_call(call)
    velo, spot = _velo(velo), _spot(spot)
    if parsed:
        pitch_type = type_for_call(parsed[1], pitch_type, his_types)
    elif score is not None or spot is not None:
        raise LogError("Enter the call first, so the score means something.")
    if score is not None and score not in SCORES:
        raise LogError("Score it 0, 1 or 2.")
    row = db.query(PitchType).filter(PitchType.type_name == pitch_type).first()
    if row is None:
        raise LogError("Pick the pitch type.")
    x = z = None
    if parsed:
        level, _digit, zone = parsed
        if keep is not None and call_code(keep) == f"{level}{zone}":
            x, z = float(keep.intended_x), float(keep.intended_z)
        else:
            x, z = (round(v, 3) for v in strike_zone.decode_pitch_code(level, zone))
    out = {"pitch_type_id": row.pitch_type_id, "intended_x": x, "intended_z": z, "velocity": velo,
           "notes": (notes or "").strip()[:2000] or None, "spot_score": score,
           "actual_x": spot[0] if spot else None, "actual_z": spot[1] if spot else None,
           **command_metrics.compute_command_pitch_fields(x, z, *(spot or (None, None)), throws)}
    if score == 2:
        out["miss_direction"] = None
    elif score is not None:
        up_down, side = miss or (None, None)
        if (up_down and up_down not in VERTICAL) or (side and side not in side_labels(throws)):
            raise LogError("Pick the miss direction again.")
        out["miss_direction"] = " ".join(x for x in (up_down, side) if x) or None
    return out


def _throws(bullpen):
    return bullpen.player.throws if bullpen.player else None


def add_pitch(db, bullpen, user_id, *, pitch_type, call="", velo=None, score=None, miss=None, spot=None, notes=None):
    """Saves the next pitch and returns it. Raises LogError if something's off.
    The caller has already checked can_log()."""
    his = arsenal(db, bullpen.player_id)
    fields = _fields(db, _throws(bullpen), pitch_type, his, call, velo, score, miss, spot, notes)
    p = CommandPitch(bullpen_id=bullpen.bullpen_id, pitch_number=next_number(db, bullpen.bullpen_id),
                     source="manual", logged_by_user_id=user_id, **fields)
    db.add(p)
    db.commit()
    return p


def edit_pitch(db, pitch, *, pitch_type, call="", velo=None, score=None, miss=None, spot=None, notes=None):
    b = pitch.bullpen
    his = arsenal(db, b.player_id)
    for k, v in _fields(db, _throws(b), pitch_type, his, call, velo, score, miss, spot, notes, keep=pitch).items():
        setattr(pitch, k, v)
    db.commit()


def mark_spot(db, pitch, spot):
    """Saves where the ball crossed, (plate_x, plate_z) in feet, or clears it
    with None. The 0/1/2 score and a miss direction someone picked stay put."""
    spot = _spot(spot)
    if spot is not None and pitch.intended_x is None:
        raise LogError("Add this pitch's call first, then mark where it crossed.")
    fields = command_metrics.compute_command_pitch_fields(
        float(pitch.intended_x) if pitch.intended_x is not None else None, float(pitch.intended_z) if pitch.intended_z is not None else None,
        *(spot or (None, None)), _throws(pitch.bullpen))
    if pitch.spot_score is not None:
        fields["miss_direction"] = pitch.miss_direction   # only ever what was picked; see miss_of()
    for k, v in fields.items():
        setattr(pitch, k, v)
    pitch.actual_x, pitch.actual_z = (round(v, 3) for v in spot) if spot else (None, None)
    db.commit()


def delete_pitch(db, pitch):
    """Removes a pitch and closes the gap, so numbers still match the order thrown."""
    bullpen_id, number = pitch.bullpen_id, pitch.pitch_number
    db.delete(pitch)
    for p in db.query(CommandPitch).filter(CommandPitch.bullpen_id == bullpen_id, CommandPitch.pitch_number > number):
        p.pitch_number -= 1
    db.commit()
    return number


def next_number(db, bullpen_id):
    top = (db.query(CommandPitch.pitch_number).filter(CommandPitch.bullpen_id == bullpen_id)
           .order_by(CommandPitch.pitch_number.desc()).first())
    return (top[0] if top else 0) + 1


def planned_pitch(db, bullpen_id, number):
    """(pitch type, call code) from the session's script for this pitch, if it has one."""
    p = db.query(BullpenPitch).filter(BullpenPitch.bullpen_id == bullpen_id, BullpenPitch.pitch_number == number).first()
    return (p.pitch_type.type_name if p.pitch_type else None, code_for_old_zone(p.target_zone)) if p else None


def start_own_bullpen(db, player_id, user_id, bullpen_type_id, day, notes=None):
    b = BullpenSession(player_id=player_id, bullpen_type_id=bullpen_type_id, session_date=day,
                       overall_notes=(notes or "").strip()[:2000] or None, created_by_user_id=user_id)
    db.add(b)
    db.commit()
    return b.bullpen_id


def can_remove_own(db, bullpen, user_id):
    """A pitcher can remove a bullpen he started while nothing is in it."""
    if bullpen is None or user_id is None or bullpen.created_by_user_id != user_id or bullpen.video_url or bullpen.source_assignment_id:
        return False
    return not any(db.query(t.bullpen_id).filter(t.bullpen_id == bullpen.bullpen_id).first()
                   for t in (CommandPitch, BullpenPitch, RapsodoPitch, Video, BullpenFeedback))


# --- reading --------------------------------------------------------------

def _pct(n, of):
    return round(100 * n / of, 1) if of >= MIN_RATE else None


def spot_stats(pitches):
    """Hit spot % = pitches scored 2 / pitches scored.
    Execution score = points / most points possible (2 per scored pitch), so a
    1 earns half credit: 10 twos and 10 ones in 25 pitches is 30 of 50, 60%.
    Pitches saved without a score are left out of both."""
    scores = [p.spot_score for p in pitches if p.spot_score is not None]
    return {"scored": len(scores), "hits": scores.count(2), "close": scores.count(1), "off": scores.count(0),
            "hit_pct": _pct(scores.count(2), len(scores)),
            "points": sum(scores), "possible": 2 * len(scores),
            "exec_score": round(100 * sum(scores) / (2 * len(scores)), 1) if len(scores) >= MIN_RATE else None}


def _common_miss(pitches):
    """Most frequent recorded miss direction, 'Low Arm Side (3 of 5)', or None.
    Ties and single misses don't count as a pattern."""
    seen = [d for d in (miss_of(p) for p in pitches if p.spot_score in (0, 1)) if d]
    counts = sorted(((seen.count(d), d) for d in set(seen)), reverse=True)
    if not counts or counts[0][0] < 2 or (len(counts) > 1 and counts[1][0] == counts[0][0]):
        return None
    return f"{counts[0][1]} ({counts[0][0]} of {len(seen)})"


def summary(pitches):
    """{"all": row, "types": [(pitch type, row), ...]}, most-thrown first."""
    def row(ps):
        velos = [float(p.velocity) for p in ps if p.velocity is not None]
        return {"n": len(ps), **spot_stats(ps), "velo": sum(velos) / len(velos) if velos else None,
                "velo_max": max(velos) if velos else None, "velo_n": len(velos), "miss": _common_miss(ps)}
    groups = {}
    for p in pitches:
        groups.setdefault(command_metrics.pitch_type_label(p), []).append(p)
    return {"all": row(pitches), "types": [(t, row(ps)) for t, ps in sorted(groups.items(), key=lambda kv: -len(kv[1]))]}


def result_text(pitch):
    """'1, close, Low Arm Side' or 'missed by 4.2 in (High)', or None."""
    if pitch.spot_score is not None:
        return ", ".join(x for x in (f"{pitch.spot_score}, {SCORES[pitch.spot_score].lower()}", miss_of(pitch)) if x)
    if pitch.miss_distance is not None:
        d = float(pitch.miss_distance)
        return "hit the spot" if d < 0.05 else f"missed by {d:.1f} in" + (f" ({pitch.miss_direction})" if pitch.miss_direction else "")
    return None
