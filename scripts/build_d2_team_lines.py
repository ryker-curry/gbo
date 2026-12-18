"""
Build analytics/d2_team_lines_2026.json -- one team-level 2026 line for every
D2 team (136 teams / 11 conferences), summed from the conference player lines
in data/d2_2026/*.csv (git-ignored, local only).

Dec 2026, Ryker: the coach Dashboard's Next game card shows the opponent's
season line. Only team totals go in the JSON (public conference stats, no
player rows), so it is safe to commit and the live app can read it.

Run from the repo root:  python scripts/build_d2_team_lines.py
"""
import csv
import glob
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "d2_2026", "*.csv")
OUT = os.path.join(ROOT, "analytics", "d2_team_lines_2026.json")

# Column positions (0-based). The header repeats intentional_walks and
# strikeouts (hitting, then pitching), so read by position, not by name.
G, PA, AB, H, D2B, D3B, HR, BB, IBB, HBP, K, SF, SH, SB, CS, R = range(4, 20)
IP, BF, OAB, HA, _2BA, _3BA, HRA, ER, RA, BBA, IBBA, KA, HBA = range(21, 34)


def _n(v):
    v = (v or "").strip()
    try:
        return float(v)
    except ValueError:
        return 0.0


def _ip_outs(v):
    """'39.1' = 39 1/3 innings -> 118 outs."""
    v = (v or "").strip()
    if not v:
        return 0
    whole, _, frac = v.partition(".")
    return int(whole or 0) * 3 + int(frac or 0)


def build():
    teams = {}
    for path in sorted(glob.glob(SRC)):
        with open(path, newline="") as f:
            rows = csv.reader(f)
            next(rows)
            for r in rows:
                kind, conf, team = r[0], r[1].strip(), r[2].strip()
                t = teams.setdefault(team, {"conf": conf, "g": 0, "pa": 0, "ab": 0, "h": 0, "2b": 0, "3b": 0, "hr": 0,
                                            "bb": 0, "hbp": 0, "k": 0, "sf": 0, "sb": 0, "r": 0,
                                            "outs": 0, "bf": 0, "ha": 0, "hra": 0, "er": 0, "ra": 0, "bba": 0, "ka": 0, "hba": 0})
                if kind == "H":
                    t["g"] = max(t["g"], int(_n(r[G])))
                    for key, i in (("pa", PA), ("ab", AB), ("h", H), ("2b", D2B), ("3b", D3B), ("hr", HR), ("bb", BB),
                                   ("hbp", HBP), ("k", K), ("sf", SF), ("sb", SB), ("r", R)):
                        t[key] += _n(r[i])
                elif kind == "P":
                    t["outs"] += _ip_outs(r[IP])
                    for key, i in (("bf", BF), ("ha", HA), ("hra", HRA), ("er", ER), ("ra", RA), ("bba", BBA), ("ka", KA), ("hba", HBA)):
                        t[key] += _n(r[i])

    out = {}
    for team, t in sorted(teams.items()):
        ab, pa, ip = t["ab"], t["pa"], t["outs"] / 3
        tb = t["h"] + t["2b"] + 2 * t["3b"] + 3 * t["hr"]
        obp_den = ab + t["bb"] + t["hbp"] + t["sf"]
        avg = t["h"] / ab if ab else None
        obp = (t["h"] + t["bb"] + t["hbp"]) / obp_den if obp_den else None
        slg = tb / ab if ab else None
        out[team] = {
            "conf": t["conf"],
            "G": t["g"] or None,
            "R/G": round(t["r"] / t["g"], 2) if t["g"] else None,
            "AVG": round(avg, 3) if avg is not None else None,
            "OBP": round(obp, 3) if obp is not None else None,
            "SLG": round(slg, 3) if slg is not None else None,
            "OPS": round(obp + slg, 3) if obp is not None and slg is not None else None,
            "HR": int(t["hr"]), "SB": int(t["sb"]),
            "K %": round(100 * t["k"] / pa, 1) if pa else None,
            "BB %": round(100 * t["bb"] / pa, 1) if pa else None,
            "ERA": round(9 * t["er"] / ip, 2) if ip else None,
            "WHIP": round((t["ha"] + t["bba"]) / ip, 2) if ip else None,
            "RA/G": round(t["ra"] / t["g"], 2) if t["g"] else None,
            "Pitching K %": round(100 * t["ka"] / t["bf"], 1) if t["bf"] else None,
            "Pitching BB %": round(100 * t["bba"] / t["bf"], 1) if t["bf"] else None,
        }
    with open(OUT, "w") as f:
        json.dump({"season": "2026", "source": "2026 D2 conference stats (team totals of player lines)",
                   "teams": out}, f, indent=1, sort_keys=True)
    print(f"Saved {len(out)} teams -> {OUT}")


if __name__ == "__main__":
    build()
