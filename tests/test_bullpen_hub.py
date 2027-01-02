"""Bullpen Dashboard data (services/bullpen_hub.py): in-memory SQLite."""
import datetime as dt
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import models as m
from services import bullpen_hub as hub

D1, D2, D3 = dt.date(2026, 9, 1), dt.date(2026, 10, 1), dt.date(2026, 11, 1)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    m.Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    s.add_all([
        m.Player(player_id=1, team_id=1, first_name="A", last_name="One", is_pitcher=True, active=True),
        m.Player(player_id=2, team_id=1, first_name="B", last_name="Two", is_pitcher=True, active=True),
        m.PitchType(pitch_type_id=1, type_name="4-Seam Fastball", display_order=1),
        m.PitchType(pitch_type_id=2, type_name="Slider", display_order=2),
        m.BullpenType(bullpen_type_id=1, type_name="Standard Bullpen", display_order=1),
        m.BullpenType(bullpen_type_id=2, type_name="Short Box", display_order=2),
        m.User(user_id=10, organization_id=1, email="c", first_name="Pat", last_name="Coach", role_id=1, active=True),
        m.User(user_id=11, organization_id=1, email="p", first_name="A", last_name="One", role_id=2, active=True, player_id=1),
    ])
    for bid, pid, kind, day in ((1, 1, 1, D1), (2, 1, 1, D2), (3, 1, 2, D3), (4, 2, 1, D1)):
        s.add(m.BullpenSession(bullpen_id=bid, player_id=pid, bullpen_type_id=kind, session_date=day, created_by_user_id=10))
    n = 0
    for bid, velo, miss, count in ((1, 88, 10, 5), (2, 90, 8, 5), (3, 75, 6, 5)):
        for i in range(count):
            n += 1
            s.add(m.CommandPitch(command_pitch_id=n, bullpen_id=bid, pitch_number=i + 1, pitch_type_id=1, velocity=velo,
                                 intended_x=0, intended_z=2.5, actual_x=0, actual_z=2.5, miss_distance=miss, horizontal_miss=miss, vertical_miss=0,
                                 within_command_target=miss <= 8))
    s.add(m.Video(video_id=1, player_id=1, bullpen_id=1, recorded_date=D1, video_url="https://x/1", pitch_number=2))
    s.add(m.Video(video_id=2, player_id=2, bullpen_id=4, recorded_date=D1, video_url="https://x/2"))
    s.commit()
    yield s
    s.close()


def test_sessions_and_progress(db):
    rows = hub.sessions(db, 1, hub.flat_clips(db, 1))
    assert [r["bullpen_id"] for r in rows] == [3, 2, 1]
    assert rows[1]["fb_velo"] == 90 and rows[1]["miss"] == 8 and rows[1]["pitches"] == 5
    assert rows[2]["clips"] == 1
    # Short box stays out unless asked for
    assert hub.progress_points(rows, "4-Seam Fastball", "velo") == [(D1, 88.0, 5, "Radar"), (D2, 90.0, 5, "Radar")]
    assert len(hub.progress_points(rows, "4-Seam Fastball", "velo", full_only=False)) == 3
    assert hub.progress_options(rows) == {"4-Seam Fastball": ["velo", "velo_max", "miss", "exec"]}


def test_under_five_located_pitches_is_blank(db):
    db.query(m.CommandPitch).filter(m.CommandPitch.bullpen_id == 1, m.CommandPitch.pitch_number == 5).delete()
    db.commit()
    first = hub.sessions(db, 1)[-1]
    assert first["miss"] is None and first["by_type"]["4-Seam Fastball"]["miss"] is None
    assert first["by_type"]["4-Seam Fastball"]["exec"] is None and first["fb_velo"] == 88


def test_clip_picks_up_the_tracked_pitch(db):
    clip = hub.flat_clips(db, 1)[0]
    assert clip["key"] == "clip_1" and clip["pitch_type"] == "4-Seam Fastball" and "88.0 mph" in clip["detail"]


def test_notes_stay_with_their_pitcher(db):
    assert not hub.add_note(db, 1, 10, "  ", video_id=1)
    assert not hub.add_note(db, 1, 10, "wrong guy", video_id=2)      # another pitcher's clip
    assert not hub.add_note(db, 1, 10, "wrong guy", bullpen_id=4)
    assert hub.add_note(db, 1, 10, "Stay tall", video_id=1) and hub.add_note(db, 1, 11, "Felt good", bullpen_id=2)
    notes = hub.notes(db, 1)
    assert {n["text"]: n["by_pitcher"] for n in notes} == {"Stay tall": False, "Felt good": True}
    assert hub.notes(db, 2) == []
    coach_note = next(n["id"] for n in notes if not n["by_pitcher"])
    assert not hub.remove_note(db, 1, coach_note, 11)                # not his to remove
    assert not hub.remove_note(db, 2, coach_note, 10)
    assert hub.remove_note(db, 1, coach_note, 10)
    assert [n["text"] for n in hub.notes(db, 1)] == ["Felt good"]


def test_star(db):
    assert not hub.set_star(db, 1, 2, True)
    assert hub.set_star(db, 1, 1, True) and hub.flat_clips(db, 1)[0]["starred"]


def _rapsodo(db, bullpen_id, count, velo, start=1):
    for i in range(count):
        db.add(m.RapsodoPitch(player_id=1, import_id=1, bullpen_id=bullpen_id, pitch_number=start + i, pitch_type_id=1, velocity=velo, vb_spin=15))
    db.commit()


def test_velo_uses_one_device_per_bullpen(db):
    _rapsodo(db, 2, 3, 95)            # 3 Rapsodo vs 5 radar: radar wins, nothing blended
    s = hub.sessions(db, 1)[1]
    assert s["velo_source"] == "Radar" and s["fb_velo"] == 90 and s["fb_max"] == 90
    assert hub.progress_points([s], "4-Seam Fastball", "ivb") == [(D2, 15.0, 3, None)]   # 3 measured, not 5
    _rapsodo(db, 1, 6, None)          # Rapsodo rows with no velo don't hide the radar
    assert hub.sessions(db, 1)[2]["fb_velo"] == 88


def test_clip_note_survives_its_bullpen(db):
    hub.add_note(db, 1, 10, "Stay tall", video_id=1)
    assert db.query(m.BullpenFeedback).one().bullpen_id is None


def test_mislabeled_clip_shows_no_numbers(db):
    db.query(m.Video).filter(m.Video.video_id == 1).update({"pitch_type_id": 2})
    db.commit()
    detail = hub.flat_clips(db, 1)[0]["detail"]
    assert "tracked as a 4-Seam Fastball" in detail and "mph" not in detail


def test_filter_clips_to_one_bullpen():
    import bullpen_hub_display as disp
    def clip(bid, day, kind="Short Box", pitch="Slider"):
        return {"bullpen_id": bid, "date": day, "session_type": kind, "pitch_type": pitch, "starred": False}
    clips = [clip(3, D3), clip(3, D3, pitch="Cutter"), clip(2, D2), clip(5, D2, "Standard Bullpen"), clip(None, D1, None)]
    assert list(disp.pen_choices(clips)) == ["b3", "b2", "b5", "d2026-09-01"]
    assert disp.pen_choices(clips)["b3"].endswith("Short Box (2)")
    assert len(disp.filter_clips(clips, pen="b3")) == 2 and len(disp.filter_clips(clips, "Slider", pen="b3")) == 1
    assert len(disp.filter_clips(clips, pen="b2")) == 1 and len(disp.filter_clips(clips)) == 5      # two bullpens, one day


def test_filter_clips_by_result():
    import bullpen_hub_display as disp
    clips = [{"pitch_type": "Slider", "session_type": "x", "starred": False, "chart": c} for c in ({"score": 2}, {"score": 1}, {"score": 0}, {"score": None}, None)]
    assert [len(disp.filter_clips(clips, result=r)) for r in ("", "2", "1", "0", "miss")] == [5, 1, 1, 1, 2]


def test_rapsodo_numbers_beside_the_clip(db):
    db.add_all([m.RapsodoPitch(rapsodo_pitch_id=1, player_id=1, import_id=1, bullpen_id=1, pitch_number=2, pitch_type_id=1, velocity=89.4,
                               total_spin=2210, vb_spin=17.2, plate_x_ft=0.4, plate_z_ft=2.0),
                m.Video(video_id=3, player_id=1, bullpen_id=3, recorded_date=D3, video_url="https://x/3", pitch_number=9)])
    db.commit()
    clips = {c["video_id"]: c["chart"] for c in hub.flat_clips(db, 1)}
    assert clips[1]["data"] == [("Velo", "89.4 mph"), ("Spin", "2,210 rpm"), ("Induced vertical break", "17.2 in")]
    assert clips[1]["intended"] == (0, 2.5) and clips[3] is None
    db.query(m.CommandPitch).filter(m.CommandPitch.bullpen_id == 1).delete()
    db.commit()
    only = next(c["chart"] for c in hub.flat_clips(db, 1) if c["video_id"] == 1)
    assert only["actual"] == (0.4, 2.0) and only["intended"] is None and only["pitch_id"] is None
    db.get(m.Video, 1).pitch_type_id = 2                            # labeled a slider: not the same pitch
    db.commit()
    assert next(c["chart"] for c in hub.flat_clips(db, 1) if c["video_id"] == 1) is None


def test_clip_text_leads_with_the_score(db):
    p = db.query(m.CommandPitch).filter(m.CommandPitch.bullpen_id == 1, m.CommandPitch.pitch_number == 2).one()
    p.spot_score, p.horizontal_miss, p.vertical_miss, p.miss_distance = 1, 0, 0, 0
    db.commit()
    clip = next(c for c in hub.flat_clips(db, 1) if c["video_id"] == 1)
    assert "close" in clip["detail"] and "hit the spot" not in clip["detail"] and clip["chart"]["miss"] is None and clip["warn"] is None
    db.get(m.Video, 1).pitch_type_id = 2
    db.commit()
    assert "check this clip" in next(c for c in hub.flat_clips(db, 1) if c["video_id"] == 1)["warn"]
