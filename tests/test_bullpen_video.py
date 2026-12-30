"""Bullpen video shows with or without a session (Dec 2026)."""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base, BullpenPitch, BullpenSession, Video
from services.bullpen_video import player_ids_with_video, session_ids_with_video, video_by_date

D1, D2 = date(2026, 8, 20), date(2026, 9, 2)
FID = "a" * 30


@pytest.fixture
def mem():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add_all([
        BullpenSession(bullpen_id=1, player_id=1, bullpen_type_id=1, session_date=D2, created_by_user_id=1,
                       video_url=f"https://drive.google.com/file/d/{FID}/view?usp=sharing"),
        BullpenSession(bullpen_id=2, player_id=1, bullpen_type_id=1, session_date=D1, created_by_user_id=1),
        BullpenPitch(bullpen_id=1, pitch_number=3, video_url="https://r2/p3.mp4"),
        Video(player_id=1, bullpen_id=1, description="c10", recorded_date=D2, video_url="https://r2/10"),
        Video(player_id=1, bullpen_id=1, description="c2", recorded_date=D2, video_url="https://r2/2"),
        Video(player_id=1, bullpen_id=1, description="same", recorded_date=D2, video_url=f"https://drive.google.com/file/d/{FID}/view"),
        Video(player_id=1, description="no date", video_url="https://r2/x"),
        Video(player_id=2, description="Bullpen", recorded_date=D1, video_url="https://r2/loose"),   # no session at all
        Video(player_id=3, assessment_id=9, recorded_date=D1, video_url="https://r2/assessment"),
        Video(player_id=4, recorded_date=D1, video_url=None),                                        # guest demo: links blanked
    ])
    s.commit()
    yield s
    s.close()


def test_who_has_video(mem):
    assert player_ids_with_video(mem, [1, 2, 3, 4]) == {1, 2}
    assert player_ids_with_video(mem, [2]) == {2} and player_ids_with_video(mem, []) == set()
    assert session_ids_with_video(mem, [1, 2]) == {1}


def test_by_date_and_order(mem):
    g = video_by_date(mem, 1)
    assert [d for d, _ in g] == [D2, None]
    assert [c["label"] for c in g[0][1]] == ["Full session video", "c2", "c10", "Pitch #3"]
    assert video_by_date(mem, 2) == [(D1, [{"label": "Bullpen", "url": "https://r2/loose", "bullpen_id": None, "kind": "clip"}])]


def test_links_blanked_after_load_and_mismatched_session(mem):
    """scout_mode blanks video_url on loaded rows; the database still has it."""
    from sqlalchemy.orm.attributes import set_committed_value
    for v in mem.query(Video).filter(Video.player_id == 2).all():
        set_committed_value(v, "video_url", None)
    keep = mem.query(Video).filter(Video.player_id == 2).all()   # hold them so the identity map returns the blanked rows
    assert keep and video_by_date(mem, 2) == []
    mem.add(Video(player_id=2, bullpen_id=2, recorded_date=D1, video_url="https://r2/wrong"))   # player 1's session
    mem.commit()
    assert session_ids_with_video(mem, [2]) == set()


def test_session_created_once_per_day(mem):
    from models import BullpenType
    from services.bullpen_video import session_for_video
    mem.add_all([BullpenType(bullpen_type_id=1, type_name="Velocity", display_order=1),
                 BullpenType(bullpen_type_id=5, type_name="Standard Bullpen", display_order=2)])
    mem.commit()
    assert session_for_video(mem, 1, D1, 1) == (2, False)          # already has one that day
    bid, created = session_for_video(mem, 2, D1, 1)
    assert created and mem.get(BullpenSession, bid).bullpen_type_id == 5
    assert session_for_video(mem, 2, D1, 1) == (bid, False)
