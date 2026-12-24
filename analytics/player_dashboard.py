"""
GBO -- Player dashboard data (Dec 20 2026, Ryker).

Stats only, so players can land on it now with stats-only mode on. When the
mode is off, shiny_app/modules/dashboard.py adds the old development
sections (testing rings, Movement Flag, today's schedule) under it.

Per side (pitching / hitting; a two-way player gets a toggle):
  last_outing   his most recent game: line, fastball velo, whiffs, strike %
                (pitching) or H-AB / BB / K / QAB and each PA's result (hitting)
  season_line   key season numbers with D2 percentiles (analytics/d2_percentiles,
                regulars only: 15 IP / 50 PA) and a last-5-games trend arrow
                (only once he has more than 5 games, and 3+ IP / 10+ PA in them)
Shared:
  next_game     next opponent, date, and whether a scouting report on them is
                published (coach_dashboard.next_game + AdvanceReport)
  recent_work   latest bullpens (pitchers) or BP days (hitters), new video,
                and the last finished week for his weekly report

Season = the season of the most recent Final game (same default as the
Coach Dashboard), so the offseason still shows last season's numbers.
"""

from datetime import date, timedelta

import game_stats
from analytics import d2_percentiles as d2
from pitch_type_config import FASTBALL_TYPES
from plate_discipline import SWING_OUTCOMES, WHIFF_OUTCOMES

LAST_N = 5
MIN_RECENT_IP = 3.0
MIN_RECENT_PA = 10
RECENT_DAYS = 14

# stat, format, lower is better, trend threshold (last 5 vs season)
PITCHING_STATS = [("ERA", "{:.2f}", True, 0.75), ("FIP", "{:.2f}", True, 0.75), ("WHIP", "{:.2f}", True, 0.15),
                  ("K%", "{:.1f}%", False, 3.0), ("BB%", "{:.1f}%", True, 2.0), ("K-BB%", "{:.1f}%", False, 3.0)]
HITTING_STATS = [("AVG", "{:.3f}", False, 0.030), ("OBP", "{:.3f}", False, 0.030), ("SLG", "{:.3f}", False, 0.050),
                 ("OPS", "{:.3f}", False, 0.070), ("wOBA", "{:.3f}", False, 0.030),
                 ("K%", "{:.1f}%", True, 3.0), ("BB%", "{:.1f}%", False, 2.0)]


# =============================================================================
# Which sides, which season
# =============================================================================

def sides(db, player):
    """["pitching"], ["hitting"] or both (pitching first) -- from his flag
    plus whether he has game data on each side."""
    from analytics.player_report import pitcher_games
    from analytics.hitter_report import hitter_games
    pid = player.player_id
    has_p = bool(player.is_pitcher) or bool(pitcher_games(db, pid))
    has_h = (not player.is_pitcher) or bool(hitter_games(db, pid))
    out = (["pitching"] if has_p else []) + (["hitting"] if has_h else [])
    return out or ["hitting"]


def default_season(db):
    from analytics.coach_dashboard import dashboard_seasons
    s = dashboard_seasons(db)
    return s[0] if s else (None, None)


# =============================================================================
# Last outing
# =============================================================================

def _game_info(g):
    from analytics.today import _game_line
    return _game_line(g)


def fastball_velo(db, pitches):
    """(avg, max, n) over his fastballs, Rapsodo first, SmartPark to fill."""
    from models import RapsodoPitch, SmartParkPitch
    fb = [p for p in pitches if p.pitch_type is not None and p.pitch_type.type_name in FASTBALL_TYPES]
    ids = [p.game_pitch_id for p in fb]
    if not ids:
        return None
    velo = {gid: float(v) for gid, v in db.query(RapsodoPitch.game_pitch_id, RapsodoPitch.velocity)
            .filter(RapsodoPitch.game_pitch_id.in_(ids), RapsodoPitch.velocity.isnot(None)).all()}
    for gid, v in (db.query(SmartParkPitch.game_pitch_id, SmartParkPitch.rel_speed)
                   .filter(SmartParkPitch.game_pitch_id.in_(ids), SmartParkPitch.rel_speed.isnot(None)).all()):
        velo.setdefault(gid, float(v))
    vals = [velo[i] for i in ids if i in velo]
    if not vals:
        return None
    return sum(vals) / len(vals), max(vals), len(vals)


def last_pitching(db, player_id, today=None):
    from analytics.player_report import pitcher_games, pitcher_pitches
    today = today or date.today()
    games = [g for g in pitcher_games(db, player_id) if g.game_date and g.game_date <= today]
    if not games:
        return None
    g = games[0]
    pitches = pitcher_pitches(db, player_id, game_id=g.game_id)
    line = game_stats.pitching_line_for(db, player_id, pitches)
    thrown = [p for p in pitches if getattr(p, "is_pitch", True) is not False]
    swings = sum(1 for p in thrown if p.pitch_outcome in SWING_OUTCOMES)
    whiffs = sum(1 for p in thrown if p.pitch_outcome in WHIFF_OUTCOMES)
    fv = fastball_velo(db, thrown)
    return {**_game_info(g), "side": "pitching", "stats": [
        ("IP", line.get("IP")), ("H", line.get("H Allowed")), ("R", line.get("Runs Allowed")),
        ("ER", line.get("ER Allowed")), ("BB", line.get("BB")), ("K", line.get("K")),
        ("Pitches", line.get("Pitches")), ("Strike %", line.get("Strike %")),
        ("Whiffs", f"{whiffs} of {swings} swings" if swings else "0"),
        ("FB velo", f"{fv[0]:.1f} avg / {fv[1]:.1f} max" if fv else "—"),
    ]}


def last_hitting(db, player_id, today=None):
    from analytics.hitter_report import hitter_games, hitter_pitches
    today = today or date.today()
    games = [g for g in hitter_games(db, player_id) if g.game_date and g.game_date <= today]
    if not games:
        return None
    g = games[0]
    pitches = hitter_pitches(db, player_id, game_id=g.game_id)
    line = game_stats.compute_batting_line(pitches)
    pas = [p.ab_outcome for p in pitches if getattr(p, "ab_outcome", None)]
    return {**_game_info(g), "side": "hitting", "stats": [
        ("H-AB", f"{line.get('H', 0)}-{line.get('AB', 0)}"), ("BB", line.get("BB")), ("K", line.get("K")),
        ("RBI", line.get("RBI")), ("QAB", f"{line.get('QAB', 0)} of {line.get('PA', 0)}"),
    ], "pas": pas}


# =============================================================================
# Season line vs D2
# =============================================================================

def _fmt(spec, v):
    if v is None:
        return "—"
    out = spec.format(v)
    return out[1:] if spec == "{:.3f}" and out.startswith("0.") else out   # .250, not 0.250


def _season_rows(values, recent_values, recent_ok, pcts, specs):
    rows = []
    for stat, spec, lower_better, thresh in specs:
        v, r = values.get(stat), recent_values.get(stat) if recent_ok else None
        trend = None
        if v is not None and r is not None and abs(r - v) >= thresh:
            better = (r < v) if lower_better else (r > v)
            trend = "up" if better else "down"
        rows.append({"stat": stat, "value": _fmt(spec, v), "d2_pct": pcts.get(stat),
                     "last5": _fmt(spec, r), "trend": trend})
    return rows


def _last_n_ids(games, n=LAST_N):
    return {g.game_id for g in games[:n]}


def season_pitching(db, player_id, season_id):
    from analytics.player_report import pitcher_games, pitcher_pitches
    pitches = pitcher_pitches(db, player_id, season_id=season_id)
    if not pitches:
        return None
    line = game_stats.pitching_line_for(db, player_id, pitches)
    games = pitcher_games(db, player_id, season_id=season_id)
    recent_ids = _last_n_ids(games)
    recent = [p for p in pitches if p.game_id in recent_ids]
    rline = game_stats.pitching_line_for(db, player_id, recent) if recent and len(games) > LAST_N else {}
    recent_ok = (d2._f(rline.get("IP (decimal)")) or 0) >= MIN_RECENT_IP
    qualified = d2.qualifies_pitcher(line)
    return {"side": "pitching", "sample": f"{line.get('IP')} IP", "qualified": qualified,
            "floor": f"{d2.MIN_IP:.0f} IP", "games": len(games),
            "rows": _season_rows(d2.pitcher_values(line), d2.pitcher_values(rline) if rline else {},
                                 recent_ok, d2.pitcher_percentiles(line), PITCHING_STATS)}


def season_hitting(db, player_id, season_id):
    from analytics.hitter_report import hitter_games, hitter_pitches
    pitches = hitter_pitches(db, player_id, season_id=season_id)
    if not pitches:
        return None
    line = game_stats.compute_batting_line(pitches)
    games = hitter_games(db, player_id, season_id=season_id)
    recent_ids = _last_n_ids(games)
    recent = [p for p in pitches if p.game_id in recent_ids]
    rline = game_stats.compute_batting_line(recent) if recent and len(games) > LAST_N else {}
    recent_ok = (rline.get("PA") or 0) >= MIN_RECENT_PA
    qualified = d2.qualifies_hitter(line)
    return {"side": "hitting", "sample": f"{line.get('PA', 0)} PA", "qualified": qualified,
            "floor": f"{d2.MIN_PA} PA", "games": len(games),
            "rows": _season_rows(d2.hitter_values(line), d2.hitter_values(rline) if rline else {},
                                 recent_ok, d2.hitter_percentiles(line), HITTING_STATS)}


# =============================================================================
# Next game + scouting report
# =============================================================================

SERIES_WINDOW_DAYS = 7      # a report's series date must be this close to the game
UNDATED_REPORT_DAYS = 30    # a report with no series date counts if made this recently


def next_game(db, today=None):
    from analytics.coach_dashboard import next_game as coach_next
    from models import AdvanceReport
    ng = coach_next(db, today)
    if ng is None:
        return None
    report = None
    if ng.get("opponent_team_id") and not ng.get("intrasquad"):
        # Dec 24 2026, Ryker: only a report for THIS series -- series date
        # within a week of the game, or (no series date) made in the last 30 days.
        from datetime import date as _date, datetime as _dt, timedelta
        from sqlalchemy import and_, or_
        gd = ng.get("date") or today or _date.today()
        now = _dt.combine(today or _date.today(), _dt.min.time())
        r = (db.query(AdvanceReport).filter(
                AdvanceReport.opponent_team_id == ng["opponent_team_id"],
                AdvanceReport.published.is_(True),
                or_(and_(AdvanceReport.series_date.isnot(None),
                         AdvanceReport.series_date >= gd - timedelta(days=SERIES_WINDOW_DAYS),
                         AdvanceReport.series_date <= gd + timedelta(days=SERIES_WINDOW_DAYS)),
                    and_(AdvanceReport.series_date.is_(None),
                         AdvanceReport.created_at >= now - timedelta(days=UNDATED_REPORT_DAYS))))
             .order_by(AdvanceReport.updated_at.desc()).first())
        if r is not None:
            report = {"report_id": r.report_id, "title": r.title, "series_date": r.series_date}
    return {**ng, "report": report}


# =============================================================================
# Recent work
# =============================================================================

def recent_bullpens(db, player_id, limit=3):
    """Latest bullpens; pitch count = max of BullpenPitch / Rapsodo / Command
    rows for the session (same no-double-count rule as workload_queries)."""
    from models import BullpenPitch, BullpenSession, BullpenType, CommandPitch, RapsodoPitch
    from sqlalchemy import func
    sess = (db.query(BullpenSession.bullpen_id, BullpenSession.session_date, BullpenType.type_name)
            .outerjoin(BullpenType, BullpenType.bullpen_type_id == BullpenSession.bullpen_type_id)
            .filter(BullpenSession.player_id == player_id)
            .order_by(BullpenSession.session_date.desc(), BullpenSession.bullpen_id.desc()).limit(limit).all())
    ids = [b for b, _d, _t in sess]
    if not ids:
        return []

    def counts(model, pk):
        return dict(db.query(model.bullpen_id, func.count(pk)).filter(model.bullpen_id.in_(ids))
                    .group_by(model.bullpen_id).all())
    c = [counts(BullpenPitch, BullpenPitch.bullpen_pitch_id), counts(RapsodoPitch, RapsodoPitch.rapsodo_pitch_id),
         counts(CommandPitch, CommandPitch.command_pitch_id)]
    return [{"date": d, "type": t or "Bullpen", "pitches": max(x.get(b, 0) for x in c)} for b, d, t in sess]


def recent_bp(db, player_id, limit=3):
    from models import BPSession, BPSwing
    from sqlalchemy import func
    rows = (db.query(BPSession.session_date, func.count(BPSwing.bp_swing_id), func.avg(BPSwing.exit_speed),
                     func.max(BPSwing.exit_speed))
            .join(BPSwing, BPSwing.bp_session_id == BPSession.bp_session_id)
            .filter(BPSwing.player_id == player_id)
            .group_by(BPSession.session_date).order_by(BPSession.session_date.desc()).limit(limit).all())
    return [{"date": d, "swings": n, "ev_avg": float(a) if a is not None else None,
             "ev_max": float(m) if m is not None else None} for d, n, a, m in rows]


def recent_video(db, player_id, today=None):
    """(new in the last RECENT_DAYS, latest date) across his uploads and
    game clips matched to his pitches / at-bats."""
    from models import Game, GamePitch, GameVideoClip, Video
    from sqlalchemy import or_
    today = today or date.today()
    since = today - timedelta(days=RECENT_DAYS)
    dates = [d for (d,) in db.query(Video.recorded_date).filter(Video.player_id == player_id).all() if d]
    dates += [c.date() for (c,) in db.query(Video.created_at)
              .filter(Video.player_id == player_id, Video.recorded_date.is_(None)).all() if c]
    dates += [d for (d,) in db.query(Game.game_date)
              .join(GameVideoClip, GameVideoClip.game_id == Game.game_id)
              .join(GamePitch, GamePitch.game_pitch_id == GameVideoClip.matched_game_pitch_id)
              .filter(or_(GamePitch.our_player_id == player_id, GamePitch.opponent_our_player_id == player_id))
              .all() if d]
    return {"new": sum(1 for d in dates if d >= since), "latest": max(dates) if dates else None, "days": RECENT_DAYS}


def recent_work(db, player_id, side, today=None):
    from analytics import weekly_report
    today = today or date.today()
    return {"side": side,
            "bullpens": recent_bullpens(db, player_id) if side == "pitching" else None,
            "bp": recent_bp(db, player_id) if side == "hitting" else None,
            "video": recent_video(db, player_id, today),
            "week": weekly_report.last_completed_week(today)}


# =============================================================================
# One call for the page
# =============================================================================

def build(db, player, side=None, today=None):
    today = today or date.today()
    avail = sides(db, player)
    side = side if side in avail else avail[0]
    season_id, season_name = default_season(db)
    pid = player.player_id
    last = last_pitching(db, pid, today) if side == "pitching" else last_hitting(db, pid, today)
    season = None
    if season_id is not None:
        season = season_pitching(db, pid, season_id) if side == "pitching" else season_hitting(db, pid, season_id)
    return {"player": player, "sides": avail, "side": side, "season_name": season_name,
            "last": last, "season": season, "next": next_game(db, today),
            "work": recent_work(db, pid, side, today)}
