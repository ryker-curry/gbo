"""
GBO -- Video pitch timing math (Nov 2026, Ryker). Data: video_pitch_timing,
filled by services/video_timing_import.py from gbo-tracker's AWRE video runs.

What's shown, per the Nov 27 2026 hand-timing check (15 PSU pitches):
  - Stretch (runners on): time to release, first move, time to plate -- used
    per pitch (release median miss ~0.04 s, first move ~0.05 s).
  - Hold time: team/pitcher trends only (median miss ~0.2 s per pitch).
  - Windup: release only (feeds tempo); windup timing isn't reliable yet.
  - Tempo: Savant-style median release-to-release between back-to-back
    pitches to the same batter, bases empty vs runners on.
Rows with review_status 'rejected' are left out of everything.
Dec 22 2026 (game-day upload, Ryker): rows still 'flagged' (waiting for review)
are left out of the numbers too; only the review page asks for them
(base_query(..., include_flagged=True)). 'auto' and 'confirmed' rows count.
"""

from collections import defaultdict
from statistics import median

from models import VideoPitchTiming

MIN_PAIRS = 3          # tempo shown with at least this many pitch pairs
TEMPO_MAX_GAP = 60.0   # longer gaps are breaks (mound visits, pickoffs), not tempo


def _f(x):
    return None if x is None else float(x)


def _med(vals):
    v = [x for x in vals if x is not None]
    return round(median(v), 2) if v else None


def _range(vals):
    v = sorted(x for x in vals if x is not None)
    if len(v) < 4:
        return None
    q = lambda p: v[min(len(v) - 1, int(round(p * (len(v) - 1))))]
    return (round(q(0.25), 2), round(q(0.75), 2))


def tempo(rows):
    """rows: VideoPitchTiming-like objects/dicts for ONE pitcher. Returns
    {'empty': (median, pairs), 'on': (median, pairs)}."""
    g = lambda r, k: getattr(r, k) if not isinstance(r, dict) else r.get(k)
    rs = sorted((r for r in rows if g(r, "release_epoch") is not None), key=lambda r: float(g(r, "release_epoch")))
    gaps = {"empty": [], "on": []}
    for a, b in zip(rs, rs[1:]):
        if g(a, "awre_atbat_id") != g(b, "awre_atbat_id"):
            continue
        d = float(g(b, "release_epoch")) - float(g(a, "release_epoch"))
        if 0 < d <= TEMPO_MAX_GAP:
            gaps["on" if g(b, "runners_on") else "empty"].append(d)
    return {k: (round(median(v), 1) if len(v) >= MIN_PAIRS else None, len(v)) for k, v in gaps.items()}


def summarize(rows):
    """Summary for one pitcher's rows (already filtered to non-rejected)."""
    from analytics import leg_lift
    st = [r for r in rows if r.runners_on and r.delivery == "Stretch"]
    legs = leg_lift.split(rows, leg_lift.label_rows(rows))
    ttr = [_f(r.time_to_release) for r in st]
    ttp = [_f(r.time_to_plate) for r in st]
    hold = [_f(r.hold_time) for r in st]
    t = tempo(rows)
    by_game = defaultdict(list)
    for r in st:
        by_game[r.game_date].append(r)
    trend = [{"Date": d.strftime("%m/%d/%y"), "Opponent": (rs[0].opponent_name or ""),
              "Pitches": len(rs),
              "Time to release": _med([_f(r.time_to_release) for r in rs]),
              "Time to plate": _med([_f(r.time_to_plate) for r in rs]),
              "Hold (median)": _med([_f(r.hold_time) for r in rs])}
             for d, rs in sorted(by_game.items(), reverse=True)]
    return {
        "pitches": len(rows), "stretch_pitches": len(st),
        "time_to_release": _med(ttr), "time_to_release_range": _range(ttr),
        "fastest_to_release": round(min(x for x in ttr if x is not None), 2) if any(x is not None for x in ttr) else None,
        "time_to_plate": _med(ttp),
        "plate_default_flight": any(r.flight_source == "default" for r in st if r.time_to_plate is not None),
        "hold": _med(hold), "hold_range": _range(hold),
        "tempo_empty": t["empty"][0], "tempo_empty_pairs": t["empty"][1],
        "tempo_on": t["on"][0], "tempo_on_pairs": t["on"][1],
        "trend": trend,
        "slide_pct": legs["slide_pct"], "slides": legs["slide"], "leg_labeled": legs["labeled"],
        "ttp_slide": legs["ttp_slide"], "ttp_normal": legs["ttp_normal"],
        "ttr_slide": legs["ttr_slide"], "ttr_normal": legs["ttr_normal"],
    }


def base_query(db, date_from=None, date_to=None, include_flagged=False):
    q = db.query(VideoPitchTiming).filter(VideoPitchTiming.active.is_(True),
                                          VideoPitchTiming.review_status != "rejected")
    if not include_flagged:
        q = q.filter(VideoPitchTiming.review_status != "flagged")
    if date_from:
        q = q.filter(VideoPitchTiming.game_date >= date_from)
    if date_to:
        q = q.filter(VideoPitchTiming.game_date <= date_to)
    return q


def pitcher_summary(db, player_id, date_from=None, date_to=None, game_id=None):
    q = base_query(db, date_from, date_to).filter(VideoPitchTiming.player_id == player_id)
    if game_id:
        q = q.filter(VideoPitchTiming.game_id == game_id)
    rows = q.all()
    return summarize(rows) if rows else None


def staff_table(db, date_from=None, date_to=None, team="ours"):
    """One row per pitcher for the Running Game page, slowest to fastest to the plate."""
    q = base_query(db, date_from, date_to)
    if team == "ours":
        q = q.filter(VideoPitchTiming.is_our_pitcher.is_(True))
    elif team == "opp":
        q = q.filter(VideoPitchTiming.is_our_pitcher.is_(False))
    groups = defaultdict(list)
    for r in q.all():
        key = ("p", r.player_id) if r.player_id else ("a", r.awre_pitcher_id or r.pitcher_name)
        groups[key].append(r)
    out = []
    for key, rs in groups.items():
        s = summarize(rs)
        name = rs[0].pitcher_name or f"{rs[0].pitcher_team or 'Opponent'} #{rs[0].awre_pitcher_id}"
        out.append({"_player_id": key[1] if key[0] == "p" else None, "Pitcher": name,
                    "Throws": rs[0].pitcher_throws or "",
                    "Team": "PSU" if rs[0].is_our_pitcher else (rs[0].pitcher_team or "Opponent"),
                    "Pitches w/ runners on": s["stretch_pitches"],
                    "Time to release": s["time_to_release"], "Fastest": s["fastest_to_release"],
                    "Time to plate": s["time_to_plate"], "Hold (median)": s["hold"],
                    "Hold range": f"{s['hold_range'][0]:.1f}-{s['hold_range'][1]:.1f}" if s["hold_range"] else None,
                    "Slide step %": s["slide_pct"],
                    "Tempo empty": s["tempo_empty"], "Tempo on": s["tempo_on"]})
    out.sort(key=lambda r: (r["Time to plate"] is None, -(r["Time to plate"] or 0)))
    return out


def review_queue(db, status=("flagged",)):
    return (base_query(db, include_flagged=True).filter(VideoPitchTiming.review_status.in_(status))
            .order_by(VideoPitchTiming.game_date.desc(), VideoPitchTiming.awre_log_id).all())
