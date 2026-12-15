"""
GBO -- D2 percentiles (Dec 14 2026, Ryker: "have percentiles compared to d2
wherever possible along with compared to team").

Where a stat is published for D2 players, GBO shows TWO percentile badges --
Team and D2 -- side by side. Pitch-level stats (whiff, chase, CSW, Stuff+,
Zone Execution %) have no public D2 data and stay team-only.

POOL (Ryker's choices, Dec 14 2026)
  Every player on the 136 teams of the same 11 conferences GBO's D2 averages
  use (MIAA, GLVC, Lone Star, PSAC, Gulf South, GAC, NSIC, Sunshine State,
  CCAA, RMAC, NE10), spring 2026, all games. Regulars only: hitters with
  50+ PA, pitchers with 15+ IP (same floors as the D2 plus stats). 1,655
  hitters / 1,304 pitchers. Pulled Dec 14 2026 from each conference site's
  own stats feed (Sidearm conf_stats); pooled totals reproduce the D2
  averages in league_baselines.py exactly (.300/.406/.457, ERA 6.73).

FILES
  data/d2_2026/*.csv          raw player lines (git-ignored, local only)
  analytics/d2_dist_2026.json sorted values per stat, no names -- what the
                              app reads (committed, so Posit Connect has it).
  Rebuild: python3 -m scripts.build_d2_percentiles   (new season: new CSVs,
  bump SEASON there).

PERCENTILE = share of the pool he's better than (ties count half), 0-100,
direction-aware (lower ERA = higher percentile), clipped to 1-99 like Savant.
Same definitions as GBO's own lines: wOBA with game_stats.WOBA_WEIGHTS
(unintentional walks, denominator AB + uBB + SF + HBP), FIP constant 4.72,
pitcher K% / BB% per batter faced.
"""

import bisect
import json
import os
from functools import lru_cache

DIST_PATH = os.path.join(os.path.dirname(__file__), "d2_dist_2026.json")
MIN_PA = 50
MIN_IP = 15.0

# stat -> higher_is_better
HITTER_STATS = {"AVG": True, "OBP": True, "SLG": True, "OPS": True, "ISO": True, "BABIP": True,
                "wOBA": True, "K%": False, "BB%": True}
PITCHER_STATS = {"ERA": False, "FIP": False, "WHIP": False, "K%": True, "BB%": False, "K-BB%": True,
                 "OBA": False, "wOBA": False, "K/9": True, "BB/9": False, "HR/9": False}


@lru_cache(maxsize=1)
def load():
    """{"meta": {...}, "hitters": {stat: sorted [..]}, "pitchers": {...}} or None."""
    try:
        with open(DIST_PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def meta():
    d = load()
    return d["meta"] if d else None


def percentile(side, stat, value):
    """side 'hitters' / 'pitchers'. None when there's no D2 data for it."""
    d = load()
    if d is None or value is None:
        return None
    vals = d.get(side, {}).get(stat)
    hib = (HITTER_STATS if side == "hitters" else PITCHER_STATS).get(stat)
    if not vals or hib is None:
        return None
    v = float(value)
    lo, hi = bisect.bisect_left(vals, v), bisect.bisect_right(vals, v)
    below = lo + (hi - lo) / 2.0          # ties count half
    pct = 100.0 * below / len(vals)
    if not hib:
        pct = 100.0 - pct
    return int(min(99, max(1, round(pct))))


def _f(x):
    return float(x) if x is not None else None


def hitter_values(line):
    """GBO batting line (game_stats.compute_batting_line) -> {stat: value}."""
    ab, h, hr, k, sf = (line.get(x) or 0 for x in ("AB", "H", "HR", "K", "SF"))
    den = ab - k - hr + sf
    obp, slg = _f(line.get("OBP")), _f(line.get("SLG"))
    return {
        "AVG": _f(line.get("AVG")), "OBP": obp, "SLG": slg,
        "OPS": (obp + slg) if obp is not None and slg is not None else None,
        "ISO": _f(line.get("ISO")), "wOBA": _f(line.get("wOBA")),
        "BABIP": (h - hr) / den if ab and den > 0 else None,
        "K%": _f(line.get("K %")), "BB%": _f(line.get("BB %")),
    }


def pitcher_values(line):
    """GBO pitching line (game_stats.compute_pitching_line) -> {stat: value}."""
    bf = line.get("Batters Faced") or 0
    k, bb = line.get("K"), line.get("BB")
    kp = 100.0 * k / bf if bf and k is not None else None
    bp = 100.0 * bb / bf if bf and bb is not None else None
    return {
        "ERA": _f(line.get("ERA")), "FIP": _f(line.get("FIP")), "WHIP": _f(line.get("WHIP")),
        "K%": kp, "BB%": bp, "K-BB%": (kp - bp) if kp is not None and bp is not None else None,
        "OBA": _f(line.get("OBA (opponent AVG)")), "wOBA": _f(line.get("wOBA")),
        "K/9": _f(line.get("K/9")), "BB/9": _f(line.get("BB/9")), "HR/9": _f(line.get("HR/9")),
    }


def qualifies_hitter(line):
    return (line.get("PA") or 0) >= MIN_PA


def qualifies_pitcher(line):
    return (_f(line.get("IP (decimal)")) or 0.0) >= MIN_IP


def hitter_percentiles(line):
    """{stat: D2 percentile} -- empty below 50 PA (same floor as the D2 plus stats)."""
    if not qualifies_hitter(line):
        return {}
    return {s: percentile("hitters", s, v) for s, v in hitter_values(line).items()}


def pitcher_percentiles(line):
    """{stat: D2 percentile} -- empty below 15 IP."""
    if not qualifies_pitcher(line):
        return {}
    return {s: percentile("pitchers", s, v) for s, v in pitcher_values(line).items()}


# Plus-stat card name -> D2 percentile stat (Overview "+" cards).
PLUS_TO_STAT_HITTING = {"OPS+": "OPS", "wOBA+": "wOBA", "AVG+": "AVG", "OBP+": "OBP", "SLG+": "SLG",
                        "ISO+": "ISO", "K%+": "K%", "BB%+": "BB%", "BABIP+": "BABIP"}
PLUS_TO_STAT_PITCHING = {"ERA+": "ERA", "FIP+": "FIP", "WHIP+": "WHIP", "K%+": "K%", "BB%+": "BB%",
                         "K-BB%+": "K-BB%"}


def plus_card_pcts_hitting(line):
    """{"OPS+": pct, ...} for ui_helpers.plus_stat_cards (empty under 50 PA)."""
    pc = hitter_percentiles(line)
    return {k: pc.get(s) for k, s in PLUS_TO_STAT_HITTING.items() if pc.get(s) is not None}


def plus_card_pcts_pitching(line):
    """{"ERA+": pct, ...} for ui_helpers.plus_stat_cards (empty under 15 IP)."""
    pc = pitcher_percentiles(line)
    return {k: pc.get(s) for k, s in PLUS_TO_STAT_PITCHING.items() if pc.get(s) is not None}
