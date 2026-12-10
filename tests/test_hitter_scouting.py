"""Opponent hitter breakdown + catcher pop time (Dec 2026). Synthetic data."""

import csv
import datetime as dt
import os
import tempfile
from types import SimpleNamespace as NS

from analytics import hitter_scouting as hs
from analytics import catcher_pop as cp
from services import catcher_throw_import as cti
from visualizations.hitter_scouting_sheet import render

D1, D2 = dt.date(2027, 2, 13), dt.date(2027, 3, 20)


def test_foul_timing_rules():
    assert hs.foul_timing(-60, "R") == "early"        # RHH fouls it down the 3B line = pulled
    assert hs.foul_timing(60, "R") == "late"
    assert hs.foul_timing(60, "L") == "early"
    assert hs.foul_timing(10, "R") == "on time"        # inside the fair lines -> went straight back
    assert hs.foul_timing(150, "L") == "on time"       # backward
    assert hs.foul_timing(None, "R") is None and hs.foul_timing(-60, None) is None


def _r(t, outcome, timing=None, x=0.0, z=2.5, date=D1, ab=None, game=1, seq=1, pa_no=1, ends=False, ev=None, side="R"):
    from strike_zone import is_in_zone
    return {"id": seq, "game_id": game, "seq": seq, "pa_no": pa_no, "ends": ends, "date": date, "type": t,
            "family": "Fastball" if "Fastball" in t else "Breaking", "outcome": outcome, "ab_outcome": ab,
            "balls": 0, "strikes": 0, "side": side, "x": x, "z": z, "in_zone": is_in_zone(x, z), "timing": timing, "ev": ev}


def test_timing_read():
    rows = [_r("4-Seam Fastball", "Foul", "late") for _ in range(4)] + [_r("4-Seam Fastball", "Foul", "on time"),
                                                                       _r("4-Seam Fastball", "Foul", None)]
    t = hs.timing_by_type(rows)[0]
    assert (t["fouls"], t["late"], t["on_time"], t["unknown"]) == (6, 4, 1, 1)
    assert t["read"].startswith("Late (4 of 5")
    assert hs.timing_by_type([_r("Slider", "Foul", "early")])[0]["read"] is None    # too few


def _pa(game, start, pitches, ab, date=D1):
    """pitches: [(type, outcome, x, z)]"""
    out = []
    for i, (t, o, x, z) in enumerate(pitches, 1):
        out.append(_r(t, o, x=x, z=z, date=date, game=game, seq=start + i, pa_no=i,
                      ends=i == len(pitches), ab=ab if i == len(pitches) else None))
    return out


def test_setups_chase_after_previous_pitch():
    rows = []
    # FB up, then slider down and away (out of zone) -- he chases 3 of 4
    for k in range(4):
        rows += _pa(1, k * 10, [("4-Seam Fastball", "Called Strike", 0.0, 3.6), ("Slider", "Swing and Miss" if k < 3 else "Ball", 0.9, 1.0)],
                    "K" if k < 3 else "BB")
    pas = hs.row_pas(rows)
    s = hs.setups(pas)
    assert s[0]["after"] == "FB up" and s[0]["then"] == "SL down" and (s[0]["chased"], s[0]["n"]) == (3, 4)
    assert hs.put_aways(pas)[0]["result"] == "K"


def test_plan_check():
    rows = []
    for k in range(4):     # before the plan: 2 hits off breaking balls
        rows += _pa(1, k * 10, [("Slider", "In Play", 0.0, 2.5)], "1B" if k < 2 else "Groundout", date=D1)
    for k in range(4):     # since: 4 outs (3 K) with breaking balls
        rows += _pa(2, k * 10, [("Slider", "Swing and Miss", 0.8, 1.2), ("Slider", "Swing and Miss", 0.8, 1.2)],
                    "K" if k < 3 else "Groundout", date=D2)
    pas = hs.row_pas(rows)
    pc = hs.plan_check(pas, "Get him out with breaking balls down", dt.date(2027, 3, 19))
    assert pc["family"] == "Breaking" and pc["verdict"].startswith("Working")
    assert pc["after"]["k"] == 3 and pc["before"]["hits"] == 2
    assert hs.plan_check(pas, None, D2)["verdict"] == "No plan written yet."
    assert "Too early" in hs.plan_check(pas, "Get him out with fastballs", dt.date(2027, 3, 19))["verdict"]


def test_seeing_it_compares_last_series():
    before = [_r("Slider", "Ball", x=1.2, z=1.0, date=D1) for _ in range(15)]
    recent = [_r("Slider", "Swing and Miss", x=1.2, z=1.0, date=D2) for _ in range(15)]
    s = hs.seeing_it(before + recent)
    assert s["recent"]["chase"] == 100 and s["before"]["chase"] == 0
    assert any("Chasing more lately" in x for x in s["lines"])


def test_catcher_import_and_summary(db):
    from models import Game, OpponentPlayer
    g = Game(game_id=960, season_id=1, opponent_team_id=1, opponent_name="Washburn", is_intrasquad=False,
             is_home=True, game_date=dt.date(2027, 3, 6), status="Final", created_by_user_id=1)
    db.add(g)
    db.flush()
    rows = [
        {"game_id": "9001", "inning": "Top 1", "catcher_name": "Cal Catcher", "catcher_team": "Washburn", "throw_type": "throwdown",
         "base": "2", "transfer": "0.75", "throw": "1.30"},
        {"game_id": "9001", "inning": "Top 2", "catcher_name": "Cal Catcher", "catcher_team": "Washburn", "throw_type": "throwdown",
         "base": "2", "transfer": "0.80", "throw": "1.35"},
        {"game_id": "9001", "log_id": "77", "inning": "Bot 4", "catcher_name": "Cal Catcher", "catcher_team": "Washburn",
         "throw_type": "steal", "base": "2", "transfer": "0.78", "throw": "1.36", "result": "safe"},
        {"game_id": "9001", "log_id": "78", "inning": "Bot 6", "catcher_name": "Cal Catcher", "catcher_team": "Washburn",
         "throw_type": "SB", "base": "2", "pop": "4.10", "result": "out"},     # bad reading -> flagged
    ]
    fd, path = tempfile.mkstemp(suffix=".csv")
    with os.fdopen(fd, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=sorted({k for r in rows for k in r}))
        w.writeheader()
        w.writerows(rows)
    try:
        rep = cti.import_file(db, path, dt.date(2027, 3, 6))
        assert rep["game_id"] == 960 and rep["rows"] == 4 and rep["flagged"] == 1 and rep["added"] == 4
        assert rep["added_to_roster"] == ["Cal Catcher"]
        again = cti.import_file(db, path, dt.date(2027, 3, 6))       # re-import updates, no duplicates
        assert again["added"] == 0 and again["updated"] == 4
        cs = cp.team_catchers(db, 1)
        assert len(cs) == 1 and cs[0]["name"] == "Cal Catcher"
        s = cs[0]["s"]
        assert s["throwdowns"] == 2 and s["game_throws"] == 2 and (s["caught"], s["attempts"]) == (1, 2)
        assert s["pop_from"] == "game throws" and s["best"] == 2.05
        assert s["read"] == "slow pop -- be aggressive"
        assert cp.steal_window(1.4, 2.1) == (3.5, "runnable")
    finally:
        os.remove(path)
        db.rollback()
        from models import CatcherThrowTiming
        db.query(CatcherThrowTiming).delete()
        db.query(OpponentPlayer).filter(OpponentPlayer.player_name == "Cal Catcher").delete()
        db.query(Game).filter(Game.game_id == 960).delete()
        db.commit()


def test_build_from_a_real_import_and_render(db):
    """SmartPark import -> their hitters' breakdown (fouls get a timing read from Direction)."""
    from models import Game, SmartParkPitch
    from services import smartpark_import as sp
    from tests.test_smartpark_import import _build_csv, _game_rows
    g = Game(game_id=961, season_id=1, opponent_team_id=1, opponent_name="Washburn", is_intrasquad=False,
             is_home=False, game_date=dt.date(2026, 10, 30), status="Scheduled", created_by_user_id=1)
    db.add(g)
    db.flush()
    try:
        sp.import_game(db, _build_csv(_game_rows()), "g.csv", g.game_id, user_id=1)
        data = hs.build(db, 1, {}, None)
        names = [h["name"] for h in data["hitters"]]
        assert "Opp Hitter 1" in names
        html = render(data, [], "Washburn")
        assert "Their catchers" in html and "Opp Hitter 1" in html and html.count('class="pg"') == 1 + 2 * len(data["hitters"])
        assert "No pop times" in html
        assert "Swing plane: launch angle by pitch height" in html and "Approach by count" in html
        h = next(h for h in data["hitters"] if h["name"] == "Opp Hitter 1")
        assert h["b"]["approach"]["All"]["n"] == h["b"]["pitches"]
        assert any(x["seen"] for x in h["b"]["swing_maps"].values())      # our pitchers' hands are known
    finally:
        db.rollback()


def test_swing_plane_and_approach_pure():
    def r(z, la, out="In Play", b=0, s=0, x=0.0, ph="R", fam="Fastball"):
        return {"z": z, "x": x, "la": la if out == "In Play" else None, "outcome": out, "balls": b, "strikes": s,
                "in_zone": abs(x) <= .708 and 1.5 <= z <= 3.5, "phand": ph, "family": fam, "hard": la is not None and la > 20}
    rows = [r(1.6 + i * .2, 30 - i * 2) for i in range(10)] + [r(2.5, None, "Swing and Miss", 1, 2), r(4.0, None, "Ball", 3, 0)]
    sp = hs.swing_plane(rows, park_line=(-10.0, 6.0))
    assert sp["line"] and sp["line"][1] < 0                     # lifts low pitches -> negative slope
    assert "uphill" in sp["read"]
    assert sum(b["seen"] for b in sp["bands"]) == len(rows)
    a = hs.approach_by_count(rows)
    assert a["Ahead"]["n"] == 1 and a["Behind"]["n"] == 1 and a["2K"]["whiff"] == 100
    assert hs.fit_line([(0, 1), (1, 3)]) == (1.0, 2.0)


def test_psu_hitters_render(db):
    from visualizations.hitter_scouting_sheet import render_psu
    hs_list = hs.psu_hitters(db)
    assert hs_list
    data = hs.build_psu(db, [hs_list[0]["id"]])
    html = render_psu(data)
    assert "Pitt State hitter breakdown" in html and "Plan of attack" not in html and html.count('class="pg"') == 2
