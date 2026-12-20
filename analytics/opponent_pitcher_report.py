"""
GBO -- Opponent Pitcher Reports from SmartPark (Dec 2026, Ryker).

Ryker: build a scouting report on every opposing pitcher who throws at our
park, from SmartPark readings, and keep them so that if we see him again --
later in the same series or next year -- the report is already there. Small
samples are fine ("anything helps"); knowing how his pitches move is the
main thing. Inspired by Pearl Player Development's advance report.

Decisions (AskUserQuestion, Dec 6 2026):
  - Build now on the TrackMan-style SmartPark columns, test on fake games.
  - GBO page (archive by team / pitcher) + one-page printout per pitcher
    (no devices in the dugout).
  - Reference ("hollow") circles = expected movement for his release, from
    every pitcher who has thrown at our park (PSU + opponents), shown only
    when there are enough comps.
  - Sections: release window, movement profile, metrics table, running-game
    timing (hold / time to plate, from AWRE video timing). NO usage-by-count
    or results tables -- Ryker: from only our games that could mislead.
    The table still shows how many of each pitch we've seen (the sample).

WHERE THE NUMBERS COME FROM
  smartpark_pitches rows. A row belongs to an opposing pitcher when its
  linked game_pitch has is_our_team_batting = TRUE -- that GamePitch's
  opponent_player_id is the pitcher (the SmartPark import fills it, adding
  new names to the opponent's roster). The report follows the
  OpponentPlayer, so every game we've seen him in piles up in one place.

SIGNS (checked from the data, not assumed)
  SmartPark's release-side and horizontal-break signs aren't confirmed yet
  (no real export existed when this was built). Two facts hold for nearly
  every pitcher: release is on his arm side, and fastballs run to his arm
  side. So the park's own data decides the sign: righties' median release
  side picks the release convention, righties' median fastball break picks
  the break convention (lefties mirror). Everything here is then shown as
    hb      -- inches, + = toward HIS arm side (Pearl-style movement plot)
    side_cv -- feet, catcher's view, + = first-base side (RHP is negative)

EXPECTED MOVEMENT (the hollow circles)
  For each of his pitch types: the K nearest pitchers at our park (by that
  pitch's average release height + arm-side distance) who throw the same
  pitch type at least MIN_COMP_PITCHES times; their per-pitcher averages,
  equally weighted. Shown with at least MIN_COMPS comps within MAX_COMP_FT.
"""

from collections import Counter, defaultdict
from statistics import median, mean

from sqlalchemy.orm import joinedload

from models import (SmartParkPitch, GamePitch, Game, OpponentPlayer, OpponentTeam, Player,
                    VideoPitchTiming, RapsodoPitch)
from pitch_type_config import normalize_pitch_type, FASTBALL_TYPES

K_COMPS = 8
MIN_COMPS = 5
MIN_COMP_PITCHES = 5
MAX_COMP_FT = 1.5
SMALL_SAMPLE = 10          # fewer pitches of a type than this -> "small sample" flag
TELL_FT = 0.25             # 3 in of release difference from his fastball
STANDS_OUT_IN = 3.0        # movement this far from comps is worth a line
MIN_SIGN_PITCHES = 20
FB_FAMILY = set(FASTBALL_TYPES) | {"Sinker"}

_cache = {"key": None, "rows": None}
_rcache = {"key": None, "rows": None}
MIN_SMARTPARK_FOR_PSU = 20     # a PSU pitcher switches from Rapsodo to SmartPark numbers here
MIN_PSU_POOL = 5               # PSU pitchers with SmartPark data before the comps pool uses SmartPark


# --------------------------------------------------------------------- rows
def _f(x):
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def _hand(v):
    s = (v or "").strip().lower()
    if s.startswith("r"):
        return "R"
    if s.startswith("l"):
        return "L"
    return None


def _type_name(sp):
    if sp.pitch_type is not None:
        return sp.pitch_type.type_name
    return (normalize_pitch_type(sp.tagged_pitch_type) or normalize_pitch_type(sp.auto_pitch_type)
            or "Unclassified")


def row_from(sp, gp, game):
    """One SmartPark pitch -> plain dict (raw signs; see orient())."""
    if sp.pitcher_player_id:
        key = ("p", sp.pitcher_player_id)
    elif gp is not None and gp.is_our_team_batting and gp.opponent_player_id:
        key = ("o", gp.opponent_player_id)
    else:
        key = ("n", (sp.pitcher_name or "").strip().lower() or None)
    throws = _hand(sp.pitcher_throws) or (gp.opponent_hand if gp is not None and gp.is_our_team_batting else None)
    t = _type_name(sp)
    return {
        "key": key, "throws": throws, "type": t, "is_fb": t in FB_FAMILY,
        "velo": _f(sp.rel_speed), "spin": _f(sp.spin_rate), "axis": _f(sp.spin_axis), "tilt": sp.tilt,
        "ivb": _f(sp.induced_vert_break), "hb_raw": _f(sp.horz_break),
        "side_raw": _f(sp.rel_side), "height": _f(sp.rel_height), "ext": _f(sp.extension),
        "game_id": sp.game_id, "date": game.game_date if game is not None else None,
        "is_intrasquad": bool(game.is_intrasquad) if game is not None else False,
        "batter_side": _hand(sp.batter_side), "name": sp.pitcher_name,
        "px": _f(sp.plate_x_ft), "pz": _f(sp.plate_z_ft), "balls": sp.balls, "strikes": sp.strikes,
        "call": sp.pitch_call, "pre": False,
    }


def park_rows(db):
    """Every SmartPark pitch as a dict, cached until a SmartPark pitch is added or removed."""
    stamp = db.query(SmartParkPitch.smartpark_pitch_id).order_by(SmartParkPitch.smartpark_pitch_id.desc()).first()
    count = db.query(SmartParkPitch).count()
    key = (stamp[0] if stamp else None, count)
    if _cache["key"] == key and _cache["rows"] is not None:
        return _cache["rows"]
    q = (db.query(SmartParkPitch, GamePitch, Game)
         .outerjoin(GamePitch, SmartParkPitch.game_pitch_id == GamePitch.game_pitch_id)
         .join(Game, SmartParkPitch.game_id == Game.game_id)
         .options(joinedload(SmartParkPitch.pitch_type)))
    rows = [row_from(sp, gp, g) for sp, gp, g in q.all()]
    _cache.update(key=key, rows=rows)
    return rows


# --------------------------------------------------------------------- signs
def _sgn(v, default):
    if v is None or v == 0:
        return default
    return 1 if v > 0 else -1


def detect_signs(rows):
    """{'side': {'R': s, 'L': s}, 'hb': {'R': s, 'L': s}, 'checked': bool}. Multiply a raw value
    by sign[hand] to get 'toward his arm side' positive. Defaults assume TrackMan's catcher's-view
    convention (+ = first-base side), where a righty's arm side is negative."""
    default = {"R": -1, "L": 1}
    out = {"side": dict(default), "hb": dict(default), "checked": False}
    for field, src in (("side", "side_raw"), ("hb", "hb_raw")):
        meds = {}
        for h in ("R", "L"):
            vals = [r[src] for r in rows if r["throws"] == h and r[src] is not None
                    and (field == "side" or r["is_fb"])]
            if len(vals) >= MIN_SIGN_PITCHES:
                meds[h] = median(vals)
        if "R" in meds:
            out[field]["R"] = _sgn(meds["R"], -1)
            out[field]["L"] = _sgn(meds.get("L"), -out[field]["R"])
            out["checked"] = True
        elif "L" in meds:
            out[field]["L"] = _sgn(meds["L"], 1)
            out[field]["R"] = -out[field]["L"]
            out["checked"] = True
    return out


def orient(rows, signs):
    """Adds hb (arm side +), side_arm (ft toward arm side), side_cv (catcher's view, + = 1B)."""
    out = []
    for r in rows:
        if r.get("pre"):
            # Rapsodo rows arrive already in the arm-side frame (see rapsodo_rows()).
            h = r["throws"] or "R"
            sa = r["side_arm"]
            out.append({**r, "hand": h, "side_cv": None if sa is None else (-sa if h == "R" else sa)})
            continue
        h = r["throws"]
        if h is None and r["side_raw"] is not None:
            # unknown hand: whichever hand's convention makes his release arm-side
            h = "R" if r["side_raw"] * signs["side"]["R"] > 0 else "L"
        h = h or "R"
        side_arm = r["side_raw"] * signs["side"][h] if r["side_raw"] is not None else None
        hb = r["hb_raw"] * signs["hb"][h] if r["hb_raw"] is not None else None
        side_cv = None if side_arm is None else (-side_arm if h == "R" else side_arm)
        out.append({**r, "hand": h, "hb": hb, "side_arm": side_arm, "side_cv": side_cv})
    return out


# --------------------------------------------------------------------- math
def _avg(vals, nd=1):
    v = [x for x in vals if x is not None]
    return round(mean(v), nd) if v else None


def _max(vals, nd=1):
    v = [x for x in vals if x is not None]
    return round(max(v), nd) if v else None


def axis_to_tilt(axis):
    """Spin axis (deg, 180 = pure backspin) -> clock string to the nearest 15 min."""
    if axis is None:
        return None
    hours = (axis / 30.0 + 6.0) % 12.0
    mins = int(round(hours * 4)) * 15
    h, m = divmod(mins, 60)
    h = h % 12 or 12
    return f"{h}:{m:02d}"


def _tilt(rs):
    axes = [r["axis"] for r in rs if r["axis"] is not None]
    if axes:
        # circular mean so 359 and 1 don't average to 180
        import math
        s = sum(math.sin(math.radians(a)) for a in axes)
        c = sum(math.cos(math.radians(a)) for a in axes)
        return axis_to_tilt(math.degrees(math.atan2(s, c)) % 360)
    tilts = [r["tilt"] for r in rs if r["tilt"]]
    return Counter(tilts).most_common(1)[0][0] if tilts else None


def pitcher_type_means(rows, min_n=1):
    """{(key, type): {n, height, side_arm, ivb, hb}} per pitcher per pitch type (oriented rows)."""
    g = defaultdict(list)
    for r in rows:
        if r["key"][1] is None:
            continue
        g[(r["key"], r["type"])].append(r)
    out = {}
    for k, rs in g.items():
        ok = [r for r in rs if None not in (r["height"], r["side_arm"], r["ivb"], r["hb"])]
        if len(ok) >= min_n:
            velo = [r["velo"] for r in ok if r["velo"] is not None]
            ext = [r["ext"] for r in ok if r["ext"]]
            out[k] = {"n": len(ok), "height": mean(r["height"] for r in ok),
                      "side_arm": mean(r["side_arm"] for r in ok),
                      "ivb": mean(r["ivb"] for r in ok), "hb": mean(r["hb"] for r in ok),
                      "velo": mean(velo) if velo else None, "ext": mean(ext) if ext else None,
                      "throws": Counter(r["hand"] for r in ok).most_common(1)[0][0]}
    return out


def expected_movement(means, key, ptype, height, side_arm):
    """(exp_ivb, exp_hb, n_comps) from the nearest pitchers at the park, or (None, None, n)."""
    if height is None or side_arm is None:
        return None, None, 0
    cands = []
    for (k, t), m in means.items():
        if t != ptype or k == key or m["n"] < MIN_COMP_PITCHES:
            continue
        d = ((m["height"] - height) ** 2 + (m["side_arm"] - side_arm) ** 2) ** 0.5
        if d <= MAX_COMP_FT:
            cands.append((d, m))
    cands.sort(key=lambda x: x[0])
    near = [m for _, m in cands[:K_COMPS]]
    if len(near) < MIN_COMPS:
        return None, None, len(near)
    return round(mean(m["ivb"] for m in near), 1), round(mean(m["hb"] for m in near), 1), len(near)


def park_fb_release(means, exclude=None):
    """Average fastball release over the OTHER pitchers (arm-side frame) -> (height, side_arm, n_pitchers)."""
    fb = [m for (k, t), m in means.items() if t in FB_FAMILY and m["n"] >= MIN_COMP_PITCHES and k != exclude]
    if len(fb) < MIN_COMPS:
        return None
    return round(mean(m["height"] for m in fb), 2), round(mean(m["side_arm"] for m in fb), 2), len(fb)


# --------------------------------------------------------------------- report
def build_from_rows(key, rows_all, timing=None, date_from=None, date_to=None, include_intrasquad=False):
    """Pure core (tests call this). rows_all = park_rows(); key = ('o', opponent_player_id).
    The comps always use the whole park; the date range only trims HIS pitches.
    include_intrasquad -- PSU pitchers' own reports (January intrasquads) count those games."""
    signs = detect_signs(rows_all)
    rows = orient(rows_all, signs)
    means = pitcher_type_means(rows)
    mine = [r for r in rows if r["key"] == key and (include_intrasquad or not r["is_intrasquad"])
            and (date_from is None or (r["date"] and r["date"] >= date_from))
            and (date_to is None or (r["date"] and r["date"] <= date_to))]
    if not mine:
        return None
    hand = Counter(r["hand"] for r in mine).most_common(1)[0][0]
    n = len(mine)

    by_type = defaultdict(list)
    for r in mine:
        by_type[r["type"]].append(r)
    fb_type = max((t for t in by_type if t in FB_FAMILY), key=lambda t: len(by_type[t]), default=None)
    fb_rel = None
    if fb_type:
        fr = by_type[fb_type]
        fb_rel = (_avg([r["height"] for r in fr], 2), _avg([r["side_arm"] for r in fr], 2))

    types = []
    for t, rs in sorted(by_type.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        h, sa = _avg([r["height"] for r in rs], 2), _avg([r["side_arm"] for r in rs], 2)
        exp_ivb, exp_hb, n_comps = expected_movement(means, key, t, h, sa)
        tell = None
        if fb_rel and t != fb_type and None not in (h, sa, *fb_rel):
            d = ((h - fb_rel[0]) ** 2 + (sa - fb_rel[1]) ** 2) ** 0.5
            if d >= TELL_FT:
                tell = round(d * 12, 1)
        types.append({
            "type": t, "n": len(rs), "pct": round(len(rs) / n * 100), "small": len(rs) < SMALL_SAMPLE,
            "is_fb": t in FB_FAMILY, "velo": _avg([r["velo"] for r in rs]), "max": _max([r["velo"] for r in rs]),
            "ivb": _avg([r["ivb"] for r in rs]), "hb": _avg([r["hb"] for r in rs]),
            "spin": _avg([r["spin"] for r in rs], 0), "tilt": _tilt(rs),
            "height": h, "side_arm": sa, "side_cv": None if sa is None else (-sa if hand == "R" else sa),
            "ext": _avg([r["ext"] for r in rs]),
            "exp_ivb": exp_ivb, "exp_hb": exp_hb, "n_comps": n_comps, "tell_in": tell,
        })

    by_game = defaultdict(list)
    for r in mine:
        by_game[(r["date"], r["game_id"])].append(r)
    outings = []
    for (d, gid), rs in sorted(by_game.items(), key=lambda kv: (kv[0][0] is None, kv[0][0]), reverse=True):
        fb = [r["velo"] for r in rs if r["is_fb"]]
        outings.append({"date": d, "game_id": gid, "pitches": len(rs), "fb_velo": _avg(fb), "fb_max": _max(fb),
                        "mix": ", ".join(f"{t} {c}" for t, c in Counter(r["type"] for r in rs).most_common())})

    park = park_fb_release(means, exclude=key)
    park_rel = None
    if park:
        ph, ps, pn = park
        park_rel = {"height": ph, "side_cv": -ps if hand == "R" else ps, "n_pitchers": pn}

    return {
        "key": key, "throws": hand, "pitches": n, "outings": outings, "types": types,
        "points": [(r["hb"], r["ivb"], r["type"]) for r in mine if r["hb"] is not None and r["ivb"] is not None],
        "release_points": [(r["side_cv"], r["height"], r["type"]) for r in mine
                           if r["side_cv"] is not None and r["height"] is not None],
        "park_release": park_rel, "signs_checked": signs["checked"],
        "timing": timing, "takeaways": takeaways(types, hand),
        "locs": [(r["px"], r["pz"], r["type"], fold_side(r.get("batter_side"), hand)) for r in mine
                 if r.get("px") is not None and r.get("pz") is not None],
        "usage": usage_by_count(mine, hand),
    }


# --------------------------------------------------------------------- usage / sides
COUNT_STATES = ("All", "0-0", "Behind", "Even", "Ahead", "Pre-2K", "2K")


def fold_side(bside, pitcher_hand):
    """Batter side as he hit vs this pitcher: a switch hitter bats opposite the pitcher's hand."""
    b = (bside or "").strip().upper()[:1]
    if b == "S":
        return "L" if pitcher_hand == "R" else "R"
    return b if b in ("R", "L") else None


def count_states(balls, strikes):
    """Count buckets from the PITCHER's side (behind = more balls than strikes)."""
    if balls is None or strikes is None:
        return ["All"]
    b, s = int(balls), int(strikes)
    out = ["All"]
    if (b, s) == (0, 0):
        out.append("0-0")
    elif b > s:
        out.append("Behind")
    elif b == s:
        out.append("Even")
    else:
        out.append("Ahead")
    out.append("2K" if s >= 2 else "Pre-2K")
    return out


def usage_by_count(rows, hand):
    """{'R'|'L': {'total': {state: n}, 'types': {type: {state: n}}}} by batter side."""
    out = {}
    for side in ("R", "L"):
        tot, by = Counter(), defaultdict(Counter)
        for r in rows:
            if fold_side(r.get("batter_side"), hand) != side:
                continue
            for st in count_states(r.get("balls"), r.get("strikes")):
                tot[st] += 1
                by[r["type"]][st] += 1
        if tot["All"]:
            out[side] = {"total": dict(tot), "types": {t: dict(c) for t, c in by.items()}}
    return out


# --------------------------------------------------------------------- "looks like"
_BREAKING = {"Slider", "Curveball", "Sweeper", "Knuckle Curve", "Slurve"}
COMP_SD = {"velo": 3.0, "ivb": 4.0, "hb": 4.0, "height": .4, "side_arm": .5, "ext": .3}
COMP_W = {"velo": 1.0, "ivb": 1.2, "hb": 1.2, "height": .8, "side_arm": .8, "ext": .4}
MIN_LOOKS_PITCHES = 10


def pitch_family(t):
    if t in FB_FAMILY or t == "Cutter":
        return "Fastball"
    if t in _BREAKING or "curve" in (t or "").lower() or "slid" in (t or "").lower():
        return "Breaking"
    return "Offspeed"


def match_score(a, b):
    """100 = identical shape; ~60 and under = a loose comp. Fields missing on either side are skipped."""
    import math
    d2 = sum(COMP_W[f] * ((a[f] - b[f]) / COMP_SD[f]) ** 2 for f in COMP_SD
             if a.get(f) is not None and b.get(f) is not None)
    return round(100 * math.exp(-d2 / 8))


def _diff_text(a, b):
    bits = []
    if a.get("velo") is not None and b.get("velo") is not None and abs(a["velo"] - b["velo"]) >= 1:
        d = a["velo"] - b["velo"]
        bits.append(f"{abs(d):.1f} mph {'harder' if d > 0 else 'slower'}")
    if abs(a["ivb"] - b["ivb"]) >= 2:
        d = a["ivb"] - b["ivb"]
        bits.append(f"{abs(d):.0f} in {'more' if d > 0 else 'less'} {'ride' if pitch_family(a['type']) == 'Fastball' else 'rise'}")
    if abs(abs(a["hb"]) - abs(b["hb"])) >= 2:
        d = abs(a["hb"]) - abs(b["hb"])
        bits.append(f"{abs(d):.0f} in {'more' if d > 0 else 'less'} {'run' if a['hb'] > 0 else 'sweep'}")
    if abs(a["height"] - b["height"]) >= .3:
        d = a["height"] - b["height"]
        bits.append(f"{abs(d):.1f} ft {'higher' if d > 0 else 'lower'} release")
    if abs(a["side_arm"] - b["side_arm"]) >= .4:
        d = a["side_arm"] - b["side_arm"]
        bits.append(f"{abs(d):.1f} ft {'wider' if d > 0 else 'tighter'} release")
    return ", ".join(bits) if bits else "nearly the same shape"


def looks_like(types, hand, pool, names, exclude=None, k=2):
    """For each of his pitches: the closest pitches in pool from a same-handed pitcher in the same family.
    pool = pitcher_type_means() ({(key, type): means}) of PSU pitchers or of opponents we've faced;
    names = {key: 'First Last'}; exclude = his own key."""
    out = []
    for t in types:
        if None in (t["ivb"], t["hb"], t["height"], t["side_arm"]):
            continue
        a = {**t, "type": t["type"]}
        cands = []
        for (key, pt), m in pool.items():
            if key == exclude or m["n"] < MIN_LOOKS_PITCHES or m.get("throws") != hand:
                continue
            if pitch_family(pt) != pitch_family(t["type"]):
                continue
            b = {**m, "type": pt}
            cands.append({"score": match_score(a, b), "name": names.get(key, "?"), "type": pt, "n": m["n"],
                          "diff": _diff_text(a, b)})
        cands.sort(key=lambda c: -c["score"])
        if cands:
            out.append({"type": t["type"], "matches": cands[:k]})
    return out


def _arm(v):
    return "arm side" if v > 0 else "glove side"


def takeaways(types, hand):
    """Short plain-English lines a hitter can use. Movement vs park comps and release tells."""
    lines = []
    fb = next((t for t in types if t["is_fb"]), None)
    if fb and fb["velo"] is not None:
        lines.append(f"{fb['type']} sits {fb['velo']:.0f} mph"
                     + (f", tops {fb['max']:.0f}" if fb["max"] and fb["max"] - fb["velo"] >= 1 else "")
                     + f" ({fb['n']} seen).")
    for t in types:
        if t["exp_ivb"] is None or t["ivb"] is None or t["hb"] is None or t["exp_hb"] is None:
            continue
        bits = []
        dv = t["ivb"] - t["exp_ivb"]
        dh = t["hb"] - t["exp_hb"]
        if abs(dv) >= STANDS_OUT_IN:
            if t["is_fb"]:
                bits.append(f"{abs(dv):.0f} in {'more ride (plays up in the zone)' if dv > 0 else 'more sink (plays down)'}")
            else:
                bits.append(f"{abs(dv):.0f} in {'less drop' if dv > 0 else 'more drop'}")
        if abs(dh) >= STANDS_OUT_IN:
            bits.append(f"{abs(dh):.0f} in more {_arm(dh)} {'run' if dh > 0 else 'sweep'}")
        if bits:
            lines.append(f"{t['type']}: {' and '.join(bits)} than pitchers with his release"
                         + (" (small sample)." if t["small"] else "."))
    for t in types:
        if t["tell_in"] is not None:
            lines.append(f"{t['type']} comes out about {t['tell_in']:.0f} in from his fastball release -- "
                         f"worth watching for a tell" + (" (small sample)." if t["small"] else "."))
    return lines


# --------------------------------------------------------------------- DB wrappers
def _norm(s):
    from services.smartpark_import import name_key
    return name_key(s)


def timing_for(db, opp, team_game_ids):
    """AWRE video timing rows for this opponent pitcher (any park), or None. Matched by name, in a
    game against his team (or an AWRE opponent/team name that matches his team)."""
    from analytics import video_timing as vt
    want = _norm(opp.player_name)
    team = _norm(opp.team.team_name) if opp.team is not None else ""
    rows = []
    for r in vt.base_query(db).filter(VideoPitchTiming.is_our_pitcher.is_(False)).all():
        if _norm(r.pitcher_name) != want:
            continue
        their = _norm(r.pitcher_team or r.opponent_name or "")
        if (r.game_id in team_game_ids) or (team and their and (team in their or their in team)):
            rows.append(r)
    return vt.summarize(rows) if rows else None


def team_game_ids(db, team_id):
    return {g for (g,) in db.query(Game.game_id).filter(Game.opponent_team_id == team_id).all()}


def _r(x):
    return _f(x)


def rapsodo_rows(db):
    """PSU pitchers' GAME pitches from Rapsodo (fall games + intrasquads), in the same dict shape as
    park_rows() but already in the arm-side frame ('pre'). Rapsodo is the pitcher's body frame
    (+ = his right side; rapsodo_conventions.py), so a righty's arm side is +, a lefty's is -."""
    from rapsodo_conventions import spin_clock_to_degrees
    stamp = db.query(RapsodoPitch.rapsodo_pitch_id).filter(RapsodoPitch.game_pitch_id.isnot(None)) \
        .order_by(RapsodoPitch.rapsodo_pitch_id.desc()).first()
    key = (stamp[0] if stamp else None,)
    if _rcache["key"] == key and _rcache["rows"] is not None:
        return _rcache["rows"]
    q = (db.query(RapsodoPitch, GamePitch, Game)
         .join(GamePitch, RapsodoPitch.game_pitch_id == GamePitch.game_pitch_id)
         .join(Game, GamePitch.game_id == Game.game_id)
         .options(joinedload(RapsodoPitch.pitch_type)))
    hands = {p.player_id: (p.throws, p.bats) for p in db.query(Player).all()}
    rows = []
    for rp, gp, g in q.all():
        pid = rp.player_id
        throws = _hand((hands.get(pid) or (None, None))[0])
        if throws is None:
            continue
        sgn = 1 if throws == "R" else -1
        t = rp.pitch_type.type_name if rp.pitch_type is not None else (gp.pitch_type.type_name if gp.pitch_type else "Unclassified")
        batter = gp.our_player_id if gp.is_our_team_batting else gp.opponent_our_player_id
        bside = _hand((hands.get(batter) or (None, None))[1]) if batter else None
        if bside is None:
            bats = (hands.get(batter) or (None, None))[1] if batter else None
            bside = "S" if (bats or "").upper().startswith("S") else _hand(gp.opponent_hand)
        deg = _r(rp.spin_axis_degrees)
        if deg is None and rp.spin_direction_clock:
            deg = spin_clock_to_degrees(rp.spin_direction_clock)
        side = _r(rp.release_side)
        hb = _r(rp.hb_trajectory)
        rows.append({
            "key": ("p", pid), "throws": throws, "type": t, "is_fb": t in FB_FAMILY,
            "velo": _r(rp.velocity), "spin": _r(rp.total_spin),
            "axis": None if deg is None else (deg + 180) % 360,      # Rapsodo 12:00 = 0  ->  TrackMan 180 = backspin
            "tilt": rp.spin_direction_clock,
            "ivb": _r(rp.vb_trajectory), "hb_raw": hb, "side_raw": side,
            "hb": None if hb is None else hb * sgn, "side_arm": None if side is None else abs(side),
            "height": _r(rp.release_height), "ext": _r(rp.release_extension) or None,
            "game_id": g.game_id, "date": g.game_date, "is_intrasquad": bool(g.is_intrasquad),
            "batter_side": bside, "name": None,
            "px": _r(rp.plate_x_ft), "pz": _r(rp.plate_z_ft),
            "balls": gp.balls_before, "strikes": gp.strikes_before, "call": gp.pitch_outcome, "pre": True,
        })
    _rcache.update(key=key, rows=rows)
    return rows


def _psu_names(db, keys):
    ids = [k[1] for k in keys if k[0] == "p"]
    if not ids:
        return {}
    return {("p", p.player_id): f"{p.first_name} {p.last_name}" for p in db.query(Player).filter(Player.player_id.in_(ids)).all()}


def psu_pool(db):
    """(pool, names, source) -- PSU pitchers' per-pitch means for the "Looks like" comps. SmartPark once
    enough of our pitchers have SmartPark readings, Rapsodo game pitches until then."""
    sp = [r for r in orient(park_rows(db), detect_signs(park_rows(db))) if r["key"][0] == "p"]
    sp_means = {k: m for k, m in pitcher_type_means(sp).items() if m["n"] >= MIN_LOOKS_PITCHES}
    if len({k for k, _ in sp_means}) >= MIN_PSU_POOL:
        pool, source = sp_means, "SmartPark"
    else:
        rr = orient(rapsodo_rows(db), {"side": {}, "hb": {}, "checked": True})
        pool, source = pitcher_type_means(rr), "Rapsodo"
    return pool, _psu_names(db, {k for k, _ in pool}), source


def opp_pool(db):
    """(pool, names) -- every opposing pitcher we've faced at our park (SmartPark, real games only), per
    pitch type, for the "Looks like" comps. names = {key: 'First Last (Team)'}."""
    rows = park_rows(db)
    opp = [r for r in orient(rows, detect_signs(rows)) if r["key"][0] == "o" and not r["is_intrasquad"]]
    pool = {k: m for k, m in pitcher_type_means(opp).items() if m["n"] >= MIN_LOOKS_PITCHES}
    ids = list({k[1] for k, _ in pool})
    names = {}
    if ids:
        for o in (db.query(OpponentPlayer).options(joinedload(OpponentPlayer.team))
                  .filter(OpponentPlayer.opponent_player_id.in_(ids)).all()):
            team = f" ({o.team.team_name})" if o.team is not None else ""
            names[("o", o.opponent_player_id)] = f"{o.player_name}{team}"
    return pool, names


def add_comps(db, rep, key):
    """Both comp lists on a report: closest PSU pitches (rep["looks_like"]) and closest opposing pitches we've
    faced (rep["looks_like_opp"]). His own pitches are never his own comp."""
    try:
        pool, names, src = psu_pool(db)
        rep["looks_like"] = looks_like(rep["types"], rep["throws"], pool, names, exclude=key)
        rep["looks_like_source"] = src
    except Exception:
        db.rollback()
        rep["looks_like"] = None
    try:
        pool, names = opp_pool(db)
        rep["looks_like_opp"] = looks_like(rep["types"], rep["throws"], pool, names, exclude=key)
    except Exception:
        db.rollback()
        rep["looks_like_opp"] = None
    return rep


def expected_for(db, pitches, intrasquad_ok=False):
    """Expected stats allowed (analytics/xwoba.py) over these GamePitch rows,
    SmartPark-tracked games only. Dec 18 2026 (Ryker): STAFF ONLY -- the
    opponent pitcher page is staff-only today; if players ever get published
    reports, drop rep["expected"] from their copy. None on any failure."""
    try:
        from analytics import xwoba
        if not intrasquad_ok:
            pitches = [p for p in pitches if not (p.game is not None and p.game.is_intrasquad)]
        return xwoba.player_line(db, pitches, side="pitcher")
    except Exception:
        db.rollback()
        return None


def psu_report(db, player_id, date_from=None, date_to=None):
    """A PSU pitcher's report in the same layout (January intrasquads): SmartPark once he has
    MIN_SMARTPARK_FOR_PSU readings, Rapsodo game pitches before that. Intrasquads count."""
    p = db.query(Player).filter(Player.player_id == player_id).first()
    if p is None:
        return None
    key = ("p", player_id)
    sp_rows = park_rows(db)
    if sum(1 for r in sp_rows if r["key"] == key) >= MIN_SMARTPARK_FOR_PSU:
        rows, source = sp_rows, "SmartPark"
        rep = build_from_rows(key, rows, None, date_from, date_to, include_intrasquad=True)
    else:
        rows, source = rapsodo_rows(db), "Rapsodo"
        # build_from_rows learns TrackMan signs from the rows; Rapsodo rows are already oriented ('pre').
        rep = build_from_rows(key, rows, None, date_from, date_to, include_intrasquad=True)
    if rep is None:
        return None
    rep.update(name=f"{p.first_name} {p.last_name}", team="Pitt State", jersey=p.jersey_number, notes=None,
               throws=_hand(p.throws) or rep["throws"], source=source, is_psu=True)
    rep["height_in"] = float(p.height_in) if p.height_in else None
    from analytics import profile_queries
    rep["expected"] = expected_for(db, profile_queries.get_pitcher_profile_pitches(
        db, player_id, date_from=date_from, date_to=date_to), intrasquad_ok=True)
    return add_comps(db, rep, key)


def psu_pitchers(db, date_from=None, date_to=None):
    """Our pitchers with readings (SmartPark or Rapsodo game pitches): same shape as team_pitchers()."""
    rows = [r for r in park_rows(db) + rapsodo_rows(db) if r["key"][0] == "p"
            and (date_from is None or (r["date"] and r["date"] >= date_from))
            and (date_to is None or (r["date"] and r["date"] <= date_to))]
    g = defaultdict(list)
    for r in rows:
        g[r["key"][1]].append(r)
    if not g:
        return []
    players = {p.player_id: p for p in db.query(Player).filter(Player.player_id.in_(list(g))).all()}
    out = []
    for pid, rs in g.items():
        p = players.get(pid)
        if p is None or p.active is False:
            continue
        dates = [r["date"] for r in rs if r["date"]]
        out.append({"id": pid, "name": f"{p.first_name} {p.last_name}", "jersey": p.jersey_number,
                    "throws": _hand(p.throws) or "", "pitches": len(rs), "outings": len({r["game_id"] for r in rs}),
                    "last": max(dates) if dates else None, "fb_velo": _avg([r["velo"] for r in rs if r["is_fb"]])})
    out.sort(key=lambda p: (-p["pitches"], p["name"]))
    return out


def report(db, opponent_player_id, date_from=None, date_to=None):
    opp = (db.query(OpponentPlayer).options(joinedload(OpponentPlayer.team))
           .filter(OpponentPlayer.opponent_player_id == opponent_player_id).first())
    if opp is None:
        return None
    timing = timing_for(db, opp, team_game_ids(db, opp.team_id))
    rep = build_from_rows(("o", opponent_player_id), park_rows(db), timing, date_from, date_to)
    if rep is None:
        return None
    rep.update(name=opp.player_name, team=opp.team.team_name if opp.team else "", jersey=opp.jersey_number,
               notes=opp.notes, throws=opp.throws or rep["throws"], source="SmartPark", is_psu=False)
    # figure on the release window: team colors + listed height (Dec 2026)
    rep["fig_colors"] = ((opp.team.primary_color, opp.team.uniform_color)
                         if opp.team is not None and getattr(opp.team, "primary_color", None) else None)
    rep["height_in"] = float(opp.height_in) if getattr(opp, "height_in", None) else None
    q = (db.query(GamePitch).join(Game, GamePitch.game_id == Game.game_id)
         .options(joinedload(GamePitch.game))
         .filter(GamePitch.is_our_team_batting.is_(True), GamePitch.opponent_player_id == opponent_player_id))
    if date_from is not None:
        q = q.filter(Game.game_date >= date_from)
    if date_to is not None:
        q = q.filter(Game.game_date <= date_to)
    rep["expected"] = expected_for(db, q.all())
    return add_comps(db, rep, ("o", opponent_player_id))


def team_pitchers(db, team_id, date_from=None, date_to=None):
    """Their pitchers we have SmartPark readings on: [{id, name, throws, pitches, outings, last, fb_velo}],
    most-seen first."""
    rows = [r for r in park_rows(db) if r["key"][0] == "o" and not r["is_intrasquad"]
            and (date_from is None or (r["date"] and r["date"] >= date_from))
            and (date_to is None or (r["date"] and r["date"] <= date_to))]
    ids = {r["key"][1] for r in rows}
    if not ids:
        return []
    opps = {o.opponent_player_id: o for o in db.query(OpponentPlayer)
            .filter(OpponentPlayer.team_id == team_id, OpponentPlayer.opponent_player_id.in_(ids)).all()}
    g = defaultdict(list)
    for r in rows:
        if r["key"][1] in opps:
            g[r["key"][1]].append(r)
    out = []
    for oid, rs in g.items():
        o = opps[oid]
        dates = [r["date"] for r in rs if r["date"]]
        seen = Counter(r["throws"] for r in rs if r["throws"])
        throws = o.throws or (seen.most_common(1)[0][0] if seen else "")
        out.append({"id": oid, "name": o.player_name, "jersey": o.jersey_number, "throws": throws,
                    "pitches": len(rs), "outings": len({r["game_id"] for r in rs}),
                    "last": max(dates) if dates else None,
                    "fb_velo": _avg([r["velo"] for r in rs if r["is_fb"]])})
    out.sort(key=lambda p: (-p["pitches"], p["name"]))
    return out


def teams_with_pitchers(db):
    """[(team_id, team_name, n_pitchers)] for opponents with any SmartPark readings, most first."""
    ids = {r["key"][1] for r in park_rows(db) if r["key"][0] == "o" and not r["is_intrasquad"]}
    if not ids:
        return []
    c = Counter(t for (t,) in db.query(OpponentPlayer.team_id).filter(OpponentPlayer.opponent_player_id.in_(ids)).all())
    names = {t.team_id: t.team_name for t in db.query(OpponentTeam).filter(OpponentTeam.team_id.in_(list(c))).all()}
    return sorted(((t, names.get(t, "?"), n) for t, n in c.items()), key=lambda x: (-x[2], x[1]))
