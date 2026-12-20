"""
GBO -- Extra bases taken: the numbers the pages show (Dec 2026, Ryker).

PSU's own plays come from the xbt_chances table (analytics/xbt_import.py).
The D2 side -- averages per chance type, every D2 team's line, the spread of
runner XBT% -- comes from analytics/xbt_d2_2026.json (scripts/build_xbt.py,
2026 box scores from 11 D2 conferences).

"Extra bases above average" = extra bases a runner took minus what an average
D2 runner takes on the same mix of chances (so a runner who mostly got the
harder 1st-to-3rd chances isn't marked down for it).
"""
from __future__ import annotations

import json
import os
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict

from sqlalchemy import text

from analytics import xbt

D2_FILE = os.path.join(os.path.dirname(__file__), "xbt_d2_2026.json")
MIN_TEAM = 40          # chances for a team to be ranked
MIN_RUNNER = 20        # chances before a runner gets a D2 percentile (Ryker, Dec 20 2026: under 20 = small sample; XBT% at 12 chances is +-28 pts)
_D2 = None


def d2() -> dict:
    global _D2
    if _D2 is None:
        try:
            _D2 = json.load(open(D2_FILE))
        except (OSError, ValueError):
            _D2 = {"baseline": {}, "teams": {}, "runner_xbt_pct_spread": [], "season": None}
    return _D2


def rates() -> dict:
    b = d2().get("baseline", {})
    return {k: b.get(k, {}).get("rate", 0.0) for k in xbt.CHANCES}


def d2_avg_pct() -> float | None:
    b = d2().get("baseline", {})
    ch = sum(b.get(k, {}).get("chances", 0) for k in xbt.CHANCES)
    x = sum(b.get(k, {}).get("xb", 0) for k in xbt.CHANCES)
    return round(100 * x / ch, 1) if ch else None


def summarize(line: dict) -> dict:
    t = xbt.totals(line)
    exp = xbt.expected(line, rates())
    t["expected"] = round(exp, 1)
    t["above_avg"] = round(t["xb"] - exp, 1)
    for k in xbt.CHANCES:
        t[k] = (line[f"{k}_xb"], line[f"{k}_ch"])
    return t


# ------------------------------------------------------------------ PSU plays
def load(db, season: int | None = None, statuses=("auto", "confirmed")) -> list[dict]:
    q = "SELECT * FROM xbt_chances WHERE review_status = ANY(:st)"
    p = {"st": list(statuses)}
    if season:
        q += " AND season = :s"; p["s"] = season
    try:
        return [dict(r._mapping) for r in db.execute(text(q + " ORDER BY game_date, half_no, row_no"), p)]
    except Exception:
        db.rollback()
        return []


def seasons(db) -> list[int]:
    try:
        return [s for (s,) in db.execute(text("SELECT DISTINCT season FROM xbt_chances ORDER BY season DESC"))]
    except Exception:
        db.rollback()
        return []


def _line(rows):
    L = xbt.empty_line()
    for r in rows:
        xbt.add(L, {"chance": r["chance"], "result": r["result"], "flags": None})
    return L


def team_lines(rows) -> dict:
    """PSU runners and what PSU's defense allowed, from PSU's games."""
    return {"psu": summarize(_line([r for r in rows if r["is_psu_batting"]])),
            "allowed": summarize(_line([r for r in rows if not r["is_psu_batting"]]))}


def by_chance(rows, psu_batting: bool) -> list[dict]:
    out, b = [], d2().get("baseline", {})
    for k in xbt.CHANCES:
        sub = [r for r in rows if r["is_psu_batting"] == psu_batting and r["chance"] == k and r["result"] in xbt.COUNTED]
        ch = len(sub); x = sum(r["result"] == "X" for r in sub)
        out.append({"chance": xbt.CHANCE_LABEL[k], "chances": ch, "xb": x,
                    "pct": round(100 * x / ch, 1) if ch else None,
                    "d2_pct": round(100 * b.get(k, {}).get("rate", 0), 1) if b else None})
    return out


def name_key(name: str) -> str:
    """'G. Nottleman' and 'Grant Nottlemann' -> 'g|nottlem' (box scores spell names both ways)."""
    n = xbt.clean_name(name)
    first = (n.split(",")[1].strip() if "," in n else n).strip()[:1].lower()
    return first + "|" + re.sub(r"[^a-z]", "", xbt.last_name(n))[:7]


def runner_lines(rows) -> list[dict]:
    """One line per PSU runner, best above-average first. Grouped by player when GBO knows him, else by name."""
    groups, label = defaultdict(list), {}
    for r in rows:
        if not r["is_psu_batting"]:
            continue
        key = ("p", r["player_id"]) if r["player_id"] else ("n", name_key(r["runner_name"]))
        groups[key].append(r)
        nm = r["runner_name"]
        if key not in label or (len(nm) > len(label[key]) and "." not in nm[:3]):
            label[key] = nm                      # prefer the full name over 'D. Brewer'
    out = []
    for key, rs in groups.items():
        s = summarize(_line(rs))
        if not s["chances"]:
            continue
        s.update(runner=label[key], player_id=key[1] if key[0] == "p" else None,
                 small=s["chances"] < MIN_RUNNER, d2_pctile=runner_percentile(s["xbt_pct"]) if s["chances"] >= MIN_RUNNER else None)
        out.append(s)
    return sorted(out, key=lambda s: (s["small"], -s["above_avg"]))


def allowed_by_hit(rows) -> list[dict]:
    order = ["LF", "LF-CF gap", "CF", "CF-RF gap", "RF", "Up the middle", "Through the left side",
             "Through the right side", "Infield", "Not given"]
    g = defaultdict(list)
    for r in rows:
        if not r["is_psu_batting"] and r["result"] in xbt.COUNTED:
            g[r["hit_to"] or "Not given"].append(r)
    out = []
    for k in order + [k for k in g if k not in order]:
        if g.get(k):
            ch = len(g[k]); x = sum(r["result"] == "X" for r in g[k])
            out.append({"hit_to": k, "chances": ch, "xb": x, "pct": round(100 * x / ch, 1)})
    return out


def player_line(db, player_id: int) -> dict | None:
    rows = [r for r in load(db) if r["player_id"] == player_id]
    if not rows:
        return None
    by = defaultdict(list)
    for r in rows:
        by[r["season"]].append(r)
    out = {"seasons": []}
    for s in sorted(by, reverse=True):
        line = summarize(_line(by[s]))
        if line["chances"]:
            line.update(season=s, small=line["chances"] < MIN_RUNNER,
                        d2_pctile=runner_percentile(line["xbt_pct"]) if line["chances"] >= MIN_RUNNER else None)
            out["seasons"].append(line)
    return out if out["seasons"] else None


# ------------------------------------------------------------------ D2 comparisons
def runner_percentile(pct) -> int | None:
    """Share of D2 runners (MIN_RUNNER+ chances, 2026) with a lower XBT% (ties count half)."""
    sp = d2().get("runner_xbt_pct_spread") or []
    if pct is None or not sp:
        return None
    lo, hi = bisect_left(sp, pct), bisect_right(sp, pct)
    return round(100 * (lo + (hi - lo) / 2) / len(sp))


def team_table(side: str = "off") -> list[dict]:
    """Every D2 team with MIN_TEAM+ chances, ranked (side 'off' = its runners, 'def' = what it allowed)."""
    rows = []
    for name, t in d2().get("teams", {}).items():
        line = t.get(side) or xbt.empty_line()
        s = summarize(line)
        if s["chances"] >= MIN_TEAM:
            s.update(team=name, conf=t.get("conf"))
            rows.append(s)
    rows.sort(key=lambda s: -s["xbt_pct"] if side == "off" else s["xbt_pct"])   # rank 1 = most aggressive / stingiest
    for i, s in enumerate(rows, 1):
        s["rank"] = i
    return rows


def team_rank(name: str, side: str = "off") -> dict | None:
    tab = team_table(side)
    hit = next((s for s in tab if s["team"] == name), None)
    if hit:
        hit = dict(hit, of=len(tab))
    return hit


def match_d2_team(name: str) -> str | None:
    """A GBO opponent name ('Northwest Missouri', 'Missouri Southern State') -> the D2 file's team name."""
    teams = list(d2().get("teams", {}))
    if not name:
        return None
    if name in teams:
        return name
    key = lambda s: re.sub(r"[^a-z]", "", s.lower().replace("university", "").replace("state", "st"))
    n = key(name)
    exact = [t for t in teams if key(t) == n]
    if exact:
        return exact[0]
    pre = [t for t in teams if n.startswith(key(t)) or key(t).startswith(n)]
    return pre[0] if len(pre) == 1 else None


def scouting_team_line(db, opponent_name: str) -> dict | None:
    """Opponent's 2026 XBT% against all D2 teams (rank) and in games against PSU."""
    t = match_d2_team(opponent_name)
    if not t:
        return None
    off = team_rank(t, "off")
    vs = [r for r in load(db) if not r["is_psu_batting"] and r["bat_team"] == t]
    vs_line = summarize(_line(vs)) if vs else None
    if not off and not vs_line:
        return None
    read = None
    if off:
        third = off["of"] / 3
        read = "Aggressive" if off["rank"] <= third else ("Station to station" if off["rank"] > 2 * third else "About average")
    return {"team": t, "season": d2().get("season"), "season_line": off, "vs_psu": vs_line, "read": read,
            "d2_avg": d2_avg_pct()}


# ------------------------------------------------------------------ review list
def needs_review(db) -> list[dict]:
    try:
        return [dict(r._mapping) for r in db.execute(text(
            "SELECT * FROM xbt_chances WHERE review_status = 'needs_review' ORDER BY game_date, half_no, row_no"))]
    except Exception:
        db.rollback()
        return []


def set_review(db, chance_id: int, status: str, user_id: int | None):
    """status 'confirmed' (count it as parsed) or 'dropped' (leave it out)."""
    db.execute(text("""UPDATE xbt_chances SET review_status = :st, reviewed_by_user_id = :u, reviewed_at = now()
                       WHERE xbt_chance_id = :id"""), {"st": status, "u": user_id, "id": chance_id})
    db.commit()
