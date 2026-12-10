"""
GBO -- BP swing workload + pregame BP vs game results (Dec 10 2026, Ryker).

"Track number of swings for workload. Look at trends between BP and in-game
performance. Try to find the ideal amount of swings for each hitter. Figure
out what approach works for them pregame."

Workload: SmartPark BP swings + extra swings SmartPark can't see (tee, flips,
cage -- bp_extra_swings) per day; 7-day total vs his 28-day weekly average
(same idea as throwing workload's ratio).

Pregame BP vs games: every pregame BP session is linked to that day's game.
For each hitter, his pregame BP days are grouped by one choice at a time --
swing count, BP type, focus, BP group, minutes before first pitch, and how BP
went vs his normal -- and his game results are pooled per group (wOBA, OPS,
QAB %, hard-hit %, exit velo, chase %, whiff %, zone swing %).

Read it as early trends: a group needs MIN_GAMES games to be compared, and
nothing is called a "best" until he has FIRM_GAMES pregame-linked games.
"""
from collections import defaultdict
from datetime import datetime, timedelta

from analytics import bp_score as bp

MIN_GAMES = 3
MIN_WORKLOAD_DAYS = 14   # days of logged swings before a 7-day vs normal ratio is shown
FIRM_GAMES = 15
HARD_EV = 95.0
SWING_BUCKETS = ((0, 20, "Under 20"), (20, 30, "20-29"), (30, 40, "30-39"), (40, 50, "40-49"), (50, 10 ** 6, "50+"))
MINUTE_BUCKETS = ((0, 45, "Under 45 min"), (45, 75, "45-74 min"), (75, 105, "75-104 min"), (105, 10 ** 6, "105+ min"))
EXTRA_KINDS = ("Tee", "Flips", "Cage", "Machine (untracked)", "Other")
FACTORS = {"swings": "Pregame swings", "type": "BP type", "focus": "Focus", "group": "BP group",
           "minutes": "Minutes before first pitch", "bp_quality": "How BP went (hard-hit % vs his normal)"}


def _bucket(v, buckets):
    if v is None:
        return None
    for lo, hi, label in buckets:
        if lo <= v < hi:
            return label
    return None


# ------------------------------------------------------------------ workload
def daily_swings(db, player_id, start=None, end=None):
    """{date: {'tracked': n, 'extra': n, 'pregame': n, 'total': n}}"""
    from models import BPSwing, BPSession, BPExtraSwings
    out = defaultdict(lambda: {"tracked": 0, "extra": 0, "pregame": 0, "total": 0})
    q = (db.query(BPSession.session_date, BPSession.is_pregame).join(BPSwing, BPSwing.bp_session_id == BPSession.bp_session_id)
         .filter(BPSwing.player_id == player_id))
    if start:
        q = q.filter(BPSession.session_date >= start)
    if end:
        q = q.filter(BPSession.session_date <= end)
    for d, pre in q.all():
        out[d]["tracked"] += 1
        out[d]["pregame"] += 1 if pre else 0
    q = db.query(BPExtraSwings).filter(BPExtraSwings.player_id == player_id)
    if start:
        q = q.filter(BPExtraSwings.swing_date >= start)
    if end:
        q = q.filter(BPExtraSwings.swing_date <= end)
    for e in q.all():
        out[e.swing_date]["extra"] += e.swings
        out[e.swing_date]["pregame"] += e.swings if e.is_pregame else 0
    for v in out.values():
        v["total"] = v["tracked"] + v["extra"]
    return dict(out)


def workload(db, player_id, on_date):
    """Today, last 7 days, 28-day weekly average, and the 7-day vs 28-day ratio."""
    days = daily_swings(db, player_id, on_date - timedelta(days=27), on_date)
    tot = lambda n: sum(v["total"] for d, v in days.items() if (on_date - d).days < n)
    s7, s28 = tot(7), tot(28)
    # Weekly average over the days he's actually had logged swings (up to 28), so a new
    # hitter isn't flagged as a "spike" against empty weeks. No ratio until MIN_WORKLOAD_DAYS.
    first = min((d for d, v in days.items() if v["total"]), default=None)
    span = min(28, (on_date - first).days + 1) if first else 0
    weekly = s28 / (span / 7.0) if span >= MIN_WORKLOAD_DAYS else None
    return {"today": days.get(on_date, {}).get("total", 0), "tracked_today": days.get(on_date, {}).get("tracked", 0),
            "extra_today": days.get(on_date, {}).get("extra", 0), "last7": s7, "weekly_avg": round(weekly, 1) if weekly else None,
            "ratio": round(s7 / weekly, 2) if weekly else None}


def team_workload(db, player_ids, on_date):
    return {pid: workload(db, pid, on_date) for pid in player_ids}


# ------------------------------------------------------------------ pregame BP days
def pregame_days(db, player_id):
    """One row per game he had pregame BP for: the BP choices + the game it fed."""
    from models import BPSession, BPSwing, BPGroup, BPExtraSwings
    from analytics import bp_report
    groups = {g.bp_group_id: g for g in db.query(BPGroup).all()}
    sess = (db.query(BPSession).join(BPSwing, BPSwing.bp_session_id == BPSession.bp_session_id)
            .filter(BPSession.is_pregame.is_(True), BPSession.game_id.isnot(None), BPSwing.player_id == player_id)
            .distinct().all())
    by_game = defaultdict(list)
    for s in sess:
        by_game[s.game_id].append(s)
    out = []
    for gid, ss in by_game.items():
        d = ss[0].session_date
        swings, types, last_t, grp, focus, score, quality = 0, set(), None, None, None, None, None
        for s in sorted(ss, key=lambda s: s.bp_session_id):
            rows = (db.query(BPSwing).filter(BPSwing.bp_session_id == s.bp_session_id, BPSwing.player_id == player_id).all())
            swings += len(rows)
            types.add(bp.BP_TYPES.get(s.bp_type, s.bp_type))
            ts = [r.swing_time for r in rows if r.swing_time]
            if ts and (last_t is None or max(ts) > last_t):
                last_t = max(ts)
            g = next((r.bp_group_id for r in rows if r.bp_group_id), None)
            grp = grp or (groups[g] if g in groups else None)
            r = bp_report.score_hitter_day(db, s, player_id, [bp.swing_dict(x) for x in rows])
            focus = focus or r["focus"]
            score = score if score is not None else r["score"]
            hh, norm = r["all"].get("hard_hit_pct"), r["normal_all"].get("hard_hit_pct")
            if hh is not None and norm is not None and quality is None:
                quality = "Above his normal" if hh >= norm + 5 else ("Below his normal" if hh <= norm - 5 else "About normal")
        extra = sum(e.swings for e in db.query(BPExtraSwings).filter(
            BPExtraSwings.player_id == player_id, BPExtraSwings.swing_date == d, BPExtraSwings.is_pregame.is_(True)).all())
        fp = next((s.first_pitch_time for s in ss if s.first_pitch_time), None)
        minutes = None
        if fp and last_t:
            minutes = int((datetime.combine(d, fp) - last_t).total_seconds() // 60)
            minutes = minutes if minutes >= 0 else None
        total = swings + extra
        out.append({"game_id": gid, "date": d, "swings": total, "tracked": swings, "extra": extra,
                    "type": " + ".join(sorted(types)), "focus": focus or "No focus", "score": score,
                    "group": f"{grp.hit_order}. {grp.group_name}" if grp else "No group", "minutes": minutes,
                    "bp_quality": quality or "Not enough BP data",
                    "swings_bucket": _bucket(total, SWING_BUCKETS), "minutes_bucket": _bucket(minutes, MINUTE_BUCKETS)})
    out.sort(key=lambda r: r["date"])
    return out


# ------------------------------------------------------------------ game results
def game_results(db, player_id, game_ids):
    """Pooled game results across these games."""
    from models import SmartParkPitch
    from game_stats import get_batting_pitches, compute_batting_line
    from plate_discipline import compute_hitter_discipline
    pitches = []
    for gid in game_ids:
        pitches.extend(get_batting_pitches(db, player_id, game_id=gid))
    if not pitches:
        return None
    line = compute_batting_line(pitches)
    disc = compute_hitter_discipline(pitches)
    bip = [p.game_pitch_id for p in pitches if p.pitch_outcome == "In Play"]
    evs = [s.exit_speed for s in db.query(SmartParkPitch).filter(SmartParkPitch.game_pitch_id.in_(bip or [-1]),
                                                                  SmartParkPitch.exit_speed.isnot(None)).all()]
    return {"PA": line.get("PA"), "wOBA": line.get("wOBA"), "OPS": line.get("OPS"), "QAB %": line.get("QAB %"),
            "Hard-hit %": round(100 * sum(1 for e in evs if e >= HARD_EV) / len(evs), 1) if evs else None,
            "Avg EV": round(sum(evs) / len(evs), 1) if evs else None, "EV balls": len(evs),
            "Chase %": disc.get("Chase %"), "Whiff %": disc.get("Whiff %"), "Zone Swing %": disc.get("Zone Swing %")}


def _key(row, factor):
    return {"swings": row["swings_bucket"], "type": row["type"], "focus": row["focus"], "group": row["group"],
            "minutes": row["minutes_bucket"], "bp_quality": row["bp_quality"]}[factor]


def factor_table(db, player_id, days, factor):
    """[(label, games, results)] for one BP choice, his games pooled per group."""
    groups = defaultdict(list)
    for r in days:
        k = _key(r, factor)
        if k:
            groups[k].append(r["game_id"])
    order = {"swings": [b[2] for b in SWING_BUCKETS], "minutes": [b[2] for b in MINUTE_BUCKETS]}.get(factor)
    labels = [l for l in order if l in groups] if order else sorted(groups, key=lambda k: -len(groups[k]))
    return [(l, len(groups[l]), game_results(db, player_id, groups[l])) for l in labels]


def best_swings(table, total_games):
    """Plain-English lean on swing count: the bucket with the best wOBA among buckets with MIN_GAMES+."""
    ok = [(l, n, r) for l, n, r in table if n >= MIN_GAMES and r and r.get("wOBA") is not None]
    if len(ok) < 2:
        return f"Not enough pregame-BP games yet (needs {MIN_GAMES}+ games in at least two swing ranges)."
    l, n, r = max(ok, key=lambda t: t[2]["wOBA"])
    tag = "" if total_games >= FIRM_GAMES else f" -- early trend, only {total_games} games"
    return f"Best so far: {l} pregame swings ({n} games, {r['wOBA']:.3f} wOBA){tag}."


def hitter_analysis(db, player_id):
    days = pregame_days(db, player_id)
    tables = {f: factor_table(db, player_id, days, f) for f in FACTORS} if days else {}
    return {"days": days, "games": len(days), "tables": tables,
            "lean": best_swings(tables.get("swings", []), len(days)) if days else "No pregame BP linked to games yet."}
