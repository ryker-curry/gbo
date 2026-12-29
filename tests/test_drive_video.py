"""Google Drive bullpen video: clip order, review list, page hookup.
(Name matching is tested in supabase/functions/_shared/drive_match_test.ts.)"""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base, DriveVideoFile, Video
from services import drive_video_service as svc


@pytest.fixture
def mem():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _clip(name, bullpen_id, fid):
    return Video(player_id=1, description=name, bullpen_id=bullpen_id, drive_file_id=fid,
                 video_url=f"https://drive.google.com/file/d/{fid}/view", recorded_date=date(2026, 9, 2))


def test_session_clips_grouped_and_in_clip_order(mem):
    mem.add_all([_clip("Curry_9/2_10", 5, "aaaaaaaaaaaaaaaaaaaaaaaaa1"), _clip("Curry_9/2_2", 5, "aaaaaaaaaaaaaaaaaaaaaaaaa2"),
                 _clip("Other", 6, "aaaaaaaaaaaaaaaaaaaaaaaaa3"), _clip("Loose", None, "aaaaaaaaaaaaaaaaaaaaaaaaa4")])
    mem.commit()
    clips = svc.session_clips(mem, [5])
    assert [v.description for v in clips[5]] == ["Curry_9/2_2", "Curry_9/2_10"] and list(clips) == [5]
    assert svc.session_clips(mem, []) == {}


def test_session_video_not_shown_twice(mem):
    from video_helpers import render_session_clips
    v = _clip("Curry", 5, "aaaaaaaaaaaaaaaaaaaaaaaaa1")
    assert render_session_clips([v], v.video_url) is None
    assert "Curry" in str(render_session_clips([v], None))


def test_ignore_only_touches_review_items(mem):
    mem.add_all([DriveVideoFile(drive_file_id="a", file_name="IMG.MOV", status="needs_review"),
                 DriveVideoFile(drive_file_id="b", file_name="C.MOV", status="imported")])
    mem.commit()
    assert [f.drive_file_id for f in svc.review_list(mem)] == ["a"]
    svc.ignore_video(mem, "a")
    svc.ignore_video(mem, "b")
    assert svc.review_list(mem) == []
    assert mem.get(DriveVideoFile, "b").status == "imported"
    assert svc.place_video(mem, "b", 1, date(2026, 9, 2), 1) == {"status": "already_done"}


def test_check_now_without_setup_is_a_message(mem):
    ok, msg = svc.check_now(mem)
    assert not ok and "set up" in msg


def test_send_back_undoes_import_and_its_empty_session(mem):
    from models import BullpenSession
    fid = "aaaaaaaaaaaaaaaaaaaaaaaaa1"
    mem.add_all([BullpenSession(bullpen_id=5, player_id=1, bullpen_type_id=1, session_date=date(2026, 9, 2),
                                created_by_user_id=1, overall_notes=svc.CREATED_NOTE),
                 _clip("Curry 1", 5, fid), _clip("Curry 2", 5, "aaaaaaaaaaaaaaaaaaaaaaaaa2"),
                 DriveVideoFile(drive_file_id=fid, file_name="Curry 1.MOV", status="imported"),
                 DriveVideoFile(drive_file_id="aaaaaaaaaaaaaaaaaaaaaaaaa2", file_name="Curry 2.MOV", status="imported")])
    mem.commit()
    ids = [v.video_id for v in svc.session_clips(mem, [5])[5]]
    assert svc.send_back(mem, ids[0])
    assert mem.query(BullpenSession).count() == 1      # the other clip still uses it
    assert mem.get(DriveVideoFile, fid).status == "held"
    assert svc.send_back(mem, ids[1])
    assert mem.query(BullpenSession).count() == 0 and mem.query(Video).count() == 0
    assert len(svc.review_list(mem)) == 2
    assert not svc.send_back(mem, 999)


def test_guest_demo_hides_drive_names_and_ids():
    import demo_real
    assert {"drive_video_files", "drive_video_sync"} <= demo_real.SKIP_TABLES
    row = {"video_id": 1, "player_id": 1, "description": "Curry_9/2_3", "drive_file_id": "abc", "video_url": "https://x/abc"}
    out = demo_real._row_transform(Video.__table__, row, {1: 7}, {}, {}, lambda v: v)
    assert "Curry" not in str(out) and "abc" not in str(out)
