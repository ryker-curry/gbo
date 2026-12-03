"""
GBO -- Advanced Stats from the charted pitch log (Dec 2026, Ryker).

Math for Pitcher Deep Dive's "Advanced Stats (charted games)" view. Every
number here needs only GamePitch rows (count, result, runners, batter hand,
batting order) -- no Rapsodo or SmartPark -- so it works for every season.

  - season_metrics(): one pitcher's headline line.
  - staff_percentiles(): where he ranks among the staff in the same window.
  - count_grid(): all 12 counts -- pitch mix, strike %, whiff %.
  - times_through_order(): 1st / 2nd / 3rd+ time facing a lineup spot.
  - takeaways(): a few plain-English lines built from the above.

Definitions match the rest of GBO: whiff % = whiffs / swings, CSW % =
(called strikes + whiffs) / pitches, runs saved per 100 = -(sum of run
value) / pitches x 100 (run value comes from GBO's D2 run-expectancy
table, so it's blank for seasons without outs/runners, e.g. fall 2025).
"""

from __future__ import annotations

from collections import defaultdict

from game_stats import compute_pitching_line

MIN_STAFF_PITCHES = 40      # to be in the staff percentile pool
MIN_CELL_PITCHES = 5        # count-grid cell shows rates from here
MIN_TAKEAWAY_PITCHES = 12   # a pitch/count needs this many to be called out

SWINGS = ("Swing and Miss", "Foul", "In Play")

# id, label, kind (pct/rate3/dec2/signed), direction (+1 higher better, -1 lower better)
METRICS = [
    ("k_pct", "K %", "pct", 1),
    ("bb_pct", "BB %", "pct", -1),
    ("kbb_pct", "K-BB %", "pct", 1),
    ("strike_pct", "Strike %", "pct", 1),
    ("fps_pct", "First-pitch strike %", "pct", 1),
    ("ea_pct", "Early + ahead %", "pct", 1),
    ("whiff_pct", "Whiff %", "pct", 1),
    ("csw_pct", "CSW %", "pct", 1),
    ("oba", "Opp. AVG", "rate3", -1),
    ("woba", "wOBA allowed", "rate3", -1),
    ("fip", "FIP", "dec2", -1),
    ("rs100", "Runs saved / 100", "signed", 1),
]


def pitcher_of(p):
    return p.our_player_id if not p.is_our_team_batting else p.opponent_our_player_id


def _thrown(pitches):
    return [p for p in pitches if getattr(p, "is_pitch", True) is not False]


def _rates(pitches):
    n = len(pitches)
    oc = [p.pitch_outcome for p in pitches]
    called = sum(o == "Called Strike" for o in oc)
    whiff = sum(o == "Swing and Miss" for o in oc)
    swings = sum(o in SWINGS for o in oc)
    balls = sum(o in ("Ball", "HBP") for o in oc)
    rvs = [float(p.run_value) for p in pitches if p.run_value is not None]
    return dict(
        n=n,
        strike_pct=(n - balls) / n * 100 if n else None,
        whiff_pct=whiff / swings * 100 if swings else None,
        csw_pct=(called + whiff) / n * 100 if n else None,
        rs100=(-sum(rvs) / len(rvs) * 100) if len(rvs) >= max(1, n // 2) else None,
    )


def season_metrics(pitches):
    """Headline metrics for one pitcher's pitches. None if no pitches."""
    pitches = _thrown(pitches)
    if not pitches:
        return None
    line = compute_pitching_line(pitches)
    r = _rates(pitches)
    bf = line.get("Batters Faced") or 0
    k, bb = line.get("K %"), (line.get("BB") / bf * 100 if bf else None)
    has_outs = any(p.outs_before is not None for p in pitches)
    return dict(
        pitches=r["n"], bf=bf,
        k_pct=k, bb_pct=bb, kbb_pct=(k - bb) if k is not None and bb is not None else None,
        strike_pct=r["strike_pct"], fps_pct=line.get("First Pitch Strike %"), ea_pct=line.get("E+A %"),
        whiff_pct=r["whiff_pct"], csw_pct=r["csw_pct"],
        oba=line.get("OBA (opponent AVG)"), woba=line.get("wOBA"),
        fip=line.get("FIP") if has_outs else None, rs100=r["rs100"],
    )


def staff_percentiles(mine, staff_pitches, player_id):
    """{metric_id: percentile 0-100} -- share of the OTHER staff pitchers in
    the same window (MIN_STAFF_PITCHES+) he did better than; ties count half.
    Also returns the pool size."""
    by = defaultdict(list)
    for p in _thrown(staff_pitches):
        pid = pitcher_of(p)
        if pid is not None and pid != player_id:
            by[pid].append(p)
    pool = [season_metrics(ps) for ps in by.values() if len(ps) >= MIN_STAFF_PITCHES]
    pool = [m for m in pool if m]
    out = {}
    if mine is None or len(pool) < 3:
        return out, len(pool)
    for mid, _lab, _kind, direction in METRICS:
        v = mine.get(mid)
        vals = [m[mid] for m in pool if m.get(mid) is not None]
        if v is None or len(vals) < 3:
            continue
        beat = sum(1 if (v > x if direction > 0 else v < x) else 0.5 if v == x else 0 for x in vals)
        out[mid] = round(beat / len(vals) * 100)
    return out, len(pool)


def count_grid(pitches):
    """{(balls, strikes): {n, mix: [(type, pct)], strike_pct, whiff_pct, csw_pct}}."""
    cells = defaultdict(list)
    for p in _thrown(pitches):
        if p.balls_before is None or p.strikes_before is None:
            continue
        cells[(int(p.balls_before), int(p.strikes_before))].append(p)
    out = {}
    for key, ps in cells.items():
        mix = defaultdict(int)
        for p in ps:
            mix[p.pitch_type.type_name if p.pitch_type is not None else "Untagged"] += 1
        r = _rates(ps)
        out[key] = dict(n=len(ps), mix=sorted(((t, c / len(ps) * 100) for t, c in mix.items()), key=lambda x: -x[1]),
                        strike_pct=r["strike_pct"], whiff_pct=r["whiff_pct"], csw_pct=r["csw_pct"])
    return out


def times_through_order(pitches):
    """Rows for 1st, 2nd, 3rd+ time a pitcher faces the same lineup spot in
    a game. Uses the batting-order slot when charted, else every 9 batters."""
    pitches = sorted(_thrown(pitches), key=lambda p: (p.game_id, p.pitch_sequence))
    tto_of = {}
    seen = defaultdict(lambda: defaultdict(int))
    pa_idx = defaultdict(int)
    cur = {}
    for p in pitches:
        g = p.game_id
        new_pa = (p.pa_pitch_number or 1) == 1 or cur.get(g) is None
        if new_pa:
            pa_idx[g] += 1
            slot = p.opponent_batting_order or ((pa_idx[g] - 1) % 9) + 1
            seen[g][slot] += 1
            cur[g] = min(seen[g][slot], 3)
        tto_of[id(p)] = cur[g]
        if p.ends_plate_appearance:
            cur[g] = None
    groups = defaultdict(list)
    for p in pitches:
        groups[tto_of[id(p)]].append(p)
    rows = []
    for t in (1, 2, 3):
        ps = groups.get(t, [])
        if not ps:
            continue
        m = season_metrics(ps)
        rows.append(dict(label={1: "1st time", 2: "2nd time", 3: "3rd time +"}[t], **m))
    return rows


def pitch_type_rows(breakdown):
    """Filter compute_pitch_type_breakdown() output to real pitch rows."""
    return [r for r in breakdown if r.get("Pitch Type") not in (None, "Total")]


def takeaways(mine, pct, prev, prev_pct, breakdown, grid, tto, hands):
    """3-5 plain-English lines. Every line is backed by a number on the page."""
    lines = []
    pts = [r for r in pitch_type_rows(breakdown) if (r.get("Total Pitches") or 0) >= MIN_TAKEAWAY_PITCHES]
    put = [r for r in pts if r.get("Putaway %") is not None and (r.get("Putaway Opportunities") or 0) >= 8]
    if put:
        b = max(put, key=lambda r: r["Putaway %"])
        lines.append(f"Best putaway pitch: {b['Pitch Type']} ({b['Putaway %']:.0f}% putaway rate with two strikes).")
    wh = [r for r in pts if r.get("Whiff %") is not None and (r.get("Total Swings") or 0) >= 8]
    if len(wh) >= 2:
        b = max(wh, key=lambda r: r["Whiff %"])
        lines.append(f"Swing-and-miss pitch: {b['Pitch Type']} ({b['Whiff %']:.0f}% whiffs on swings).")
    behind = [grid[k] for k in ((2, 0), (3, 0), (3, 1), (2, 1)) if k in grid]
    nb = sum(c["n"] for c in behind)
    if nb >= MIN_TAKEAWAY_PITCHES:
        fb = sum(c["n"] * pctv / 100 for c in behind for t, pctv in c["mix"] if "Fastball" in t)
        lines.append(f"Behind in the count (2-0, 3-0, 3-1, 2-1) he goes to a fastball {fb / nb * 100:.0f}% of the time.")
    if hands.get("R") and hands.get("L"):
        r_, l_ = hands["R"], hands["L"]
        if r_.get("woba") is not None and l_.get("woba") is not None and abs(r_["woba"] - l_["woba"]) >= 0.040:
            worse = "lefties" if l_["woba"] > r_["woba"] else "righties"
            hi, lo = max(r_["woba"], l_["woba"]), min(r_["woba"], l_["woba"])
            lines.append(f"Platoon split: {worse} hit him harder (wOBA {hi:.3f} vs {lo:.3f}).".replace("0.", "."))
    if len(tto) >= 2 and tto[0].get("whiff_pct") is not None and tto[-1].get("whiff_pct") is not None \
            and tto[-1]["pitches"] >= MIN_TAKEAWAY_PITCHES:
        d = tto[-1]["whiff_pct"] - tto[0]["whiff_pct"]
        if abs(d) >= 5:
            lines.append(f"Whiff % goes from {tto[0]['whiff_pct']:.0f}% the 1st time through to "
                         f"{tto[-1]['whiff_pct']:.0f}% the {tto[-1]['label']}.")
    if prev and pct and prev_pct:
        moves = [(pct[m] - prev_pct[m], lab) for m, lab, _k, _d in METRICS if m in pct and m in prev_pct]
        if moves:
            d, lab = max(moves, key=lambda x: abs(x[0]))
            if abs(d) >= 20:
                lines.append(f"Biggest change from last season: {lab} {'up' if d > 0 else 'down'} "
                             f"{abs(d):.0f} percentile points on the staff.")
    return lines[:5]


# id in compute_pitch_type_breakdown, label, direction
PITCH_HEAT = [("Strike %", 1), ("Whiff %", 1), ("CSW %", 1), ("Putaway %", 1), ("Ground Ball %", 1), ("RV/100", -1)]
MIN_TYPE_PITCHES = 15


def pitch_type_staff_pct(mine_rows, staff_pitches, player_id):
    """{(pitch_type, column): percentile} -- each of his pitches against the
    same pitch type from the rest of the staff (MIN_TYPE_PITCHES+ each)."""
    from game_stats import compute_pitch_type_breakdown
    by = defaultdict(list)
    for p in _thrown(staff_pitches or []):
        pid = pitcher_of(p)
        if pid is not None and pid != player_id:
            by[pid].append(p)
    pools = defaultdict(lambda: defaultdict(list))
    for ps in by.values():
        for r in pitch_type_rows(compute_pitch_type_breakdown(ps)):
            if (r.get("Total Pitches") or 0) >= MIN_TYPE_PITCHES:
                for col, _d in PITCH_HEAT:
                    if r.get(col) is not None:
                        pools[r["Pitch Type"]][col].append(r[col])
    out = {}
    for r in mine_rows:
        t = r.get("Pitch Type")
        for col, d in PITCH_HEAT:
            vals, v = pools[t][col], r.get(col)
            if v is None or len(vals) < 3:
                continue
            beat = sum(1 if (v > x if d > 0 else v < x) else 0.5 if v == x else 0 for x in vals)
            out[(t, col)] = round(beat / len(vals) * 100)
    return out
