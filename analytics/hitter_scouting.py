"""
GBO -- Opponent hitter breakdown (Dec 2026, Ryker). Feeds Advance Scouting's
"Hitter breakdown" view: one page per hitter on their team.

Ryker's asks: is he on time / early / late by pitch, where have we pitched
him and did he take or swing, is he seeing the ball well, does he chase a
pitch based on the pitch before it, how do we set him up, is our plan
working, do we need to change it.

Decisions (Dec 6 2026):
  - Timing comes from FOUL BALLS: pulled foul = early, opposite-field foul =
    late, straight back = on time. Direction comes from SmartPark (home
    games); a foul with no direction is "unknown" and left out.
  - The plan of attack lives in Advance Scouting: it's the hitter's one-line
    plan on the report ("h:<id>" in AdvanceReport.lines). "Is it working"
    compares pitches from the report's series date on vs before it.
  - Setups / chase-after-previous-pitch use every game we've charted
    against them, home and away (it's how WE pitched him, so it isn't
    skewed the way their pitchers' usage from only our games would be).

FOUL DIRECTION (SmartPark, deg, + = right field after DIRECTION_SIGN)
  Fair territory is -45..+45. A foul landing outside that on his pull side
  is early, on the opposite side late. A foul with a direction inside the
  fair lines (it can't have landed there -- it went back) or going backward
  (|dir| > BACK_DEG) is straight back = on time. Thresholds live here.
"""

from collections import Counter, defaultdict
from datetime import timedelta

from analytics.advance_scouting import (their_hitting_pitches, _pas, _rapsodo_loc, _family, X_THIRD, Z_LOW, Z_HIGH,
                                        HITS, NON_AB, KS, FAMILY_WORDS)
from strike_zone import is_in_zone
from analytics import bat_speed
from batted_ball import is_hard_hit, is_barrel  # Dec 14 2026: SmartPark-aware contact grading

FAIR_DEG = 45.0
BACK_DEG = 100.0
MIN_FOULS = 3            # fouls of a pitch type before calling him early / late
LEAN_PCT = 60            # share of those fouls on one side to call it
MIN_RECENT = 12          # pitches in each window for "lately vs before"
SWINGS = {"Swing and Miss", "Foul", "In Play"}
TAKES = {"Ball", "Called Strike"}
HARD_EV = 95.0
SERIES_DAYS = 6


def _label(p):
    return p.pitch_type.type_name if getattr(p, "pitch_type", None) is not None else "Unspecified"


def _pct(a, b):
    return round(a / b * 100) if b else None


# ------------------------------------------------------------------ timing
def foul_timing(direction, bat_side):
    """'early' / 'on time' / 'late' / None (no direction or unknown side)."""
    if direction is None or bat_side not in ("R", "L"):
        return None
    d = float(direction)
    if abs(d) > BACK_DEG or abs(d) < FAIR_DEG:
        return "on time"
    pull = -d if bat_side == "R" else d     # RHH pulls to left field (negative direction)
    return "early" if pull > 0 else "late"


def timing_by_type(rows):
    """rows: [{type, outcome, timing}] -> [{type, fouls, early, on_time, late, unknown, read}]"""
    by = defaultdict(Counter)
    for r in rows:
        if r["outcome"] != "Foul":
            continue
        by[r["type"]][r["timing"] or "unknown"] += 1
    out = []
    for t, c in sorted(by.items(), key=lambda kv: -sum(kv[1].values())):
        known = c["early"] + c["on time"] + c["late"]
        read = None
        if known >= MIN_FOULS:
            for k, word in (("early", "Early"), ("late", "Late"), ("on time", "On time")):
                if _pct(c[k], known) >= LEAN_PCT:
                    read = f"{word} ({c[k]} of {known} fouls)"
                    break
            read = read or f"Mixed ({known} fouls)"
        out.append({"type": t, "fouls": sum(c.values()), "early": c["early"], "on_time": c["on time"],
                    "late": c["late"], "unknown": c["unknown"], "read": read})
    return out


# ------------------------------------------------------------------ decisions
def decisions(rows):
    """Swing decisions by pitch type: seen, zone swing, chase, whiff, foul, in play, EV."""
    by = defaultdict(list)
    for r in rows:
        by[r["type"]].append(r)
    out = []
    for t, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        z = [r for r in rs if r["in_zone"] is True]
        o = [r for r in rs if r["in_zone"] is False]
        sw = [r for r in rs if r["outcome"] in SWINGS]
        ev = [r["ev"] for r in rs if r["ev"] is not None]
        out.append({"type": t, "n": len(rs), "swing": _pct(len(sw), len(rs)),
                    "z_swing": _pct(sum(1 for r in z if r["outcome"] in SWINGS), len(z)),
                    "chase": _pct(sum(1 for r in o if r["outcome"] in SWINGS), len(o)), "out_n": len(o),
                    "whiff": _pct(sum(1 for r in sw if r["outcome"] == "Swing and Miss"), len(sw)),
                    "foul": _pct(sum(1 for r in sw if r["outcome"] == "Foul"), len(sw)),
                    "in_play": sum(1 for r in rs if r["outcome"] == "In Play"),
                    "hits": sum(1 for r in rs if r["outcome"] == "In Play" and r["ab_outcome"] in HITS),
                    "ev": round(sum(ev) / len(ev), 1) if ev else None, "ev_max": round(max(ev), 1) if ev else None})
    return out


def _disc(rs):
    o = [r for r in rs if r["in_zone"] is False]
    z = [r for r in rs if r["in_zone"] is True]
    sw = [r for r in rs if r["outcome"] in SWINGS]
    ev = [r["ev"] for r in rs if r["ev"] is not None]
    return {"n": len(rs), "chase": _pct(sum(1 for r in o if r["outcome"] in SWINGS), len(o)),
            "z_swing": _pct(sum(1 for r in z if r["outcome"] in SWINGS), len(z)),
            "whiff": _pct(sum(1 for r in sw if r["outcome"] == "Swing and Miss"), len(sw)),
            "hard": _pct(sum(1 for x in ev if x >= HARD_EV), len(ev)) if ev else None, "ev_n": len(ev)}


def seeing_it(rows):
    """Is he seeing the ball well? Most recent series vs everything before it.
    -> {recent, before, lines} or None when either side is too small."""
    dates = sorted({r["date"] for r in rows if r["date"]})
    if not dates:
        return None
    start = dates[-1] - timedelta(days=SERIES_DAYS)
    rec = [r for r in rows if r["date"] and r["date"] >= start]
    bef = [r for r in rows if r["date"] and r["date"] < start]
    a = _disc(rec)
    out = {"recent": a, "before": _disc(bef) if bef else None, "lines": [], "since": start}
    if len(rec) < MIN_RECENT:
        out["lines"].append(f"Only {len(rec)} pitches in his last series -- too few to judge.")
        return out
    b = out["before"]
    if b and b["n"] >= MIN_RECENT:
        for k, word, up_bad in (("chase", "Chasing", True), ("whiff", "Missing", True), ("z_swing", "Swinging at strikes", False)):
            if a[k] is not None and b[k] is not None and abs(a[k] - b[k]) >= 10:
                more = a[k] > b[k]
                out["lines"].append(f"{word} {'more' if more else 'less'} lately ({a[k]}% vs {b[k]}% before)"
                                    + (" -- not seeing it well." if more == up_bad else " -- seeing it better."))
    if a["hard"] is not None and a["ev_n"] >= 3:
        out["lines"].append(f"{a['hard']}% of his tracked balls in play / fouls were 95+ mph lately ({a['ev_n']} tracked).")
    if a["chase"] is not None and a["chase"] <= 18 and a["whiff"] is not None and a["whiff"] <= 15:
        out["lines"].append("Laying off and making contact -- he's seeing it well.")
    if not out["lines"]:
        out["lines"].append("No real change from before.")
    return out


# ------------------------------------------------------------------ setups
def _spot(r):
    """'up' / 'down' / 'in' / 'away' / 'middle' relative to the hitter, from plate x/z."""
    if r["x"] is None or r["z"] is None or r["side"] not in ("R", "L"):
        return None
    if r["z"] > Z_HIGH + 0.25:
        return "up"
    if r["z"] < Z_LOW - 0.25:
        return "down"
    in_side = -r["x"] if r["side"] == "R" else r["x"]
    if in_side > X_THIRD:
        return "in"
    if in_side < -X_THIRD:
        return "away"
    return "middle"


def _short(t):
    from analytics.sequencing import short
    return short(t)


def setups(pas, min_n=2):
    """Chase after the previous pitch: every out-of-zone pitch B with a pitch A before it in the
    same PA, grouped by (A type + where A was, B type) -- B's usual spot is shown with it. Small
    samples are the norm here, so B's spot isn't part of the grouping. Best chase % first."""
    c = defaultdict(lambda: [0, 0, Counter()])
    for pa in pas:
        for a, b in zip(pa, pa[1:]):
            if b["in_zone"] is not False:
                continue
            key = (_short(a["type"]), _spot(a) or "?", _short(b["type"]))
            c[key][1] += 1
            c[key][0] += b["outcome"] in SWINGS
            c[key][2][_spot(b) or "?"] += 1
    rows = []
    for k, (chased, n, spots) in c.items():
        if n < min_n:
            continue
        spot = spots.most_common(1)[0][0]
        rows.append({"after": f"{k[0]} {k[1]}", "then": f"{k[2]} {spot}" if spot != "?" else k[2],
                     "chased": chased, "n": n, "pct": _pct(chased, n)})
    rows.sort(key=lambda r: (-(r["pct"] or 0), -r["n"]))
    return rows


def put_aways(pas):
    """How his outs ended: [(last-two-pitch sequence, outcome)] for PAs we got him out."""
    out = []
    for pa in pas:
        last = pa[-1]
        res = last["ab_outcome"]
        if res in HITS or res in NON_AB or not res:
            continue
        seq = " → ".join(f"{_short(r['type'])} {_spot(r) or ''}".strip() for r in pa[-2:])
        out.append({"seq": seq, "result": res, "date": last["date"]})
    return out


# ------------------------------------------------------------------ plan
def planned_family(line):
    first = (line or "").split(";")[0]
    for f, w in FAMILY_WORDS.items():
        if w in first:
            return f
    return None


def _plan_stats(pas, fam):
    fin = [pa[-1] for pa in pas]
    with_plan = [p for p in fin if p["family"] == fam]
    pitches = [r for pa in pas for r in pa if r["family"] == fam]
    sw = [r for r in pitches if r["outcome"] in SWINGS]
    return {"pa": len(pas), "ended_with": len(with_plan),
            "outs": sum(1 for p in with_plan if p["ab_outcome"] not in HITS and p["ab_outcome"] not in NON_AB),
            "hits": sum(1 for p in with_plan if p["ab_outcome"] in HITS),
            "k": sum(1 for p in with_plan if p["ab_outcome"] in KS),
            "pitches": len(pitches), "whiff": _pct(sum(1 for r in sw if r["outcome"] == "Swing and Miss"), len(sw))}


def plan_check(pas, line, since):
    """Is the plan working? Plan = the hitter's one-liner; 'since' = the report's series date."""
    fam = planned_family(line)
    if not line:
        return {"line": None, "verdict": "No plan written yet."}
    if since is None:
        return {"line": line, "family": fam, "verdict": "The report has no series date, so there's no 'since the plan' yet."}
    if fam is None:
        return {"line": line, "family": fam, "verdict": "Plan doesn't name a pitch family (fastballs, breaking balls, "
                "changeups), so GBO can't grade it -- read the results below."}
    after = [pa for pa in pas if pa[-1]["date"] and pa[-1]["date"] >= since]
    before = [pa for pa in pas if pa[-1]["date"] and pa[-1]["date"] < since]
    a, b = _plan_stats(after, fam), _plan_stats(before, fam)
    if a["ended_with"] < 3:
        v = f"Too early -- {a['ended_with']} PA{'s' if a['ended_with'] != 1 else ''} finished with {FAMILY_WORDS[fam]} since the plan."
    elif a["hits"] >= 2 and a["hits"] / a["ended_with"] >= 0.4:
        v = f"Change it -- {a['hits']} hits in {a['ended_with']} PAs finished with {FAMILY_WORDS[fam]}."
    elif a["outs"] / a["ended_with"] >= 0.7:
        v = f"Working -- {a['outs']} outs in {a['ended_with']} PAs finished with {FAMILY_WORDS[fam]}."
    else:
        v = f"Mixed -- {a['outs']} outs, {a['hits']} hits in {a['ended_with']} PAs finished with {FAMILY_WORDS[fam]}."
    return {"line": line, "family": fam, "since": since, "after": a, "before": b, "verdict": v}


# ------------------------------------------------------------------ assemble
def pitch_rows(pitches, bats, loc, sp_by_gp, phands=None, batter_is_psu=False):
    """phands = {player_id: 'R'/'L'} for OUR pitchers (who threw to their hitters / in intrasquads)."""
    phands = phands or {}
    rows = []
    for p in pitches:
        if getattr(p, "is_pitch", True) is False:
            continue
        b1 = (bats or "").strip().upper()[:1]
        if batter_is_psu and b1 in ("R", "L"):
            side = b1                      # our hitter: his own roster hand (opponent_hand is THEIR batter's)
        else:
            side = p.opponent_hand if p.opponent_hand in ("R", "L") else (b1 if b1 in ("R", "L") else None)
        xy = (loc or {}).get(p.game_pitch_id)
        if xy is None and p.actual_plate_x is not None and p.actual_plate_z is not None:
            xy = (float(p.actual_plate_x), float(p.actual_plate_z))
        sp = sp_by_gp.get(p.game_pitch_id)
        direction = getattr(sp, "direction", None)
        ev = getattr(sp, "exit_speed", None)
        la = getattr(sp, "launch_angle", None)
        # pitcher's hand: SmartPark's reading first, else our pitcher's roster hand
        ph = (getattr(sp, "pitcher_throws", None) or "").strip().upper()[:1] or None
        if ph not in ("R", "L"):
            if batter_is_psu:
                # our hitter: in an intrasquad the pitcher is the other PSU side; vs a real opponent he's theirs
                pid = p.opponent_our_player_id if p.is_our_team_batting else p.our_player_id
            else:
                pid = p.our_player_id if not p.is_our_team_batting else None
            ph = phands.get(pid)
        if (side not in ("R", "L") or (batter_is_psu and b1 == "S")) and b1 == "S" and ph in ("R", "L"):
            side = "L" if ph == "R" else "R"
        rows.append({
            "id": p.game_pitch_id, "game_id": p.game_id, "seq": p.pitch_sequence, "pa_no": p.pa_pitch_number,
            "ends": p.ends_plate_appearance, "date": p.game.game_date if p.game else None,
            "type": _label(p), "family": _family(p), "outcome": p.pitch_outcome, "ab_outcome": p.ab_outcome,
            "balls": p.balls_before, "strikes": p.strikes_before, "side": side,
            "x": xy[0] if xy else None, "z": xy[1] if xy else None,
            "in_zone": is_in_zone(*xy) if xy else None,
            "timing": foul_timing(direction, side) if p.pitch_outcome == "Foul" else None,
            "ev": float(ev) if ev is not None and p.pitch_outcome in ("Foul", "In Play") else None,
            "la": float(la) if la is not None and p.pitch_outcome == "In Play" else None,
            "phand": ph if ph in ("R", "L") else None,
            "bs": bat_speed.ball(sp, p.pitch_outcome),     # (EV, plate speed, measured) for estimated bat speed
            "hard": p.pitch_outcome == "In Play" and (
                (ev is not None and float(ev) >= HARD_EV) or (ev is None and is_hard_hit(p))),
        })
    return rows


# ------------------------------------------------------------------ approach / swing maps / swing plane
COUNT_STATES = ("All", "0-0", "Ahead", "Even", "Behind", "Pre-2K", "2K")   # HITTER's side (ahead = more balls)
HEIGHT_BANDS = (("Above zone", 3.5, 99), ("Upper third", 2.83, 3.5), ("Middle third", 2.17, 2.83),
                ("Lower third", 1.5, 2.17), ("Below zone", -99, 1.5))
MIN_LA_FIT = 8          # balls in play with a launch angle before drawing his trend line


def _states(r):
    b, s = r["balls"], r["strikes"]
    if b is None or s is None:
        return ["All"]
    out = ["All", "0-0" if (b, s) == (0, 0) else "Ahead" if b > s else "Even" if b == s else "Behind"]
    out.append("2K" if s >= 2 else "Pre-2K")
    return out


def approach_by_count(rows):
    """{state: {n, swing, chase, whiff}} -- hitter's counts."""
    by = defaultdict(list)
    for r in rows:
        for st in _states(r):
            by[st].append(r)
    out = {}
    for st in COUNT_STATES:
        rs = by.get(st, [])
        o = [r for r in rs if r["in_zone"] is False]
        sw = [r for r in rs if r["outcome"] in SWINGS]
        out[st] = {"n": len(rs), "swing": _pct(len(sw), len(rs)),
                   "chase": _pct(sum(1 for r in o if r["outcome"] in SWINGS), len(o)),
                   "whiff": _pct(sum(1 for r in sw if r["outcome"] == "Swing and Miss"), len(sw))}
    return out


def swing_maps(rows):
    """{(pitcher hand, family): {seen, swings: [(x,z)], whiffs: [(x,z)], hard: [(x,z)]}} -- where he swings."""
    out = {}
    for h in ("R", "L"):
        for fam in ("Fastball", "Breaking", "Offspeed"):
            rs = [r for r in rows if r["phand"] == h and r["family"] == fam]
            loc = [r for r in rs if r["x"] is not None]
            out[(h, fam)] = {"seen": len(rs),
                             "swings": [(r["x"], r["z"]) for r in loc if r["outcome"] in SWINGS],
                             "whiffs": [(r["x"], r["z"]) for r in loc if r["outcome"] == "Swing and Miss"],
                             "hard": [(r["x"], r["z"]) for r in loc if r["hard"]]}
    return out


def fit_line(pts):
    """Least-squares y = a + b*x -> (a, b) or None."""
    if len(pts) < 2:
        return None
    n = len(pts)
    mx = sum(x for x, _ in pts) / n
    my = sum(y for _, y in pts) / n
    sxx = sum((x - mx) ** 2 for x, _ in pts)
    if sxx == 0:
        return None
    b = sum((x - mx) * (y - my) for x, y in pts) / sxx
    return my - b * mx, b


def swing_plane(rows, park_line=None):
    """Launch angle by pitch height (Ryker, Dec 9): uphill swings lift low pitches and get beat up in the
    zone; flat swings handle the high fastball and beat low pitches into the ground. Launch angle comes
    from SmartPark; the counts by height work from any located pitch."""
    pts = [(r["z"], r["la"]) for r in rows if r["la"] is not None and r["z"] is not None]
    bands = []
    for name, lo, hi in HEIGHT_BANDS:
        rs = [r for r in rows if r["z"] is not None and lo <= r["z"] < hi]
        sw = [r for r in rs if r["outcome"] in SWINGS]
        bip = [r for r in rs if r["outcome"] == "In Play"]
        las = [r["la"] for r in bip if r["la"] is not None]
        bands.append({"band": name, "seen": len(rs), "swings": len(sw),
                      "whiffs": sum(1 for r in sw if r["outcome"] == "Swing and Miss"),
                      "bip": len(bip), "hard": sum(1 for r in bip if r["hard"]),
                      "la": round(sum(las) / len(las)) if las else None, "la_n": len(las)})
    line = fit_line(pts) if len(pts) >= MIN_LA_FIT else None
    read = None
    if line and park_line:
        mid = 2.5
        d = (line[0] + line[1] * mid) - (park_line[0] + park_line[1] * mid)
        read = ("Lifts the ball more than the park average at the same pitch height -- uphill swing: "
                "elevate fastballs, stay out of the bottom of the zone." if d >= 5 else
                "Flatter than the park average -- handles the high fastball, beats low pitches into the ground: "
                "work down." if d <= -5 else "About the park average for his pitch heights.")
    return {"points": pts, "bands": bands, "line": line, "park_line": park_line, "read": read}


def park_la_line(db):
    """Park-wide launch angle vs pitch height line from every SmartPark ball in play (None until 30)."""
    from models import SmartParkPitch
    q = (db.query(SmartParkPitch.plate_z_ft, SmartParkPitch.launch_angle)
         .filter(SmartParkPitch.launch_angle.isnot(None), SmartParkPitch.plate_z_ft.isnot(None)).all())
    pts = [(float(z), float(a)) for z, a in q]
    return fit_line(pts) if len(pts) >= 30 else None


def row_pas(rows):
    """Group rows into plate appearances (same rule as advance_scouting._pas)."""
    by_game = defaultdict(list)
    for r in rows:
        by_game[r["game_id"]].append(r)
    out = []
    for gid in by_game:
        cur = []
        for r in sorted(by_game[gid], key=lambda q: q["seq"]):
            if r["pa_no"] == 1 and cur:
                out.append(cur)
                cur = []
            cur.append(r)
        if cur:
            out.append(cur)
    return [pa for pa in out if pa[-1]["ends"] and pa[-1]["ab_outcome"] != "No Result"]


def hitter_breakdown(rows, line=None, since=None, park_line=None):
    pas = row_pas(rows)
    res = [pa[-1]["ab_outcome"] for pa in pas]
    ab = sum(1 for r in res if r not in NON_AB)
    hits = sum(1 for r in res if r in HITS)
    return {
        "pitches": len(rows), "pa": len(pas), "ab": ab, "hits": hits,
        "k": sum(1 for r in res if r in KS), "bb": sum(1 for r in res if r in ("BB", "IBB", "HBP")),
        "timing": timing_by_type(rows), "decisions": decisions(rows), "seeing": seeing_it(rows),
        "setups": setups(pas), "put_aways": put_aways(pas), "plan": plan_check(pas, line, since),
        "points": [(r["x"], r["z"], r["type"], r["outcome"], r["ab_outcome"]) for r in rows if r["x"] is not None],
        "side": Counter(r["side"] for r in rows if r["side"]).most_common(1)[0][0] if any(r["side"] for r in rows) else None,
        "games": len({r["game_id"] for r in rows}),
        "approach": approach_by_count(rows), "swing_maps": swing_maps(rows),
        "swing_plane": swing_plane(rows, park_line),
        "bat_speed": bat_speed.summarize([r.get("bs") for r in rows]),
    }


def team_setups(all_pas, min_n=4):
    """Same chase-after table across their whole lineup (bigger sample)."""
    return setups(all_pas, min_n=min_n)


def _expected(db, pitches):
    """Dec 18 2026 (Ryker): expected stats (analytics/xwoba.py), staff only --
    callers pass expected=True only for staff. None on any failure."""
    try:
        from analytics import xwoba
        return xwoba.player_line(db, pitches, side="hitter")
    except Exception:
        db.rollback()
        return None


def build(db, opponent_team_id, plan_lines=None, since=None, expected=False):
    """{'hitters': [{id, name, bats, order, notes, b: hitter_breakdown}], 'team_setups': [...]} for their
    hitters, lineup order first. plan_lines = {opponent_player_id: the one-line plan shown on the report}.
    expected=True (staff only) adds h["expected"] -- xwOBA etc. vs us in SmartPark games."""
    from models import OpponentPlayer, SmartParkPitch
    from analytics.advance_scouting import usual_order
    plan_lines = plan_lines or {}
    ps = their_hitting_pitches(db, opponent_team_id)
    by = defaultdict(list)
    for p in ps:
        if p.opponent_player_id is not None:
            by[p.opponent_player_id].append(p)
    if not by:
        return {"hitters": [], "team_setups": []}
    loc = _rapsodo_loc(db, ps)
    ids = [p.game_pitch_id for p in ps]
    sp_by_gp = {s.game_pitch_id: s for s in db.query(SmartParkPitch).filter(SmartParkPitch.game_pitch_id.in_(ids)).all()}
    phands = _our_hands(db)
    try:
        pline = park_la_line(db)
    except Exception:
        db.rollback()
        pline = None
    roster = {op.opponent_player_id: op for op in
              db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id.in_(list(by))).all()}
    order = usual_order(db, opponent_team_id)
    out, all_pas = [], []
    for pid, pitches in by.items():
        op = roster.get(pid)
        if op is None:
            continue
        rows = pitch_rows(pitches, op.bats, loc, sp_by_gp, phands)
        all_pas.extend(row_pas(rows))
        out.append({"id": pid, "name": op.player_name, "bats": op.bats, "order": order.get(pid), "notes": op.notes,
                    "b": hitter_breakdown(rows, plan_lines.get(pid), since, pline),
                    "expected": _expected(db, pitches) if expected else None})
    out.sort(key=lambda h: (h["order"] or 99, -h["b"]["pa"], h["name"]))
    return {"hitters": out, "team_setups": team_setups(all_pas)}



def _our_hands(db):
    from models import Player
    return {p.player_id: (p.throws or "").strip().upper()[:1] for p in db.query(Player).all()}


def psu_hitters(db, date_from=None):
    """Our hitters with charted plate appearances: [{id, name, bats, pa}] most PAs first."""
    from models import Player, GamePitch, Game
    from sqlalchemy import or_, and_
    q = (db.query(GamePitch).join(Game, GamePitch.game_id == Game.game_id)
         .filter(or_(and_(GamePitch.is_our_team_batting.is_(True), GamePitch.our_player_id.isnot(None)),
                     and_(GamePitch.is_our_team_batting.is_(False), GamePitch.opponent_our_player_id.isnot(None))),
                 GamePitch.ends_plate_appearance.is_(True)))
    if date_from is not None:
        q = q.filter(Game.game_date >= date_from)
    pa = Counter((p.our_player_id if p.is_our_team_batting else p.opponent_our_player_id) for p in q.all())
    if not pa:
        return []
    ps = {p.player_id: p for p in db.query(Player).filter(Player.player_id.in_(list(pa))).all()}
    out = [{"id": i, "name": f"{p.first_name} {p.last_name}", "bats": p.bats, "pa": n}
           for i, n in pa.items() if (p := ps.get(i)) is not None and p.active is not False]
    out.sort(key=lambda h: (-h["pa"], h["name"]))
    return out


def build_psu(db, player_ids, date_from=None, expected=False):
    """Our hitters in the same breakdown (January intrasquads): every game we've charted, intrasquads
    included. No plan line -- plans live on opponent reports."""
    from models import Player, SmartParkPitch, Game, GamePitch
    from analytics.profile_queries import _base_batting_query
    phands = _our_hands(db)
    try:
        pline = park_la_line(db)
    except Exception:
        db.rollback()
        pline = None
    out = []
    for pid in player_ids:
        p = db.query(Player).filter(Player.player_id == pid).first()
        if p is None:
            continue
        q = _base_batting_query(db, pid)
        if date_from is not None:
            q = q.filter(Game.game_date >= date_from)
        ps = q.order_by(Game.game_date, GamePitch.pitch_sequence).all()
        if not ps:
            continue
        loc = _rapsodo_loc(db, ps)
        ids = [x.game_pitch_id for x in ps]
        sp_by_gp = {s.game_pitch_id: s for s in db.query(SmartParkPitch).filter(SmartParkPitch.game_pitch_id.in_(ids)).all()}
        rows = pitch_rows(ps, p.bats, loc, sp_by_gp, phands, batter_is_psu=True)
        out.append({"id": pid, "name": f"{p.first_name} {p.last_name}", "bats": p.bats, "order": None, "notes": None,
                    "b": hitter_breakdown(rows, None, None, pline),
                    "expected": _expected(db, ps) if expected else None})
    return {"hitters": out, "team_setups": []}
