"""Fastball vs. another pitch card: import and wording. In-memory SQLite."""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "shiny_app")]
import body_compare_display as bcd
import models as m
from scripts.import_body_compare import load


def row(pitcher, pitch="Slider", **stats):
    fr = [[[i * 3 - 60, -j * 40] for j in range(17)] for i in range(37)]
    base = dict(diff=-2.4, q=.001, p=.001, status="real", n=20, games=3, agree=3)
    return dict(pitcher=pitcher, fastball="4-Seam Fastball", pitch=pitch, n_fastball=40, n_pitch=20, games=3, first_date="2026-01-01",
                last_date="2026-02-01", lefty=False, at=[3, 24, 30, 35], stats={k: {**base, **v} for k, v in stats.items()}, fb=fr, alt=fr)


@pytest.fixture
def db():
    e = create_engine("sqlite://"); m.Base.metadata.create_all(e); s = sessionmaker(bind=e)()
    for i, (f, l) in enumerate((("Alan", "McTest"), ("Carl", "Sample"), ("Chris", "Twin"), ("Dan", "Twin")), 1):
        s.add(m.Player(player_id=i, team_id=1, first_name=f, last_name=l, is_pitcher=True, active=True))
    for i, t in enumerate(("4-Seam Fastball", "Slider", "Changeup"), 1):
        s.add(m.PitchType(pitch_type_id=i, type_name=t, display_order=i))
    s.commit(); yield s; s.close()


def test_import_matches_names_and_replaces(db):
    assert load(db, [row("Alan Mctest"), row("Alan Mctest", "Changeup"), row("J. Carl Sample"), row("Dan Twin")]) == (4, 3)
    assert {r.player_id for r in db.query(m.PitchBodyCompare)} == {1, 2, 4}
    load(db, [row("Alan Mctest")])                      # a rerun replaces his rows and leaves the others
    assert sorted(r.player_id for r in db.query(m.PitchBodyCompare)) == [1, 2, 4]


def test_import_saves_nothing_on_a_bad_name(db):
    with pytest.raises(ValueError):
        load(db, [row("Alan Mctest"), row("Nobody Here")])
    assert db.query(m.PitchBodyCompare).count() == 0


def test_findings_wording():
    s = dict(diff=-2.4, status="real", games=3, agree=3)
    assert bcd.finding("rel_elbow", s)["text"] == "Elbow at its highest 2.4 in lower"
    assert bcd.finding("tilt_max", {**s, "diff": 5.0})["text"] == "Trunk lean after release 5.0° farther forward"
    assert bcd.finding("rel_elbow", {**s, "status": "none"}) is None and bcd.finding("rel_elbow", None) is None


def test_rapsodo_gap_is_within_the_day():
    # his whole release dropped half a foot between days; the pitch gap is 1.2 in on both
    assert bcd.rapsodo_gap([(5.9, 6, 6.0, 20), (5.4, 6, 5.5, 5)]) == pytest.approx(-1.2)
    assert bcd.rapsodo_gap([(5.9, 5, 6.0, 20)]) is None and bcd.rapsodo_gap([]) is None


def test_headline():
    st = dict(diff=-1.5, status="real", games=3, agree=3)
    elbow, glove = [bcd.finding("rel_elbow", st)], [bcd.finding("fs_glove", st)]
    assert "don't agree" in " ".join(bcd.takeaway("Slider", elbow, 2.0))
    assert "don't agree" not in " ".join(bcd.takeaway("Slider", elbow, -2.0))
    assert "don't agree" not in " ".join(bcd.takeaway("Slider", [bcd.finding("rel_elbow", {**st, "status": "early"})], 2.0))
    assert "before release" in bcd.takeaway("Slider", glove, None)[0] and "Early look" not in bcd.takeaway("Slider", glove, None)[0]
    assert bcd.takeaway("Slider", [bcd.finding("lift_hands", {**st, "status": "early"})], None)[0].startswith("Early look")
    assert "doesn't rule out" in bcd.takeaway("Slider", [], None)[0]


def test_import_needs_the_first_name_too(db):
    with pytest.raises(ValueError):
        load(db, [row("Zed Mctest")])


def test_card(db):
    assert bcd.card(db, 1) is None
    load(db, [row("Alan Mctest", rel_elbow={}, lift_hands={"status": "none"})])
    html = str(bcd.card(db, 1))
    assert "Elbow at its highest 2.4 in lower" in html and "Hands" not in html and "gbo-body-compare" in html
    data = json.loads(html.split('type="application/json">')[1].split("</script>")[0])
    assert len(data["pitches"][0]["fb"]) == 37 and len(data["pitches"][0]["fb"][0]) == 26


def test_lefty_is_drawn_as_a_lefty(db):
    def fig(lefty):
        load(db, [{**row("Alan Mctest", rel_elbow={}), "lefty": lefty}])
        html = str(bcd.card(db, 1))
        return json.loads(html.split('type="application/json">')[1].split("</script>")[0])["pitches"][0]
    r, l = fig(False), fig(True)
    assert l["lefty"] and not r["lefty"]
    assert [-x for x in r["fb"][0][::2]] == l["fb"][0][::2] and r["fb"][0][1::2] == l["fb"][0][1::2]


def test_staff_note():
    sizes = {("breaking balls", "rel_elbow"): {i: d for i, d in enumerate([-2, -1.5, -1, -3, -.2, .5, 1])}}   # pitcher 0 is him
    note = lambda *a: bcd.staff_note(sizes, 0, *a)
    assert note("Slider", "rel_elbow", -2) == ("common", "Common on our staff: 3 of 6 others")
    assert note("Curveball", "rel_elbow", 2)[0] == "unusual"
    assert note("Changeup", "rel_elbow", -2) is None and note("Slider", "tilt_max", 4) is None
    assert bcd.staff_note({("breaking balls", "rel_elbow"): {1: -2, 2: -2}}, 0, "Slider", "rel_elbow", -2) is None


def test_every_measure_can_be_shown():
    assert set(bcd.MIN_SIZE) == set(bcd.MEASURES) and {m[0] for m in bcd.MEASURES.values()} == set(bcd.AT)
    assert all(f"{k}: {{ b:" in bcd.BODY_COMPARE_JS for k in bcd.MEASURES)


def test_import_stops_on_the_wrong_throwing_hand(db):
    db.get(m.Player, 1).throws = "L"; db.commit()
    with pytest.raises(ValueError, match="throws L"):
        load(db, [row("Alan Mctest")])
    load(db, [{**row("Alan Mctest"), "lefty": True}])
    assert db.query(m.PitchBodyCompare).count() == 1
