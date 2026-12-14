"""
GBO -- Daily BP score (Dec 10 2026, Ryker).

Each hitter gets a focus for the day (set by a coach: "let it get deep and go
the other way", "elevate", ...). After BP, his SmartPark BP swings are scored
on the metrics that focus is built from, against HIS OWN BP baseline:

    metric score = 50 + 15 x z     (clipped 0-100; 50 = his normal BP)
    z            = (today - his average) / his spread, flipped for lower-is-better
    focus score  = weighted average of the focus's metric scores

Baseline = his last BASELINE_SESSIONS BP days before today of the SAME BP type
(machine / coach throwing / live arm -- Ryker, Dec 10 2026; the caller filters). Until he has
MIN_HISTORY days, the baseline is the whole team's BP days instead (labeled).
A day needs MIN_BALLS batted balls to be scored, and each metric has its own
minimum (e.g. 3 outer-third pitches) or it's left out.

Focuses are data (bp_focuses table): a list of {"key", "weight"} from METRICS
below, so a coach can build any focus from the metric library. Built-ins are
seeded by migrations/migrate_bp_score.py from BUILT_IN_FOCUSES.

Pure logic -- swings are plain dicts (see swing_dict), no DB or Shiny here.
"""
from math import sqrt
from statistics import mean, pstdev

from analytics import bat_speed as _bs
from strike_zone import ZONE_HALF_WIDTH

HARD_EV = 95.0               # same hard-hit line the rest of GBO uses
SPRAY_EDGE = 15.0            # deg either side of straightaway = "center"
OUTER_X = ZONE_HALF_WIDTH / 3  # outer third starts 1/3 of the half-plate out from the middle
BP_TYPES = {"Machine": "Machine", "Coach": "Coach throwing", "Live": "Live arm"}
MIN_BALLS = 8
MIN_HISTORY = 3
BASELINE_SESSIONS = 10
Z_SCALE = 15.0


def swing_dict(s):
    """BPSwing row (or anything with the same attributes) -> plain dict."""
    g = lambda k: getattr(s, k, None)
    return {"side": (g("batter_side") or "").upper()[:1] or None, "ev": g("exit_speed"), "la": g("launch_angle"),
            "dir": g("direction"), "px": g("plate_x_ft"), "pz": g("plate_z_ft"), "dist": g("distance"),
            "rel": g("rel_speed"), "zone": g("zone_speed"), "bat": g("bat_speed"), "aa": g("attack_angle"),
            "round": g("round_no"), "call": g("pitch_call")}


# ------------------------------------------------------------------ building blocks
def _batted(sw):
    return [s for s in sw if s.get("ev") is not None]


def pull_angle(s):
    """Spray angle with + = his pull side (None without side or direction)."""
    if s.get("dir") is None or s.get("side") not in ("R", "L"):
        return None
    return -s["dir"] if s["side"] == "R" else s["dir"]


def spray(s):
    a = pull_angle(s)
    if a is None or abs(a) > 45:          # foul or unknown
        return None
    return "pull" if a > SPRAY_EDGE else ("oppo" if a < -SPRAY_EDGE else "center")


def outer_third(s):
    """Pitch on the outer third (away from him), catcher's view x: + = 1B side."""
    if s.get("px") is None or s.get("side") not in ("R", "L"):
        return None
    away = s["px"] if s["side"] == "R" else -s["px"]
    return away > OUTER_X


def _share(sw, base, hit):
    pool = [s for s in sw if base(s)]
    return (100.0 * sum(1 for s in pool if hit(s)) / len(pool), len(pool)) if pool else (None, 0)


def _pctile(vals, p):
    v = sorted(vals)
    if not v:
        return None
    k = (len(v) - 1) * p
    f, c = int(k), min(int(k) + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


def _fair(s):
    return spray(s) is not None


def _m_bat_speed(sw):
    meas = [s["bat"] for s in sw if s.get("bat")]
    if len(meas) >= 3:
        return mean(meas), len(meas)
    balls = []
    for s in _batted(sw):
        v = s["zone"] if s.get("zone") else (s["rel"] * _bs.PLATE_FACTOR if s.get("rel") else None)
        if v:
            balls.append((s["ev"], v, None))
    r = _bs.summarize(balls)
    return r["est"], r["n_bip"]


def _sd(vals):
    return (pstdev(vals), len(vals)) if len(vals) >= 2 else (None, len(vals))


# key -> label, unit, higher_is_better, min count, spread floor (for z), function(swings) -> (value, n)
METRICS = {
    "oppo_pct": ("Oppo %", "%", True, 5, 5.0,
                 lambda sw: _share(_batted(sw), _fair, lambda s: spray(s) == "oppo")),
    "oppo_hard_pct": ("Oppo hard-hit %", "%", True, 5, 4.0,
                      lambda sw: _share(_batted(sw), _fair, lambda s: spray(s) == "oppo" and s["ev"] >= HARD_EV)),
    "outer_not_pulled_pct": ("Outer pitches: center/oppo %", "%", True, 3, 8.0,
                             lambda sw: _share(_batted(sw), lambda s: _fair(s) and outer_third(s), lambda s: spray(s) != "pull")),
    "center_pct": ("Center %", "%", True, 5, 5.0,
                   lambda sw: _share(_batted(sw), _fair, lambda s: spray(s) == "center")),
    "center_hard_pct": ("Center hard-hit %", "%", True, 5, 4.0,
                        lambda sw: _share(_batted(sw), _fair, lambda s: spray(s) == "center" and s["ev"] >= HARD_EV)),
    "pull_air_pct": ("Pull-side air %", "%", True, 5, 4.0,
                     lambda sw: _share(_batted(sw), _fair, lambda s: spray(s) == "pull" and (s.get("la") or -99) >= 10)),
    "sweet_spot_pct": ("Sweet spot % (8-32 deg)", "%", True, 5, 5.0,
                       lambda sw: _share(_batted(sw), lambda s: s.get("la") is not None, lambda s: 8 <= s["la"] <= 32)),
    "line_drive_pct": ("Line drive % (10-25 deg)", "%", True, 5, 5.0,
                       lambda sw: _share(_batted(sw), lambda s: s.get("la") is not None, lambda s: 10 <= s["la"] <= 25)),
    "gb_pct": ("Ground ball % (under 10 deg)", "%", False, 5, 5.0,
               lambda sw: _share(_batted(sw), lambda s: s.get("la") is not None, lambda s: s["la"] < 10)),
    "la_sd": ("Launch angle spread", "deg", False, 5, 2.0,
              lambda sw: _sd([s["la"] for s in _batted(sw) if s.get("la") is not None])),
    "hard_hit_pct": ("Hard-hit % (95+)", "%", True, 5, 5.0,
                     lambda sw: _share(_batted(sw), lambda s: True, lambda s: s["ev"] >= HARD_EV)),
    "barrel_pct": ("Barrel-type % (95+, 10-35 deg)", "%", True, 5, 4.0,
                   lambda sw: _share(_batted(sw), lambda s: s.get("la") is not None,
                                     lambda s: s["ev"] >= HARD_EV and 10 <= s["la"] <= 35)),
    "ev90": ("Exit velo, 90th pct", "mph", True, 5, 1.5,
             lambda sw: (_pctile([s["ev"] for s in _batted(sw)], 0.9), len(_batted(sw)))),
    "avg_ev": ("Avg exit velo", "mph", True, 5, 1.5,
               lambda sw: (mean([s["ev"] for s in _batted(sw)]) if _batted(sw) else None, len(_batted(sw)))),
    "ev_sd": ("Exit velo spread", "mph", False, 5, 1.5,
              lambda sw: _sd([s["ev"] for s in _batted(sw)])),
    "bat_speed": ("Bat speed (measured, else estimated)", "mph", True, 5, 1.0, _m_bat_speed),
    "attack_sd": ("Attack angle spread (Blast)", "deg", False, 5, 1.5,
                  lambda sw: _sd([s["aa"] for s in sw if s.get("aa") is not None])),
}

BUILT_IN_FOCUSES = [
    ("Deep / other way", "Let the ball get deep and drive it the other way.",
     [("oppo_pct", 1), ("oppo_hard_pct", 1), ("outer_not_pulled_pct", 1)]),
    ("Middle of the field", "Stay through the middle with hard contact.", [("center_pct", 1), ("center_hard_pct", 1)]),
    ("Elevate / launch angle", "Get the ball in the air in the sweet spot, fewer ground balls.",
     [("sweet_spot_pct", 1), ("gb_pct", 1), ("la_sd", 1)]),
    ("Hard contact / damage", "Hit it hard: hard-hit rate, top-end exit velo, barrels.",
     [("hard_hit_pct", 1), ("ev90", 1), ("barrel_pct", 1)]),
    ("Line drives", "Flat, hard line drives.", [("line_drive_pct", 1), ("avg_ev", 1)]),
    ("Pull-side power", "Turn on it and lift it to the pull side.", [("pull_air_pct", 1), ("ev90", 1), ("hard_hit_pct", 1)]),
    ("Consistency", "Repeat the same swing: tight exit velo and launch angle.",
     [("ev_sd", 1), ("la_sd", 1), ("sweet_spot_pct", 1)]),
    ("Bat speed", "Swing fast (Blast bat speed when available, else estimated).", [("bat_speed", 1), ("ev90", 1)]),
    ("Swing path (Blast)", "Repeat his attack angle (needs Blast sensors).", [("attack_sd", 1), ("sweet_spot_pct", 1)]),
]


# ------------------------------------------------------------------ scoring
def session_metrics(swings, keys=None):
    """{key: value or None} for one hitter's day (None when below that metric's minimum)."""
    out = {}
    for k in (keys or METRICS):
        label, unit, hib, need, floor, fn = METRICS[k]
        v, n = fn(swings)
        out[k] = round(v, 1) if v is not None and n >= need else None
    return out


def metric_score(key, value, baseline_values):
    """0-100 vs a list of past values for this metric. None without 2+ past values."""
    if value is None:
        return None
    past = [v for v in baseline_values if v is not None]
    if len(past) < 2:
        return None
    _, _, hib, _, floor, _ = METRICS[key]
    sd = max(pstdev(past), floor)
    z = (value - mean(past)) / sd
    if not hib:
        z = -z
    return int(round(min(100, max(0, 50 + Z_SCALE * z))))


def score_day(swings, focus_metrics, his_history, team_history=None):
    """swings: today's swing dicts. focus_metrics: [{"key","weight"}].
    his_history: [{key: value}] from his previous BP days (most recent last).
    team_history: [{key: value}] from every hitter's BP days (fallback baseline).
    -> {'score', 'baseline', 'balls', 'metrics': [{key,label,unit,value,base,score,weight}], 'reason'}"""
    batted = len(_batted(swings))
    keys = [m["key"] for m in focus_metrics if m.get("key") in METRICS]
    today = session_metrics(swings, keys)
    hist = [h for h in his_history if h][-BASELINE_SESSIONS:]
    use_his = len(hist) >= MIN_HISTORY
    base_rows = hist if use_his else (team_history or [])
    rows, tot, wsum = [], 0.0, 0.0
    for m in focus_metrics:
        k = m.get("key")
        if k not in METRICS:
            continue
        w = float(m["weight"]) if m.get("weight") is not None else 1.0   # 0 = switched off, not "missing"
        past = [b.get(k) for b in base_rows if b.get(k) is not None]
        sc = metric_score(k, today.get(k), past) if batted >= MIN_BALLS else None
        label, unit = METRICS[k][0], METRICS[k][1]
        rows.append({"key": k, "label": label, "unit": unit, "value": today.get(k),
                     "base": round(mean(past), 1) if past else None, "score": sc, "weight": w,
                     "higher_better": METRICS[k][2]})
        if sc is not None:
            tot += sc * w
            wsum += w
    reason = None
    if batted < MIN_BALLS:
        reason = f"Needs {MIN_BALLS}+ batted balls to score (has {batted})."
    elif wsum == 0:
        reason = "Not enough baseline yet for this focus's numbers."
    return {"score": int(round(tot / wsum)) if wsum else None,
            "baseline": "his own" if use_his else "team (until he has 3 BP days)", "baseline_his": use_his,
            "balls": batted, "metrics": rows, "reason": reason}


def ev_by_round(swings):
    """[(round, avg EV, n)] when the file has rounds -- does he fade late?"""
    by = {}
    for s in _batted(swings):
        if s.get("round") is not None:
            by.setdefault(s["round"], []).append(s["ev"])
    return [(r, round(mean(v), 1), len(v)) for r, v in sorted(by.items())]
