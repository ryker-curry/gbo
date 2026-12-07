"""
GBO sample-size rules (Dec 2026, Ryker) -- one place for every page, so a
coach always knows why a number is missing. Change a threshold here and it
changes everywhere.

  1. Rates (whiff %, chase %, hard-hit %, AVG/SLG, swing %, RV/100 ...): show
     "—" when fewer than MIN_RATE_CHANCES of the stat's OWN denominator back
     it (swings for whiff %, pitches off the plate for chase %, balls in play
     for hard-hit %, at-bats for AVG/SLG, pitches for per-pitch rates).
  2. Grades and comparisons (colors, ▲ ▼, percentiles, D2 plus stats) need a
     bigger sample: PLUS_MIN_IP / PLUS_MIN_PA here, and each grade's own
     pitch floor. Below that the raw number shows, without the grade.
  3. Counts (pitches, PA, AB, balls in play) are never dashed -- they're
     facts, and they explain the dashes.
  4. One note per section saying what "—" means (dash_note()).
"""

DASH = "—"
MIN_RATE_CHANCES = 5      # rule 1
PLUS_MIN_IP = 15          # rule 2: pitcher D2 plus stats
PLUS_MIN_PA = 50          # rule 2: hitter D2 plus stats


def enough(chances):
    """Rule 1: are there enough chances behind a rate?"""
    return (chances or 0) >= MIN_RATE_CHANCES


def rate(value, chances):
    """The rate if it has enough chances behind it, else None (shown as "—")."""
    return value if value is not None and enough(chances) else None


def dash_note(what):
    """Rule 4: e.g. dash_note("swings or at-bats") -> '— = fewer than 5 swings or at-bats.'"""
    return f"{DASH} = fewer than {MIN_RATE_CHANCES} {what}."
