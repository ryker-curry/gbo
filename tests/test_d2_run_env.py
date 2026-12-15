"""D2-wide run environment (Dec 15 2026): one source for the RE table and
the wOBA weights."""

import json
import os
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = json.load(open(os.path.join(ROOT, "analytics", "d2_run_env_2026.json")))
RE = {(r["outs"], r["bases"], r["count"]): r["re"] for r in DATA["re288"]}


def test_table_is_complete():
    assert len(RE) == 288
    for o in range(3):
        for b in ("000", "100", "010", "110", "001", "101", "011", "111"):
            for c in (f"{x}-{y}" for x in range(4) for y in range(3)):
                assert (o, b, c) in RE


def test_start_of_inning_is_d2_scale():
    # D2 teams score about 0.9 runs an inning
    assert 0.85 <= RE[(0, "000", "0-0")] <= 0.95


def test_more_outs_fewer_runs():
    for b in ("000", "100", "010", "110", "001", "101", "011", "111"):
        assert RE[(0, b, "0-0")] > RE[(1, b, "0-0")] > RE[(2, b, "0-0")]


def test_counts_move_the_right_way():
    for o in range(3):
        assert RE[(o, "000", "3-0")] > RE[(o, "000", "0-0")] > RE[(o, "000", "0-2")]


def test_woba_weights_come_from_the_same_build():
    from game_stats import WOBA_WEIGHTS
    for k, v in DATA["woba"]["weights"].items():
        assert abs(WOBA_WEIGHTS[k] - v) < 0.006, k
    assert WOBA_WEIGHTS["uBB"] < WOBA_WEIGHTS["HBP"] < WOBA_WEIGHTS["1B"] < WOBA_WEIGHTS["2B"] \
        < WOBA_WEIGHTS["3B"] < WOBA_WEIGHTS["HR"]


def test_one_set_of_weights_everywhere():
    import game_stats
    from analytics import pitcher_game_report
    assert pitcher_game_report.WOBA_WEIGHTS is game_stats.WOBA_WEIGHTS


def test_league_woba_sits_at_league_obp():
    from analytics import league_baselines as lb
    assert abs(lb.HITTING["D2"]["wOBA"] - lb.HITTING["D2"]["OBP"]) < 0.01


def test_migration_matches_save_time_rule():
    from migrations.migrate_run_expectancy_d2wide import compute
    # 0 out, empty, 1-1 ball -> 2-1, same base/out state
    p = SimpleNamespace(outs_before=0, bases_before="000", balls_before=1, strikes_before=1,
                        pitch_outcome="Ball", ends_plate_appearance=False,
                        outs_after=None, bases_after=None, runs_scored_on_play=0)
    rb, ra, rv = compute(RE, p)
    assert rb == RE[(0, "000", "1-1")] and ra == RE[(0, "000", "2-1")]
    assert rv == round(ra - rb, 3)
    # solo homer: back to 0 out, empty, plus a run
    p = SimpleNamespace(outs_before=0, bases_before="000", balls_before=0, strikes_before=0,
                        pitch_outcome="In Play", ends_plate_appearance=True,
                        outs_after=0, bases_after="000", runs_scored_on_play=1)
    assert compute(RE, p)[2] == 1.0
    # inning-ending out: RE after = 0
    p = SimpleNamespace(outs_before=2, bases_before="100", balls_before=0, strikes_before=0,
                        pitch_outcome="In Play", ends_plate_appearance=True,
                        outs_after=3, bases_after="000", runs_scored_on_play=0)
    assert compute(RE, p)[2] == round(-RE[(2, "100", "0-0")], 3)
