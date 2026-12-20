"""
GBO -- BP score queries (Dec 10 2026, Ryker). DB side of analytics/bp_score.py:
loads BP days, picks the baseline (same BP type, earlier days) and scores
each hitter-day against his focus for that date.
"""
from collections import defaultdict

from analytics import bp_score as bp


def _hitter_days(db, bp_type=None, player_id=None, before=None, pregame=None):
    """{(session_id, player_id): (session, [swing dicts])} ordered by date.
    pregame=True/False keeps only pregame / practice sessions (Ryker: separate baselines)."""
    from models import BPSession, BPSwing
    q = db.query(BPSwing, BPSession).join(BPSession, BPSwing.bp_session_id == BPSession.bp_session_id)
    if bp_type:
        q = q.filter(BPSession.bp_type == bp_type)
    if player_id is not None:
        q = q.filter(BPSwing.player_id == player_id)
    if before is not None:
        q = q.filter(BPSession.session_date < before)
    if pregame is not None:
        q = q.filter(BPSession.is_pregame.is_(bool(pregame)))
    q = q.filter(BPSwing.player_id.isnot(None)).order_by(BPSession.session_date, BPSession.bp_session_id, BPSwing.swing_no)
    out = {}
    for sw, s in q.all():
        out.setdefault((s.bp_session_id, sw.player_id), (s, []))[1].append(bp.swing_dict(sw))
    return out


def focus_for(db, player_id, d):
    from models import BPDailyFocus
    return db.query(BPDailyFocus).filter(BPDailyFocus.player_id == player_id, BPDailyFocus.focus_date == d).first()


def _means(rows):
    """{metric key: average over his baseline days} (only metrics he has)."""
    out = {}
    for k in bp.METRICS:
        v = [r.get(k) for r in rows if r and r.get(k) is not None]
        if v:
            out[k] = round(sum(v) / len(v), 1)
    return out


def score_hitter_day(db, session, player_id, swings, focus_row=None):
    """score_day for one hitter in one session, with his baseline from earlier same-type days."""
    focus_row = focus_row if focus_row is not None else focus_for(db, player_id, session.session_date)
    metrics = (focus_row.focus.metrics if focus_row and focus_row.focus else None)
    prior = _hitter_days(db, session.bp_type, before=session.session_date, pregame=bool(session.is_pregame))
    # Machine days (Ryker): compare to the same machine setting (pitch type + hand) once he has
    # MIN_HISTORY of them; otherwise every machine day of his.
    same_setting = False
    if session.bp_type == "Machine" and session.machine_pitch_type_id:
        key = (session.machine_pitch_type_id, session.machine_hand)
        same = {k: v for k, v in prior.items() if (v[0].machine_pitch_type_id, v[0].machine_hand) == key}
        if sum(1 for (sid, pid) in same if pid == player_id) >= bp.MIN_HISTORY:
            prior, same_setting = same, True
    his = [bp.session_metrics(sw) for (sid, pid), (s, sw) in prior.items() if pid == player_id]
    team = [bp.session_metrics(sw) for (sid, pid), (s, sw) in prior.items()]
    out = {"focus": focus_row.focus.focus_name if focus_row and focus_row.focus else None,
           "note": focus_row.coach_note if focus_row else None,
           "all": bp.session_metrics(swings), "rounds": bp.ev_by_round(swings),
           "balls": sum(1 for s in swings if s.get("ev") is not None), "swings": len(swings),
           "normal_all": _means(his), "same_setting": same_setting}
    if metrics:
        out.update(bp.score_day(swings, metrics, his, team))
        kind = "pregame" if session.is_pregame else "practice"
        btype = bp.BP_TYPES.get(session.bp_type, session.bp_type).lower()
        out["baseline"] = (f"his own {kind} {btype} days" + (" on the same machine setting" if same_setting else "")
                           if out.get("baseline_his") else f"the team's {kind} {btype} days (until he has {bp.MIN_HISTORY})")
    else:
        out.update({"score": None, "metrics": [], "reason": "No focus set for this day.", "baseline": None})
    return out


def session_board(db, session_id):
    """Every hitter in one BP session: [{player_id, name, focus, score, balls, reason}]."""
    from models import BPSession, Player
    s = db.query(BPSession).filter(BPSession.bp_session_id == session_id).first()
    if s is None:
        return None, []
    days = {pid: sw for (sid, pid), (_, sw) in _hitter_days(db, s.bp_type).items() if sid == session_id}
    players = {p.player_id: p for p in db.query(Player).filter(Player.player_id.in_(list(days) or [-1])).all()}
    rows = []
    for pid, sw in days.items():
        r = score_hitter_day(db, s, pid, sw)
        p = players.get(pid)
        rows.append({"player_id": pid, "name": f"{p.first_name} {p.last_name}" if p else str(pid),
                     "focus": r["focus"], "score": r["score"], "balls": r["balls"], "reason": r["reason"],
                     "hard": r["all"].get("hard_hit_pct"), "ev90": r["all"].get("ev90")})
    rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), r["name"]))
    return s, rows


def player_history(db, player_id):
    """His scored BP days, oldest first: [{date, type, session_id, focus, score, balls}]."""
    out = []
    for (sid, pid), (s, sw) in _hitter_days(db, player_id=player_id).items():
        r = score_hitter_day(db, s, pid, sw)
        out.append({"date": s.session_date, "type": s.bp_type, "session_id": sid, "focus": r["focus"], "pregame": bool(s.is_pregame),
                    "score": r["score"], "balls": r["balls"], "detail": r})
    return out


# ------------------------------------------------------------------ session summary (Dec 10 2026, Ryker)
FLAG_HARD_DROP = 15.0    # hard-hit % points below his normal
FLAG_EV90_DROP = 3.0     # mph below his normal 90th-pct exit velo
FLAG_HIGH, FLAG_LOW = 80, 20


def _read(r):
    """One plain sentence on his focus: the focus number that moved most vs his normal."""
    ms = [m for m in r.get("metrics") or [] if m["value"] is not None and m["base"] is not None]
    if not ms:
        return None
    m = max(ms, key=lambda m: abs((m["score"] or 50) - 50))
    unit = "%" if m["unit"] == "%" else f" {m['unit']}"
    diff = m["value"] - m["base"]
    word = "up" if diff > 0 else "down"
    pts = " points" if m["unit"] == "%" else ""
    return f"{m['label']}: {m['value']:.0f}{unit} -- {word} {abs(diff):.0f}{pts or unit} from his normal {m['base']:.0f}{unit}."


def bp_xwobacon(db, swings):
    """(xwOBAcon, balls) for BP swing dicts (Dec 18 2026, Ryker): xwOBA on
    contact from exit velo + launch angle + direction, same model as games
    (analytics/xwoba.py). Contact quality only -- BP has no defense, so there
    is no "actual" to compare. None until the model is switched on or under
    xwoba.MIN_BIP_CON balls."""
    from analytics import xwoba
    m = xwoba.model(db)
    if m is None:
        return None, 0
    balls = [(s["ev"], s["la"], xwoba.spray_bucket(s.get("dir"), s.get("side")))
             for s in swings if s.get("ev") is not None and s.get("la") is not None]
    if len(balls) < xwoba.MIN_BIP_CON:
        return None, len(balls)
    v = xwoba.xwobacon(balls, m)
    return (round(v, 3) if v is not None else None), len(balls)


def hitter_summary(db, session, player_id, swings, name):
    r = score_hitter_day(db, session, player_id, swings)
    batted = [s for s in swings if s.get("ev") is not None]
    top = sorted(batted, key=lambda s: s["ev"], reverse=True)[:3]
    longest = max((s["dist"] for s in batted if s.get("dist")), default=None)
    trend = []
    if r["focus"]:
        for h in player_history(db, player_id):
            if h["focus"] == r["focus"] and h["date"] <= session.session_date and h["score"] is not None:
                trend.append((h["date"], h["score"]))
        trend = trend[-5:]
    est = bp._m_bat_speed(swings)
    xcon, _n = bp_xwobacon(db, swings)
    xcon_normal = None
    if xcon is not None:   # his normal: every earlier day of this BP type
        prior = [x for (_sid, _pid), (_s, sw) in _hitter_days(db, session.bp_type, player_id=player_id,
                                                               before=session.session_date).items() for x in sw]
        xcon_normal = bp_xwobacon(db, prior)[0]
    return {"xwobacon": xcon, "xwobacon_normal": xcon_normal,"player_id": player_id, "name": name, **r, "read": _read(r),
            "top_ev": [round(s["ev"], 1) for s in top], "longest": round(longest) if longest else None,
            "spray": [(s["dir"], s.get("dist"), s["ev"]) for s in batted if s.get("dir") is not None],
            "locs": [(s["px"], s["pz"], s.get("ev")) for s in swings if s.get("px") is not None and s.get("pz") is not None],
            "side": next((s["side"] for s in swings if s.get("side")), None),
            "trend": trend, "bat_speed": round(est[0], 1) if est[0] is not None else None,
            "bat_measured": sum(1 for s in swings if s.get("bat")) >= 3}


def _flags(h):
    out = []
    if not h["focus"]:
        out.append("No focus set")
    if h["balls"] < bp.MIN_BALLS:
        out.append(f"Thin session ({h['balls']} batted balls)")
    n, a = h["normal_all"], h["all"]
    if a.get("hard_hit_pct") is not None and n.get("hard_hit_pct") is not None and a["hard_hit_pct"] <= n["hard_hit_pct"] - FLAG_HARD_DROP:
        out.append(f"Hard-hit % down {n['hard_hit_pct'] - a['hard_hit_pct']:.0f} points -- check in")
    if a.get("ev90") is not None and n.get("ev90") is not None and a["ev90"] <= n["ev90"] - FLAG_EV90_DROP:
        out.append(f"Top-end exit velo down {n['ev90'] - a['ev90']:.1f} mph")
    w = h.get("workload") or {}
    if w.get("ratio") is not None and w["ratio"] >= 1.3:
        out.append(f"Swing spike: {w['last7']} swings in 7 days vs {w['weekly_avg']:.0f} a normal week")
    if h["score"] is not None and h["score"] >= FLAG_HIGH:
        out.append(f"Big day on his focus ({h['score']})")
    if h["score"] is not None and h["score"] <= FLAG_LOW:
        out.append(f"Well below normal on his focus ({h['score']})")
    return out


def game_line(db, player_id, game_id):
    """That night's game for one hitter: box line + quality numbers (None until the game is charted)."""
    from analytics import bp_game
    from game_stats import get_batting_pitches, compute_batting_line
    ps = get_batting_pitches(db, player_id, game_id=game_id)
    if not ps:
        return None
    line = compute_batting_line(ps)
    r = bp_game.game_results(db, player_id, [game_id]) or {}
    bits = [f"{line.get('H', 0)}-for-{line.get('AB', 0)}"]
    for k, lab in (("2B", "2B"), ("3B", "3B"), ("HR", "HR"), ("BB", "BB"), ("HBP", "HBP"), ("K", "K")):
        n = line.get(k) or 0
        if n:
            bits.append(f"{n} {lab}" if n > 1 else lab)
    return {"box": ", ".join(bits), "PA": line.get("PA"), "QAB": line.get("QAB"), "wOBA": line.get("wOBA"), **r}


def session_summary(db, session_id, only_player_id=None):
    """Everything the BP summary sheet shows. only_player_id -> just that hitter (player view: no team page)."""
    from models import BPSession, Player, PitchType, BPSwing, BPGroup, Game, BPRoundTag
    from analytics import bp_game, bp_situations, bp_research
    groups = {g.bp_group_id: g for g in db.query(BPGroup).all()}
    s = db.query(BPSession).filter(BPSession.bp_session_id == session_id).first()
    if s is None:
        return None
    days = {pid: sw for (sid, pid), (_, sw) in _hitter_days(db, s.bp_type).items() if sid == session_id}
    tags = {t.round_no: t.situation for t in db.query(BPRoundTag).filter(BPRoundTag.bp_session_id == session_id).all()}
    matchup = bp_research.pitcher_profile(db, s.matchup_opponent_player_id) if s.matchup_opponent_player_id else None
    if matchup:   # baseline for the matchup score: his earlier days of this BP type, practice + pregame
        prior_all = _hitter_days(db, s.bp_type, before=s.session_date)
    if only_player_id is not None:
        days = {k: v for k, v in days.items() if k == only_player_id}
    players = {p.player_id: p for p in db.query(Player).filter(Player.player_id.in_(list(days) or [-1])).all()}
    hitters = []
    for pid, sw in days.items():
        p = players.get(pid)
        h = hitter_summary(db, s, pid, sw, f"{p.first_name} {p.last_name}" if p else str(pid))
        h["workload"] = bp_game.workload(db, pid, s.session_date)
        gid = next((x.bp_group_id for x in db.query(BPSwing).filter(BPSwing.bp_session_id == s.bp_session_id,
                                                                      BPSwing.player_id == pid, BPSwing.bp_group_id.isnot(None)).limit(1)), None)
        g = groups.get(gid)
        h["group"], h["group_order"] = (g.group_name, g.hit_order) if g else (None, 99)
        h["flags"] = _flags(h)
        h["game"] = game_line(db, pid, s.game_id) if s.is_pregame and s.game_id else None
        h["situations"] = bp_situations.by_situation(sw, tags) if tags else {}
        if matchup:
            his = [bp.session_metrics(x) for (sid_, pid_), (_, x) in prior_all.items() if pid_ == pid]
            team_ = [bp.session_metrics(x) for (_, x) in prior_all.values()]
            h["matchup"] = bp.score_day(sw, bp_research.MATCHUP_METRICS, his, team_)
        hitters.append(h)
    hitters.sort(key=lambda h: (h["group_order"], h["score"] is None, -(h["score"] or 0), h["name"]))
    game = db.query(Game).filter(Game.game_id == s.game_id).first() if s.game_id else None
    pt = db.query(PitchType).filter(PitchType.pitch_type_id == s.machine_pitch_type_id).first() if s.machine_pitch_type_id else None
    all_sw = [x for sw in days.values() for x in sw]
    prior = _hitter_days(db, s.bp_type, before=s.session_date, pregame=bool(s.is_pregame))
    by_session = {}
    for (sid, pid), (_, sw) in prior.items():
        by_session.setdefault(sid, []).extend(sw)
    team_normal = _means([bp.session_metrics(sw) for sw in by_session.values()])
    batted = [x for x in all_sw if x.get("ev") is not None]
    best_ev = sorted(((x["ev"], n) for n, sw in ((h["name"], days[h["player_id"]]) for h in hitters)
                      for x in sw if x.get("ev") is not None), reverse=True)[:3]
    long_balls = sorted(((x["dist"], n) for n, sw in ((h["name"], days[h["player_id"]]) for h in hitters)
                         for x in sw if x.get("dist")), reverse=True)[:3]
    sit_team = {}
    for sit in set(tags.values()):
        d_ = sum(h["situations"].get(sit, {}).get("done", 0) for h in hitters)
        n_ = sum(h["situations"].get(sit, {}).get("n", 0) for h in hitters)
        sit_team[sit] = {"done": d_, "n": n_, "pct": round(100 * d_ / n_) if n_ else None}
    return {"kind": "Pregame" if s.is_pregame else "Practice", "tags": tags, "situations": sit_team,
            "matchup": matchup, "matchup_text": bp_research.profile_text(matchup) if matchup else None,
            "session": {"id": s.bp_session_id, "is_pregame": bool(s.is_pregame),
                        "matchup_vs": matchup["name"] if matchup else None, "date": s.session_date, "type": s.bp_type, "label": s.label,
                        "machine": (f"{s.machine_hand + 'HP ' if s.machine_hand else ''}{pt.type_name if pt else ''}".strip()
                                    + (f", {s.machine_speed:.0f} mph" if s.machine_speed else "")) if s.bp_type == "Machine" else None,
                        "pregame": (f"Pregame vs {game.opponent_team.team_name if game.opponent_team else (game.opponent_name or 'Intrasquad')}"
                                    + (f", first pitch {s.first_pitch_time:%I:%M %p}".replace(" 0", " ") if s.first_pitch_time else ""))
                                   if s.is_pregame and game else ("Pregame" if s.is_pregame else None)},
            "hitters": hitters, "swings": len(all_sw), "batted": len(batted),
            "team": bp.session_metrics(all_sw), "team_normal": team_normal,
            "team_xwobacon": bp_xwobacon(db, all_sw)[0],
            "spray_split": {z: sum(1 for x in batted if bp.spray(x) == z) for z in ("pull", "center", "oppo")},
            "rounds": bp.ev_by_round(all_sw),
            "top_scores": sorted([(h["name"], h["focus"], h["score"]) for h in hitters if h["score"] is not None], key=lambda t: -t[2])[:3],
            "best_ev": [(round(e, 1), n) for e, n in best_ev], "long_balls": [(round(d), n) for d, n in long_balls]}
