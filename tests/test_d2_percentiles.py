"""Dec 14 2026: D2 percentiles (analytics/d2_percentiles.py)."""
from analytics import d2_percentiles as d2


def test_pool_loaded():
    m = d2.meta()
    assert m and m["teams"] == 136 and m["hitters"] > 1000 and m["pitchers"] > 1000


def test_direction_and_range():
    assert d2.percentile("hitters", "AVG", 0.450) >= 95
    assert d2.percentile("hitters", "AVG", 0.150) <= 5
    assert d2.percentile("pitchers", "ERA", 1.50) >= 95       # lower ERA = better
    assert d2.percentile("pitchers", "ERA", 15.0) <= 5
    assert d2.percentile("hitters", "K%", 5.0) >= 90           # fewer K = better
    assert d2.percentile("pitchers", "Stuff+", 120) is None    # no D2 data for it
    assert 1 <= d2.percentile("hitters", "OPS", 0.84) <= 99


def test_qualifiers():
    assert d2.hitter_percentiles({"PA": 49, "AVG": 0.4}) == {}
    assert d2.pitcher_percentiles({"IP (decimal)": 14.9, "ERA": 2.0}) == {}
    pc = d2.pitcher_percentiles({"IP (decimal)": 30, "ERA": 3.0, "Batters Faced": 120, "K": 30, "BB": 10})
    assert pc["ERA"] > 50 and pc["K%"] > 50 and pc["K-BB%"] > 50
