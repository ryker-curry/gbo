"""
GBO -- Game Rating: process vs. result, 1.0-5.0 stars (Dec 2026, Ryker).

Inspired by the Brewers' post-outing report (fire / snowflake). Every
outing gets two ratings: PROCESS (what the player controlled) and RESULT
(what happened). Built and tuned on the fall 2026 prototype
("Game ratings prototype (Fall 2026)" Sheet, rules v3); spec doc
"Game rating: process vs. result".

Choices (AskUserQuestion, Dec 14-15 2026):
  - 1-5 with one decimal, shown as partly filled stars (3.3 = three stars
    and a third of the fourth). Percentile cutoffs 0/10/30/70/90% ->
    1/2/3/4/5, smooth in between; 3.5 = median day.
  - Pools: starts vs. relief rated separately; hitters one pool; same
    season only (fall and spring never mixed).
  - Game type: every input and the result is first compared within its
    game type (intrasquad vs. outside game), so a JUCO lineup doesn't
    inflate ratings. Spring: may become an opponent-strength adjustment.
  - Sample size: a short outing is pulled toward the middle,
    w = sqrt(min(1, n / full)); full = 30 pitches / 8 BF (pitchers),
    15 pitches / 4 PA (hitters).
  - Tags (STAFF ONLY): Earned / Unlucky / Lucky / Needs work, split at 3.5.
    Guardrail: 75%+ hard contact on 4+ balls in play can't be Unlucky
    (tag -> Needs work, ratings unchanged).
  - Pitcher process inputs (weight): Strike % (1), CSW % (1), Command =
    average miss in inches from the edge of the called zone cell (1),
    Stuff = fastball velo vs. his own season average (1; stand-in until a
    SmartPark Stuff+ is wired in -- see stuff_value()), Hard contact %
    allowed (2). Result = run value saved per batter faced.
  - Hitter process inputs (equal): Decision % (swing at strikes, take
    balls), Zone contact %, Whiff % (5+ swings), Hard contact % (2+ BIP).
    Needs 2+ inputs. Result = run value per PA.

PLUGGABLE INPUTS -- each comes from one helper, so spring swaps are local:
  - hard contact: batted_ball.is_hard_hit() (SmartPark 95+ mph when
    measured, the charter's Barreled/Solid call otherwise), plus a line
    drive with no contact grade counting hard (fall prototype rule).
  - in-zone / location: strike_zone.is_in_zone on tracked locations only
    (Rapsodo / SmartPark), same as Zone Whiff %.
  - stuff: fastball velo from SmartPark rel_speed, else Rapsodo.
  - contact quality (Dec 18 2026, Ryker): once SmartPark measures the
    outing's balls in play, the hard-contact input becomes xwOBA on contact
    (xwOBAcon, analytics/xwoba.py) -- every ball graded by its exit velo,
    launch angle and direction instead of a 95 mph yes/no. Same slot and
    weight (2 for pitchers, 1 for hitters); outings with xwOBAcon are ranked
    against other outings with xwOBAcon, the rest keep hard contact %. The
    75% hard-contact guardrail is unchanged.

Pure functions below take plain dicts; season_ratings() does the DB work
and is cached.
"""

from collections import defaultdict
from statistics import mean
import math

import batted_ball
import strike_zone
from pitch_type_config import FASTBALL_TYPES

VERSION = "v3"

# --- rules ---------------------------------------------------------------
CUTS = ((0.0, 1.0), (0.10, 2.0), (0.30, 3.0), (0.70, 4.0), (0.90, 5.0))
TAG_SPLIT = 3.5
MIN_PITCHES_PITCHER = 15
MIN_PA_HITTER = 3
FULL_PITCHES_PITCHER, FULL_BF = 30, 8
FULL_PITCHES_HITTER, FULL_PA = 15, 4
MIN_MISS_PITCHES = 8
MIN_FB_VELO = 3
MIN_BIP_PITCHER = 3
MIN_LOC_HITTER = 8
MIN_ZONE_SWINGS = 3
MIN_SWINGS_WHIFF = 5
MIN_BIP_HITTER = 2
MIN_INPUTS = 2
GUARD_HARD, GUARD_BIP = 0.75, 4

PITCHER_INPUTS = (("strike", 1, True), ("csw", 1, True), ("miss", 1, False), ("stuff", 1, True), ("hard", 2, False))
HITTER_INPUTS = (("decision", 1, True), ("zone_contact", 1, True), ("whiff", 1, False), ("hard", 1, True))

SWINGS = {"Swing and Miss", "Foul", "In Play"}
NOT_STRIKES = {"Ball", "HBP"}
CSW = {"Called Strike", "Swing and Miss"}
TAGS = ("Earned", "Unlucky", "Lucky", "Needs work")
TRACKED = getattr(strike_zone, "TRACKED_LOCATION_SOURCES", {"rapsodo", "smartpark"})


# --- small helpers -------------------------------------------------------
def prank(vals):
    """SQL-style percent_rank: (rank-1)/(n-1), ties share the lowest rank."""
    s = sorted(vals)
    n = len(s)
    first = {}
    for i, v in enumerate(s):
        first.setdefault(v, i)
    return [0.5 if n == 1 else first[v] / (n - 1) for v in vals]


def rating_from_pct(p):
    """Percentile 0-1 -> rating 1.0-5.0 (one decimal) on the fixed cutoffs."""
    p = max(0.0, min(1.0, p))
    for (p0, r0), (p1, r1) in zip(CUTS, CUTS[1:]):
        if p < p1:
            return round(r0 + (p - p0) / (p1 - p0) * (r1 - r0), 1)
    return 5.0


def shrink(p, n, full):
    """Pull a percentile toward 0.5 for small samples."""
    w = math.sqrt(min(1.0, n / full)) if full else 1.0
    return 0.5 + (p - 0.5) * w


def tag_for(process, result):
    if process is None or result is None:
        return None
    if process >= TAG_SPLIT and result >= TAG_SPLIT:
        return "Earned"
    if process >= TAG_SPLIT:
        return "Unlucky"
    if result >= TAG_SPLIT:
        return "Lucky"
    return "Needs work"


def _f(v):
    return None if v is None else float(v)


def pitcher_of(p):
    return p.opponent_our_player_id if p.is_our_team_batting else p.our_player_id


def batter_of(p):
    return p.our_player_id if p.is_our_team_batting else p.opponent_our_player_id


def is_hard(p):
    """Hard contact on a ball in play (pluggable: SmartPark EV when measured)."""
    if batted_ball.is_hard_hit(p):
        return True
    return (not batted_ball.has_contact_grade(p)) and (getattr(p, "batted_ball_type", None) == "Line Drive")


def tracked_location(p):
    x, z = _f(getattr(p, "actual_plate_x", None)), _f(getattr(p, "actual_plate_z", None))
    if x is None or z is None:
        return None
    if (getattr(p, "location_source", None) or "") not in TRACKED:
        return None
    return x, z


def miss_inches(p):
    """Distance (in) from the tracked location to the edge of the called
    zone cell (0 when inside it). None when there is no call or location."""
    loc = tracked_location(p)
    ix, iz = _f(getattr(p, "intended_plate_x", None)), _f(getattr(p, "intended_plate_z", None))
    if loc is None or ix is None or iz is None or getattr(p, "intended_zone", None) == 0:
        return None
    hw, hh = strike_zone._CODE_COL_WIDTH / 2.0, strike_zone._CODE_ROW_HEIGHT / 2.0
    dx = max(abs(loc[0] - ix) - hw, 0.0)
    dz = max(abs(loc[1] - iz) - hh, 0.0)
    return 12.0 * math.hypot(dx, dz)


# --- outing metrics (pure) -----------------------------------------------
def _xcon(bip, ball_x, min_n):
    """Mean xwOBA on contact over this outing's measured balls in play
    (ball_x: {game_pitch_id: expected wOBA}), or None under min_n."""
    if not ball_x:
        return None
    vals = [ball_x[p.game_pitch_id] for p in bip if getattr(p, "game_pitch_id", None) in ball_x]
    return sum(vals) / len(vals) if len(vals) >= min_n else None


def pitcher_outing_metrics(pitches, fb_velos, season_fb_avg, role, game_type, ball_x=None):
    """pitches: GamePitch-like rows for one pitcher in one game.
    fb_velos: fastball velos for this outing; season_fb_avg: his season avg.
    ball_x: {game_pitch_id: xwOBA} for measured balls in play (optional)."""
    n = len(pitches)
    bf = sum(1 for p in pitches if p.ends_plate_appearance)
    bip = [p for p in pitches if p.pitch_outcome == "In Play"]
    misses = [m for m in (miss_inches(p) for p in pitches) if m is not None]
    rv = sum(_f(p.run_value) or 0.0 for p in pitches)
    return {
        "role": role, "game_type": game_type, "pitches": n, "bf": bf, "bip": len(bip),
        "strike": sum(1 for p in pitches if p.pitch_outcome not in NOT_STRIKES) / n if n else None,
        "csw": sum(1 for p in pitches if p.pitch_outcome in CSW) / n if n else None,
        "miss": mean(misses) if len(misses) >= MIN_MISS_PITCHES else None,
        "stuff": (mean(fb_velos) - season_fb_avg) if (len(fb_velos) >= MIN_FB_VELO and season_fb_avg) else None,
        "hard": sum(1 for p in bip if is_hard(p)) / len(bip) if len(bip) >= MIN_BIP_PITCHER else None,
        "xcon": _xcon(bip, ball_x, MIN_BIP_PITCHER),
        "rv": (-rv / bf) if bf else None,
    }


def hitter_game_metrics(pitches, game_type, ball_x=None):
    n = len(pitches)
    pa = sum(1 for p in pitches if p.ends_plate_appearance)
    located = [(p, strike_zone.is_in_zone(*tracked_location(p))) for p in pitches if tracked_location(p)]
    good = sum(1 for p, z in located if (z and p.pitch_outcome in SWINGS) or (not z and p.pitch_outcome not in SWINGS))
    outside = [p for p, z in located if not z]
    zone_sw = [p for p, z in located if z and p.pitch_outcome in SWINGS]
    swings = [p for p in pitches if p.pitch_outcome in SWINGS]
    bip = [p for p in pitches if p.pitch_outcome == "In Play"]
    rv = sum(_f(p.run_value) or 0.0 for p in pitches)
    return {
        "role": "H", "game_type": game_type, "pitches": n, "pa": pa,
        "decision": good / len(located) if len(located) >= MIN_LOC_HITTER else None,
        "chase": (sum(1 for p in outside if p.pitch_outcome in SWINGS) / len(outside))
                 if len(located) >= MIN_LOC_HITTER and outside else None,
        "zone_contact": (sum(1 for p in zone_sw if p.pitch_outcome != "Swing and Miss") / len(zone_sw))
                        if len(zone_sw) >= MIN_ZONE_SWINGS else None,
        "whiff": (sum(1 for p in swings if p.pitch_outcome == "Swing and Miss") / len(swings))
                 if len(swings) >= MIN_SWINGS_WHIFF else None,
        "hard": sum(1 for p in bip if is_hard(p)) / len(bip) if len(bip) >= MIN_BIP_HITTER else None,
        "xcon": _xcon(bip, ball_x, MIN_BIP_HITTER),
        "rv": (rv / pa) if pa else None,
    }


# --- rating (pure) -------------------------------------------------------
def _game_type_adjust(rows, key):
    by = defaultdict(list)
    for r in rows:
        if r.get(key) is not None:
            by[r["game_type"]].append(r[key])
    m = {k: mean(v) for k, v in by.items()}
    for r in rows:
        r[key + "_adj"] = None if r.get(key) is None else r[key] - m[r["game_type"]]


def _pct_in_pool(rows, key, higher_better):
    pools = defaultdict(list)
    for r in rows:
        if r.get(key + "_adj") is not None:
            pools[r["role"]].append(r)
    for pool in pools.values():
        vals = [r[key + "_adj"] if higher_better else -r[key + "_adj"] for r in pool]
        for r, p in zip(pool, prank(vals)):
            r["p_" + key] = p


def rate(rows, inputs, n_key, full_n, res_key, full_res):
    """Adds process, result, tag, n_inputs to each row (in place); returns rows."""
    for key, _w, _hb in inputs:
        _game_type_adjust(rows, key)
    _game_type_adjust(rows, "rv")
    for key, _w, hb in inputs:
        _pct_in_pool(rows, key, hb)
    _pct_in_pool(rows, "rv", True)
    # Dec 18 2026: xwOBAcon takes the hard-contact slot where SmartPark measured
    # the outing (ranked only against other measured outings).
    hard_hb = next((hb for k, _w, hb in inputs if k == "hard"), None)
    if hard_hb is not None:
        _game_type_adjust(rows, "xcon")
        _pct_in_pool(rows, "xcon", hard_hb)
        for r in rows:
            if r.get("p_xcon") is not None:
                r["p_hard"] = r["p_xcon"]
                r["contact_src"] = "xcon"
    for r in rows:
        got = [(r["p_" + k], w) for k, w, _ in inputs if r.get("p_" + k) is not None]
        r["n_inputs"] = len(got)
        # rounded so exact ties tie (float noise would otherwise break them arbitrarily)
        r["comp"] = round(sum(p * w for p, w in got) / sum(w for _, w in got), 9) if len(got) >= MIN_INPUTS else None
    pools = defaultdict(list)
    for r in rows:
        pools[r["role"]].append(r)
    for pool in pools.values():
        rated = [r for r in pool if r["comp"] is not None]
        for r, p in zip(rated, prank([r["comp"] for r in rated])):
            r["process"] = rating_from_pct(shrink(p, r[n_key], full_n))
    for r in rows:
        r.setdefault("process", None)
        r["result"] = rating_from_pct(shrink(r["p_rv"], r[res_key], full_res)) if r.get("p_rv") is not None else None
        r["tag"] = tag_for(r["process"], r["result"])
        r["guardrail"] = False
    return rows


def rate_pitchers(rows):
    rate(rows, PITCHER_INPUTS, "pitches", FULL_PITCHES_PITCHER, "bf", FULL_BF)
    for r in rows:
        if (r["tag"] == "Unlucky" and r["bip"] >= GUARD_BIP and r.get("hard") is not None
                and r["hard"] >= GUARD_HARD):
            r["tag"], r["guardrail"] = "Needs work", True
    return rows


def rate_hitters(rows):
    return rate(rows, HITTER_INPUTS, "pitches", FULL_PITCHES_HITTER, "pa", FULL_PA)


# --- season build (pure over rows) ---------------------------------------
def build_season(pitches, games, fb_velo_by_gp, ball_x=None):
    """pitches: every GamePitch of the season's games (pitch events only).
    games: {game_id: Game}. fb_velo_by_gp: {game_pitch_id: velo} for fastballs.
    ball_x: {game_pitch_id: xwOBA} for SmartPark-measured balls in play.
    -> {"pitchers": {(game_id, pid): row}, "hitters": {(game_id, pid): row}}"""
    pitches = [p for p in pitches if getattr(p, "is_pitch", True) is not False]
    pitches.sort(key=lambda p: (p.game_id, p.pitch_sequence or 0))
    starters = {}
    for p in pitches:
        pid = pitcher_of(p)
        if pid is not None:
            starters.setdefault((p.game_id, bool(p.is_our_team_batting)), pid)
    starter_set = {(g, pid) for (g, _side), pid in starters.items()}

    by_pitcher, by_batter = defaultdict(list), defaultdict(list)
    for p in pitches:
        if pitcher_of(p) is not None:
            by_pitcher[(p.game_id, pitcher_of(p))].append(p)
        if batter_of(p) is not None:
            by_batter[(p.game_id, batter_of(p))].append(p)

    season_velos = defaultdict(list)
    for (gid, pid), ps in by_pitcher.items():
        season_velos[pid] += [fb_velo_by_gp[p.game_pitch_id] for p in ps if p.game_pitch_id in fb_velo_by_gp]
    season_avg = {pid: mean(v) for pid, v in season_velos.items() if v}

    def gtype(gid):
        g = games.get(gid)
        return "Intrasquad" if (g is not None and g.is_intrasquad) else "Outside"

    prow = []
    for (gid, pid), ps in by_pitcher.items():
        if len(ps) < MIN_PITCHES_PITCHER:
            continue
        velos = [fb_velo_by_gp[p.game_pitch_id] for p in ps if p.game_pitch_id in fb_velo_by_gp]
        role = "SP" if (gid, pid) in starter_set else "RP"
        r = pitcher_outing_metrics(ps, velos, season_avg.get(pid), role, gtype(gid), ball_x)
        if r["bf"]:
            r.update(game_id=gid, player_id=pid)
            prow.append(r)
    hrow = []
    for (gid, pid), ps in by_batter.items():
        r = hitter_game_metrics(ps, gtype(gid), ball_x)
        if r["pa"] >= MIN_PA_HITTER:
            r.update(game_id=gid, player_id=pid)
            hrow.append(r)
    rate_pitchers(prow)
    rate_hitters(hrow)
    return {"pitchers": {(r["game_id"], r["player_id"]): r for r in prow},
            "hitters": {(r["game_id"], r["player_id"]): r for r in hrow},
            "version": VERSION}


# --- DB ------------------------------------------------------------------
def _season_ratings_uncached(db, season_id):
    from models import Game, GamePitch, PitchType, RapsodoPitch
    games = {g.game_id: g for g in db.query(Game).filter(Game.season_id == season_id).all()}
    if not games:
        return {"pitchers": {}, "hitters": {}, "version": VERSION}
    gids = list(games)
    pitches = db.query(GamePitch).filter(GamePitch.game_id.in_(gids)).all()
    fb_ids = {pt.pitch_type_id for pt in db.query(PitchType).all() if pt.type_name in FASTBALL_TYPES}
    fb_gp = {p.game_pitch_id for p in pitches if p.pitch_type_id in fb_ids}
    velo = {}
    try:
        from models import SmartParkPitch as SmartparkPitch
        for gp_id, v in (db.query(SmartparkPitch.game_pitch_id, SmartparkPitch.rel_speed)
                         .filter(SmartparkPitch.game_id.in_(gids), SmartparkPitch.game_pitch_id.isnot(None),
                                 SmartparkPitch.rel_speed.isnot(None)).all()):
            if gp_id in fb_gp:
                velo[gp_id] = float(v)
    except ImportError:
        pass
    if fb_gp:
        for gp_id, v in (db.query(RapsodoPitch.game_pitch_id, RapsodoPitch.velocity)
                         .filter(RapsodoPitch.game_pitch_id.in_(list(fb_gp)), RapsodoPitch.velocity.isnot(None)).all()):
            velo.setdefault(gp_id, float(v))
    return build_season(pitches, games, velo, _ball_xwoba(db, pitches))


def _ball_xwoba(db, pitches):
    """{game_pitch_id: expected wOBA} for measured, non-bunt balls in play,
    or {} when the xwOBA model isn't switched on yet."""
    try:
        from analytics import xwoba
        m = xwoba.model(db)
        if m is None:
            return {}
        bip = [p for p in pitches if p.pitch_outcome == "In Play" and xwoba.measured(p) and not xwoba.is_bunt(p)]
        if not bip:
            return {}
        from game_stats import get_batter_hands
        hands = get_batter_hands(db, bip)
        return {p.game_pitch_id: m.ball_values(float(p.exit_velo), float(p.launch_angle),
                                               xwoba._ball_spray(p, hands))["xwoba"] for p in bip}
    except Exception:  # pragma: no cover -- ratings must still build
        db.rollback()
        return {}


try:
    from gbo_cache import cached as _cached
    season_ratings = _cached("game_ratings", tables={"game_pitches", "games", "rapsodo_pitches", "smartpark_pitches"})(
        _season_ratings_uncached)
except Exception:  # pragma: no cover
    season_ratings = _season_ratings_uncached


def game_ratings(db, game):
    """Ratings for one game: {"pitchers": [row...], "hitters": [row...]} sorted best first."""
    if game is None or game.season_id is None:
        return {"pitchers": [], "hitters": []}
    s = season_ratings(db, game.season_id)
    pr = [r for (gid, _), r in s["pitchers"].items() if gid == game.game_id]
    hr = [r for (gid, _), r in s["hitters"].items() if gid == game.game_id]
    key = lambda r: (-(r["process"] or 0), -(r["result"] or 0))
    return {"pitchers": sorted(pr, key=key), "hitters": sorted(hr, key=key)}


def player_game_rating(db, game, player_id, side):
    """side 'pitcher' or 'hitter' -> row or None."""
    if game is None or game.season_id is None:
        return None
    s = season_ratings(db, game.season_id)
    return s["pitchers" if side == "pitcher" else "hitters"].get((game.game_id, player_id))


def season_average(db, season_id, player_id, side):
    s = season_ratings(db, season_id)
    rows = [r for (_g, pid), r in s["pitchers" if side == "pitcher" else "hitters"].items() if pid == player_id]
    pr = [r["process"] for r in rows if r["process"] is not None]
    rr = [r["result"] for r in rows if r["result"] is not None]
    return {"games": len(rows), "process": round(mean(pr), 1) if pr else None,
            "result": round(mean(rr), 1) if rr else None}


# --- what drove it (Dec 15 2026, Ryker) ----------------------------------
# One strength and one drag per outing, from the same percentiles the
# process rating is built on (already compared within game type and pool).
INPUT_LABELS = {
    "pitcher": {
        "strike": ("Strike %", lambda v: f"{100 * v:.0f}%"),
        "csw": ("CSW %", lambda v: f"{100 * v:.0f}%"),
        "miss": ("Command", lambda v: f"{v:.1f} in avg miss"),
        "stuff": ("Fastball velo", lambda v: f"{v:+.1f} mph vs his avg"),
        "hard": ("Hard contact allowed", lambda v: f"{100 * v:.0f}%"),
    },
    "pitcher_xcon": ("xwOBA on contact allowed", lambda v: f"{v:.3f}".lstrip("0")),
    "hitter_xcon": ("xwOBA on contact", lambda v: f"{v:.3f}".lstrip("0")),
    "hitter": {
        "decision": ("Swing decisions", lambda v: f"{100 * v:.0f}% right"),
        "zone_contact": ("Zone contact", lambda v: f"{100 * v:.0f}%"),
        "whiff": ("Whiff %", lambda v: f"{100 * v:.0f}%"),
        "hard": ("Hard contact", lambda v: f"{100 * v:.0f}%"),
    },
}


def drivers(row, side):
    """-> {"best": {...}, "worst": {...} or None}, each {key, label, value, pct}
    (pct = share of comparable outings this one beat, 0-100). None when the
    outing has no process rating."""
    if row is None or row.get("process") is None:
        return None
    labels = INPUT_LABELS["pitcher" if side == "pitcher" else "hitter"]
    got = []
    for key, (label, fmt) in labels.items():
        p, v = row.get("p_" + key), row.get(key)
        if key == "hard" and row.get("contact_src") == "xcon":
            label, fmt = INPUT_LABELS[("pitcher" if side == "pitcher" else "hitter") + "_xcon"]
            v = row.get("xcon")
        if p is not None and v is not None:
            got.append({"key": key, "label": label, "value": fmt(v), "pct": round(100 * p)})
    if not got:
        return None
    got.sort(key=lambda d: d["pct"], reverse=True)
    best, worst = got[0], got[-1]
    if len(got) == 1 or worst["pct"] == best["pct"]:
        worst = None
    return {"best": best, "worst": worst}
