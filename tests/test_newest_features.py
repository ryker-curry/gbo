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


# ---------------------------------------------------------------- replay result wording (Dec 18 2026)
def _pitch(out, ab=None, bbt=None, x=None, y=None):
    return NS(pitch_outcome=out, ab_outcome=ab, ends_plate_appearance=ab is not None,
              batted_ball_type=bbt, batted_ball_x=x, batted_ball_y=y)


@pytest.mark.parametrize("pitch,expected", [
    (_pitch("Swing and Miss"), "Whiff"),
    (_pitch("Swing and Miss", "K"), "Whiff · K"),
    (_pitch("Called Strike"), "C Strike"),
    (_pitch("Called Strike", "K (Looking)"), "C Strike · K"),
    (_pitch("Ball", "BB"), "Ball · BB"),
    (_pitch("In Play", "Groundout", "Ground Ball", -40, 110), "Groundout to SS"),
    (_pitch("In Play", "Groundout", "Ground Ball", 75, 75), "Groundout to 1B"),
    (_pitch("In Play", "1B", "Line Drive", -60, 200), "Line drive single"),
    (_pitch("In Play", "Flyout", "Fly Ball", 0, 330), "Flyout to CF"),
    (_pitch("In Play", "Flyout", "Pop Up", 30, 120), "Popout to 2B"),
    (_pitch("In Play", "HR", "Fly Ball", 0, 400), "Home run"),
    (_pitch("In Play", "Groundout", "Ground Ball"), "Groundout"),      # no spray location: no fielder
])
def test_replay_result_wording(pitch, expected):
    import pitch_replay as pr
    assert pr.result_text(pitch) == expected


def test_replay_payload_carries_result(db):
    import pitch_replay as pr
    from game_stats import get_pitching_pitches
    from models import Player
    p = db.get(Player, 1)
    rows = pr.build_payload(db, get_pitching_pitches(db, 1), p)["pitches"]
    assert rows and all(r["rt"] for r in rows)
    assert not any(r["rt"] == "In Play" for r in rows)


# ---------------------------------------------------------------- holding runners (Dec 18 2026)
def _vpt(holds, looks=None, epoch0=1000.0):
    return [NS(runners_on=True, hold_time=h, time_to_release=1.1, time_to_plate=1.35 + i * 0.01,
               looks=(looks[i] if looks else None), release_epoch=epoch0 + 20 * i, inning_number=1,
               balls_before=0, strikes_before=0, bases="1B", game_pitch_id=100 + i, awre_log_id=i)
            for i, h in enumerate(holds)]


def test_hold_mix_repeats_and_spread():
    from analytics import hold_mix as hm
    same = hm.report(_vpt([1.5, 1.55, 1.6, 1.5, 1.52, 1.58]))
    assert same["repeat_pct"] == 100 and same["longest_same"] == 6
    mixed = hm.report(_vpt([0.8, 2.6, 1.2, 3.1, 1.0, 2.2]))
    assert mixed["repeat_pct"] == 0 and mixed["longest_same"] == 1
    assert mixed["spread"] > same["spread"]
    assert (mixed["hold_min"], mixed["hold_max"]) == (0.8, 3.1)


def test_hold_mix_vs_staff_and_counts():
    from analytics import hold_mix as hm
    staff = {(k, 1): _vpt([1.5, 1.6, 1.55, 1.5, 1.6]) for k in range(2, 8)}     # six steady outings
    rep = hm.report(_vpt([0.8, 2.6, 1.2, 3.1, 1.0, 2.2], looks=[1, 2, 0, 3, None, 1]), staff,
                    pickoffs=[NS(result="out"), NS(result="safe")], sb=1, cs=0, picked_off=1, outing_key=(1, 1))
    assert rep["spread_pct"] == 100 and rep["staff_outings"] == 6
    assert rep["looks_per_pitch"] == 1.4 and rep["looks_tagged"] == 5
    assert (rep["pickoff_throws"], rep["pickoff_outs"]) == (2, 1)
    assert "more mixed than 100%" in hm.read(rep)


def test_hold_mix_too_few_and_empty():
    from analytics import hold_mix as hm
    assert hm.report([])["pitches"] == 0
    assert "No timed holds" in hm.read(hm.report([]))
    few = hm.report(_vpt([1.0, 2.0]))
    assert few["spread_pct"] is None and "too few" in hm.read(few)
    # bases-empty pitches and pitches with no hold are left out
    rows = _vpt([1.0, 2.0, 3.0])
    rows[0].runners_on = False
    rows[1].hold_time = None
    assert hm.report(rows)["pitches"] == 1


def test_replay_shows_timing(db):
    import pitch_replay as pr
    from game_stats import get_pitching_pitches
    from models import Player
    ps = get_pitching_pitches(db, 1)[:3]
    payload = pr.build_payload(db, ps, db.get(Player, 1), timing={ps[0].game_pitch_id: {"hold": 1.8, "ttp": 1.33}})
    assert payload["pitches"][0]["tm"] == {"hold": 1.8, "ttp": 1.33}
    assert payload["pitches"][1]["tm"] is None


def test_import_looks(db, tmp_path):
    from models import VideoPitchTiming
    from services.video_timing_import import import_looks
    db.add(VideoPitchTiming(awre_game_id=1, awre_log_id=555001, is_our_pitcher=True, runners_on=True,
                            review_status="auto", active=True))
    db.commit()
    f = tmp_path / "looks.csv"
    f.write_text("log_id,looks\n555001,2\n999999,1\n555002,\n")
    res = import_looks(db, str(f))
    assert res == {"updated": 1, "not_found": 1, "blank": 1}
    assert db.query(VideoPitchTiming).filter_by(awre_log_id=555001).one().looks == 2


# ---------------------------------------------------------------- normal vs slide step (Dec 18 2026)
def _st(ttr, lift=None, label=None, pid=1):
    return NS(runners_on=True, delivery="Stretch", time_to_release=ttr, leg_lift=lift, leg_lift_label=label,
              player_id=pid, awre_pitcher_id=None, pitcher_name=None, time_to_plate=(ttr + 0.4 if ttr else None))


def _season(n_normal=16, n_slide=6):
    return [_st(1.25 + 0.01 * (i % 5), 0.9) for i in range(n_normal)] + [_st(1.0, 0.4) for _ in range(n_slide)]


def test_slide_step_needs_quicker_and_lower():
    from analytics import leg_lift as ll
    norm = ll.normal_for(_season())
    assert norm["ttr"] > 1.2 and norm["lift"] == pytest.approx(0.9)
    assert ll.auto_label(_st(1.0, 0.4), norm) == "slide"        # quicker and lower
    assert ll.auto_label(_st(1.0, 0.95), norm) == "normal"      # quicker but same lift
    assert ll.auto_label(_st(1.22, 0.4), norm) == "normal"      # lower but not quicker
    assert ll.auto_label(_st(0.95), dict(norm, lift=None)) == "slide"   # no lift reading: 0.25 s quicker alone
    assert ll.auto_label(_st(1.10), dict(norm, lift=None)) == "normal"


def test_slide_step_hand_label_wins_and_minimum():
    from analytics import leg_lift as ll
    norm = ll.normal_for(_season())
    assert ll.label(_st(1.0, 0.4, label="normal"), norm) == "normal"
    assert ll.label(_st(1.3, 0.9, label="slide"), norm) == "slide"
    assert ll.normal_for(_season(8, 2)) is None                 # 10 stretch pitches: too few
    assert ll.label(_st(1.0, 0.4), None) is None
    assert ll.label(_st(1.0, 0.4, label="slide"), None) == "slide"  # a hand label still counts


def test_slide_step_split_and_normal_resists_many_slides():
    from analytics import leg_lift as ll
    rows = _season(10, 8)                                     # slides nearly half his pitches
    labels = ll.label_rows(rows)
    sp = ll.split(rows, labels)
    assert sp["slide"] == 8 and sp["slide_pct"] == 44
    assert sp["ttp_slide"] < sp["ttp_normal"]
    # bases empty / windup pitches are never labeled
    assert ll.auto_label(NS(runners_on=False, delivery="Windup", time_to_release=1.0, leg_lift=0.4),
                         ll.normal_for(rows)) is None
