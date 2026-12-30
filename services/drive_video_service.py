"""
GBO -- bullpen video from Google Drive, app side (Dec 2026).

The Drive folder is read by the drive-video-sync Edge Function every 10
minutes (supabase/functions/drive-video-sync). The app shows how that is
going, asks it to run now, and places the videos it couldn't match.
"""

import json
import re
import urllib.request

from sqlalchemy import text
from sqlalchemy.orm import joinedload

from models import (BullpenFeedback, BullpenPitch, BullpenSession, CommandPitch, DriveVideoFile, DriveVideoSync, RapsodoPitch, Video)
from services.bullpen_video import clip_order

# needs_review: the Drive check couldn't place it, and looks again if it is
# renamed. held: staff sent it back, so only staff can place it.
WAITING = ("needs_review", "held")
CREATED_NOTE = "Created from Google Drive video."  # same text as import_drive_video()

SYNC_URL = "https://zjqwirsxofosungqoyau.supabase.co/functions/v1/drive-video-sync"


def sync_status(db):
    return db.query(DriveVideoSync).filter(DriveVideoSync.sync_id == 1).first()


def review_list(db):
    return (db.query(DriveVideoFile).filter(DriveVideoFile.status.in_(WAITING))
            .order_by(DriveVideoFile.file_name).all())


def session_clips(db, bullpen_ids):
    """{bullpen_id: [Video, ...]} for clips attached to these sessions, in
    clip order (2 before 10)."""
    out = {}
    if not bullpen_ids:
        return out
    for v in (db.query(Video).options(joinedload(Video.pitch_type))
              .filter(Video.bullpen_id.in_(list(bullpen_ids))).all()):
        out.setdefault(v.bullpen_id, []).append(v)
    for clips in out.values():
        clips.sort(key=clip_order)
    return out


def place_video(db, file_id, player_id, recorded_date, user_id):
    """Import one video from the review list. Returns the function's result."""
    f = db.query(DriveVideoFile).filter(DriveVideoFile.drive_file_id == file_id).first()
    if f is None or f.status not in WAITING:
        return {"status": "already_done"}
    is_live = re.search(r"\blive\b", re.sub(r"[^a-z]+", " ", f"{f.folder_path or ''} {f.file_name}".lower()))
    res = db.execute(
        text("SELECT import_drive_video(:file_id, :name, :path, :player_id, :day, :type_name, :descr, :user_id)"),
        {"file_id": f.drive_file_id, "name": f.file_name, "path": f.folder_path, "player_id": player_id,
         "day": recorded_date, "type_name": "Live AB" if is_live else "Standard Bullpen",
         "descr": re.sub(r"\.\w{2,4}$", "", f.file_name), "user_id": user_id},
    ).scalar()
    db.commit()
    return res


def ignore_video(db, file_id):
    f = db.query(DriveVideoFile).filter(DriveVideoFile.drive_file_id == file_id,
                                        DriveVideoFile.status.in_(WAITING)).first()
    if f is not None:
        f.status = "ignored"
        db.commit()


def send_back(db, video_id):
    """Undo a wrong import: take the clip off the player and put the video
    back on the review list. A session the import created goes too, if
    nothing else is in it. Returns False if this isn't a Drive clip."""
    v = db.query(Video).filter(Video.video_id == video_id, Video.drive_file_id.isnot(None)).first()
    f = v and db.query(DriveVideoFile).filter(DriveVideoFile.drive_file_id == v.drive_file_id).first()
    if not f:
        return False
    bullpen_id = v.bullpen_id
    f.status, f.reason, f.video_id = "held", "Sent back for review.", None
    db.flush()
    db.delete(v)
    db.flush()
    b = db.query(BullpenSession).filter(BullpenSession.bullpen_id == bullpen_id).first() if bullpen_id else None
    if b is not None and b.overall_notes == CREATED_NOTE and not b.video_url and not any(
            db.query(t.bullpen_id).filter(t.bullpen_id == bullpen_id).first()
            for t in (BullpenPitch, RapsodoPitch, CommandPitch, Video, BullpenFeedback)):
        db.delete(b)
    db.commit()
    return True


def check_now(db, timeout=100):
    """Run the Drive check right away. Returns (ok, message)."""
    try:
        key = db.execute(text("SELECT decrypted_secret FROM vault.decrypted_secrets WHERE name = 'drive_sync_key'")).scalar()
    except Exception as e:  # SQLite demo / tests, or migration not run yet
        db.rollback()
        return False, f"The Drive check isn't set up on this database yet ({type(e).__name__})."
    if not key:
        return False, "Sync key missing -- run python3 -m migrations.migrate_drive_video."
    req = urllib.request.Request(SYNC_URL, data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json", "x-sync-key": key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode() or "{}")
    except Exception as e:
        return False, f"Couldn't reach the Drive check: {e}"
    if not body.get("ok"):
        return False, body.get("message") or "The Drive check failed."
    n, r = body.get("imported", 0), body.get("review", 0)
    msg = f"Added {n} new video{'s' if n != 1 else ''}." if n else "No new videos to add."
    return True, msg + (f" {r} need{'s' if r == 1 else ''} review." if r else "")
