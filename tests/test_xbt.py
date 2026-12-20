"""Extra bases taken rules (analytics/xbt.py), Dec 20 2026."""
from analytics import xbt


def _game(*plays, cap="Pittsburg St. - Bottom of 1st"):
    rows, score = [], 0
    for p in plays:
        score += p.count("scored")
        rows.append([p, "0", str(score)])
    return xbt.parse_game([(cap, rows)], "Baseball vs X on 3/8/2026 - Box Score", "/x/boxscore/1")


def _one(cs, runner, chance):
    return next(c for c in cs if runner in c["runner"] and c["chance"] == chance)


def test_first_to_third_on_single():
    cs = _game("Eric Bacon singled to right field.", "Dagen Brewer singled to center field; Eric Bacon advanced to third.")
    c = _one(cs, "Bacon", "S1")
    assert c["result"] == "X" and not c["flags"] and c["hit_to"] == "CF"


def test_held_and_scored_from_second():
    cs = _game("Eric Bacon doubled to left field.", "Dagen Brewer singled to left field; Eric Bacon scored.",
               "Isaac Webb singled up the middle; Dagen Brewer advanced to second.")
    assert _one(cs, "Bacon", "S2")["result"] == "X"
    assert _one(cs, "Brewer", "S1")["result"] == "H"


def test_out_trying_beats_advanced():
    cs = _game("Eric Bacon doubled to left field.", "Dagen Brewer singled to right field; Eric Bacon advanced to third, out at home rf to c.")
    assert _one(cs, "Bacon", "S2")["result"] == "O"


def test_blocked_by_runner_ahead():
    cs = _game("Eric Bacon doubled.", "Dagen Brewer walked.",
               "Isaac Webb singled to center field; Dagen Brewer advanced to second; Eric Bacon advanced to third.")
    assert _one(cs, "Brewer", "S1")["result"] == "B"
    assert _one(cs, "Bacon", "S2")["result"] == "H"


def test_ground_rule_double_is_not_a_chance():
    cs = _game("Eric Bacon singled.", "Dagen Brewer doubled, ground-rule; Eric Bacon advanced to third.")
    assert not [c for c in cs if c["chance"] == "D1"]


def test_error_and_unlisted_runner():
    cs = _game("Eric Bacon singled.", "Dagen Brewer singled to center field; Eric Bacon advanced to third on a throwing error by cf.")
    assert _one(cs, "Bacon", "S1")["result"] == "E"
    cs = _game("Eric Bacon singled.", "Dagen Brewer singled to center field.")
    assert "runner's move not listed" in _one(cs, "Bacon", "S1")["flags"]


def test_was_hit_by_pitch_name():
    cs = _game("D. Brewer was hit by pitch.", "I. Webb doubled to left field; D. Brewer scored.")
    c = _one(cs, "Brewer", "D1")
    assert c["runner"] == "D. Brewer" and c["result"] == "X" and not c["flags"]
