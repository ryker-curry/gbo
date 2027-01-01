"""Bullpen report and the staff list (services/bullpen_report.py): in-memory SQLite."""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models as m
from services import bullpen_hub as hub, bullpen_log as blog, bullpen_report as rep
from visualizations import multi_line_chart
from visualizations.bullpen_report_sheet import render_sheet

D = [dt.date(2027, 1, d) for d in (1, 8, 15, 20)]


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    m.Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine, autoflush=False)()
    s.add_all([
        m.Player(player_id=1, team_id=1, first_name="A<b>", last_name="One", is_pitcher=True, active=True, throws="R"),
        m.Player(player_id=2, team_id=1, first_name="B", last_name="Two", is_pitcher=True, active=True, throws="L"),
        m.PitchType(pitch_type_id=1, type_name="4-Seam Fastball", display_order=1), m.PitchType(pitch_type_id=2, type_name="Slider", display_order=2),
        m.BullpenType(bullpen_type_id=1, type_name="Standard Bullpen", display_order=1), m.BullpenType(bullpen_type_id=2, type_name="Short Box", display_order=2),
        m.User(user_id=10, organization_id=1, email="c", first_name="P", last_name="C", role_id=1, active=True),
        *[m.BullpenSession(bullpen_id=i, player_id=p, bullpen_type_id=t, session_date=D[d], created_by_user_id=10)
          for i, p, t, d in ((1, 1, 1, 0), (2, 1, 2, 1), (3, 1, 1, 2), (4, 1, 1, 3), (5, 2, 1, 3))],
    ])
    s.commit()
    for bid, scores, velo in ((1, (2, 2, 1, 1, 0), 88), (2, (2,) * 5, 75), (3, (1,) * 10, 90), (4, (2, 2, 2, 1, 0, 0), 91)):
        for n, sc in enumerate(scores):
            blog.add_pitch(s, s.get(m.BullpenSession, bid), 10, pitch_type="4-Seam Fastball", call="24" if n < 4 else "13", score=sc, velo=velo,
                           miss=(None, "Glove Side") if sc < 2 else None)
    s.add(m.Video(video_id=1, player_id=1, bullpen_id=4, recorded_date=D[3], video_url="https://x/1", pitch_number=4))
    s.commit()
    yield s
    s.close()


def build(db, bid=4):
    return rep.build(db, 1, bid, hub.flat_clips(db, 1))


def test_report_numbers(db):
    r = build(db)
    assert (r["row"]["points"], r["row"]["possible"], round(r["row"]["exec_score"])) == (7, 12, 58)
    assert r["grid"] == {(2, 4): {"n": 4, "points": 7, "possible": 8}, (1, 3): {"n": 2, "points": 0, "possible": 4}}
    assert sum(c["points"] for c in r["grid"].values()) == r["row"]["points"]
    assert r["pitches"][3]["clip"] == "clip_1" and r["pitches"][0]["clip"] is None
    assert r["types"][0]["miss_dir"] == "Glove Side (3 of 3)"


def test_compare_skips_short_box_and_pools(db):
    c = {x[0]: x for x in build(db)["compare"]}
    label, _u, _dp, now, last, day, avg, n = c["Execution score"]
    assert (round(now), last, day, n) == (58, 50, D[2], 2)          # last full bullpen, not the short box
    assert avg == pytest.approx(100 * (6 + 10) / (10 + 20))         # all points over all possible, not an average of averages
    assert c["Fastball avg"][3:5] == (91, 90) and c["Fastball avg"][6] == 89
    assert c["Hit spot %"][6] == pytest.approx(100 * 2 / 15)
    assert build(db, 1)["compare"] == [] and build(db, 2)["compare"] == []
    assert build(db)["types"][0]["before"] == pytest.approx(100 * 16 / 30)


def test_only_his_own(db):
    assert rep.build(db, 2, 4) is None


def test_finish_and_notes(db):
    assert not rep.finish(db, 5, 10)                                # nothing charted
    r = build(db)
    assert not rep.player_can_open(r, False) and rep.player_can_open(r, True)
    rep.save_notes(db, 4, 10, "  Fastball down ", "")
    assert build(db)["finished_at"] is None                         # notes alone don't finish it
    assert rep.finish(db, 4, 10)
    r = build(db)
    assert rep.player_can_open(r, False) and r["went_well"] == "Fastball down" and r["next_focus"] == ""
    rep.reopen(db, 4)
    assert build(db)["finished_at"] is None and build(db)["went_well"] == "Fastball down"


def test_sheet(db):
    html = render_sheet(build(db))
    assert "A&lt;b&gt; One" in html and "7/12" in html and "58%" in html and "7/8" in html
    for bid in (1, 2, 3):
        render_sheet(build(db, bid))
    assert "No pitches charted" in render_sheet(rep.build(db, 2, 5))


def test_recent(db):
    rep.finish(db, 4, 10)
    rows = rep.recent(db, [1, 2])
    assert [r["bullpen_id"] for r in rows] == [5, 4, 3, 2, 1]
    assert rows[1]["finished"] and rows[1]["clips"] == 1 and rows[1]["top"] == 91 and rows[1]["pitches"] == 6
    assert rows[0]["pitches"] == 0 and [r["bullpen_id"] for r in rep.recent(db, [2])] == [5] and rep.recent(db, []) == []


def test_trend_lines(db):
    rows = hub.sessions(db, 1)
    lines = dict(hub.execution_lines(rows))
    assert list(lines) == ["All pitches", "4-Seam Fastball"]
    assert [d for d, _v in lines["All pitches"]] == [D[0], D[2], D[3]] and len(dict(hub.execution_lines(rows, False))["All pitches"]) == 4
    for narrow in (False, True):
        assert multi_line_chart.render_svg([(n, "red", p) for n, p in lines.items()], narrow=narrow).count("<circle") == 8
    assert multi_line_chart.render_svg([]) == ""


def test_wrongly_labeled_clip_is_not_attached(db):
    db.get(m.Video, 1).pitch_type_id = 2                            # labeled slider, charted 4-seam
    db.commit()
    assert all(p["clip"] is None for p in build(db)["pitches"])


def test_old_bullpens_stay_open_and_guest_sees_no_notes(db):
    import scout_mode
    for p in db.query(m.CommandPitch).filter(m.CommandPitch.bullpen_id == 3):
        p.logged_by_user_id = None
    db.commit()
    assert rep.player_can_open(build(db, 3), False) and not rep.player_can_open(build(db, 4), False)
    assert {"went_well", "next_focus"} <= set(scout_mode.BLANK_COLUMNS)


def test_grids_are_from_the_mound(db):
    import bullpen_report_display as disp
    html = render_sheet(build(db))                                  # righty: arm side is on the right from the mound
    assert html.index(">25<") < html.index("24 · ") < html.index(">21<")
    assert html.index("<span>Glove Side</span><span>pitcher") < html.index("view</span><span>Arm Side")
    box = str(disp.call_box("24", "R"))
    assert box.index("Glove Side") < box.index("Arm Side")
    cells = box.split("height:30px")[1:]
    assert [i for i, c in enumerate(cells) if "--gbo-crimson" in c] == [11]      # knees row, second from the left
