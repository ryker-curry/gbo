"""Play Race (Dec 2026): sample plays, race math, figure frames."""
import math

from analytics import play_race as pr


def test_every_play_type_has_a_sample():
    plays = pr.sample_plays()
    assert {p.play_type for p in plays} == set(pr.PLAY_TYPES)
    assert all(p.is_sample for p in plays)


def test_race_parts_add_up_and_margin_sign():
    for p in pr.sample_plays():
        for r in p.races:
            assert math.isclose(sum(s for _, s in r.defense_parts), r.defense_time, abs_tol=0.011)
            assert math.isclose(sum(s for _, s in r.runner_parts), r.runner_time, abs_tol=0.011)
            assert r.is_out == (r.runner_time > r.defense_time)


def test_uab_style_grounder_matches_clip_numbers():
    s1 = pr.find_play(pr.sample_plays(), "s1")
    r = s1.races[0]
    assert (r.defense_time, r.runner_time, r.margin) == (3.92, 4.08, 0.16)
    assert r.release_by == 3.16          # 4.08 runner - 0.92 throw


def test_runner_arrives_at_bag_on_time():
    s1 = pr.find_play(pr.sample_plays(), "s1")
    br = next(t for t in s1.tracks if t.key == "BR")
    x, y = br.at(s1.races[0].runner_time)
    assert math.hypot(x - pr.FIRST[0], y - pr.FIRST[1]) < 0.5


def test_ball_reaches_1b_at_catch_time():
    s1 = pr.find_play(pr.sample_plays(), "s1")
    ball = next(t for t in s1.tracks if t.kind == "ball")
    x, y = ball.at(s1.races[0].defense_time)
    assert math.hypot(x - pr.FIRST[0], y - pr.FIRST[1]) < 2.0


def test_figure_has_a_frame_per_step_and_opens_on_the_last():
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "shiny_app"))
    import play_race_display as prd
    p = pr.sample_plays()[0]
    fig = prd.build_figure(p)
    assert len(fig.frames) == len(prd._frame_times(p))
    assert fig.layout.sliders[0].active == len(fig.frames) - 1
    assert all(len(f.data) == len(fig.data) for f in fig.frames)
