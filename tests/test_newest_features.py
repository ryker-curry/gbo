"""Tests for the newest GBO features (Dec 2026): Running Game Replay plays,
Game Video Timer import, pitch replay payloads, Game Breakdown filters,
BP Score weights, umpire tendencies and catcher framing.

These were all exercised by hand during the Dec 13 2026 bug hunt; these
tests pin that behavior down so later changes can't quietly break it."""

import datetime as dt
import json
import random
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest


# ---------------------------------------------------------------- running game plays
def _throw(**chg):
    base = dict(
        throw_id=1, game_id=5, game_date=dt.date(2026, 10, 1), inning_number=3,
        player_id=None, opponent_player_id=None, catcher_name="C",
        runner_player_id=None, runner_opponent_player_id=None, runner_name="R",
        pitcher_player_id=None, pitcher_opponent_player_id=None, pitcher_name=None,
        is_our_catcher=True, is_our_runner=False, is_our_pitcher=True,
        arrival_side=None, arrival_height=None, result=None, review_status="auto", awre_share_url=None,
        transfer_s=0.75, throw_s=1.2, base=2, throw_type="steal", thrower="catcher",
        runner_time=3.4, runner_first_move_s=10.1, time_to_plate=None, pitcher_first_move_s=None,
        move_s=None, pickoff_first_move_s=None,
    )
    base.update(chg)
    return NS(**base)


_VPT = NS(time_to_plate=1.35, first_move_s=10.0, pitcher_name="P", is_our_pitcher=True, player_id=1)
_NAMES = ({}, {})


def test_steal_result_from_the_clocks():
    from analytics import run_game_plays as rg
    # runner: 0.1 jump + 3.4 = 3.5 s; defense: 1.35 + 0.75 + 1.2 = 3.3 s -> ball wins
    p = rg.build_play(_throw(), _VPT, _NAMES, "Oct 1")
    assert (p["type"], p["to"], p["result"]) == ("steal", 2, "out")
    assert p["jump"] == pytest.approx(0.1)
    # runner leaves early (-0.5 jump): 2.9 s beats the 3.3 s throw
    p = rg.build_play(_throw(runner_first_move_s=9.5), _VPT, _NAMES, "Oct 1")
    assert p["result"] == "safe"


def test_charted_result_beats_the_clocks():
    from analytics import run_game_plays as rg
    p = rg.build_play(_throw(result="safe"), _VPT, _NAMES, "Oct 1")
    assert p["result"] == "safe"


def test_steal_needs_full_timing():
    from analytics import run_game_plays as rg
    # no pitch timing and no time to plate on the row -> not a fully timed play
    assert rg.build_play(_throw(), None, _NAMES, "Oct 1") is None


def test_throwdown_and_pickoffs():
    from analytics import run_game_plays as rg
    t = rg.build_play(_throw(throw_type="throwdown"), None, _NAMES, "Oct 1")
    assert t["type"] == "throwdown" and t["result"] is None
    pp = rg.build_play(_throw(throw_type="pickoff", thrower="pitcher", move_s=0.6,
                              pickoff_first_move_s=10.0, base=1), None, _NAMES, "Oct 1")
    assert (pp["type"], pp["to"]) == ("ppick", 1)
    cb = rg.build_play(_throw(throw_type="pickoff", base=1), _VPT, _NAMES, "Oct 1")
    assert (cb["type"], cb["to"]) == ("pickoff", 1)


# ---------------------------------------------------------------- Game Video Timer import
@pytest.mark.parametrize("typed,expected", [
    ("CS", "out"), ("out", "out"), ("Out", "out"), ("Picked off", "out"),
    ("SB", "safe"), ("safe", "safe"), ("Safe back", "safe"), ("", ""), ("—", ""),
])
def test_timer_results_are_never_dropped(typed, expected):
    from services.catcher_throw_import import from_timer_rows
    row = {"play_type": "throw", "kind": "Steal", "base": "2B", "result": typed, "log_id": "123",
           "inning": "Top 3", "cteam": "PSU", "mark_mitt_s": "1.0", "mark_rel_s": "1.75", "mark_glove_s": "2.95"}
    out = from_timer_rows([row])
    assert len(out) == 1 and out[0]["result"] == expected


def test_timer_throwdown_has_no_result():
    from services.catcher_throw_import import from_timer_rows
    row = {"play_type": "throw", "kind": "Between innings", "base": "2B", "result": "out", "log_id": "1"}
    assert from_timer_rows([row])[0]["result"] == ""


# ---------------------------------------------------------------- pitch replay payloads
def test_pitch_replay_payloads_for_every_player(db):
    import pitch_replay as pr
    from game_stats import get_batting_pitches, get_pitching_pitches
    from models import Player
    made = 0
    for p in db.query(Player).all():
        ps = get_pitching_pitches(db, p.player_id)
        if ps:
            payload = pr.build_payload(db, ps, p)
            assert len(payload["pitches"]) == len(ps)
            json.dumps(payload)                       # must be JSON-safe for the page
            made += 1
        bs = get_batting_pitches(db, p.player_id)
        if bs:
            payload = pr.build_hitter_payload(db, bs, p)
            assert payload["mode"] == "hitter"
            assert all("cb" not in row or row["cb"] is None for row in payload["pitches"])  # no pitcher's call
            json.dumps(payload)
            made += 1
    assert made > 0


def test_pitch_replay_empty():
    import pitch_replay as pr
    assert pr.build_payload(None, [], None)["pitches"] == []
    pr.replay_ui(pr.build_payload(None, [], None))    # renders without data


# ---------------------------------------------------------------- Game Breakdown filters
def test_game_filters_every_combination(db):
    import game_filters as gf
    for side in ("hit", "pitch"):
        by_player = gf.player_games(db, side)
        all_games = set().union(*by_player.values()) if by_player else set()
        choices, default = gf.season_choices(db, all_games)
        assert default in choices or default is None
        for season in list(choices) + [None]:
            for scope in gf.SCOPE_CHOICES:
                games = gf.filtered_games(db, all_games, season, scope)
                assert {g.game_id for g in games} <= all_games
                gf.player_choices(db, by_player, {g.game_id for g in games}, "All")


def test_game_filters_empty(db):
    import game_filters as gf
    gf.season_choices(db, set())
    assert gf.filtered_games(db, set(), "__all__", "all") == []


# ---------------------------------------------------------------- BP Score
def _swings(n=40, seed=7):
    rng = random.Random(seed)
    return [{"side": "R", "ev": rng.uniform(60, 100), "la": rng.uniform(-10, 40), "dir": rng.uniform(-40, 40),
             "px": rng.uniform(-1, 1), "pz": rng.uniform(1.5, 3.5), "dist": rng.uniform(50, 380),
             "rel": 55.0, "zone": 50.0, "bat": rng.uniform(55, 75), "aa": rng.uniform(0, 20),
             "round": 1 + i // 10, "call": "InPlay"} for i in range(n)]


def test_bp_score_weight_zero_switches_a_metric_off():
    from analytics import bp_score as bs
    keys = list(bs.METRICS)[:2]
    history = [bs.session_metrics(_swings(seed=s), keys) for s in range(5)]
    today = _swings(seed=99)
    one = bs.score_day(today, [{"key": keys[0], "weight": 1}], history)
    with_off = bs.score_day(today, [{"key": keys[0], "weight": 1}, {"key": keys[1], "weight": 0}], history)
    assert one["score"] is not None
    assert with_off["score"] == one["score"]
    missing = bs.score_day(today, [{"key": keys[0]}], history)     # no weight on file = 1
    assert missing["score"] == one["score"]


# ---------------------------------------------------------------- umpires and framing
def _called(n, seed=1, umps=(7, 8)):
    from analytics.strike_zone import CALLED_STRIKE
    rng = np.random.default_rng(seed)
    df = pd.DataFrame({"plate_x": rng.normal(0, .9, n), "plate_z": rng.normal(2.5, .8, n), "batter_height_in": 72,
                       "batter_hand": rng.choice(["R", "L"], n), "balls": 0, "strikes": 0,
                       "catcher_id": rng.choice([1, 2], n), "umpire_id": rng.choice(list(umps), n).astype(object),
                       "game_id": 1})
    df["pitch_call"] = np.where(np.abs(df.plate_x) < .75, CALLED_STRIKE, "BallCalled")
    return df


def test_umpire_tendencies_with_no_called_pitches():
    from analytics import umpire_scorecard as us
    empty = _called(0)
    tend = us.umpire_tendencies(empty, 7)
    assert set(tend.index) == {"top", "bottom", "inside", "outside"}
    assert isinstance(us.tendency_notes(tend), list)


def test_framing_keeps_umpire_adjustment_when_some_umpires_missing():
    from analytics import catcher_framing as cf
    from analytics.strike_zone import prepare_called_pitches
    df = _called(600, seed=3)
    df.loc[:3, "umpire_id"] = None
    model = cf.fit_called_strike_model(prepare_called_pitches(df))
    assert model["umpire_levels"] == ["7", "8", "__unknown__"]
    board = cf.framing_leaderboard(df)
    assert len(board) > 0
