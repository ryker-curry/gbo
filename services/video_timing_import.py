"""
GBO -- Import video pitch timing from a gbo-tracker run (Nov 2026, Ryker).

Input: gbo-tracker's output/<game>/delivery.csv (one row per AWRE pitch clip).
For each pitch:
  - links the PSU pitcher by name (AWRE "First Last" -> players.first/last),
  - links the GBO game by date (+ opponent when given) and the GBO pitch by
    walking the half-inning's pitches in order and matching the count,
  - applies the Nov 27 2026 accuracy rules: windup pitches keep release only
    (for tempo); stretch pitches keep hold / first move / time to release /
    time to plate. Script-flagged pitches go to the review queue.
Re-importing updates rows by AWRE pitch id but never overwrites a pitch a
coach already confirmed or rejected in the review queue.
"""

import csv
from datetime import datetime

from models import Game, GamePitch, Player, VideoPitchTiming

OUR_TEAM = "Pittsburg State University"
MODEL_VERSION = "tracker-2026-11-27"


def _num(x):
    try:
        return None if x in (None, "", "None", "nan") else float(x)
    except ValueError:
        return None


def _int(x):
    v = _num(x)
    return None if v is None else int(v)


def _bool(x):
    return str(x).strip().lower() in ("true", "1", "yes")


def parse_rows(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def align_counts(awre, gbo, lookahead=3):
    """Pair AWRE pitches with GBO pitches of the same half-inning, in order.
    awre / gbo: lists of (key, balls, strikes). A pair is made when the counts
    agree within `lookahead` pitches of where the GBO list currently is.
    Returns {awre_key: gbo_key}."""
    out, j = {}, 0
    for ak, ab, as_ in awre:
        for k in range(j, min(j + lookahead + 1, len(gbo))):
            gk, gb, gs = gbo[k]
            if gb == ab and gs == as_:
                out[ak] = gk
                j = k + 1
                break
    return out


def build_records(rows, game_date, opponent=None):
    """Turn tracker rows into dicts for video_pitch_timing (no DB access)."""
    recs = []
    for r in rows:
        inning = (r.get("inning") or "").split()
        count = (r.get("count") or "-").split("-")
        bases = r.get("bases") or "Empty"
        runners_on = bases != "Empty"
        ours = r.get("pitcher_team") == OUR_TEAM
        rec = {
            "awre_game_id": _int(r.get("game_id")), "awre_log_id": _int(r.get("log_id")),
            "awre_atbat_id": _int(r.get("atbat_id")), "awre_share_url": r.get("share_url") or None,
            "pitcher_name": r.get("pitcher_name") or None, "pitcher_team": r.get("pitcher_team") or None,
            "awre_pitcher_id": _int(r.get("pitcher_id")), "is_our_pitcher": ours,
            "pitcher_throws": "L" if _bool(r.get("pitcher_lefty")) else "R",
            "game_date": game_date, "opponent_name": opponent,
            "inning_number": _int(inning[1]) if len(inning) == 2 else None,
            "is_top": (inning[0] == "Top") if inning else None,
            "outs_before": _int(r.get("outs")), "balls_before": _int(count[0]), "strikes_before": _int(count[-1]),
            "bases": bases, "runners_on": runners_on, "delivery": "Stretch" if runners_on else "Windup",
            "release_s": _num(r.get("release_s")), "release_epoch": _num(r.get("release_epoch")),
            "release_epoch_synced": _num(r.get("release_epoch_synced")), "camera_offset": _num(r.get("camera_offset")),
            "leg_lift": _num(r.get("leg_lift")), "flag": (r.get("flag") or r.get("error") or None),
            "model_version": MODEL_VERSION,
        }
        if runners_on:
            rec.update({"hold_start_s": _num(r.get("hold_start_s")), "first_move_s": _num(r.get("first_move_s")),
                        "hold_time": _num(r.get("hold_time")), "time_to_release": _num(r.get("time_to_release")),
                        "flight_s": _num(r.get("flight")), "flight_source": r.get("flight_source") or None,
                        "time_to_plate": _num(r.get("time_to_plate"))})
            if r.get("looks") not in (None, ""):      # Dec 18 2026: looks at the runner, when the run tagged them
                rec["looks"] = _int(r.get("looks"))
        if rec["flag"]:
            rec["flag"] = rec["flag"][:80]
        recs.append(rec)
    return recs


def link(db, recs, game_date, opponent=None):
    """Fill player_id, game_id, game_pitch_id. Returns a short report dict."""
    players = {(p.first_name or "").strip().lower() + " " + (p.last_name or "").strip().lower(): p.player_id
               for p in db.query(Player).all()}
    for rec in recs:
        if rec["is_our_pitcher"] and rec["pitcher_name"]:
            rec["player_id"] = players.get(rec["pitcher_name"].strip().lower())

    q = db.query(Game).filter(Game.game_date == game_date, Game.is_intrasquad.isnot(True))
    games = q.all()
    if opponent and len(games) > 1:
        games = [g for g in games if opponent.lower() in (g.opponent_name or "").lower()]
    game = games[0] if len(games) == 1 else None
    report = {"game_id": game.game_id if game else None, "games_found": len(games),
              "our_pitchers_unmatched": sorted({r["pitcher_name"] for r in recs if r["is_our_pitcher"] and not r.get("player_id")} - {None}),
              "pitches_linked": 0}
    if not game:
        return report

    gps = (db.query(GamePitch).filter(GamePitch.game_id == game.game_id)
           .order_by(GamePitch.inning, GamePitch.pitch_sequence).all())
    for ours in (True, False):
        side = [g for g in gps if (g.is_our_team_batting is not True) == ours and g.is_pitch is not False]
        mine = [r for r in recs if r["is_our_pitcher"] == ours]
        for inn in sorted({r["inning_number"] for r in mine if r["inning_number"]}):
            a = [(r["awre_log_id"], r["balls_before"], r["strikes_before"]) for r in mine if r["inning_number"] == inn]
            g = [(x.game_pitch_id, x.balls_before, x.strikes_before) for x in side if x.inning == inn]
            pairs = align_counts(a, g)
            for r in mine:
                if r["awre_log_id"] in pairs:
                    r["game_pitch_id"] = pairs[r["awre_log_id"]]
    for r in recs:
        r["game_id"] = game.game_id
    report["pitches_linked"] = sum(1 for r in recs if r.get("game_pitch_id"))
    return report


def save(db, recs):
    """Insert or update by AWRE pitch id. Never touches a confirmed/rejected pitch's review."""
    existing = {v.awre_log_id: v for v in db.query(VideoPitchTiming)
                .filter(VideoPitchTiming.awre_log_id.in_([r["awre_log_id"] for r in recs])).all()}
    added = updated = 0
    for rec in recs:
        v = existing.get(rec["awre_log_id"])
        if v is None:
            v = VideoPitchTiming(**{k: val for k, val in rec.items()})
            v.review_status = "flagged" if rec.get("flag") else "auto"
            db.add(v)
            added += 1
        else:
            for k, val in rec.items():
                setattr(v, k, val)
            if v.review_status not in ("confirmed", "rejected"):
                v.review_status = "flagged" if rec.get("flag") else "auto"
            v.updated_at = datetime.utcnow()
            updated += 1
    db.commit()
    return added, updated


def import_file(db, path, game_date, opponent=None, dry_run=False):
    recs = build_records(parse_rows(path), game_date, opponent)
    report = link(db, recs, game_date, opponent)
    report["rows"] = len(recs)
    report["flagged"] = sum(1 for r in recs if r.get("flag"))
    if not dry_run:
        report["added"], report["updated"] = save(db, recs)
    return report


def import_looks(db, path, dry_run=False):
    """Looks at the runner from a Game Video Timer export (Dec 18 2026).
    Any CSV with a log_id (AWRE pitch id) and a looks column works; each value
    is written onto that pitch's video_pitch_timing row. Rows whose pitch isn't
    in GBO yet are skipped and counted. Returns {'updated', 'not_found', 'blank'}."""
    rows = parse_rows(path)
    want = {}
    blank = 0
    for r in rows:
        log_id = _int((r.get("log_id") or "").split(".")[0])
        looks = r.get("looks")
        if log_id is None:
            continue
        if looks in (None, "", "—", "-"):
            blank += 1
            continue
        want[log_id] = _int(looks)
    found = {v.awre_log_id: v for v in db.query(VideoPitchTiming)
             .filter(VideoPitchTiming.awre_log_id.in_(list(want))).all()} if want else {}
    for log_id, n in want.items():
        if log_id in found:
            found[log_id].looks = n
            found[log_id].updated_at = datetime.utcnow()
    if dry_run:
        db.rollback()
    else:
        db.commit()
    return {"updated": len(found), "not_found": len(want) - len(found), "blank": blank}
