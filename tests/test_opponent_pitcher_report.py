"""Opponent Pitcher Reports (Dec 2026): park comps, sign checks, report + sheet.
Synthetic SmartPark readings -- no real export existed when this was built."""

import datetime as dt
import random

from analytics import opponent_pitcher_report as opr
from visualizations.opponent_pitcher_sheet import render_pitcher, render_staff

TARGET = ("o", 500)


def _row(key, throws, ptype, height, side_arm, ivb, hb_arm, velo, game_id=1, d=dt.date(2027, 2, 12),
         flip_side=1, flip_hb=1, intrasquad=False, bside="R", balls=0, strikes=0, px=None, pz=None):
    """Raw TrackMan-style row: catcher's view, + = 1B side, so a righty's arm side is negative."""
    s = -1 if throws == "R" else 1
    return {"key": key, "throws": throws, "type": ptype, "is_fb": ptype in opr.FB_FAMILY,
            "velo": velo, "spin": 2200.0, "axis": 210.0 if ptype in opr.FB_FAMILY else 60.0, "tilt": None,
            "ivb": ivb, "hb_raw": hb_arm * s * flip_hb, "side_raw": side_arm * s * flip_side,
            "height": height, "ext": 6.0, "game_id": game_id, "date": d, "is_intrasquad": intrasquad,
            "batter_side": bside, "name": str(key), "balls": balls, "strikes": strikes, "px": px, "pz": pz,
            "call": "Ball", "pre": False}


def _park(flip_side=1, flip_hb=1, seed=3):
    rnd = random.Random(seed)
    rows = []
    for i in range(14):                                    # 14 park pitchers, slots 5.2-6.4 ft
        throws = "L" if i % 4 == 0 else "R"
        h, sa = 5.2 + 0.09 * i, 1.6 + 0.05 * (i % 5)
        for _ in range(12):
            rows.append(_row(("p", i + 1), throws, "4-Seam Fastball", h + rnd.uniform(-.05, .05), sa, 15 + rnd.uniform(-1, 1),
                             12 + rnd.uniform(-1, 1), 88, flip_side=flip_side, flip_hb=flip_hb))
            rows.append(_row(("p", i + 1), throws, "Slider", h - .05, sa, 2 + rnd.uniform(-1, 1),
                             -4 + rnd.uniform(-1, 1), 78, flip_side=flip_side, flip_hb=flip_hb))
    # the opponent: big ride on the fastball, normal slider, changeup released 0.4 ft from his FB
    for g, d in ((10, dt.date(2027, 2, 13)), (11, dt.date(2027, 2, 15))):
        for _ in range(14):
            rows.append(_row(TARGET, "R", "4-Seam Fastball", 5.8, 1.8, 20.0, 12.0, 91 + rnd.uniform(-1, 1), g, d,
                             flip_side, flip_hb))
        for _ in range(6):
            rows.append(_row(TARGET, "R", "Slider", 5.75, 1.8, 2.0, -4.0, 80, g, d, flip_side, flip_hb))
        for _ in range(3):
            rows.append(_row(TARGET, "R", "Changeup", 5.4, 1.9, 8.0, 14.0, 83, g, d, flip_side, flip_hb))
    return rows


def test_report_core():
    rep = opr.build_from_rows(TARGET, _park())
    assert rep["pitches"] == 46 and rep["throws"] == "R" and len(rep["outings"]) == 2
    assert rep["outings"][0]["date"] == dt.date(2027, 2, 15)        # newest first
    fb = rep["types"][0]
    assert fb["type"] == "4-Seam Fastball" and fb["n"] == 28 and fb["hb"] == 12.0 and fb["ivb"] == 20.0
    assert fb["side_cv"] < 0                                           # righty releases on the 3B side
    assert fb["n_comps"] >= opr.MIN_COMPS and abs(fb["exp_ivb"] - 15) < 1.5
    assert fb["tilt"] == "1:00"
    ch = next(t for t in rep["types"] if t["type"] == "Changeup")
    assert ch["small"] and ch["tell_in"] and ch["tell_in"] >= 3
    text = " ".join(rep["takeaways"])
    assert "more ride" in text and "Changeup comes out" in text
    assert rep["park_release"]["side_cv"] < 0 and rep["park_release"]["n_pitchers"] == 14


def test_signs_are_learned_from_the_park():
    a = opr.build_from_rows(TARGET, _park())
    b = opr.build_from_rows(TARGET, _park(flip_side=-1, flip_hb=-1))
    for ta, tb in zip(a["types"], b["types"]):
        assert (ta["hb"], ta["side_cv"], ta["exp_hb"]) == (tb["hb"], tb["side_cv"], tb["exp_hb"])
    assert a["signs_checked"] and b["signs_checked"]


def test_no_comps_hides_circles_and_date_filter():
    rows = [r for r in _park() if r["key"] == TARGET]
    rep = opr.build_from_rows(TARGET, rows)
    assert all(t["exp_ivb"] is None for t in rep["types"])
    rep = opr.build_from_rows(TARGET, _park(), date_from=dt.date(2027, 2, 14))
    assert rep["pitches"] == 23 and len(rep["outings"]) == 1
    assert opr.build_from_rows(TARGET, _park(), date_from=dt.date(2028, 1, 1)) is None


def test_intrasquad_rows_never_count_as_his():
    rows = _park() + [_row(TARGET, "R", "Cutter", 5.8, 1.8, 8, 0, 85, intrasquad=True)]
    assert all(t["type"] != "Cutter" for t in opr.build_from_rows(TARGET, rows)["types"])


def test_axis_to_tilt():
    assert opr.axis_to_tilt(180) == "12:00" and opr.axis_to_tilt(0) == "6:00" and opr.axis_to_tilt(225) == "1:30"


def test_sheet_renders():
    rep = opr.build_from_rows(TARGET, _park())
    rep.update(name="Opp RHP", team="Washburn", jersey="22", notes="Quick pitches with a runner on 1st.",
               timing={"pitches": 30, "stretch_pitches": 12, "time_to_release": 1.12, "time_to_release_range": (1.0, 1.2),
                       "fastest_to_release": 0.98, "time_to_plate": 1.55, "plate_default_flight": False, "hold": 1.8,
                       "hold_range": (1.2, 2.6), "tempo_empty": 14.2, "tempo_empty_pairs": 8, "tempo_on": 19.0,
                       "tempo_on_pairs": 5, "trend": []})
    html = render_pitcher(rep)
    assert "Opp RHP" in html and "Release window" in html and "Movement profile" in html
    assert "run on him" in html and "Quick pitches" in html and html.count("<svg") >= 4
    assert render_staff([rep, rep]).count('class="pg"') == 4        # report + locations/usage page each


def test_report_from_a_real_import(db):
    """End to end: SmartPark import -> their pitcher (Opp RHP, id 200) has a report."""
    from models import Game
    from services import smartpark_import as sp
    from tests.test_smartpark_import import _build_csv, _game_rows
    g = Game(game_id=950, season_id=1, opponent_team_id=1, opponent_name="Washburn", is_intrasquad=False,
             is_home=False, game_date=dt.date(2026, 10, 30), status="Scheduled", created_by_user_id=1)
    db.add(g)
    db.flush()
    try:
        sp.import_game(db, _build_csv(_game_rows()), "g.csv", g.game_id, user_id=1)
        assert (1, "Washburn") in [(t, n) for t, n, _ in opr.teams_with_pitchers(db)]
        ps = opr.team_pitchers(db, 1)
        assert ps and ps[0]["id"] == 200 and ps[0]["throws"] == "R"
        rep = opr.report(db, 200)
        assert rep["name"] == "Opp RHP" and rep["pitches"] == ps[0]["pitches"]
        assert {t["type"] for t in rep["types"]} >= {"4-Seam Fastball"}
        assert "Opp RHP" in render_pitcher(rep)
    finally:
        db.rollback()


# ---- Dec 9 2026 additions: usage by count, locations, pitcher's-view HB, "looks like", PSU reports
def test_usage_by_count_and_switch_hitters():
    rows = [_row(TARGET, "R", "4-Seam Fastball", 5.8, 1.8, 18, 12, 91, bside="S", balls=0, strikes=0),
            _row(TARGET, "R", "Slider", 5.8, 1.8, 2, -5, 80, bside="L", balls=1, strikes=2),
            _row(TARGET, "R", "4-Seam Fastball", 5.8, 1.8, 18, 12, 91, bside="R", balls=2, strikes=0)]
    u = opr.usage_by_count(opr.orient(rows, opr.detect_signs(rows)), "R")
    assert u["L"]["total"]["All"] == 2 and u["L"]["total"]["0-0"] == 1 and u["L"]["total"]["2K"] == 1
    assert u["L"]["types"]["Slider"]["Ahead"] == 1                      # 1-2 = pitcher ahead
    assert u["R"]["types"]["4-Seam Fastball"]["Behind"] == 1           # 2-0 = pitcher behind
    assert opr.count_states(1, 1) == ["All", "Even", "Pre-2K"]


def test_locations_feed_page_two():
    rows = _park()
    rows += [_row(TARGET, "R", "Slider", 5.75, 1.8, 2.0, -4.0, 80, 10, dt.date(2027, 2, 13), bside="R",
                  px=0.5 + i * .05, pz=1.6) for i in range(6)]
    rep = opr.build_from_rows(TARGET, rows)
    assert sum(1 for x in rep["locs"] if x[2] == "Slider" and x[3] == "R") == 6
    html = render_pitcher({**rep, "name": "Opp RHP", "team": "Washburn"})
    assert "Where it goes vs RHH" in html and "Usage vs RHH" in html and "games vs PSU only" in html


def test_movement_is_pitchers_view():
    """Righty: fastball +, slider - in the table; lefty: mirrored (Ryker, Dec 9)."""
    from visualizations.opponent_pitcher_sheet import _view
    rep = opr.build_from_rows(TARGET, _park())
    sl = next(t for t in rep["types"] if t["type"] == "Slider")
    assert sl["hb"] < 0 and _view(sl["hb"], "R") < 0 and _view(sl["hb"], "L") > 0
    assert _view(12.0, "L") == -12.0


def test_looks_like_matches_same_hand_and_family():
    rows = opr.orient(_park(), opr.detect_signs(_park()))
    pool = {k: m for k, m in opr.pitcher_type_means(rows).items() if k[0][0] == "p"}
    names = {k: f"P{k[1]}" for k, _ in pool}
    rep = opr.build_from_rows(TARGET, _park())
    ll = opr.looks_like(rep["types"], "R", pool, names)
    fb = next(x for x in ll if x["type"] == "4-Seam Fastball")
    assert fb["matches"] and all(opr.pitch_family(m["type"]) == "Fastball" for m in fb["matches"])
    assert 0 < fb["matches"][0]["score"] <= 100 and "ride" in fb["matches"][0]["diff"]
    lefties = {("p", i + 1) for i in range(14) if i % 4 == 0}
    assert all(m["name"] not in {names[k] for k in lefties} for m in fb["matches"])     # same hand only
    assert opr.match_score({"velo": 90, "ivb": 15, "hb": 10, "height": 6, "side_arm": 2, "ext": 6},
                           {"velo": 90, "ivb": 15, "hb": 10, "height": 6, "side_arm": 2, "ext": 6}) == 100


def test_psu_report_from_rapsodo(db):
    """Our pitcher's report (January intrasquads) builds from Rapsodo game pitches, intrasquads included."""
    ps = opr.psu_pitchers(db)
    assert ps, "seed has Rapsodo-tracked game pitches"
    rep = opr.psu_report(db, ps[0]["id"])
    assert rep and rep["is_psu"] and rep["source"] == "Rapsodo" and rep["team"] == "Pitt State"
    fb = rep["types"][0]
    assert fb["side_arm"] > 0 and fb["height"] > 4
    html = render_pitcher(rep)
    assert "Pitt State pitcher report" in html and "#a3182a" in html     # illustrated pitcher (crimson cap)


def test_figure_wears_team_colors_and_height():
    from visualizations.pitcher_figure import parse_height, fmt_height, size_factor
    assert parse_height("6-2") == 74 and parse_height("6'2\"") == 74 and parse_height("74") == 74
    assert parse_height("tall") is None and parse_height("") is None and fmt_height(74) == "6-2"
    assert size_factor(None) == 1.0 and size_factor(79) > 1.0 > size_factor(68)
    rep = opr.build_from_rows(TARGET, _park())
    rep.update(name="Opp RHP", team="Northwest Missouri", jersey="22", fig_colors=("#006747", None), height_in=77)
    html = render_pitcher(rep)
    assert "#006747" in html and "#a3182a" not in html and "6-5" in html


def test_looks_like_uses_psu_and_opponents_faced():
    rows = opr.orient(_park(), opr.detect_signs(_park()))
    means = opr.pitcher_type_means(rows)
    psu = {k: m for k, m in means.items() if k[0][0] == "p"}
    opp = {(("o", 900 + key[1]), t): m for (key, t), m in psu.items()}          # other teams' arms, same shapes
    opp.update({k: m for k, m in means.items() if k[0] == TARGET})        # ...and him (must be skipped)
    rep = opr.build_from_rows(TARGET, _park())
    rep.update(name="Opp RHP", team="Washburn")
    rep["looks_like"] = opr.looks_like(rep["types"], "R", psu, {k: f"P{k[1]}" for k, _ in psu})
    rep["looks_like_opp"] = opr.looks_like(rep["types"], "R", opp, {k: f"O{k[1]} (Emporia State)" for k, _ in opp},
                                           exclude=TARGET)
    assert rep["looks_like_opp"]
    assert all(m["name"] != f"O{TARGET[1]} (Emporia State)" for x in rep["looks_like_opp"] for m in x["matches"])
    html = render_pitcher(rep)
    assert "Closest PSU pitch" in html and "Closest opponent we've faced" in html
    assert "(Emporia State)" in html and "we&#x27;ve faced it" in html or "we've faced it" in html


def test_pitch_type_with_release_but_no_movement_renders():
    # Live bug (Dec 10 2026): older Rapsodo game pitches have HB but no IVB, so a 2-seamer had park comps
    # (from its release) but ivb = None -> "unsupported operand type(s) for -: 'NoneType' and 'float'".
    rep = opr.build_from_rows(TARGET, _park())
    rep.update(name="PSU RHP", team="Pitt State", jersey="5", is_psu=True, source="Rapsodo")
    t = next(t for t in rep["types"] if t["exp_ivb"] is not None)
    t["ivb"] = None
    opr.takeaways(rep["types"], "R")
    assert "PSU RHP" in render_pitcher(rep)
    t["ivb"], t["hb"] = 5.0, None
    assert "PSU RHP" in render_pitcher(rep)
