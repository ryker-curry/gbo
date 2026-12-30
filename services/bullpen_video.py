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

from models import BullpenPitch, BullpenSession, BullpenType, Video


KINDS = ("session", "clip", "pitch")


def _general_clips(db):
    """Video rows that aren't tied to one Rapsodo assessment pitch."""
    return db.query(Video).filter(Video.assessment_id.is_(None), Video.video_url.isnot(None), Video.video_url != "")


def _natural(label):
    return [(0, int(t), "") if t.isdigit() else (1, 0, t.lower()) for t in re.split(r"(\d+)", label) if t]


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
    """[(date or None, [{"label", "url", "bullpen_id", "kind"}, ...]), ...], newest
    date first, undated last. bullpen_id is None for a clip with no session.
    The same video saved twice on one date is listed once."""
    sessions = {b.bullpen_id: b for b in db.query(BullpenSession).filter(BullpenSession.player_id == player_id)}
    found = []
    for b in sessions.values():
        if b.video_url:
            found.append((b.session_date, 0, "Full session video", b.video_url, b.bullpen_id))
    for v in _general_clips(db).filter(Video.player_id == player_id):
        b = sessions.get(v.bullpen_id)
        found.append((b.session_date if b else v.recorded_date, 1, v.description or "Clip", v.video_url, b.bullpen_id if b else None))
    if sessions:
        for p in (db.query(BullpenPitch).options(joinedload(BullpenPitch.pitch_type))
                  .filter(BullpenPitch.bullpen_id.in_(list(sessions)), BullpenPitch.video_url.isnot(None), BullpenPitch.video_url != "")):
            label = f"Pitch #{p.pitch_number}" + (f" ({p.pitch_type.type_name})" if p.pitch_type else "")
            found.append((sessions[p.bullpen_id].session_date, 2, label, p.video_url, p.bullpen_id))
    found.sort(key=lambda x: (x[1], _natural(x[2])))
    by_date, seen = {}, set()
    for day, kind, label, url, bullpen_id in found:
        if not url:   # the shared Guest login blanks links after rows load (scout_mode)
            continue
        # Drive links to one file come in several spellings; compare the file id.
        drive_id = re.search(r"drive\.google\.com.*?([\w-]{25,})", url)
        key = (day, drive_id.group(1) if drive_id else url)
        if key in seen:
            continue
        seen.add(key)
        by_date.setdefault(day, []).append({"label": label, "url": url, "bullpen_id": bullpen_id, "kind": KINDS[kind]})
    dated = sorted((d for d in by_date if d is not None), reverse=True)
    return [(d, by_date[d]) for d in dated + ([None] if None in by_date else [])]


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
