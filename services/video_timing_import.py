"""
GBO -- Import video pitch timing from a gbo-tracker run (Nov 2026, Ryker).

Input: gbo-tracker's output/<game>/delivery.csv (one row per AWRE pitch clip).
For each pitch:
  - links the PSU pitcher by name (AWRE "First Last" -> players.first/last),
  - links the GBO game by date (+ opponent when given) and the GBO pitch by
    lining up the half-inning's pitches in order by count and outs,
  - applies the Nov 27 2026 accuracy rules: windup pitches keep release only
    (for tempo); stretch pitches keep hold / first move / time to release /
    time to plate. Script-flagged pitches go to the review queue.
Re-importing updates rows by AWRE pitch id. A rejected pitch stays rejected.
A confirmed pitch stays confirmed only if its numbers didn't change; if a new
run changes them it goes back to 'flagged' for review (Dec 24 2026, Ryker), so
numbers nobody has checked never count.
"""

import csv
from datetime import datetime

from models import Game, GamePitch, Player, SmartParkPitch, VideoPitchTiming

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


def align_counts(awre, gbo):
    """Pair AWRE pitches with GBO pitches of the same half-inning, in order.
    awre / gbo: lists of (key, balls, strikes) or (key, balls, strikes, outs).
    Lines up the whole half-inning at once (Dec 24 2026), so a pitch missing on
    either side doesn't knock the ones after it off: a pair must have the same
    count, and pairs with the same outs are preferred.
    Returns {awre_key: gbo_key}."""
    def score(a, g):
        if tuple(a[1:3]) != tuple(g[1:3]):
            return 0
        ao, go = (a[3] if len(a) > 3 else None), (g[3] if len(g) > 3 else None)
        return 3 if ao is None or go is None or ao == go else 1

    n, m = len(awre), len(gbo)
    best = [[0] * (m + 1) for _ in range(n + 1)]     # best[i][j] = best total for awre[i:], gbo[j:]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            sc = score(awre[i], gbo[j])
            best[i][j] = max(best[i + 1][j], best[i][j + 1], sc + best[i + 1][j + 1] if sc else 0)
    out, i, j = {}, 0, 0
    while i < n and j < m:
        sc = score(awre[i], gbo[j])
        if sc and best[i][j] == sc + best[i + 1][j + 1]:
            out[awre[i][0]] = gbo[j][0]
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    return out


def real_innings(pitches, file_innings=None):
    """{game_pitch_id: real inning (1..9)} for one game's GamePitch rows (Dec 24 2026).
    GamePitch.inning means two different things:
      - games charted live or imported from SmartPark count HALF-innings
        (1 = top 1st, 2 = bottom 1st, 3 = top 2nd...)
      - the imported spring 2026 games (PSU pitching only) hold real innings
    file_innings: {game_pitch_id: real inning} from the SmartPark file, which wins.
    Otherwise it's a half-inning count when both teams' at-bats are in the game,
    or when one team's innings only ever go up by twos (1, 3, 5...)."""
    file_innings = file_innings or {}
    sides = {p.is_our_team_batting is True for p in pitches}
    nums = {p.inning for p in pitches if p.inning is not None}
    halves = len(sides) == 2 or (len(nums) > 1 and len({n % 2 for n in nums}) == 1)
    out = {}
    for p in pitches:
        real = file_innings.get(p.game_pitch_id)
        if real is None and p.inning is not None:
            real = (p.inning + 1) // 2 if halves else p.inning
        out[p.game_pitch_id] = real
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


def build_model_records(rows, model_rows, game_date, opponent=None):
    """Dec 22 2026 (game-day upload): tracker rows from delivery.csv for the pitch facts (inning, count, AWRE ids,
    pitcher), timing from the LOCKED pitcher model (gbo-tracker output/<game>/pitcher.csv, gbo_tracker/pitcher.py).
    Model rules (pitcher chat, checked on 793900 + 772718: 37/37 unflagged stretch pitches within 4 frames):
      - stretch pitches: first move, release, time to release, time to plate; hold only where the model kept it
        (holds it isn't sure of are already blank; holds never send a pitch to review)
      - windups (and windups with runners on): release only, for tempo
      - review=True -> flag = the model's reasons -> review_status 'flagged' (kept out of the numbers until reviewed)
    leg_lift = the model's knee lift reading; GBO still labels normal / slide step itself (analytics/leg_lift.py)."""
    recs = build_records(rows, game_date, opponent)
    model = {_int(m.get("log_id")): m for m in model_rows}
    for rec in recs:
        m = model.get(rec["awre_log_id"])
        for k in ("hold_start_s", "first_move_s", "hold_time", "time_to_release", "flight_s", "flight_source",
                  "time_to_plate", "flag"):
            rec[k] = None                # set, not dropped: a re-import must clear numbers a pitch no longer has
        if m is None:
            rec["flag"] = "not in the pitcher model run"
            continue
        stretch = (m.get("delivery") == "Stretch")
        rec["delivery"] = m.get("delivery") or rec["delivery"]
        old_rel, new_rel = rec.get("release_s"), _num(m.get("release_s"))
        rec["release_s"] = new_rel
        # the clock times (tempo, hold mix) must follow the model's release, not the old rule's
        if old_rel is not None and new_rel is not None:
            for k in ("release_epoch", "release_epoch_synced"):
                if rec.get(k) is not None:
                    rec[k] = round(rec[k] + (new_rel - old_rel), 3)
        elif new_rel is None:
            rec["release_epoch"] = rec["release_epoch_synced"] = None
        rec["leg_lift"] = _num(m.get("knee_lift"))
        mv = m.get("model_version") or MODEL_VERSION   # e.g. "pitcher locked_2026-12-10 / entry 2026-12-20"
        rec["model_version"] = ("pitcher-" + mv.split("entry")[-1].strip())[:20] if "entry" in mv else mv[:20]
        rec["camera"] = "pittstate_1_4" if _bool(m.get("lefty")) else "pittstate_1_3"
        if stretch:
            rec.update({"first_move_s": _num(m.get("first_move_s")), "time_to_release": _num(m.get("time_to_release")),
                        "time_to_plate": _num(m.get("time_to_plate")), "flight_s": _num(m.get("flight")),
                        "flight_source": (m.get("flight_source") or None),
                        "hold_start_s": _num(m.get("hold_start_s")), "hold_time": _num(m.get("hold_time"))})
        if _bool(m.get("review")):
            rec["flag"] = (m.get("flag_reasons") or "pitcher model review")[:80]
        else:
            rec["flag"] = None
    return recs


def _pick_game(db, recs, games):
    """Which of two games on the same day this file is (doubleheaders, Dec 31 2026): the one it was put in before,
    else the only one where every PSU pitcher in the file threw. None when that doesn't settle it (a game not charted
    yet, or the same pitchers in both)."""
    ids = {g.game_id: g for g in games}
    awre = {r.get("awre_game_id") for r in recs} - {None}
    if awre:
        before = {x for (x,) in db.query(VideoPitchTiming.game_id).filter(VideoPitchTiming.awre_game_id.in_(awre)).distinct()} & set(ids)
        if len(before) == 1:
            return ids[before.pop()]
    if any(r["is_our_pitcher"] and not r.get("player_id") for r in recs):
        return None
    ours = {r["player_id"] for r in recs if r["is_our_pitcher"]}
    threw = {g: {p for (p,) in db.query(GamePitch.our_player_id).filter(
        GamePitch.game_id == g, GamePitch.is_our_team_batting.isnot(True)).distinct()} for g in ids}
    if not ours or not all(threw.values()):
        return None
    fits = [g for g, who in threw.items() if ours <= who]
    return ids[fits[0]] if len(fits) == 1 else None


def _check_not_taken(db, recs, game, chosen=False):
    """A GBO game that already holds another AWRE game's pitches, or that none of this file's pitchers threw in, is the
    other half of a doubleheader. chosen (--game-id): the pitchers aren't checked, and a file already in GBO can be
    moved, so two games saved the wrong way round can be put right one at a time."""
    awre = {r.get("awre_game_id") for r in recs} - {None}
    if chosen and awre and db.query(VideoPitchTiming.timing_id).filter(VideoPitchTiming.awre_game_id.in_(awre), VideoPitchTiming.game_id.isnot(None),
                                                                      VideoPitchTiming.game_id != game.game_id).first():
        return
    if not chosen:
        ours = {r.get("player_id") for r in recs if r["is_our_pitcher"]}
        threw = {p for (p,) in db.query(GamePitch.our_player_id).filter(GamePitch.game_id == game.game_id, GamePitch.is_our_team_batting.isnot(True)).distinct()}
        if ours and None not in ours and threw and not ours & threw:
            raise ValueError(f"none of this file's PSU pitchers threw in GBO game {game.game_id}. If it's the other game of a doubleheader, add that "
                             "game to GBO first; if it is the right game, add --game-id. Nothing saved.")
    other = {x for (x,) in db.query(VideoPitchTiming.awre_game_id).filter(VideoPitchTiming.game_id == game.game_id).distinct()} - awre - {None}
    if awre and other:
        raise ValueError(f"GBO game {game.game_id} already has pitch timing from AWRE game {', '.join(map(str, sorted(other)))}. "
                         "Is this the other game of the doubleheader? Nothing saved.")


def link(db, recs, game_date, opponent=None, game_id=None):
    """Fill player_id, game_id, game_pitch_id. Returns a short report dict.
    game_id: the GBO game, for a doubleheader the pitchers can't settle (see _pick_game)."""
    players = {(p.first_name or "").strip().lower() + " " + (p.last_name or "").strip().lower(): p.player_id
               for p in db.query(Player).all()}
    for rec in recs:
        if rec["is_our_pitcher"] and rec["pitcher_name"]:
            rec["player_id"] = players.get(rec["pitcher_name"].strip().lower())

    q = db.query(Game).filter(Game.game_date == game_date, Game.is_intrasquad.isnot(True))
    games = q.order_by(Game.game_id).all()
    if game_id:
        if game_id not in {g.game_id for g in games}:
            raise ValueError(f"GBO game {game_id} isn't a game on {game_date}. Nothing saved.")
        games = [g for g in games if g.game_id == game_id]
    elif opponent and len(games) > 1:
        games = [g for g in games if opponent.lower() in (g.opponent_name or "").lower()]
    game = games[0] if len(games) == 1 else _pick_game(db, recs, games) if games else None
    if len(games) > 1 and game is None:
        raise ValueError(f"GBO has {len(games)} games on {game_date} that fit (game numbers {', '.join(str(g.game_id) for g in games)}), and the "
                         "pitchers don't settle which one this is. Chart both games first, or add --game-id with the right number. Nothing saved.")
    if game:
        _check_not_taken(db, recs, game, chosen=bool(game_id))
    report = {"game_id": game.game_id if game else None, "games_found": len(games),
              "our_pitchers_unmatched": sorted({r["pitcher_name"] for r in recs if r["is_our_pitcher"] and not r.get("player_id")} - {None}),
              "pitches_linked": 0}
    if not game:
        return report

    gps = (db.query(GamePitch).filter(GamePitch.game_id == game.game_id)
           .order_by(GamePitch.inning, GamePitch.pitch_sequence).all())
    file_innings = dict(db.query(SmartParkPitch.game_pitch_id, SmartParkPitch.inning)
                        .filter(SmartParkPitch.game_id == game.game_id, SmartParkPitch.inning.isnot(None)).all())
    inning_of = real_innings(gps, file_innings)
    for r in recs:
        r["game_pitch_id"] = None        # set, not left out: a re-import must clear a link that no longer holds
    for ours in (True, False):
        side = [g for g in gps if (g.is_our_team_batting is not True) == ours and g.is_pitch is not False]
        mine = [r for r in recs if r["is_our_pitcher"] == ours]
        for inn in sorted({r["inning_number"] for r in mine if r["inning_number"]}):
            a = [(r["awre_log_id"], r["balls_before"], r["strikes_before"], r.get("outs_before"))
                 for r in mine if r["inning_number"] == inn]
            g = [(x.game_pitch_id, x.balls_before, x.strikes_before, x.outs_before)
                 for x in side if inning_of[x.game_pitch_id] == inn]
            pairs = align_counts(a, g)
            for r in mine:
                if r["awre_log_id"] in pairs:
                    r["game_pitch_id"] = pairs[r["awre_log_id"]]
    for r in recs:
        r["game_id"] = game.game_id
    report["pitches_linked"] = sum(1 for r in recs if r.get("game_pitch_id"))
    return report


# What a coach checks when he confirms a pitch: only these send it back to review.
_REVIEWED = ("delivery", "release_s", "release_epoch", "release_epoch_synced", "hold_start_s", "first_move_s",
             "hold_time", "time_to_release", "flight_s", "flight_source", "time_to_plate", "leg_lift")


def _differs(key, old, new):
    """Compared at the column's own decimal places, so a value the database
    rounded on the way in doesn't count as a change."""
    from decimal import Decimal
    num = (int, float, Decimal)
    if isinstance(old, num) and isinstance(new, num) and not isinstance(old, bool) and not isinstance(new, bool):
        scale = getattr(VideoPitchTiming.__table__.columns[key].type, "scale", None) or 3
        return round(Decimal(str(old)), scale) != round(Decimal(str(new)), scale)
    if old is None or new is None:
        return (old is None) != (new is None)
    return str(old) != str(new)


def save(db, recs):
    """Insert or update by AWRE pitch id. Rejected stays rejected; confirmed
    stays confirmed unless its numbers changed, then it goes back to review."""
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
            changed = any(_differs(k, getattr(v, k, None), rec[k]) for k in _REVIEWED if k in rec)
            for k, val in rec.items():
                setattr(v, k, val)
            if v.review_status == "confirmed" and changed:
                # Dec 24 2026: what the coach confirmed isn't what's there now
                v.review_status = "flagged"
                if not v.flag:
                    v.flag = "numbers changed after review"
            elif v.review_status not in ("confirmed", "rejected"):
                v.review_status = "flagged" if rec.get("flag") else "auto"
            v.updated_at = datetime.utcnow()
            updated += 1
    db.commit()
    return added, updated


def import_file(db, path, game_date, opponent=None, dry_run=False, model_path=None, game_id=None):
    """model_path: the locked pitcher model's pitcher.csv (game-day upload, Dec 22 2026); without it, the Nov 27 rules."""
    if model_path:
        recs = build_model_records(parse_rows(path), parse_rows(model_path), game_date, opponent)
    else:
        recs = build_records(parse_rows(path), game_date, opponent)
    report = link(db, recs, game_date, opponent, game_id)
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
