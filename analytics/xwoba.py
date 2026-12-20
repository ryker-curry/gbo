"""
GBO -- Expected stats: xwOBA, xBA, xSLG, xwOBAcon, xERA (Dec 18 2026, Ryker).

What it does: every measured ball in play (SmartPark exit velo + launch
angle, plus spray direction) gets the chance it turns into an out, 1B,
2B, 3B or HR. Those chances times GBO's D2 wOBA weights
(game_stats.WOBA_WEIGHTS) give an expected wOBA for that ball. Walks, HBP
and strikeouts count at their actual values, just like Statcast.

Ryker's choices (AskUserQuestion, Dec 18 2026):
  - Inputs: exit velo + launch angle + spray (pull / center / oppo, from
    the batter's side). Bunts are left out of the model and count at their
    actual result.
  - Starting point: MLB batted-ball curves from public Baseball Savant data
    (scripts/build_xwoba_prior.py -> analytics/xwoba_prior_mlb.json), moved
    to D2's level (the D2-wide 1B/2B/3B/HR/out mix on balls in play, from
    the same 2026 D2 build as the wOBA weights, analytics/d2_run_env_2026.json).
  - Gradual blend toward PSU park results: every measured ball in play from
    a game at our park (both teams batting) is added on top of the starting
    curves. Each spot on the EV/LA chart moves toward what actually happened
    there as balls pile up; PRIOR_STRENGTH is how many balls in roughly the
    same spot it takes for PSU results to count as much as the starting
    curve. No hard switch-over.
  - Shown on Hitter + Pitcher Deep Dive, the game rating (process side),
    BP summaries (xwOBAcon) and opponent scouting reports. STAFF ONLY for now.
  - Only games SmartPark tracked count toward a player's expected line
    ("SmartPark games only"), and his actual wOBA is shown for the same
    games so the two can be compared. Inside a tracked game, a ball the
    system missed counts at its actual result.

Until the MLB starting curves file exists, model() returns None and every
page hides its expected stats (nothing breaks).

Pure functions take plain values / GamePitch-like rows; the DB helpers are
at the bottom.
"""

from __future__ import annotations

import json
import math
import os
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
PRIOR_PATH = os.path.join(HERE, "xwoba_prior_mlb.json")
D2_PATH = os.path.join(HERE, "d2_run_env_2026.json")

CLASSES = ("out", "1B", "2B", "3B", "HR")
SPRAYS = ("pull", "center", "oppo")
ANY = "any"                     # spray unknown (no hand / no direction)
PULL_CUT = 15.0                 # deg from center (pull-adjusted) -> pull / oppo

# Grid (same in the build script and here)
EV_LO, EV_STEP, N_EV = 30.0, 2.0, 46      # 30-122 mph
LA_LO, LA_STEP, N_LA = -80.0, 4.0, 40     # -80..80 deg
SMOOTH_SIGMA = 1.25                       # grid cells (Gaussian, EV and LA)

PRIOR_STRENGTH = 40.0           # balls-in-a-spot for PSU results to equal the starting curve
MIN_BIP_SHOW = 10               # measured balls in play before a line is shown
MIN_BIP_CON = 5                 # for a game-level xwOBAcon (game rating, BP)


# --- small helpers ---------------------------------------------------------
def _f(v):
    return None if v is None else float(v)


def ev_bin(ev):
    return int(min(N_EV - 1, max(0, (float(ev) - EV_LO) // EV_STEP)))


def la_bin(la):
    return int(min(N_LA - 1, max(0, (float(la) - LA_LO) // LA_STEP)))


def spray_angle_from_xy(x, y):
    """GBO field coords (feet; x right of the CF line, y toward CF) ->
    spray angle in deg, + = right field. None without both."""
    x, y = _f(x), _f(y)
    if x is None or y is None or (x == 0 and y == 0):
        return None
    return math.degrees(math.atan2(x, y))


def spray_bucket(angle, bat_side):
    """Pull / center / oppo from a spray angle (+ = right field) and the
    batter's side. ANY when either is missing (switch hitter resolved
    upstream)."""
    if angle is None or bat_side not in ("R", "L"):
        return ANY
    pull_deg = -angle if bat_side == "R" else angle    # + = pulled
    if pull_deg > PULL_CUT:
        return "pull"
    if pull_deg < -PULL_CUT:
        return "oppo"
    return "center"


def outcome_class(ab_outcome):
    if ab_outcome in ("1B", "2B", "3B", "HR"):
        return ab_outcome
    return "out"


def is_bunt(p):
    return (getattr(p, "contact_quality", None) == "Bunt"
            or getattr(p, "ab_outcome", None) == "Sac Bunt")


def measured(p):
    return _f(getattr(p, "exit_velo", None)) is not None and _f(getattr(p, "launch_angle", None)) is not None


# --- smoothing -------------------------------------------------------------
def _kernel(sigma=SMOOTH_SIGMA):
    r = max(1, int(math.ceil(3 * sigma)))
    k = [math.exp(-0.5 * (i / sigma) ** 2) for i in range(-r, r + 1)]
    s = sum(k)
    return [v / s for v in k], r


def smooth(grid, sigma=SMOOTH_SIGMA):
    """grid[ev][la][class] counts -> Gaussian-smoothed copy (EV then LA).
    Edges are renormalized so balls near the chart edge aren't lost."""
    k, r = _kernel(sigma)
    nc = len(CLASSES)

    def pass_(g, along_ev):
        out = [[[0.0] * nc for _ in range(N_LA)] for _ in range(N_EV)]
        for i in range(N_EV):
            for j in range(N_LA):
                acc = [0.0] * nc
                wsum = 0.0
                for d in range(-r, r + 1):
                    ii, jj = (i + d, j) if along_ev else (i, j + d)
                    if 0 <= ii < N_EV and 0 <= jj < N_LA:
                        w = k[d + r]
                        wsum += w
                        cell = g[ii][jj]
                        for c in range(nc):
                            acc[c] += w * cell[c]
                out[i][j] = [a / wsum for a in acc] if wsum else acc
        return out

    return pass_(pass_(grid, True), False)


def empty_grid():
    return [[[0.0] * len(CLASSES) for _ in range(N_LA)] for _ in range(N_EV)]


def count_grids(balls):
    """balls: iterable of (ev, la, spray_bucket, class) -> {spray: grid}
    with ANY holding every ball."""
    grids = {s: empty_grid() for s in SPRAYS + (ANY,)}
    ci = {c: i for i, c in enumerate(CLASSES)}
    for ev, la, sp, cls in balls:
        i, j, c = ev_bin(ev), la_bin(la), ci[cls]
        grids[ANY][i][j][c] += 1
        if sp in SPRAYS:
            grids[sp][i][j][c] += 1
    return grids


# --- the model -------------------------------------------------------------
class Model:
    """probs[spray][ev_bin][la_bin] -> (p_out, p_1B, p_2B, p_3B, p_HR)."""

    def __init__(self, probs, meta):
        self.probs = probs
        self.meta = meta

    def probs_for(self, ev, la, spray=ANY):
        tab = self.probs.get(spray) or self.probs[ANY]
        return tab[ev_bin(ev)][la_bin(la)]

    def ball_values(self, ev, la, spray=ANY, weights=None):
        """-> dict(xwoba, xhit, xtb, probs) for one ball in play."""
        w = weights or woba_weights()
        p = self.probs_for(ev, la, spray)
        return {
            "xwoba": sum(p[i] * w.get(c, 0.0) for i, c in enumerate(CLASSES)),
            "xhit": 1.0 - p[0],
            "xtb": p[1] + 2 * p[2] + 3 * p[3] + 4 * p[4],
            "probs": dict(zip(CLASSES, p)),
        }


def woba_weights():
    from game_stats import WOBA_WEIGHTS
    return {"out": 0.0, **WOBA_WEIGHTS}


def d2_bip_mix(path=D2_PATH):
    """D2-wide share of non-bunt balls in play by class (2026 build).
    Errors, fielder's choices, double plays and sac flies count as outs,
    the same way Statcast scores them."""
    ev = json.load(open(path))["woba"]["events"]
    outs = sum(ev.get(k, 0) for k in ("OUT", "DP", "FC", "SF", "ROE"))
    tot = outs + sum(ev.get(k, 0) for k in ("1B", "2B", "3B", "HR"))
    return {"out": outs / tot, "1B": ev["1B"] / tot, "2B": ev["2B"] / tot,
            "3B": ev["3B"] / tot, "HR": ev["HR"] / tot}


def _normalize(v):
    s = sum(v)
    return [x / s for x in v] if s > 0 else [1.0] + [0.0] * (len(v) - 1)


def level_factors(mlb_mix, target_mix):
    return [target_mix[c] / mlb_mix[c] if mlb_mix.get(c) else 1.0 for c in CLASSES]


def build_model(prior, psu_balls=(), target_mix=None, strength=PRIOR_STRENGTH):
    """prior: the JSON written by scripts/build_xwoba_prior.py.
    psu_balls: (ev, la, spray, class) for measured, non-bunt balls in play at
    our park. target_mix: D2 class mix (None = keep MLB level)."""
    fac = level_factors(prior["meta"]["mix"], target_mix) if target_mix else [1.0] * len(CLASSES)
    psu = {s: smooth(g) for s, g in count_grids(psu_balls).items()} if psu_balls else None
    n_psu = len(psu_balls) if psu_balls else 0
    probs = {}
    for s in SPRAYS + (ANY,):
        base = prior["probs"][s]
        tab = []
        for i in range(N_EV):
            row = []
            for j in range(N_LA):
                p = _normalize([base[i][j][c] * fac[c] for c in range(len(CLASSES))])
                if psu is not None:
                    cnt = psu[s][i][j]
                    n = sum(cnt)
                    p = [(strength * p[c] + cnt[c]) / (strength + n) for c in range(len(CLASSES))]
                row.append(tuple(p))
            tab.append(row)
        probs[s] = tab
    meta = dict(prior["meta"], d2_level=bool(target_mix), psu_bip=n_psu, strength=strength)
    return Model(probs, meta)


def load_prior(path=PRIOR_PATH):
    if not os.path.exists(path):
        return None
    with open(path) as fh:
        return json.load(fh)


# --- per-PA expected values ------------------------------------------------
def _pa_groups(pitches):
    from game_stats import _group_into_plate_appearances
    pas = _group_into_plate_appearances(pitches)
    return [pa for pa in pas if pa[-1].ends_plate_appearance and pa[-1].ab_outcome != "No Result"]


def _ball_spray(p, hands):
    ang = spray_angle_from_xy(getattr(p, "batted_ball_x", None), getattr(p, "batted_ball_y", None))
    return spray_bucket(ang, (hands or {}).get(getattr(p, "game_pitch_id", None)))


def expected_line(pitches, model, hands=None, weights=None):
    """Expected + actual line over the completed PAs in `pitches`.

    Conventions match game_stats.compute_batting_line: wOBA denominator =
    AB + BB + SF + HBP (IBB and sac bunts left out). Returns None when the
    model isn't loaded. Keys: pa, bip, measured_bip, xwoba, woba, xba, avg,
    xslg, slg, xwobacon, wobacon, ab, enough (measured_bip >= MIN_BIP_SHOW).
    """
    if model is None:
        return None
    from game_stats import K_OUTCOMES
    w = weights or woba_weights()
    pa_n = ab = den = 0
    xnum = anum = 0.0
    xh = ah = 0.0
    xtb = atb = 0.0
    bip = mbip = 0
    xcon = acon = 0.0
    tb_of = {"1B": 1, "2B": 2, "3B": 3, "HR": 4}
    for pa in _pa_groups(pitches):
        e = pa[-1]
        o = e.ab_outcome
        pa_n += 1
        if o in ("IBB", "Sac Bunt"):
            continue
        if o == "BB":
            den += 1
            xnum += w["uBB"]
            anum += w["uBB"]
            continue
        if o == "HBP":
            den += 1
            xnum += w["HBP"]
            anum += w["HBP"]
            continue
        den += 1
        is_ab = o != "Sac Fly"
        ab += is_ab
        act_w = w.get(o, 0.0) if o in tb_of else 0.0
        act_h = 1.0 if o in tb_of else 0.0
        act_tb = tb_of.get(o, 0)
        anum += act_w
        ah += act_h * is_ab
        atb += act_tb * is_ab
        in_play = e.pitch_outcome == "In Play" and o not in K_OUTCOMES
        if not in_play:                      # K or a non-BIP ending (e.g. CI) -- actual
            xnum += act_w
            xh += act_h * is_ab
            xtb += act_tb * is_ab
            continue
        bip += 1
        acon += act_w
        if measured(e) and not is_bunt(e):
            v = model.ball_values(_f(e.exit_velo), _f(e.launch_angle), _ball_spray(e, hands), w)
            mbip += 1
            xnum += v["xwoba"]
            xcon += v["xwoba"]
            xh += v["xhit"] * is_ab
            xtb += v["xtb"] * is_ab
        else:                                # missed by tracking / bunt -- actual
            xnum += act_w
            xcon += act_w
            xh += act_h * is_ab
            xtb += act_tb * is_ab
    r = lambda a, b: round(a / b, 3) if b else None
    return {
        "pa": pa_n, "ab": ab, "bip": bip, "measured_bip": mbip,
        "xwoba": r(xnum, den), "woba": r(anum, den),
        "xba": r(xh, ab), "avg": r(ah, ab),
        "xslg": r(xtb, ab), "slg": r(atb, ab),
        "xwobacon": r(xcon, bip), "wobacon": r(acon, bip),
        "enough": mbip >= MIN_BIP_SHOW,
    }


def xwobacon(balls, model, weights=None):
    """balls: (ev, la, spray) for measured, non-bunt balls in play -> mean
    expected wOBA on contact, or None."""
    if model is None:
        return None
    vals = [model.ball_values(ev, la, sp, weights)["xwoba"] for ev, la, sp in balls
            if ev is not None and la is not None]
    return sum(vals) / len(vals) if vals else None


# --- xERA ------------------------------------------------------------------
def league_constants():
    """D2 league ERA (analytics.league_baselines, 2026 D2), runs per 9 from
    the run-environment build (runs per inning x 9), so ER/R = ERA / RA9;
    league wOBA and scale from the same build as the wOBA weights."""
    from analytics import league_baselines
    env = json.load(open(D2_PATH))
    era = float(league_baselines.pitching("era"))
    ra9 = float(env["meta"]["runs_per_inning_all"]) * 9
    return {"lg_era": era, "lg_ra9": ra9, "er_share": min(1.0, era / ra9),
            "lg_woba": env["woba"]["lg_woba"], "scale": env["woba"]["scale"]}


def xera(xwoba_allowed, bf, ip, lc=None):
    """xERA = league ERA + runs above average from xwOBA allowed, per 9 IP
    at his own batters-per-inning, times D2's earned share of runs:
        lgERA + (xwOBA - lg wOBA) / scale * (BF / IP) * 9 * ER/R
    None without the inputs."""
    if xwoba_allowed is None or not bf or not ip:
        return None
    lc = lc or league_constants()
    return round(lc["lg_era"] + (xwoba_allowed - lc["lg_woba"]) / lc["scale"] * (bf / ip) * 9 * lc["er_share"], 2)


# --- DB --------------------------------------------------------------------
def home_park_balls(db):
    """(ev, la, spray, class) for every measured, non-bunt ball in play at
    our park (both teams batting) -- SmartPark is only at our park, so any
    measured game ball is a home ball."""
    from models import GamePitch
    from game_stats import get_batter_hands
    rows = (db.query(GamePitch)
            .filter(GamePitch.pitch_outcome == "In Play", GamePitch.exit_velo.isnot(None),
                    GamePitch.launch_angle.isnot(None), GamePitch.ends_plate_appearance.is_(True))
            .all())
    rows = [p for p in rows if not is_bunt(p) and p.ab_outcome not in (None, "No Result")]
    hands = get_batter_hands(db, rows) if rows else {}
    return [(float(p.exit_velo), float(p.launch_angle), _ball_spray(p, hands), outcome_class(p.ab_outcome))
            for p in rows]


def _model_uncached(db):
    prior = load_prior()
    if prior is None:
        return None
    try:
        balls = home_park_balls(db)
    except Exception:  # pragma: no cover -- DB hiccup: fall back to the starting curves
        balls = []
    return build_model(prior, balls, target_mix=d2_bip_mix())


try:
    from gbo_cache import cached as _cached
    model = _cached("xwoba_model", tables={"game_pitches"})(_model_uncached)
except Exception:  # pragma: no cover
    model = _model_uncached


def tracked_game_ids(pitches):
    return {p.game_id for p in pitches if p.pitch_outcome == "In Play" and measured(p)}


def player_line(db, pitches, side=None):
    """Expected line for one player's pitches (already filtered to him and
    the page's window), over SmartPark-tracked games only. For a pitcher
    (side='pitcher') adds bf / ip / xera."""
    m = model(db)
    if m is None:
        return None
    games = tracked_game_ids(pitches)
    ps = [p for p in pitches if p.game_id in games]
    if not ps:
        return {"enough": False, "measured_bip": 0, "games": 0}
    from game_stats import get_batter_hands
    line = expected_line(ps, m, get_batter_hands(db, ps))
    line["games"] = len(games)
    if side == "pitcher":
        from game_stats import compute_pitching_line
        pl = compute_pitching_line(ps)
        bf, ip = pl.get("Batters Faced"), pl.get("IP (decimal)")
        line.update(bf=bf, ip=ip, xera=xera(line["xwoba"], bf, ip))
    line["model"] = {"psu_bip": m.meta.get("psu_bip", 0), "seasons": m.meta.get("seasons")}
    return line
