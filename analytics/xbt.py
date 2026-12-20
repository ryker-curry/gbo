"""
GBO -- Extra bases taken (XBT) from box-score play-by-play (Dec 2026, Ryker).

A chance is a runner on 1st when a single is hit (S1), a runner on 2nd when a
single is hit (S2), or a runner on 1st when a double is hit (D1). Extra base =
1st to 3rd or home on a single, 2nd to home on a single, 1st to home on a
double. Thrown out trying = a chance with no extra base.

Not chances: a runner blocked by the runner ahead (he stopped at the base this
runner needed), ground-rule doubles (the runner can't score), and runners who
moved up on an error. A play is "unclear" when the play-by-play can't place the
runner (a missed substitution, a runner the play never mentions when he had to
move, or a half inning whose runs don't match the box score). Unclear PSU
plays go to a list for staff to confirm on the Running Game page; unclear D2
plays are left out of the D2 numbers.

Same rules as the standalone spring 2026 report (Dec 19-20 2026). Parsing
helpers follow scripts/build_d2_run_env.py (the D2 run-environment pull).
"""
from __future__ import annotations

import re
from collections import defaultdict

CHANCES = ("S1", "S2", "D1")
CHANCE_LABEL = {"S1": "1st to 3rd on a single", "S2": "2nd to home on a single", "D1": "1st to home on a double"}
RESULT_LABEL = {"X": "Extra base", "H": "Held", "O": "Thrown out", "B": "Blocked", "E": "Moved up on error"}
COUNTED = ("X", "H", "O")
BASE_NUM = {"first": 1, "second": 2, "third": 3, "home": 4}


# ------------------------------------------------------------------ text helpers
def clean_name(s: str) -> str:
    """'D. Brewer was' (from 'was hit by pitch') -> 'D. Brewer'."""
    return re.sub(r"\s+(was|is|had)$", "", s.strip().rstrip(","), flags=re.I)


def last_name(s: str) -> str:
    s = clean_name(s).strip(".")
    if "," in s:
        return s.split(",")[0].strip().lower()
    toks = s.replace(".", ". ").split()
    toks = [t for t in toks if not re.fullmatch(r"[A-Za-z]\.?", t)] or toks
    return toks[-1].lower().strip(".") if toks else ""


def normalize(t: str) -> str:
    t = re.sub(r"\s*\([^)]*\)", "", t)                          # pitch sequence "(2-1 BKB)"
    t = re.sub(r"\b(first|second|third) base\b(?! side| line)", r"\1", t, flags=re.I)
    t = re.sub(r"\bout at (1B|2B|3B|HP|home plate)\b",
               lambda m: "out at " + {"1b": "first", "2b": "second", "3b": "third"}.get(m.group(1).lower(), "home"),
               t, flags=re.I)
    t = re.sub(r"\bflew\b", "flied", t, flags=re.I)
    return t.strip().rstrip(".")


SUB_RE = re.compile(r"\b(to (p|c|1b|2b|3b|ss|lf|cf|rf|dh|dp) for|pinch hit|pinch hitting|pitching change|"
                    r"substitution|position change|remains in the game|now playing)\b", re.I)
PR_RE = re.compile(r"^(.*?)\s+pinch (?:ran|running) for\s+(.*?)\.?$", re.I)
BATTER_VERB = re.compile(
    r"\b(singled|doubled|tripled|homered|intentionally walked|walked|hit by pitch|struck out|grounded out|"
    r"flied out|lined out|popped up|popped out|fouled out|infield fly|grounded into|hit into|lined into|"
    r"flied into|popped into|fouled into|reached|out at first|sacrifice fly|sacrifice bunt|"
    r"out on batter's interference)\b", re.I)
RUNNER_VERB = re.compile(r"\b(scored|advanced to (second|third|home)|out at (first|second|third|home)|"
                         r"stole (second|third|home)|caught stealing|picked off|out on the play|to (second|third))\b", re.I)
HIT_TO = [("lf line", "LF"), ("left field", "LF"), ("left center", "LF-CF gap"), ("center field", "CF"),
          ("right center", "CF-RF gap"), ("right field", "RF"), ("rf line", "RF"), ("up the middle", "Up the middle"),
          ("middle", "Up the middle"), ("through the left side", "Through the left side"),
          ("through the right side", "Through the right side")]


def hit_to(clause: str) -> str:
    c = clause.lower()
    for k, v in HIT_TO:
        if k in c:
            return v
    if re.search(r"\b(to|down the) (third|shortstop|second|first|pitcher|catcher|3b line|1b line)\b", c):
        return "Infield"
    return "Not given"


def runner_dest(clause: str):
    c = clause.lower()
    if re.search(r"out at|out on the play|caught stealing|picked off|out on double play", c):
        return 0
    if "scored" in c or "stole home" in c or "advanced to home" in c:
        return 4
    m = re.search(r"(advanced to|stole|to) (second|third)", c)
    return BASE_NUM[m.group(2)] if m else None


def batter_result(clause: str):
    """(event, dest) for the batter. dest 0 = out, 1-4 base, None = unknown."""
    c = clause.lower()
    if "homered" in c:
        return "HR", 4
    if "tripled" in c:
        ev, d = "3B", 3
    elif "doubled" in c:
        ev, d = "2B", 2
    elif "singled" in c:
        ev, d = "1B", 1
    elif re.search(r"walked|hit by pitch", c):
        return "BB", 1
    elif "struck out" in c:
        return ("K_reach", 1) if re.search(r"reached (first|on)", c) else ("K", 0)
    elif "reached" in c:
        ev, d = "REACH", 1
        m = re.search(r"reached (second|third)", c)
        if m:
            d = BASE_NUM[m.group(1)]
    elif BATTER_VERB.search(c):
        return "OUT", 0
    else:
        return None, None
    if re.search(r",\s*scored|and scored", c):
        d = 4
    m = re.search(r"advanced to (second|third|home)", c)
    if m:
        d = max(d, BASE_NUM[m.group(1)])
    if re.search(r"out at (second|third|home)", c):
        d = 0
    return ev, d


def inning_of(cap: str) -> str:
    m = re.search(r"(Top|Bottom) of (\w+)", cap)
    return f"{m.group(1)} {m.group(2)}" if m else ""


def team_of(cap: str) -> str:
    return cap.split(" - ")[0].strip()


# ------------------------------------------------------------------ one half inning
def parse_half(cap: str, rows, bat_col: int, prior_runs: int):
    """Chances in one half inning. rows = [[text, score_a, score_b], ...]."""
    bases: dict[int, tuple[str, str]] = {}     # base -> (last name, name as written)
    out, unclear_from = [], None
    runs = 0
    last_score = None
    for idx, r in enumerate(rows):
        if len(r) < 1:
            continue
        raw = r[0].strip()
        if len(r) > bat_col:
            try:
                last_score = int(r[bat_col])
            except (ValueError, TypeError):
                pass
        text = normalize(raw)
        clauses = [c.strip() for c in text.split(";") if c.strip()]
        if not clauses:
            continue
        first = clauses[0]
        pr = PR_RE.match(first.split(":")[-1].strip())
        if pr:
            new, old = clean_name(pr.group(1)), last_name(pr.group(2))
            hit = [b for b, (ln, _) in bases.items() if ln == old]
            if hit:
                bases[hit[0]] = (last_name(new), new)
            elif unclear_from is None:
                unclear_from = idx
            continue
        lineup_note = (not BATTER_VERB.search(first) and not RUNNER_VERB.search(first)
                       and re.search(r"\bto (p|c|1b|2b|3b|ss|lf|cf|rf|dh)\.?$", first, re.I))
        if SUB_RE.search(first) or lineup_note:
            continue
        ev, bdest = None, None
        if BATTER_VERB.search(first) and not re.search(r"\b(stole|caught stealing|picked off)\b", first, re.I):
            ev, bdest = batter_result(first)
        runner_clauses = clauses[1:] if ev is not None else clauses
        moves = []
        for c in runner_clauses:
            m = RUNNER_VERB.search(c)
            if not m:
                continue
            d = runner_dest(c)
            if d is None:
                continue
            moves.append((clean_name(c[:m.start()]), d, c))
        # where does each mover start?
        srcs, used = [], set()
        for name, d, c in moves:
            ln = last_name(name)
            src = next((b for b, (n, _) in bases.items() if n == ln and b not in used), None)
            if src is None:
                cands = [b for b, (n, _) in bases.items() if b not in used and n and ln and (n.startswith(ln) or ln.startswith(n))]
                src = cands[0] if len(cands) == 1 else None
            srcs.append(src)
            if src is not None:
                used.add(src)
        missing = [i for i, s in enumerate(srcs) if s is None]
        free = [b for b in bases if b not in used]
        if len(missing) == 1 and len(free) == 1:
            srcs[missing[0]] = free[0]; used.add(free[0]); missing = []
        if missing and unclear_from is None:
            unclear_from = idx
        before = dict(bases)
        final = {b: b for b in before}                 # where each starting runner ended (0 = out, 4 = scored)
        err = set()
        for (name, d, c), s in zip(moves, srcs):
            if s is None:
                continue
            final[s] = d
            if "error" in c.lower():
                err.add(s)
        # chances on singles / doubles
        is_hit = ev in ("1B", "2B") and not re.search(r"ground-rule", first, re.I)
        if is_hit:
            cases = [(1, "S1"), (2, "S2")] if ev == "1B" else [(1, "D1")]
            after_occ = {}
            for b0, f in final.items():
                if f in (1, 2, 3):
                    after_occ[f] = b0
            for b0, ctype in cases:
                if b0 not in before:
                    continue
                ln, nm = before[b0]
                f = final[b0]
                flags = []
                if unclear_from is not None:
                    flags.append("base state unclear earlier in inning" if unclear_from < idx else "runner could not be placed")
                mentioned = any(s == b0 for s in srcs)
                must_move = ctype in ("S1", "D1") or 1 in before
                if not mentioned and must_move:
                    flags.append("runner's move not listed")
                if f == 0:
                    res = "O"
                elif b0 in err:
                    res = "E"
                elif (ctype == "S1" and f >= 3) or (ctype in ("S2", "D1") and f == 4):
                    res = "X"
                elif f == 2 and after_occ.get(3) not in (None, b0):
                    res = "B"                      # the runner ahead stopped at third
                else:
                    res = "H"
                out.append({"inning": inning_of(cap), "team": team_of(cap), "runner": nm, "runner_last": ln,
                            "chance": ctype, "result": res, "hit_to": hit_to(first), "flags": flags,
                            "text": raw, "row": idx})
        # apply moves, then the batter
        nb = {b: v for b, v in bases.items() if b not in used}
        for (name, d, c), s in zip(moves, srcs):
            if s is None:
                continue
            if d == 4:
                runs += 1
            elif d in (1, 2, 3):
                if d in nb and unclear_from is None:
                    unclear_from = idx
                nb[d] = bases[s]
        if ev is not None and bdest is not None:
            m = BATTER_VERB.search(first)
            bname = clean_name(first[:m.start()])
            if bdest == 4:
                runs += 1
            elif bdest in (1, 2, 3):
                if bdest in nb and unclear_from is None:
                    unclear_from = idx
                nb[bdest] = (last_name(bname), bname)
        elif ev is not None and bdest is None and unclear_from is None:
            unclear_from = idx
        bases = nb
    # runs we tracked must match the box score's runs for the half
    if last_score is not None and runs != last_score - prior_runs:
        for c in out:
            if "runs in this inning don't match the box score" not in c["flags"]:
                c["flags"].append("runs in this inning don't match the box score")
    return out, (last_score if last_score is not None else prior_runs)


def parse_game(halves, title: str = "", url: str = ""):
    """Every chance in one game. halves = [(caption, rows), ...] in order."""
    m = re.search(r"on (\d{1,2})/(\d{1,2})/(\d{4})", title)
    date = f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}" if m else None
    teams = []
    for cap, _ in halves:
        t = team_of(cap)
        if t not in teams:
            teams.append(t)
    prior = {1: 0, 2: 0}
    chances = []
    for i, (cap, rows) in enumerate(halves):
        col = 1 if "Top of" in cap else 2
        cs, prior[col] = parse_half(cap, rows, col, prior[col])
        bat = team_of(cap)
        field = next((t for t in teams if t != bat), "")
        for c in cs:
            c.update(date=date, url=url, half=i, fielding=field)
        chances += cs
    return chances


# ------------------------------------------------------------------ summaries
def empty_line():
    return {f"{k}_{x}": 0 for k in CHANCES for x in ("ch", "xb", "out")}


def add(line, c):
    if c["result"] in COUNTED and not c.get("flags"):
        line[f"{c['chance']}_ch"] += 1
        line[f"{c['chance']}_xb"] += c["result"] == "X"
        line[f"{c['chance']}_out"] += c["result"] == "O"
    return line


def totals(line):
    ch = sum(line[f"{k}_ch"] for k in CHANCES)
    xb = sum(line[f"{k}_xb"] for k in CHANCES)
    outs = sum(line[f"{k}_out"] for k in CHANCES)
    return {"chances": ch, "xb": xb, "outs": outs, "xbt_pct": round(100 * xb / ch, 1) if ch else None}


def expected(line, rates):
    """Extra bases an average runner (rates = D2 rate per chance type) takes on this mix of chances."""
    return sum(line[f"{k}_ch"] * rates[k] for k in CHANCES)
