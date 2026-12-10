"""
GBO -- Import catcher throw timing (pop time) from AWRE game video (Dec 2026, Ryker).

Input CSV, one row per catcher throw (steal attempts AND between-inning
throwdowns). Column names (order doesn't matter, extra columns are ignored):

    game_id        AWRE game id (optional but recommended)
    log_id         AWRE clip / pitch id for the throw (optional)
    share_url      AWRE share link (optional)
    inning         "Top 3" / "Bot 3" or a number (optional)
    catcher_name   "First Last"
    catcher_team   team name as AWRE shows it (PSU = "Pittsburg State University")
    throw_type     steal / throwdown / pickoff
    base           2 or 3 (1 for a back-pick at first)
    transfer       seconds, ball in mitt -> release
    throw          seconds, release -> ball caught at the bag
    pop            seconds (optional -- transfer + throw when blank)
    result         out / safe (blank for throwdowns)
    flag           anything the timer wasn't sure about -> review queue

Links PSU catchers by name, their catchers to the opponent's roster (adds a
name GBO hasn't seen, position C), and the GBO game by date (+ opponent).
Re-importing the same file updates rows instead of duplicating them, and
never overwrites a throw a coach already confirmed or rejected.
"""

import csv
from collections import Counter
from datetime import datetime

from models import CatcherThrowTiming, Game, OpponentPlayer, Player

OUR_TEAM = "Pittsburg State University"
THROW_TYPES = {"steal": "steal", "sb": "steal", "cs": "steal", "attempt": "steal",
               "throwdown": "throwdown", "throw down": "throwdown", "between innings": "throwdown", "warmup": "throwdown",
               "pickoff": "pickoff", "backpick": "pickoff", "back pick": "pickoff"}


def _num(x):
    try:
        return None if x in (None, "", "None", "nan") else float(x)
    except ValueError:
        return None


def _int(x):
    v = _num(x)
    return None if v is None else int(v)


def _inning(v):
    s = (v or "").strip().split()
    return _int(s[-1]) if s else None


def _name_key(s):
    from services.smartpark_import import name_key
    return name_key(s)


def build_records(rows, game_date):
    """Tracker rows -> dicts for catcher_throw_timing (no DB access)."""
    recs, seen = [], Counter()
    for i, r in enumerate(rows):
        ttype = THROW_TYPES.get((r.get("throw_type") or "steal").strip().lower(), "steal")
        transfer, throw = _num(r.get("transfer")), _num(r.get("throw"))
        pop = _num(r.get("pop"))
        if pop is None and transfer is not None and throw is not None:
            pop = round(transfer + throw, 3)
        team = (r.get("catcher_team") or "").strip() or None
        name = (r.get("catcher_name") or "").strip() or None
        game = _int(r.get("game_id"))
        log = _int(r.get("log_id"))
        if log is not None:
            uid = f"{game or game_date}-{log}-{ttype}"
        else:
            k = (game or str(game_date), _inning(r.get("inning")), _name_key(name), ttype)
            seen[k] += 1
            uid = f"{k[0]}-{k[1]}-{k[2].replace(' ', '_')}-{ttype}-{seen[k]}"
        res = (r.get("result") or "").strip().lower() or None
        flag = (r.get("flag") or "").strip() or None
        if pop is not None and not (1.5 <= pop <= 3.0):
            flag = (flag + "; " if flag else "") + f"pop {pop:.2f} s looks off"
        recs.append({
            "source_uid": uid[:80], "awre_game_id": game, "awre_log_id": log,
            "awre_share_url": r.get("share_url") or None, "game_date": game_date,
            "catcher_name": name, "catcher_team": team, "is_our_catcher": team == OUR_TEAM,
            "throw_type": ttype, "base": _int(r.get("base")) or (2 if ttype != "pickoff" else 1),
            "inning_number": _inning(r.get("inning")),
            "transfer_s": transfer, "throw_s": throw, "pop_time": pop,
            "result": res if res in ("out", "safe") else None,
            "source": (r.get("source") or "tracker").strip().lower()[:12], "flag": flag[:80] if flag else None,
        })
    return recs


def link(db, recs, game_date, opponent=None):
    games = db.query(Game).filter(Game.game_date == game_date, Game.is_intrasquad.isnot(True)).all()
    if opponent and len(games) > 1:
        games = [g for g in games if opponent.lower() in (g.opponent_name or "").lower()]
    game = games[0] if len(games) == 1 else None
    players = {_name_key(f"{p.first_name} {p.last_name}"): p.player_id for p in db.query(Player).all()}
    roster = {}
    if game and game.opponent_team_id:
        roster = {_name_key(o.player_name): o for o in
                  db.query(OpponentPlayer).filter(OpponentPlayer.team_id == game.opponent_team_id).all()}
    added_names = []
    for r in recs:
        r["game_id"] = game.game_id if game else None
        key = _name_key(r["catcher_name"])
        if r["is_our_catcher"]:
            r["player_id"] = players.get(key)
        elif key and game and game.opponent_team_id:
            op = roster.get(key)
            if op is None:
                op = OpponentPlayer(team_id=game.opponent_team_id, player_name=key.title(), position="C")
                db.add(op)
                db.flush()
                roster[key] = op
                added_names.append(op.player_name)
            r["opponent_player_id"] = op.opponent_player_id
    return {"game_id": game.game_id if game else None, "games_found": len(games),
            "our_unmatched": sorted({r["catcher_name"] for r in recs if r["is_our_catcher"] and not r.get("player_id")} - {None}),
            "added_to_roster": added_names}


def save(db, recs):
    existing = {v.source_uid: v for v in db.query(CatcherThrowTiming)
                .filter(CatcherThrowTiming.source_uid.in_([r["source_uid"] for r in recs])).all()}
    added = updated = 0
    for rec in recs:
        v = existing.get(rec["source_uid"])
        if v is None:
            v = CatcherThrowTiming(**rec)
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
    with open(path, newline="") as fh:
        recs = build_records(list(csv.DictReader(fh)), game_date)
    report = link(db, recs, game_date, opponent)
    report["rows"] = len(recs)
    report["flagged"] = sum(1 for r in recs if r.get("flag"))
    if dry_run:
        db.rollback()
    else:
        report["added"], report["updated"] = save(db, recs)
    return report
