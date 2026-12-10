"""
GBO -- BP research views (Dec 10 2026, Ryker): matchup BP, BP-to-game transfer
(staff-only research piece -- "wouldn't want hitters to see"), and BP swing plane.

Matchup BP: the machine is set to look like an opposing pitcher. His profile
(hand, velo, pitch mix) comes from SmartPark pitches he's thrown to us; the
session is scored on MATCHUP_METRICS against each hitter's own normal.

Transfer: each hitter's BP numbers vs the same numbers in games (SmartPark home
games). gap = game - BP. Across the team, which BP number lines up best with
game results (Pearson r across hitters; needs MIN_HITTERS hitters, and it's a
research read, not a grade).

Swing plane: launch angle vs pitch height from BP swings (far more than games
give), his game line, and the park line -- same read as the scouting sheets.
"""
from collections import Counter, defaultdict
from math import sqrt

from analytics import bp_score as bp
from analytics.hitter_scouting import fit_line, MIN_LA_FIT

MATCHUP_METRICS = [{"key": "hard_hit_pct", "weight": 1}, {"key": "ev90", "weight": 1}, {"key": "sweet_spot_pct", "weight": 1}]
TRANSFER_METRICS = ("hard_hit_pct", "avg_ev", "ev90", "sweet_spot_pct", "gb_pct", "oppo_pct")
MIN_GAME_BALLS = 10
MIN_HITTERS = 6


# ------------------------------------------------------------------ matchup
def pitcher_profile(db, opponent_player_id):
    """{'name', 'hand', 'pitches': [(type, n, pct, avg velo)], 'n'} from what he's thrown us (SmartPark)."""
    from models import OpponentPlayer, GamePitch, SmartParkPitch
    op = db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id == opponent_player_id).first()
    if op is None:
        return None
    rows = (db.query(SmartParkPitch, GamePitch).join(GamePitch, SmartParkPitch.game_pitch_id == GamePitch.game_pitch_id)
            .filter(GamePitch.is_our_team_batting.is_(True), GamePitch.opponent_player_id == opponent_player_id).all())
    by = defaultdict(list)
    for sp, gp in rows:
        t = (gp.pitch_type.type_name if getattr(gp, "pitch_type", None) else None) or sp.tagged_pitch_type or "Unknown"
        by[t].append(sp.rel_speed)
    n = sum(len(v) for v in by.values())
    pitches = sorted(((t, len(v), round(100 * len(v) / n), round(sum(x for x in v if x) / max(1, sum(1 for x in v if x)), 1)
                       if any(v) else None) for t, v in by.items()), key=lambda r: -r[1])
    hand = op.throws or next((sp.pitcher_throws[:1].upper() for sp, _ in rows if sp.pitcher_throws), None)
    return {"name": op.player_name, "hand": hand, "pitches": pitches, "n": n}


def profile_text(p):
    if not p:
        return ""
    mix = ", ".join(f"{t} {pct}%" + (f" ({v:.0f})" if v else "") for t, _, pct, v in p["pitches"][:4])
    return f"{p['name']} ({p['hand'] or '?'}HP)" + (f" · {mix}" if mix else " · no SmartPark pitches vs us yet")


# ------------------------------------------------------------------ transfer (staff only)
def _game_balls(db, player_id):
    """His SmartPark batted balls in games, as swing dicts (side from his roster hand / SmartPark)."""
    from models import SmartParkPitch, GamePitch, Player
    p = db.query(Player).filter(Player.player_id == player_id).first()
    bats = (p.bats or "").upper()[:1] if p else ""
    out = []
    for sp in db.query(SmartParkPitch).filter(SmartParkPitch.batter_player_id == player_id,
                                              SmartParkPitch.exit_speed.isnot(None)).all():
        side = (sp.batter_side or "").upper()[:1]
        side = side if side in ("R", "L") else (bats if bats in ("R", "L") else None)
        out.append({"side": side, "ev": sp.exit_speed, "la": sp.launch_angle, "dir": sp.direction, "px": sp.plate_x_ft,
                    "pz": sp.plate_z_ft, "dist": sp.distance, "rel": sp.rel_speed, "zone": sp.zone_speed,
                    "bat": sp.bat_speed, "aa": None, "round": None, "call": sp.pitch_call})
    return out


def _bp_swings(db, player_id, pregame=None):
    from models import BPSwing, BPSession
    q = db.query(BPSwing).join(BPSession, BPSwing.bp_session_id == BPSession.bp_session_id).filter(BPSwing.player_id == player_id)
    if pregame is not None:
        q = q.filter(BPSession.is_pregame.is_(pregame))
    return [bp.swing_dict(s) for s in q.all()]


def _pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if not sxx or not syy:
        return None
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sqrt(sxx * syy), 2)


def transfer(db, player_ids):
    """Per hitter: BP vs game numbers + gap; team: which BP number tracks game wOBA / game hard-hit best."""
    from analytics import bp_game
    rows = []
    for pid in player_ids:
        bps = _bp_swings(db, pid)
        gms = _game_balls(db, pid)
        if not bps:
            continue
        bm, gm = bp.session_metrics(bps, TRANSFER_METRICS), bp.session_metrics(gms, TRANSFER_METRICS)
        enough = len(gms) >= MIN_GAME_BALLS
        from game_stats import get_batting_pitches, compute_batting_line
        line = compute_batting_line(get_batting_pitches(db, pid)) if enough else {}
        rows.append({"player_id": pid, "bp": bm, "game": gm if enough else {}, "bp_balls": len(bps), "game_balls": len(gms),
                     "gap": {k: round(gm[k] - bm[k], 1) for k in TRANSFER_METRICS
                             if enough and gm.get(k) is not None and bm.get(k) is not None},
                     "woba": line.get("wOBA")})
    preds = []
    usable = [r for r in rows if r["game"] and r["woba"] is not None]
    for k in TRANSFER_METRICS:
        pts = [(r["bp"][k], r["woba"]) for r in usable if r["bp"].get(k) is not None]
        pts2 = [(r["bp"][k], r["game"].get("hard_hit_pct")) for r in usable
                if r["bp"].get(k) is not None and r["game"].get("hard_hit_pct") is not None]
        preds.append({"key": k, "label": bp.METRICS[k][0], "n": len(pts),
                      "r_woba": _pearson([a for a, _ in pts], [b for _, b in pts]) if len(pts) >= MIN_HITTERS else None,
                      "r_hard": _pearson([a for a, _ in pts2], [b for _, b in pts2]) if len(pts2) >= MIN_HITTERS else None})
    return {"hitters": rows, "predictors": preds, "usable": len(usable)}


# ------------------------------------------------------------------ swing plane from BP
def bp_swing_plane(db, player_id):
    """{'bp_points', 'bp_line', 'game_line', 'park_line', 'read', 'n_bp', 'n_game'}"""
    from analytics.hitter_scouting import park_la_line
    bps = [s for s in _bp_swings(db, player_id) if s.get("la") is not None and s.get("pz") is not None]
    gms = [s for s in _game_balls(db, player_id) if s.get("la") is not None and s.get("pz") is not None]
    bpts = [(s["pz"], s["la"]) for s in bps]
    gpts = [(s["pz"], s["la"]) for s in gms]
    bl = fit_line(bpts) if len(bpts) >= MIN_LA_FIT else None
    gl = fit_line(gpts) if len(gpts) >= MIN_LA_FIT else None
    try:
        pl = park_la_line(db)
    except Exception:
        db.rollback()
        pl = None
    read = []
    at = lambda ln, z=2.5: ln[0] + ln[1] * z
    if bl and pl:
        d = at(bl) - at(pl)
        read.append("BP swing lifts the ball more than the park's game average at the same height (uphill)." if d >= 5 else
                    "BP swing is flatter than the park's game average." if d <= -5 else "BP swing plane is about the park average.")
    if bl and gl:
        d = at(gl) - at(bl)
        if abs(d) >= 5:
            read.append(f"In games he hits it {abs(d):.0f} deg {'higher' if d > 0 else 'lower'} than in BP at the same pitch height "
                        "-- the swing changes against live pitching.")
        else:
            read.append("His game swing plane matches his BP swing plane.")
    if bl and abs(bl[1]) >= 0:
        slope = bl[1]
        read.append(f"Launch angle changes {slope:+.0f} deg per foot of pitch height in BP "
                    + ("(lifts high pitches more)." if slope > 3 else "(lifts low pitches more)." if slope < -3 else "(about the same at every height)."))
    return {"bp_points": bpts, "bp_line": bl, "game_line": gl, "park_line": pl, "read": read,
            "n_bp": len(bpts), "n_game": len(gpts), "min": MIN_LA_FIT}
