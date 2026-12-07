"""Innings when a game was imported without outs (Dec 2026, Fall 2025
intrasquads): outs come from the play result instead."""

from types import SimpleNamespace as P

from game_stats import outs_on_play, _innings_pitched


def _p(result, before=None, after=None):
    return P(ab_outcome=result, outs_before=before, outs_after=after)


def test_recorded_outs_win():
    assert outs_on_play(_p("Groundout", 0, 2)) == 2     # a recorded double play stays 2
    assert outs_on_play(_p("1B", 1, 2)) == 1            # runner thrown out on a single


def test_result_fallback():
    assert [outs_on_play(_p(r)) for r in ("K", "K (Looking)", "Groundout", "Flyout", "Lineout", "FC", "Sac Fly")] == [1] * 7
    assert outs_on_play(_p("Double Play")) == 2
    assert [outs_on_play(_p(r)) for r in ("1B", "BB", "HBP", "E", "HR", "K - Reached on Dropped 3rd", "No Result")] == [0] * 7


def test_innings_without_outs_columns():
    pas = [_p("K"), _p("Groundout"), _p("1B"), _p("Flyout"), _p("BB"), _p("K (Looking)")]
    assert _innings_pitched(pas) == ("1.1", 1 + 1 / 3)
