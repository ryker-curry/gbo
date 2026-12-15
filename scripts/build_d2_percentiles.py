"""
Build analytics/d2_dist_2026.json from the raw D2 player files in
data/d2_2026/*.csv (pulled from the 11 conference sites' stats feeds,
Dec 14 2026). Writes sorted values per stat for qualified regulars only --
no names leave this script. See analytics/d2_percentiles.py.

    python3 -m scripts.build_d2_percentiles
"""
import glob
import json
import os

import pandas as pd

from analytics import d2_percentiles as d2
from game_stats import WOBA_WEIGHTS, FIP_CONSTANT

SEASON = "2026"
SRC = os.path.join("data", "d2_2026", "*.csv")


def ip_decimal(x):
    x = float(x or 0)
    whole = int(x)
    return whole + round((x - whole) * 10) / 3.0


def main():
    files = sorted(glob.glob(SRC))
    if not files:
        raise SystemExit(f"No files at {SRC}")
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    h = df[df.kind == "H"].fillna(0)
    # The CSV header repeats "strikeouts" / "intentional_walks" (hitting block,
    # then pitching block); pandas names the pitching ones "<name>.1".
    p = df[df.kind == "P"].fillna(0)
    p = p.drop(columns=["strikeouts", "intentional_walks"]).rename(
        columns={"strikeouts.1": "strikeouts", "intentional_walks.1": "intentional_walks"})

    h = h[h.total_plate_appearances >= d2.MIN_PA]
    ubb = h.walks - h.intentional_walks
    singles = h.hits - h.doubles - h.triples - h.home_runs
    tb = singles + 2 * h.doubles + 3 * h.triples + 4 * h.home_runs
    obp_den = h.at_bats + h.walks + h.hit_by_pitch + h.sacrifice_flies
    babip_den = h.at_bats - h.strikeouts - h.home_runs + h.sacrifice_flies
    woba_den = h.at_bats + ubb + h.sacrifice_flies + h.hit_by_pitch
    hv = pd.DataFrame({
        "AVG": h.hits / h.at_bats,
        "OBP": (h.hits + h.walks + h.hit_by_pitch) / obp_den,
        "SLG": tb / h.at_bats,
        "ISO": (tb - h.hits) / h.at_bats,
        "BABIP": (h.hits - h.home_runs) / babip_den.where(babip_den > 0),
        "wOBA": (WOBA_WEIGHTS["uBB"] * ubb + WOBA_WEIGHTS["HBP"] * h.hit_by_pitch + WOBA_WEIGHTS["1B"] * singles
                 + WOBA_WEIGHTS["2B"] * h.doubles + WOBA_WEIGHTS["3B"] * h.triples + WOBA_WEIGHTS["HR"] * h.home_runs) / woba_den,
        "K%": 100 * h.strikeouts / h.total_plate_appearances,
        "BB%": 100 * h.walks / h.total_plate_appearances,
    })
    hv["OPS"] = hv.OBP + hv.SLG

    p = p.assign(ipd=p.innings_pitched.map(ip_decimal))
    p = p[p.ipd >= d2.MIN_IP]
    bf = p.batters_faced.where(p.batters_faced > 0,
                               p.opponents_at_bats + p.walks_allowed + p.hit_batters + p.sacrifice_flies_allowed + p.sacrifice_hits_allowed)
    ubb_a = p.walks_allowed - p.intentional_walks
    singles_a = p.hits_allowed - p.doubles_allowed - p.triples_allowed - p.home_runs_allowed
    woba_den_a = p.opponents_at_bats + ubb_a + p.sacrifice_flies_allowed + p.hit_batters
    pv = pd.DataFrame({
        "ERA": 9 * p.earned_runs_allowed / p.ipd,
        "FIP": (13 * p.home_runs_allowed + 3 * (p.walks_allowed + p.hit_batters) - 2 * p.strikeouts) / p.ipd + FIP_CONSTANT,
        "WHIP": (p.walks_allowed + p.hits_allowed) / p.ipd,
        "K%": 100 * p.strikeouts / bf, "BB%": 100 * p.walks_allowed / bf,
        "OBA": p.hits_allowed / p.opponents_at_bats.where(p.opponents_at_bats > 0),
        "wOBA": (WOBA_WEIGHTS["uBB"] * ubb_a + WOBA_WEIGHTS["HBP"] * p.hit_batters + WOBA_WEIGHTS["1B"] * singles_a
                 + WOBA_WEIGHTS["2B"] * p.doubles_allowed + WOBA_WEIGHTS["3B"] * p.triples_allowed
                 + WOBA_WEIGHTS["HR"] * p.home_runs_allowed) / woba_den_a.where(woba_den_a > 0),
        "K/9": 9 * p.strikeouts / p.ipd, "BB/9": 9 * p.walks_allowed / p.ipd, "HR/9": 9 * p.home_runs_allowed / p.ipd,
    })
    pv["K-BB%"] = pv["K%"] - pv["BB%"]

    def dist(frame, stats):
        return {s: sorted(round(float(v), 4) for v in frame[s].dropna()) for s in stats}

    out = {
        "meta": {"season": SEASON, "built": pd.Timestamp.now().strftime("%Y-%m-%d"),
                 "source": "11 D2 conference stats feeds (Sidearm conf_stats), all games",
                 "conferences": sorted(df.conf.unique().tolist()), "teams": int(df.team.nunique()),
                 "hitters": int(len(hv)), "pitchers": int(len(pv)),
                 "min_pa": d2.MIN_PA, "min_ip": d2.MIN_IP},
        "hitters": dist(hv, d2.HITTER_STATS), "pitchers": dist(pv, d2.PITCHER_STATS),
    }
    with open(d2.DIST_PATH, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print(out["meta"])


if __name__ == "__main__":
    main()
