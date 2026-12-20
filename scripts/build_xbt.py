"""
GBO -- build extra-bases-taken (XBT) numbers from the 2026 box-score pull.

Dec 2026, Ryker: extra bases taken on the Running Game page, Hitter Profile and
opponent scouting reports, compared with all of D2 (not just PSU games).

Source: data/d2_pbp_2026/*.json (the Chrome pull behind the D2 run environment,
11 D2 conferences, git-ignored). One copy per game (scripts/build_d2_run_env.py
dedupe, every opponent kept). Rules: analytics/xbt.py.

Writes
  analytics/xbt_d2_2026.json  D2 averages per chance type, every D2 team's
                              offense line (its runners) and defense line (what
                              it allowed), and the spread of runner XBT% (no
                              names) -- team totals only, safe to commit.
  data/xbt_psu_2026.csv       every chance in PSU's games (PSU and opponent
                              runners), for migrations/migrate_xbt.py to load.

Team names: the box scores spell teams many ways ("Mo. Southern St."), so each
spelling is matched to the D2 team list by the opponent named in the box
score's web address, voted across every copy of every game.

Run from the repo root:  python3 scripts/build_xbt.py
"""
import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import build_d2_run_env as pull          # noqa: E402  (load_games, dedupe, slugify, opp_slug)
from analytics import xbt               # noqa: E402

OUT_JSON = os.path.join(ROOT, "analytics", "xbt_d2_2026.json")
OUT_CSV = os.path.join(ROOT, "data", "xbt_psu_2026.csv")
MANUAL = {"Missouri S&T": "Missouri S&T", "Auburn Montgomery": "AUM", "Auburn University at Montgomery": "AUM",
          "East Stroudsburg": "E. Stroudsburg"}
MIN_RUNNER = 20            # chances for a runner to be in the D2 spread (same as analytics/xbt_stats.MIN_RUNNER)


def team_map(games, d2_names):
    slug = {pull.slugify(t): t for t in d2_names}

    def from_slug(s):
        if not s:
            return None
        s = re.sub(r"-(\d+)$", "", s)
        if s in slug:
            return slug[s]
        c = {t for k, t in slug.items() if s.startswith(k + "-") or k.startswith(s + "-") or (s.startswith(k) and len(k) >= 6)}
        return c.pop() if len(c) == 1 else None

    hostcaps = defaultdict(Counter)
    for host, url, title, head, halves in games:
        for t in {xbt.team_of(c) for c, _ in halves}:
            hostcaps[host][t] += 1
    hostcap = {h: c.most_common(1)[0][0] for h, c in hostcaps.items()}
    votes = defaultdict(Counter)
    for host, url, title, head, halves in games:
        opp = [c for c in {xbt.team_of(c) for c, _ in halves} if c != hostcap[host]]
        cn = from_slug(pull.opp_slug(url))
        if len(opp) == 1 and cn:
            votes[opp[0]][cn] += 1
    m = {c: v.most_common(1)[0][0] for c, v in votes.items()}
    m.update({k: v for k, v in MANUAL.items() if v in d2_names})
    return m


def final_score(halves):
    last = {1: None, 2: None}
    for cap, rows in halves:
        for r in rows:
            for col in (1, 2):
                try:
                    last[col] = int(r[col])
                except (ValueError, TypeError, IndexError):
                    pass
    return last[1], last[2]


def dedupe(games, cap2team):
    """One copy per game: same date, same two teams (after name matching) and same final score.
    (Text hashing misses games the two schools' sites word differently.)"""
    seen, kept, kinds = set(), [], Counter()
    for g in games:
        host, url, title, head, halves = g
        m = re.search(r"on (\d{1,2})/(\d{1,2})/(\d{4})", title)
        teams = frozenset(cap2team.get(xbt.team_of(c), xbt.team_of(c)) for c, _ in halves)
        key = (m.groups() if m else url, teams, final_score(halves))
        if key in seen:
            kinds["duplicate copy"] += 1
            continue
        seen.add(key)
        kept.append(g)
        kinds["kept"] += 1
    return kept, kinds


def main():
    d2 = json.load(open(os.path.join(ROOT, "analytics", "d2_team_lines_2026.json")))["teams"]
    games = pull.load_games()
    cap2team = team_map(games, set(d2))
    kept, kinds = dedupe(games, cap2team)

    base = {k: [0, 0] for k in xbt.CHANCES}
    off, dfn = defaultdict(xbt.empty_line), defaultdict(xbt.empty_line)
    runners = defaultdict(xbt.empty_line)
    psu_rows, n_games, n_ch, n_unclear = [], 0, 0, 0
    for host, url, title, head, halves in kept:
        cs = xbt.parse_game(halves, title, url)
        n_games += 1
        for c in cs:
            bat, fld = cap2team.get(c["team"]), cap2team.get(c["fielding"])
            n_ch += 1
            n_unclear += bool(c["flags"])
            if bat:
                xbt.add(off[bat], c)
                xbt.add(runners[(bat, c["runner_last"])], c)
                if c["result"] in xbt.COUNTED and not c["flags"]:
                    base[c["chance"]][0] += 1
                    base[c["chance"]][1] += c["result"] == "X"
            if fld:
                xbt.add(dfn[fld], c)

    rates = {k: (base[k][1] / base[k][0] if base[k][0] else 0) for k in xbt.CHANCES}
    spread = []
    for key, line in runners.items():
        t = xbt.totals(line)
        if t["chances"] >= MIN_RUNNER:
            spread.append(round(t["xbt_pct"], 1))
    out = {
        "season": 2026,
        "source": "2026 box-score play-by-play, 11 D2 conferences (data/d2_pbp_2026); rules in analytics/xbt.py",
        "games": n_games,
        "baseline": {k: {"chances": base[k][0], "xb": base[k][1], "rate": round(rates[k], 4)} for k in xbt.CHANCES},
        "teams": {t: {"conf": d2[t].get("conf"), "off": off[t], "def": dfn[t]} for t in sorted(d2) if t in off or t in dfn},
        "runner_xbt_pct_spread": sorted(spread),
        "runner_min_chances": MIN_RUNNER,
    }
    json.dump(out, open(OUT_JSON, "w"), indent=1)

    # PSU games: every game on PSU's own site (all 56, any opponent), one row per chance
    for host, url, title, head, halves in games:
        if host.replace("www.", "") == "pittstategorillas.com":
            for c in xbt.parse_game(halves, title, url):
                psu_rows.append(c | {"bat_team": cap2team.get(c["team"], c["team"]),
                                     "field_team": cap2team.get(c["fielding"], c["fielding"])})
    seen, rows = set(), []
    for c in psu_rows:
        k = (c["url"], c["half"], c["row"], c["runner_last"], c["chance"])
        if k in seen:
            continue
        seen.add(k)
        rows.append(c)
    with open(OUT_CSV, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["game_date", "box_score_url", "half", "row", "inning", "bat_team", "field_team", "runner",
                    "chance", "result", "hit_to", "flags", "play_text"])
        for c in sorted(rows, key=lambda c: (c["date"] or "", c["half"], c["row"])):
            w.writerow([c["date"], c["url"], c["half"], c["row"], c["inning"], c["bat_team"], c["field_team"],
                        c["runner"], c["chance"], c["result"], c["hit_to"], "; ".join(c["flags"]), c["text"]])
    print(f"{n_games} games ({kinds}), {n_ch} chances, {n_unclear} unclear")
    print("D2 rates:", {k: f"{rates[k]:.3f} ({base[k][0]})" for k in xbt.CHANCES})
    print(f"teams with lines: {len(out['teams'])}; runners in spread (>= {MIN_RUNNER} chances): {len(spread)}")
    print(f"PSU-game chances -> {OUT_CSV}: {len(rows)}")
    psu = out["teams"].get("Pittsburg State", {})
    print("PSU line in D2 file: off", xbt.totals(psu.get("off", xbt.empty_line())), "def", xbt.totals(psu.get("def", xbt.empty_line())))


if __name__ == "__main__":
    main()
