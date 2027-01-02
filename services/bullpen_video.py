"""
GBO -- every bullpen video for a pitcher, with or without a session
(Dec 2026, Ryker: "need to be able to see bullpen video even if a bullpen
session was not created").

Bullpen video is saved in three places: the session's pasted full video
(BullpenSession.video_url), single-pitch clips (BullpenPitch.video_url) and
Video rows (Video Import and Google Drive), which may or may not belong to a
session. The caller decides which players the user may see.
"""

import re

from sqlalchemy.orm import joinedload

from models import BullpenPitch, BullpenSession, BullpenType, CommandPitch, RapsodoPitch, Video
from services.bullpen_log import full_call, miss_of, result_text


KINDS = ("session", "clip", "pitch")


def _general_clips(db):
    """Video rows that aren't tied to one Rapsodo assessment pitch."""
    return db.query(Video).filter(Video.assessment_id.is_(None), Video.video_url.isnot(None), Video.video_url != "")


def _natural(label):
    return [(0, int(t), "") if t.isdigit() else (1, 0, t.lower()) for t in re.split(r"(\d+)", label) if t]


def logged_pitches(db, bullpen_ids):
    """{(bullpen_id, pitch_number): BullpenPitch} for matching labeled clips."""
    if not bullpen_ids:
        return {}
    return _by_number(_session_pitches(db, bullpen_ids))


def _session_pitches(db, bullpen_ids):
    return (db.query(BullpenPitch).options(joinedload(BullpenPitch.pitch_type))
            .filter(BullpenPitch.bullpen_id.in_(list(bullpen_ids))).order_by(BullpenPitch.bullpen_pitch_id).all())


def _by_number(pitches):
    out = {}
    for p in pitches:   # a number logged twice: the first one wins
        out.setdefault((p.bullpen_id, p.pitch_number), p)
    return out


def tracked_pitches(db, bullpen_ids):
    """{(bullpen_id, pitch_number): CommandPitch} -- velo and called vs actual spot."""
    if not bullpen_ids:
        return {}
    return _by_number(db.query(CommandPitch).options(joinedload(CommandPitch.pitch_type), joinedload(CommandPitch.bullpen).joinedload(BullpenSession.player))
                      .filter(CommandPitch.bullpen_id.in_(list(bullpen_ids))).order_by(CommandPitch.command_pitch_id).all())


def rapsodo_pitches(db, bullpen_ids):
    """{(bullpen_id, pitch_number): RapsodoPitch}"""
    if not bullpen_ids:
        return {}
    return _by_number(db.query(RapsodoPitch).options(joinedload(RapsodoPitch.pitch_type))
                      .filter(RapsodoPitch.bullpen_id.in_(list(bullpen_ids))).order_by(RapsodoPitch.rapsodo_pitch_id).all())


# (label, RapsodoPitch column, unit, decimals) -- what shows beside a clip, when it was measured
PITCH_DATA = (("Velo", "velocity", " mph", 1), ("Spin", "total_spin", " rpm", 0), ("Spin efficiency", "spin_efficiency", "%", 0),
              ("Induced vertical break", "vb_spin", " in", 1), ("Horizontal break", "hb_spin", " in", 1),
              ("Release height", "release_height", " ft", 1), ("Extension", "release_extension", " ft", 1))


def _xz(x, z):
    return (float(x), float(z)) if x is not None and z is not None else None


def clip_info(v, logged=None, tracked=None, rapsodo=None):
    """How to show one clip: {"label", "pitch_type", "detail"}. logged: the
    logged pitch with the same number in the same session, if there is one;
    its type is used when the clip has none. Its notes are left out on
    purpose: players see this too, and staff write them in the pitch log.
    tracked: the same pitch from the Command Tracker, if it was tracked there. rapsodo: the same pitch from Rapsodo."""
    kind = v.pitch_type or (logged.pitch_type if logged else None) or (tracked.pitch_type if tracked else None) or (rapsodo.pitch_type if rapsodo else None)
    kind = kind.type_name if kind else None
    name = v.description or "Clip"
    if v.pitch_number:
        label = f"Pitch #{v.pitch_number}" + (f" ({kind})" if kind else "")
    else:
        label = f"{kind} — {name}" if kind else name
    detail = []
    if logged is not None:
        if logged.pitch_type and logged.pitch_type.type_name != kind:
            detail.append(f"logged as {logged.pitch_type.type_name}")
        if logged.target_zone is not None:
            detail.append("intended: bury" if logged.target_zone == 0 else f"intended zone {logged.target_zone}")
    chart, warn = None, None   # the pitch's call and result, for showing beside the video
    said = ["Logged pitch: " + ", ".join(detail)] if detail else []
    detail = []
    # A clip labeled one pitch and tracked as another isn't the same pitch, so show no numbers.
    if tracked is not None and tracked.pitch_type and tracked.pitch_type.type_name != kind:
        warn = f"Pitch #{v.pitch_number} was tracked as a {tracked.pitch_type.type_name}, so check this clip's label"
        said.append(warn)
    elif tracked is not None:
        chart = {"call": full_call(tracked), "score": tracked.spot_score, "result": result_text(tracked), "miss": miss_of(tracked),
                 "pitch_id": tracked.command_pitch_id, "intended": _xz(tracked.intended_x, tracked.intended_z), "actual": _xz(tracked.actual_x, tracked.actual_z),
                 "inches": float(tracked.miss_distance) if tracked.miss_distance is not None else None, "marked": tracked.actual_x is not None,
                 "data": [("Velo", f"{float(tracked.velocity):.1f} mph")] if tracked.velocity is not None else []}
        if tracked.velocity is not None:
            detail.append(f"{float(tracked.velocity):.1f} mph")
        if tracked.spot_score is not None:
            detail.append(("not close", "close", "hit the spot")[tracked.spot_score] + (f" ({miss_of(tracked)})" if miss_of(tracked) else ""))
        elif tracked.miss_distance is not None:
            miss = float(tracked.miss_distance)
            detail.append("hit the spot" if miss < 0.05 else f"missed the spot by {miss:.1f} in" + (f" ({tracked.miss_direction})" if tracked.miss_direction else ""))
    if rapsodo is not None and (rapsodo.pitch_type is None or kind is None or rapsodo.pitch_type.type_name == kind):
        measured = [(name, f"{float(getattr(rapsodo, col)):,.{dp}f}{unit}") for name, col, unit, dp in PITCH_DATA if getattr(rapsodo, col) is not None]
        crossed = _xz(rapsodo.plate_x_ft, rapsodo.plate_z_ft)
        if measured or crossed:
            chart = chart or {"call": None, "score": None, "result": None, "miss": None, "pitch_id": None, "intended": None, "actual": None, "inches": None, "marked": False, "data": []}
            chart["data"] = measured if any(k == "Velo" for k, _v in measured) else chart["data"] + measured
            chart["actual"] = chart["actual"] or crossed
    if detail:
        said.append("Tracked: " + ", ".join(detail))
    return {"label": label, "pitch_type": kind, "detail": ". ".join(said) or None, "chart": chart, "warn": warn, "pitch_number": v.pitch_number}


def clip_order(v):
    """Numbered clips first, in pitch order, then the rest by name (2 before 10)."""
    return (v.pitch_number is None, v.pitch_number or 0, _natural(v.description or ""))


def save_clip_labels(db, bullpen_id, labels):
    """labels: {video_id: (pitch_number or None, pitch_type_id or None)}. Only
    touches this session's clips. Returns how many changed."""
    changed = 0
    for v in db.query(Video).filter(Video.bullpen_id == bullpen_id, Video.video_id.in_(list(labels))).all():
        if (v.pitch_number, v.pitch_type_id) != labels[v.video_id]:
            v.pitch_number, v.pitch_type_id = labels[v.video_id]
            changed += 1
    db.commit()
    return changed


def pitch_types_in(groups):
    """Pitch types that have video, for a filter list."""
    return sorted({c["pitch_type"] for _d, clips in groups for c in clips if c["pitch_type"]})


def only_pitch_type(groups, pitch_type):
    """video_by_date() groups cut down to one pitch type."""
    out = [(d, [c for c in clips if c["pitch_type"] == pitch_type]) for d, clips in groups]
    return [(d, clips) for d, clips in out if clips]


def player_ids_with_video(db, player_ids, sessions=None):
    """sessions: session_ids_with_video() for the same players, if already known."""
    if not player_ids:
        return set()
    ids = {r[0] for r in _general_clips(db).filter(Video.player_id.in_(player_ids)).with_entities(Video.player_id).distinct()}
    sessions = session_ids_with_video(db, player_ids) if sessions is None else sessions
    if sessions:
        ids |= {r[0] for r in db.query(BullpenSession.player_id).filter(BullpenSession.bullpen_id.in_(sessions)).distinct()}
    return ids


def session_ids_with_video(db, player_ids):
    """Bullpen sessions that have any video of their own."""
    if not player_ids:
        return set()
    mine = db.query(BullpenSession.bullpen_id).filter(BullpenSession.player_id.in_(player_ids))
    full = mine.filter(BullpenSession.video_url.isnot(None), BullpenSession.video_url != "")
    pitch = mine.join(BullpenPitch, BullpenPitch.bullpen_id == BullpenSession.bullpen_id).filter(
        BullpenPitch.video_url.isnot(None), BullpenPitch.video_url != "")
    clips = (_general_clips(db).filter(Video.player_id.in_(player_ids), Video.bullpen_id.isnot(None))
             .join(BullpenSession, BullpenSession.bullpen_id == Video.bullpen_id)
             .filter(BullpenSession.player_id.in_(player_ids)).with_entities(Video.bullpen_id))
    return {r[0] for q in (full, pitch, clips) for r in q.distinct()}


def video_by_date(db, player_id):
    """[(date or None, [{"label", "url", "bullpen_id", "kind", "pitch_type", "detail",
    "video_id", "pitch_id", "starred", "session_type"}, ...]), ...], newest
    date first, undated last. bullpen_id is None for a clip with no session.
    The same video saved twice on one date is listed once."""
    sessions = {b.bullpen_id: b for b in db.query(BullpenSession).options(joinedload(BullpenSession.bullpen_type))
                .filter(BullpenSession.player_id == player_id)}
    tracked, measured = tracked_pitches(db, sessions), rapsodo_pitches(db, sessions)
    pitches = _session_pitches(db, sessions) if sessions else []
    logged = _by_number(pitches)
    found = []
    for b in sessions.values():
        if b.video_url:
            found.append((b.session_date, 0, (), {"label": "Full session video", "pitch_type": None, "detail": None}, b.video_url, b.bullpen_id))
    for v in _general_clips(db).options(joinedload(Video.pitch_type)).filter(Video.player_id == player_id):
        b = sessions.get(v.bullpen_id)
        at = (b.bullpen_id, v.pitch_number) if b else None
        info = clip_info(v, logged.get(at), tracked.get(at), measured.get(at))
        info.update(video_id=v.video_id, starred=bool(v.starred))
        found.append((b.session_date if b else v.recorded_date, 1, clip_order(v), info, v.video_url, b.bullpen_id if b else None))
    for p in pitches:
        if p.video_url:
            kind = p.pitch_type.type_name if p.pitch_type else None
            info = {"label": f"Pitch #{p.pitch_number}" + (f" ({kind})" if kind else ""), "pitch_type": kind, "detail": None, "pitch_id": p.bullpen_pitch_id}
            found.append((sessions[p.bullpen_id].session_date, 2, (p.pitch_number,), info, p.video_url, p.bullpen_id))
    found.sort(key=lambda x: (x[1], x[2]))
    by_date, seen = {}, set()
    for day, kind, _order, info, url, bullpen_id in found:
        if not url:   # the shared Guest login blanks links after rows load (scout_mode)
            continue
        # Drive links to one file come in several spellings; compare the file id.
        drive_id = re.search(r"drive\.google\.com.*?([\w-]{25,})", url)
        key = (day, drive_id.group(1) if drive_id else url)
        if key in seen:
            continue
        seen.add(key)
        by_date.setdefault(day, []).append({"video_id": None, "pitch_id": None, "starred": False, "chart": None, "warn": None, "pitch_number": None,
                                             "session_type": _type_name(sessions.get(bullpen_id)), **info, "url": url, "bullpen_id": bullpen_id, "kind": KINDS[kind]})
    dated = sorted((d for d in by_date if d is not None), reverse=True)
    return [(d, by_date[d]) for d in dated + ([None] if None in by_date else [])]


def _type_name(b):
    return b.bullpen_type.type_name if b is not None and b.bullpen_type else None


def session_for_video(db, player_id, day, user_id):
    """The bullpen session a video from this day belongs to, created if the
    pitcher doesn't have one yet. Returns (bullpen_id, created). Not
    committed; the caller saves the clip in the same transaction."""
    b = (db.query(BullpenSession).filter(BullpenSession.player_id == player_id, BullpenSession.session_date == day)
         .order_by(BullpenSession.bullpen_id).first())
    if b is not None:
        return b.bullpen_id, False
    types = db.query(BullpenType).order_by(BullpenType.bullpen_type_id).all()
    kind = next((t for t in types if t.type_name == "Standard Bullpen"), types[0])
    b = BullpenSession(player_id=player_id, session_date=day, bullpen_type_id=kind.bullpen_type_id,
                       overall_notes="Created from bullpen video.", created_by_user_id=user_id)
    db.add(b)
    db.flush()
    return b.bullpen_id, True
