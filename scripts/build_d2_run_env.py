"""
GBO -- build a D2-wide run environment from 2026 play-by-play.

Builds, from ONE source, both:
  * a D2 RE288 table (outs x bases x count), same shape as run_expectancy
  * D2 wOBA linear weights (uBB, HBP, 1B, 2B, 3B, HR) and the wOBA scale

Source: public box-score play-by-play from school athletics sites
(11 D2 conferences, 2026), saved by the Chrome pull as
data/d2_pbp_2026/d2pbp_2026_*.json (git-ignored).

Method
  1. Load every box-score copy; drop non-D2 hosts (Dallas Baptist).
  2. Dedupe: two schools' sites carry the same StatCrew text for one game,
     so the key is a hash of the play text. A game is kept when both teams
     are on the 11-conference D2 list: two of our sites carried it, or the
     one site that did names a D2 opponent. Games against D1/NAIA/other-
     conference opponents are dropped. (--all keeps every game.)
  3. Walk each half inning: track outs, runners by name, score. A half
     inning is used only if it ends with 3 outs (or is a walk-off / final
     half) AND the runs tracked from the text equal the box score's runs.
  4. RE24 = mean runs from each base-out state to the end of the inning,
     taken at the start of every plate appearance.
  5. Count cells: for clean PAs (no runner event mid-PA, pitch sequence
     matches the listed count), every count the PA passed through adds a
     sample. RE288 = RE24 + count delta, where the cell's delta is shrunk
     toward the D2 count pattern for those outs (k = 100 PAs) -- the same
     smoothing the MIAA table used. 0-0 is anchored to RE24.
  6. wOBA: run value of each PA = RE24 after - RE24 before + runs scored.
     Weight = event's average run value minus the average out's, then
     scaled so league wOBA = league OBP.
  7. Bias correction: clean innings average a little fewer runs than all
     innings (big innings fail to parse more), so the RE table is lifted
     by all-innings runs / clean-innings runs (about +4%).

Feeds: migrations/migrate_run_expectancy_d2wide.py (RE table + every
charted pitch's RE/run value) and game_stats.WOBA_WEIGHTS.

Run:
    python3 scripts/build_d2_run_env.py            # D2-vs-D2 games only
    python3 scripts/build_d2_run_env.py --all      # every parsed game
Writes analytics/d2_run_env_2026.json and prints a summary.
"""

import glob
import hashlib
import json
import os
import re
import sys
from collections import defaultdict, Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "d2_pbp_2026")
OUT = os.path.join(ROOT, "analytics", "d2_run_env_2026.json")
EXCLUDE_HOSTS = {"dbupatriots.com"}  # Dallas Baptist is D1
K_SHRINK = 100

BASE_NUM = {"first": 1, "second": 2, "third": 3, "home": 4}
COUNTS = [f"{b}-{s}" for b in range(4) for s in range(3)]
BASES = ["000", "100", "010", "110", "001", "101", "011", "111"]


# ---------------------------------------------------------------- loading
def load_games():
    games = []
    for f in sorted(glob.glob(os.path.join(SRC, "*.json"))):
        d = json.load(open(f))
        if "games" in d:  # per-team format (MIAA pull)
            for g in d["games"]:
                games.append((d["host"], g["url"], g["title"], g["head"],
                              [(h["cap"], h["rows"]) for h in g["halves"]]))
        else:             # per-conference format
            games += [tuple(x) for x in d["g"]]
    return [g for g in games if g[0].replace("www.", "") not in EXCLUDE_HOSTS and g[4]]


def game_key(g):
    txt = "|".join(r[0] for _, rows in g[4] for r in rows)
    return hashlib.sha1(txt.encode()).hexdigest()


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower().replace("&", "").replace("'", "")).strip("-")


def opp_slug(url):
    m = re.search(r"/stats/\d{4}/([^/]+)/boxscore", url)
    return m.group(1) if m else None


def d2_team_slugs():
    """Slugs for every team on the 11-conference D2 list (from the D2 stat CSVs)."""
    import csv
    slugs = set()
    for f in glob.glob(os.path.join(ROOT, "data", "d2_2026", "*.csv")):
        for r in csv.DictReader(open(f)):
            slugs.add(slugify(r["team"].strip()))
    return slugs


def dedupe(games, d2_only=True):
    """One copy per game. With d2_only, keep a game when both teams are D2:
    either two of our D2 sites carried it, or the one site that did names an
    opponent whose URL slug is a D2 team (the slugs our sites use for each
    other in two-site games, plus the D2 team names)."""
    by = defaultdict(list)
    for g in games:
        by[game_key(g)].append(g)
    known = d2_team_slugs()
    for gs in by.values():
        if len({g[0].replace("www.", "") for g in gs}) >= 2:
            for g in gs:
                s = opp_slug(g[1])
                if s:
                    known.add(s)
    out, kinds = [], Counter()
    for gs in by.values():
        hosts = {g[0].replace("www.", "") for g in gs}
        if len(hosts) >= 2:
            out.append(gs[0]); kinds["both sites"] += 1
            continue
        s = opp_slug(gs[0][1])
        if d2_only and not (s and any(s == k or s.startswith(k + "-") for k in known)):
            kinds["non-D2 / unknown opponent (dropped)"] += 1
            continue
        out.append(gs[0]); kinds["one site, D2 opponent"] += 1
    return out, len(by), kinds


# ---------------------------------------------------------------- names
def last_name(s):
    s = s.strip().strip(".")
    if "," in s:                      # "Last,First"
        return s.split(",")[0].strip().lower()
    toks = s.replace(".", ". ").split()
    toks = [t for t in toks if not re.fullmatch(r"[A-Za-z]\.?", t)] or toks
    return toks[-1].lower().strip(".") if toks else ""


SUB_RE = re.compile(r"\b(to (p|c|1b|2b|3b|ss|lf|cf|rf|dh|dp) for|pinch hit|pinch hitting|"
                    r"pitching change|substitution|position change|defensive substitution|"
                    r"remains in the game|now playing)\b", re.I)
PR_RE = re.compile(r"^(.*?)\s+pinch (?:ran|running) for\s+(.*?)\.?$", re.I)

BATTER_VERB = re.compile(
    r"\b(singled|doubled|tripled|homered|intentionally walked|walked|hit by pitch|"
    r"struck out|grounded out|flied out|lined out|popped up|popped out|fouled out|"
    r"infield fly|grounded into|hit into|lined into|flied into|popped into|fouled into|"
    r"reached|out at first|sacrifice fly|sacrifice bunt|out on batter's interference)\b", re.I)
RUNNER_VERB = re.compile(
    r"\b(scored|advanced to (second|third|home)|out at (first|second|third|home)|"
    r"stole (second|third|home)|caught stealing|picked off|out on the play|"
    r"to (second|third))\b", re.I)


_BASE_ABBR = {"1b": "first", "2b": "second", "3b": "third", "hp": "home", "home plate": "home"}


def normalize(t):
    """Fold the wording variants different sites use onto one vocabulary."""
    t = re.sub(r"\b(first|second|third) base\b(?! side)", r"\1", t, flags=re.I)
    t = re.sub(r"\bout at (1B|2B|3B|HP|home plate)\b",
               lambda m: "out at " + _BASE_ABBR[m.group(1).lower()], t, flags=re.I)
    t = re.sub(r"\bflew into\b", "flied into", t, flags=re.I)
    t = re.sub(r"\bflew out\b", "flied out", t, flags=re.I)
    t = re.sub(r"\bin a double play\b", "double play", t, flags=re.I)
    return t


def runner_dest(clause):
    c = clause.lower()
    if "scored" in c or "stole home" in c or "advanced to home" in c:
        return 4
    if re.search(r"out at|out on the play|caught stealing|picked off", c):
        return 0
    m = re.search(r"(advanced to|stole|to) (second|third)", c)
    if m:
        return BASE_NUM[m.group(2)]
    if "failed pickoff" in c or "no advance" in c:
        return None
    return None


def batter_result(clause):
    """(event, dest) for the batter. dest 0 = out, 1-4 base, None = unknown."""
    c = clause.lower()
    sf = bool(re.search(r"\bsf\b|sac fly", c))
    sh = bool(re.search(r"\bsac\b|sacrifice", c)) and not sf
    if "homered" in c:
        return "HR", 4
    if "tripled" in c:
        ev, d = "3B", 3
    elif "doubled" in c:
        ev, d = "2B", 2
    elif "singled" in c:
        ev, d = "1B", 1
    elif "intentionally walked" in c:
        return "IBB", 1
    elif "walked" in c:
        return "BB", 1
    elif "hit by pitch" in c:
        return "HBP", 1
    elif "struck out" in c:
        if "reached first" in c or "reached on" in c:
            return "K_reach", 1
        return "K", 0
    elif "reached" in c:
        if "fielder's choice" in c:
            ev = "FC"
        elif "error" in c:
            ev = "ROE"
        elif "interference" in c:
            ev = "INT"
        else:
            ev = "REACH"
        d = 1
        m = re.search(r"reached (second|third)", c)
        if m:
            d = BASE_NUM[m.group(1)]
        if sh:
            ev = "SH_reach"
    elif re.search(r"double play|triple play|grounded into|hit into|lined into|flied into|popped into|fouled into", c):
        return "DP", 0
    elif re.search(r"grounded out|flied out|lined out|popped up|popped out|fouled out|infield fly|"
                   r"out at first|sacrifice fly|sacrifice bunt|out on batter's interference", c):
        if re.search(r"sacrifice fly", c):
            return "SF", 0
        if sf:
            return "SF", 0
        if sh:
            return "SH", 0
        return "OUT", 0
    else:
        return None, None
    # hits / reaches can carry the batter further in the same clause
    if "scored" in c.split(",", 1)[-1] and ev not in ("HR",):
        if re.search(r",\s*scored|and scored", c):
            d = 4
    m = re.search(r"advanced to (second|third|home)", c)
    if m:
        d = max(d, BASE_NUM[m.group(1)])
    if re.search(r"out at (second|third|home)", c):
        d = 0
    return ev, d


SEQ_RE = re.compile(r"\((\d)-(\d)(?:\s+([A-Z]+))?\)")


def pa_counts(clause, event):
    """Counts the PA passed through, or None if the sequence can't be trusted."""
    m = SEQ_RE.search(clause)
    if not m:
        return None
    b_end, s_end, seq = int(m.group(1)), int(m.group(2)), m.group(3) or ""
    terminal_in_seq = event in ("K", "K_reach", "BB", "HBP") and event != "IBB"
    b = s = 0
    seen = [(0, 0)]
    pitches = list(seq)
    if terminal_in_seq and pitches:
        pitches = pitches[:-1]
    for p in pitches:
        if p == "B":
            b += 1
        elif p in "KS":
            s += 1
        elif p in "FTL":
            if p != "F" or s < 2:
                s = min(s + 1, 2) if p == "F" else s + 1
        elif p in "HNPV":
            continue
        else:
            return None
        if b > 3 or s > 2:
            return None
        if (b, s) != seen[-1]:
            seen.append((b, s))
    if (b, s) != (b_end, s_end):
        return None
    return [f"{x}-{y}" for x, y in seen]


# ---------------------------------------------------------------- half innings
def parse_half(cap, rows, bat_col):
    """Return (ok, events, runs) where events are dicts for each PA."""
    bases = {}           # base -> runner last name
    outs = 0
    runs = 0
    start_score = None
    events = []
    mid_pa_event = False
    prev_score = None
    for r in rows:
        if len(r) < 3:
            continue
        text = normalize(r[0].strip())
        try:
            score = int(r[bat_col])
        except ValueError:
            return False, [], 0
        if prev_score is None:
            # score before the first play = score after it minus runs on it;
            # resolved below from run tracking instead
            pass
        clauses = [c.strip() for c in text.split(";") if c.strip()]
        if not clauses:
            continue
        first = clauses[0]
        # substitutions / lineup notes
        pr = PR_RE.match(first.split(":")[-1].strip())
        if pr:
            new, old = last_name(pr.group(1)), last_name(pr.group(2))
            for bnum, nm in list(bases.items()):
                if nm == old:
                    bases[bnum] = new
            prev_score = score
            continue
        is_lineup_note = (not BATTER_VERB.search(first) and not RUNNER_VERB.search(first)
                          and re.search(r"\bto (p|c|1b|2b|3b|ss|lf|cf|rf|dh)\.?$", first, re.I))
        if SUB_RE.search(first) or is_lineup_note:
            prev_score = score
            continue

        state_outs, state_bases = outs, "".join("1" if b in bases else "0" for b in (1, 2, 3))
        ev, bdest = (None, None)
        if BATTER_VERB.search(first) and not re.match(r"^.*\b(stole|caught stealing|picked off)\b", first, re.I):
            ev, bdest = batter_result(first)
        run_this = 0
        ok = True
        runner_clauses = clauses[1:]
        if ev is None:
            # non-batter event: first clause is a runner event (SB, WP advance, CS, PO...)
            runner_clauses = clauses
            mid_pa_event = True
        moves = []
        for c in runner_clauses:
            m = RUNNER_VERB.search(c)
            if not m:
                continue
            dest = runner_dest(c)
            if dest is None:
                continue
            moves.append((last_name(c[:m.start()]), dest))
        # resolve every runner's starting base BEFORE moving anyone, so
        # "A advanced to second; B advanced to third" can't overwrite B
        srcs, used = [], set()
        for name, dest in moves:
            src = next((b for b, nm in bases.items() if nm == name and b not in used), None)
            if src is None:
                cands = [b for b, nm in bases.items() if b not in used and nm and name
                         and (nm.startswith(name) or name.startswith(nm))]
                src = cands[0] if len(cands) == 1 else None
            srcs.append(src)
            if src is not None:
                used.add(src)
        unresolved = [i for i, s in enumerate(srcs) if s is None]
        free = [b for b in bases if b not in used]
        if len(unresolved) == 1 and len(free) == 1:   # one spelling mismatch
            srcs[unresolved[0]] = free[0]
        elif unresolved:
            ok = False
        new_bases = dict(bases)
        if ok:
            for s in srcs:
                del new_bases[s]
            for (name, dest), s in zip(moves, srcs):
                if dest == 0:
                    outs += 1
                elif dest == 4:
                    run_this += 1
                else:
                    if dest in new_bases:
                        ok = False
                    new_bases[dest] = bases[s]
        if ev is not None:
            bname = last_name(first[:BATTER_VERB.search(first).start()])
            if bdest is None:
                ok = False
            elif bdest == 0:
                outs += 1
            elif bdest == 4:
                run_this += 1
            else:
                if bdest in new_bases:
                    ok = False
                new_bases[bdest] = bname
            # DP: runner clause normally carries the second out; if not, add it
            if ev == "DP" and not any(re.search(r"out (at|on)", c, re.I) for c in clauses[1:]) \
                    and "double play" in first.lower():
                outs += 1
                # remove the lead forced runner we can't identify -> mark unclean
                ok = False
        if not ok:
            return False, [], 0
        bases = new_bases
        runs += run_this
        if ev is not None:
            counts = None if mid_pa_event else pa_counts(first, ev)
            events.append({"outs": state_outs, "bases": state_bases, "ev": ev,
                           "runs_on": run_this, "runs_before": runs - run_this,
                           "counts": counts,
                           "outs_after": min(outs, 3),
                           "bases_after": "".join("1" if b in bases else "0" for b in (1, 2, 3))})
            mid_pa_event = False
        prev_score = score
        if outs > 3:
            return False, [], 0
    return outs, events, runs


def team_runs_in_half(rows, bat_col, prior):
    last = None
    for r in rows:
        if len(r) >= 3:
            try:
                last = int(r[bat_col])
            except ValueError:
                return None
    return None if last is None else last - prior


BIAS = Counter()


def process(games):
    halves_used = halves_total = 0
    pas = []
    for g in games:
        prior = {1: 0, 2: 0}
        n = len(g[4])
        for i, (cap, rows) in enumerate(g[4]):
            top = "Top of" in cap
            col = 1 if top else 2
            halves_total += 1
            box_runs = team_runs_in_half(rows, col, prior[col])
            if box_runs is None:
                continue
            outs, events, runs = parse_half(cap, rows, col)
            prior[col] += box_runs
            final_half = i >= n - 1
            if not final_half:
                BIAS["all_runs"] += box_runs; BIAS["all_n"] += 1
            if outs is False:
                continue
            if runs != box_runs:
                continue
            if outs != 3 and not final_half:
                continue
            if outs != 3:
                # walk-off / last half: runs-to-end is truncated -> skip for RE
                continue
            halves_used += 1
            BIAS["used_runs"] += runs; BIAS["used_n"] += 1
            for e in events:
                e["roi"] = runs - e["runs_before"]      # runs from this PA to inning end
            pas += events
    return pas, halves_used, halves_total


# ---------------------------------------------------------------- tables
def build(pas):
    s = defaultdict(float); n = Counter()
    for e in pas:
        k = (e["outs"], e["bases"]); s[k] += e["roi"]; n[k] += 1
    re24 = {k: s[k] / n[k] for k in n}
    re24n = dict(n)

    # count cells
    cs = defaultdict(float); cn = Counter()
    pat_s = defaultdict(float); pat_n = Counter()
    for e in pas:
        if not e["counts"]:
            continue
        k0 = (e["outs"], e["bases"])
        for c in e["counts"]:
            d = e["roi"] - re24[k0]
            cs[(k0[0], k0[1], c)] += d; cn[(k0[0], k0[1], c)] += 1
            pat_s[(k0[0], c)] += d; pat_n[(k0[0], c)] += 1
    pattern = {k: pat_s[k] / pat_n[k] for k in pat_n}
    # anchor the pattern so 0-0 adds nothing
    for o in range(3):
        base = pattern.get((o, "0-0"), 0.0)
        for c in COUNTS:
            if (o, c) in pattern:
                pattern[(o, c)] -= base
    re288 = []
    for o in range(3):
        for b in BASES:
            r24 = re24.get((o, b))
            if r24 is None:
                continue
            for c in COUNTS:
                if c == "0-0":
                    v = r24
                else:
                    k = (o, b, c)
                    nn = cn.get(k, 0)
                    cell = (cs[k] / nn) if nn else 0.0
                    cell -= (cs.get((o, b, "0-0"), 0) / cn[(o, b, "0-0")]) if cn.get((o, b, "0-0")) else 0.0
                    pat = pattern.get((o, c), 0.0)
                    v = r24 + (nn * cell + K_SHRINK * pat) / (nn + K_SHRINK)
                re288.append({"outs": o, "bases": b, "count": c, "re": round(max(v, 0.0), 3),
                              "n": cn.get((o, b, c), 0) if c != "0-0" else re24n[(o, b)]})
    return re24, re24n, re288, pattern


def woba(pas, re24):
    def re_of(o, b):
        return 0.0 if o >= 3 else re24.get((o, b), 0.0)
    rv = defaultdict(float); n = Counter()
    for e in pas:
        v = re_of(e["outs_after"], e["bases_after"]) - re24[(e["outs"], e["bases"])] + e["runs_on"]
        ev = e["ev"]
        grp = {"BB": "uBB", "HBP": "HBP", "1B": "1B", "2B": "2B", "3B": "3B", "HR": "HR",
               "K": "OUT", "OUT": "OUT", "DP": "OUT", "SF": "OUT", "SH": "OUT",
               "ROE": "ROE", "FC": "OUT", "IBB": "IBB"}.get(ev)
        if grp:
            rv[grp] += v; n[grp] += 1
    avg = {k: rv[k] / n[k] for k in n}
    out = avg["OUT"]
    rel = {k: avg[k] - out for k in ("uBB", "HBP", "1B", "2B", "3B", "HR")}
    # league OBP / raw wOBA over the same PAs
    cnt = Counter(e["ev"] for e in pas)
    h = cnt["1B"] + cnt["2B"] + cnt["3B"] + cnt["HR"]
    ab = h + cnt["K"] + cnt["OUT"] + cnt["DP"] + cnt["ROE"] + cnt["FC"] + cnt["K_reach"]
    obp_num = h + cnt["BB"] + cnt["IBB"] + cnt["HBP"]
    obp_den = ab + cnt["BB"] + cnt["IBB"] + cnt["HBP"] + cnt["SF"]
    lg_obp = obp_num / obp_den
    raw = (rel["uBB"] * cnt["BB"] + rel["HBP"] * cnt["HBP"] + rel["1B"] * cnt["1B"] +
           rel["2B"] * cnt["2B"] + rel["3B"] * cnt["3B"] + rel["HR"] * cnt["HR"])
    woba_den = ab + cnt["BB"] + cnt["SF"] + cnt["HBP"]
    raw_woba = raw / woba_den
    scale = lg_obp / raw_woba
    weights = {k: round(v * scale, 3) for k, v in rel.items()}
    return {"weights": weights, "scale": round(scale, 3), "lg_obp": round(lg_obp, 3),
            "lg_woba": round(lg_obp, 3), "run_values": {k: round(v, 3) for k, v in avg.items()},
            "n": dict(n), "events": dict(cnt)}


def main():
    both = "--all" not in sys.argv
    raw = load_games()
    games, uniq, kinds = dedupe(raw, d2_only=both)
    print("games:", dict(kinds))
    pas, used, total = process(games)
    re24, re24n, re288, pattern = build(pas)
    w = woba(pas, re24)
    n_count_pa = sum(1 for e in pas if e["counts"])
    # Bias correction (Ryker approved Dec 15 2026): innings that parse
    # cleanly run a bit low (big, messy innings fail more often), so lift
    # the whole RE table by all-innings runs / clean-innings runs. This
    # scales every run value by the same factor; the wOBA weights are
    # unchanged because they're re-scaled to league OBP anyway.
    re_scale = (BIAS["all_runs"] / BIAS["all_n"]) / (BIAS["used_runs"] / BIAS["used_n"])
    re24 = {k: v * re_scale for k, v in re24.items()}
    for r in re288:
        r["re"] = round(r["re"] * re_scale, 3)
    pattern = {k: v * re_scale for k, v in pattern.items()}
    w["run_values"] = {k: round(v * re_scale, 3) for k, v in w["run_values"].items()}
    meta = {"season": 2026, "source": "school athletics box-score play-by-play, 11 D2 conferences",
            "box_score_copies": len(raw), "unique_games": uniq, "games_used": len(games),
            "d2_vs_d2_only": both, "half_innings_used": used, "half_innings_total": total,
            "pas": len(pas), "pas_with_count_path": n_count_pa, "k_shrink": K_SHRINK,
            "runs_per_inning_all": round(BIAS["all_runs"] / max(BIAS["all_n"], 1), 3),
            "runs_per_inning_used": round(BIAS["used_runs"] / max(BIAS["used_n"], 1), 3),
            "re_scale_applied": round(re_scale, 4)}
    out = {"meta": meta,
           "re24": [{"outs": o, "bases": b, "re": round(re24[(o, b)], 3), "n": re24n[(o, b)]}
                    for o in range(3) for b in BASES if (o, b) in re24],
           "re288": re288, "woba": w,
           "count_pattern": {f"{o}|{c}": round(v, 3) for (o, c), v in pattern.items()}}
    if both:
        json.dump(out, open(OUT, "w"), indent=1)
    print(json.dumps(meta, indent=1))
    print("RE24:")
    for o in range(3):
        print(o, " ".join(f"{b}:{re24[(o, b)]:.3f}({re24n[(o, b)]})" for b in BASES))
    print("wOBA:", json.dumps(w["weights"]), "scale", w["scale"], "lgOBP", w["lg_obp"])
    print("run values:", w["run_values"])


if __name__ == "__main__":
    main()
