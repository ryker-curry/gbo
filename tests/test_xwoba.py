"""Tests for analytics/xwoba.py (Dec 18 2026) -- synthetic data only."""
import json
import math
import os
import random
from types import SimpleNamespace as NS

import pytest

from analytics import xwoba


def _fake_prior():
    """A small made-up MLB-style prior: hits get likelier with EV on line
    drives, HR on hard fly balls."""
    random.seed(3)
    balls = []
    for _ in range(30000):
        ev, la = random.gauss(89, 14), random.gauss(12, 26)
        sp = random.choice(xwoba.SPRAYS)
        hr = 1 / (1 + math.exp(-(ev - 103) / 2.5)) * math.exp(-((la - 28) / 8) ** 2) * (1.4 if sp == "pull" else 0.6)
        ld = 0.7 * math.exp(-((la - 15) / 8) ** 2) * min(1, max(0, (ev - 65) / 30))
        u = random.random()
        cls = "HR" if u < hr else "1B" if u < hr + ld * 0.7 + (0.24 if la < 10 else 0) else \
              "2B" if u < hr + ld * 0.9 + (0.24 if la < 10 else 0) else "out"
        balls.append((ev, la, sp, cls))
    grids = {s: xwoba.smooth(g) for s, g in xwoba.count_grids(balls).items()}
    probs = {s: [[xwoba._normalize(g[i][j]) for j in range(xwoba.N_LA)] for i in range(xwoba.N_EV)]
             for s, g in grids.items()}
    mix = {c: sum(b[3] == c for b in balls) / len(balls) for c in xwoba.CLASSES}
    mix["3B"] = mix["3B"] or 0.003
    return {"meta": {"mix": mix, "seasons": ["fake"], "bip": len(balls)}, "probs": probs}


PRIOR = _fake_prior()
W = {"out": 0.0, "uBB": 0.83, "HBP": 0.86, "1B": 0.96, "2B": 1.28, "3B": 1.53, "HR": 1.70}


def test_spray_bucket_pull_depends_on_side():
    assert xwoba.spray_bucket(-30, "R") == "pull"      # RHH to left field
    assert xwoba.spray_bucket(-30, "L") == "oppo"
    assert xwoba.spray_bucket(30, "L") == "pull"
    assert xwoba.spray_bucket(5, "R") == "center"
    assert xwoba.spray_bucket(None, "R") == xwoba.ANY
    assert xwoba.spray_bucket(20, None) == xwoba.ANY


def test_spray_angle_from_field_xy():
    assert xwoba.spray_angle_from_xy(0, 300) == 0
    assert xwoba.spray_angle_from_xy(-200, 200) == pytest.approx(-45)
    assert xwoba.spray_angle_from_xy(None, 200) is None


def test_probs_sum_to_one_and_hard_contact_is_worth_more():
    m = xwoba.build_model(PRIOR)
    for ev, la in ((60, -20), (95, 15), (108, 28)):
        assert sum(m.probs_for(ev, la)) == pytest.approx(1.0)
    weak = m.ball_values(62, -15, weights=W)["xwoba"]
    liner = m.ball_values(98, 15, weights=W)["xwoba"]
    bomb = m.ball_values(108, 28, weights=W)["xwoba"]
    assert weak < liner < bomb


def test_pulled_fly_ball_beats_oppo_fly_ball():
    m = xwoba.build_model(PRIOR)
    assert m.ball_values(104, 28, "pull", W)["xwoba"] > m.ball_values(104, 28, "oppo", W)["xwoba"]


def test_d2_level_shift_moves_the_overall_mix():
    m0 = xwoba.build_model(PRIOR)
    target = dict(PRIOR["meta"]["mix"])
    target["1B"] *= 1.3
    target["out"] = 1 - sum(v for k, v in target.items() if k != "out")
    m1 = xwoba.build_model(PRIOR, target_mix=target)
    assert m1.probs_for(90, 12)[1] > m0.probs_for(90, 12)[1]


def test_psu_blend_is_gradual():
    m0 = xwoba.build_model(PRIOR)
    base = m0.probs_for(100, 15)[0]
    few = [(100.5, 15.5, xwoba.ANY, "out")] * 5
    many = [(100.5, 15.5, xwoba.ANY, "out")] * 400
    p_few = xwoba.build_model(PRIOR, few).probs_for(100, 15)[0]
    p_many = xwoba.build_model(PRIOR, many).probs_for(100, 15)[0]
    assert base < p_few < p_many < 1.0
    assert p_many > 0.65
    # far-away spots barely move
    assert xwoba.build_model(PRIOR, many).probs_for(60, -40)[0] == pytest.approx(m0.probs_for(60, -40)[0], abs=1e-6)


def test_d2_bip_mix_from_run_env_file():
    mix = xwoba.d2_bip_mix()
    assert sum(mix.values()) == pytest.approx(1.0)
    assert 0.6 < mix["out"] < 0.75 and mix["HR"] > mix["3B"]


def _pa(gid, seq, outcome, ab_outcome, ev=None, la=None, x=None, y=None, cq=None):
    return NS(game_id=gid, game_pitch_id=gid * 1000 + seq, pitch_sequence=seq, pa_pitch_number=1,
              pitch_outcome=outcome, ab_outcome=ab_outcome, ends_plate_appearance=True,
              exit_velo=ev, launch_angle=la, batted_ball_x=x, batted_ball_y=y, contact_quality=cq,
              is_pitch=True)


def test_expected_line_counts_bb_k_and_bip():
    m = xwoba.build_model(PRIOR)
    ps = [
        _pa(1, 1, "Ball", "BB"),
        _pa(1, 2, "Swing and Miss", "K"),
        _pa(1, 3, "In Play", "Groundout", 70, -10, -50, 100),
        _pa(1, 4, "In Play", "HR", 108, 28, -150, 330),
        _pa(1, 5, "In Play", "1B", None, None),            # missed by tracking -> actual
        _pa(1, 6, "In Play", "Sac Bunt", 40, -20, cq="Bunt"),  # left out
        _pa(1, 7, "Ball", "IBB"),                           # left out
    ]
    line = xwoba.expected_line(ps, m, hands={1004: "R", 1003: "R"}, weights=W)
    assert line["pa"] == 7 and line["bip"] == 3 and line["measured_bip"] == 2
    assert line["woba"] == round((0.83 + 1.70 + 0.96) / 5, 3)   # BB, K, GO, HR, 1B
    assert 0 < line["xwoba"] < 1
    assert line["ab"] == 4
    assert line["wobacon"] == round((1.70 + 0.96) / 3, 3)
    assert line["enough"] is False


def test_expected_line_none_without_model():
    assert xwoba.expected_line([], None) is None


def test_xera_moves_with_xwoba():
    lc = {"lg_era": 6.0, "lg_ra9": 7.0, "er_share": 6 / 7, "lg_woba": 0.399, "scale": 0.894}
    assert xwoba.xera(0.399, 40, 9, lc) == 6.0
    assert xwoba.xera(0.300, 40, 9, lc) < 6.0 < xwoba.xera(0.450, 40, 9, lc)
    assert xwoba.xera(None, 40, 9, lc) is None


def test_league_constants_from_d2_files():
    lc = xwoba.league_constants()
    assert 4 < lc["lg_era"] < 9 and 0 < lc["er_share"] <= 1


# --- game rating: xwOBAcon takes the hard-contact slot when measured --------
def _rating_row(pid, hard, xcon):
    return {"role": "SP", "game_type": "Outside", "pitches": 80, "bf": 20, "bip": 12, "player_id": pid,
            "strike": 0.62, "csw": 0.28, "miss": None, "stuff": None, "hard": hard, "xcon": xcon, "rv": 0.0}


def test_game_rating_uses_xwobacon_when_measured():
    from analytics import game_rating as gr
    rows = [_rating_row(1, 0.20, 0.250), _rating_row(2, 0.20, 0.450), _rating_row(3, 0.20, 0.350),
            _rating_row(4, 0.60, None), _rating_row(5, 0.10, None)]
    gr.rate_pitchers(rows)
    by = {r["player_id"]: r for r in rows}
    # same hard %, different contact quality -> lower xwOBAcon allowed ranks better
    assert by[1]["p_hard"] > by[3]["p_hard"] > by[2]["p_hard"]
    assert by[1]["contact_src"] == "xcon" and "contact_src" not in by[4]
    assert by[5]["p_hard"] > by[4]["p_hard"]                  # unmeasured outings keep hard %
    d = gr.drivers(by[1], "pitcher")
    labels = {d["best"]["label"], (d["worst"] or {}).get("label")}
    assert "Hard contact allowed" not in labels


def test_outing_metrics_xcon_needs_min_balls():
    from analytics import game_rating as gr
    bip = [NS(game_pitch_id=i, pitch_outcome="In Play", ends_plate_appearance=True, run_value=0,
              exit_velo=None, contact_quality=None, batted_ball_type=None, actual_plate_x=None, actual_plate_z=None,
              intended_plate_x=None, intended_plate_z=None, intended_zone=None, location_source=None) for i in range(4)]
    m = gr.pitcher_outing_metrics(bip, [], None, "SP", "Outside", ball_x={0: 0.2, 1: 0.4, 2: 0.3})
    assert m["xcon"] == pytest.approx(0.3)
    m2 = gr.pitcher_outing_metrics(bip, [], None, "SP", "Outside", ball_x={0: 0.2})
    assert m2["xcon"] is None


def test_player_line_uses_only_smartpark_games(monkeypatch):
    m = xwoba.build_model(PRIOR)
    monkeypatch.setattr(xwoba, "model", lambda db: m)
    import game_stats
    monkeypatch.setattr(game_stats, "get_batter_hands", lambda db, ps: {})
    tracked = [_pa(1, i, "In Play", "1B", 95, 12) for i in range(1, 12)]
    away = [_pa(2, i, "In Play", "HR") for i in range(1, 6)]      # no SmartPark -> left out
    line = xwoba.player_line(None, tracked + away, side="hitter")
    assert line["games"] == 1 and line["pa"] == 11 and line["measured_bip"] == 11 and line["enough"]
    assert line["woba"] == pytest.approx(0.96, abs=0.01)           # W from game_stats (D2)
