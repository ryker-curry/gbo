"""
GBO -- build the MLB starting curves for xwOBA (Dec 18 2026, Ryker).

Reads Baseball Savant pitch-level CSV exports (statcast_search "Export
Data", any number of files, e.g. one per month of a season) and writes
analytics/xwoba_prior_mlb.json: for every exit velo x launch angle spot,
split by spray (pull / center / oppo, plus "any"), the share of balls in
play that became an out, 1B, 2B, 3B or HR. analytics/xwoba.py then moves
these to D2's level and blends in PSU park results.

Usage:
    python3 -m scripts.build_xwoba_prior path/to/savant_csvs/
    python3 -m scripts.build_xwoba_prior path/to/savant_csvs/ --out analytics/xwoba_prior_mlb.json

Columns used: events, launch_speed, launch_angle, hc_x, hc_y, stand,
bb_type, game_year. Bunts (sac bunts and any description with "bunt")
are left out, the same as in GBO. Errors, fielder's choices and sac flies
count as outs (Statcast's convention).

Savant spray: hc_x/hc_y are image pixels with home plate at (125.42,
198.27); angle = atan((hc_x - 125.42) / (198.27 - hc_y)), + = right field.
"""

import argparse
import csv
import glob
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from analytics import xwoba  # noqa: E402

HIT = {"single": "1B", "double": "2B", "triple": "3B", "home_run": "HR"}
OUT_EVENTS = {
    "field_out", "force_out", "grounded_into_double_play", "double_play", "triple_play",
    "fielders_choice", "fielders_choice_out", "field_error", "sac_fly", "sac_fly_double_play",
}


def savant_spray(hc_x, hc_y):
    try:
        x, y = float(hc_x), float(hc_y)
    except (TypeError, ValueError):
        return None
    dy = 198.27 - y
    if dy <= 0 and x == 125.42:
        return None
    return math.degrees(math.atan2(x - 125.42, dy))


def read_balls(paths):
    balls, years, skipped = [], set(), 0
    for path in paths:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                ev = r.get("events") or ""
                if ev in HIT:
                    cls = HIT[ev]
                elif ev in OUT_EVENTS:
                    cls = "out"
                else:
                    continue
                if "bunt" in (r.get("des") or "").lower() or ev == "sac_bunt":
                    continue
                try:
                    s, a = float(r["launch_speed"]), float(r["launch_angle"])
                except (KeyError, TypeError, ValueError):
                    skipped += 1
                    continue
                sp = xwoba.spray_bucket(savant_spray(r.get("hc_x"), r.get("hc_y")), r.get("stand"))
                balls.append((s, a, sp, cls))
                if r.get("game_year"):
                    years.add(r["game_year"])
    return balls, sorted(years), skipped


def build(balls, years):
    grids = {s: xwoba.smooth(g) for s, g in xwoba.count_grids(balls).items()}
    probs = {}
    for s, g in grids.items():
        probs[s] = [[[round(v, 5) for v in xwoba._normalize(g[i][j])] for j in range(xwoba.N_LA)]
                    for i in range(xwoba.N_EV)]
    mix = {c: sum(1 for b in balls if b[3] == c) / len(balls) for c in xwoba.CLASSES}
    return {
        "meta": {
            "source": "Baseball Savant pitch-level exports (MLB)",
            "seasons": years, "bip": len(balls), "mix": mix,
            "grid": {"ev_lo": xwoba.EV_LO, "ev_step": xwoba.EV_STEP, "n_ev": xwoba.N_EV,
                     "la_lo": xwoba.LA_LO, "la_step": xwoba.LA_STEP, "n_la": xwoba.N_LA,
                     "sigma": xwoba.SMOOTH_SIGMA, "pull_cut": xwoba.PULL_CUT},
        },
        "probs": probs,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv_dir")
    ap.add_argument("--out", default=xwoba.PRIOR_PATH)
    args = ap.parse_args()
    paths = sorted(glob.glob(os.path.join(args.csv_dir, "*.csv")))
    if not paths:
        sys.exit(f"No CSV files in {args.csv_dir}")
    balls, years, skipped = read_balls(paths)
    if len(balls) < 20000:
        sys.exit(f"Only {len(balls)} balls in play found -- need at least 20,000 (about a month of MLB).")
    out = build(balls, years)
    with open(args.out, "w") as fh:
        json.dump(out, fh, separators=(",", ":"))
    m = out["meta"]["mix"]
    print(f"{len(balls):,} balls in play ({', '.join(years)}), {skipped} skipped (no EV/LA).")
    print("MLB mix on contact: " + ", ".join(f"{c} {100 * m[c]:.1f}%" for c in xwoba.CLASSES))
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
