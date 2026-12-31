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

  Runner (Dec 12 2026, optional -- steals and pickoffs):
    runner_name        "First Last"
    runner_team        team name as AWRE shows it
    from_base          1 (stealing 2nd) or 2 (stealing 3rd); defaults to base - 1
    runner_first_move  seconds into the clip, runner's first move toward the base
    runner_arrival     seconds into the clip, runner reaches the bag (or the tag)
    runner_time        seconds, first move -> bag (arrival - first move when blank)
    runner_lead        feet off the bag (optional)
    runner_lead_at_release  feet off the bag when the pitch was released (optional)

  Throw arrival (optional, any throw):
    arrival_side       runner side / on line / away side
    arrival_height     high / chest / tag height / short hop / in dirt
    arrival_x, arrival_z  optional measured spot in inches (x + = runner side, z = above the bag)

  Game Video Timer export (handtimes_*.csv) is read directly -- see from_timer_rows():
  catcher throwdowns (steal attempts, pickoff throws, between-innings) and
  Base stealer plays (steal attempts with the catcher's throw, and pitcher
  pickoff attempts), with every mark it tagged.

  Pitcher pickoffs (Dec 12 2026): same file, thrower = pitcher, throw_type = pickoff
    thrower            catcher (default) / pitcher
    pitcher_name, pitcher_team
    move               seconds, pitcher's first move -> release
    pickoff_first_move seconds into the clip of that first move (lines the runner's read up with it)
    throw              seconds, release -> ball caught at the bag
    (pitcher rows leave pop empty so they never count as catcher pop times)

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
ARRIVAL_SIDES = {"runner side": "runner side", "runner": "runner side", "into runner": "runner side",
                 "on line": "on line", "on the bag": "on line", "on": "on line", "line": "on line", "center": "on line",
                 "away side": "away side", "away": "away side", "wide": "away side"}
ARRIVAL_HEIGHTS = {"high": "high", "over": "high", "chest": "chest", "tag height": "tag height", "tag": "tag height",
                   "knee": "tag height", "knees": "tag height", "low": "tag height",
                   "short hop": "short hop", "hop": "short hop", "in dirt": "in dirt", "dirt": "in dirt", "bounce": "in dirt"}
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


def _mark(r, k):
    return _num(r.get(f"mark_{k}_s"))


def _diff(a, b):
    return None if a is None or b is None else round(b - a, 3)


_NONE = ("", "—", "-", "none", "n/a")


def from_timer_rows(rows):
    """Game Video Timer (handtimes_*.csv) rows -> this importer's columns.
    Only plays with a throw to a base: Catcher throwdown plays, and Base
    stealer plays (steal attempts where the catcher threw, pitcher pickoff
    attempts). Skipped clips and other play types are left out."""
    out = []
    for r in rows:
        if (r.get("note") or "").startswith("SKIPPED"):
            continue
        typ = (r.get("play_type") or "").strip()
        base_s = (r.get("base") or "").strip().upper()
        to = _int(base_s[:1]) if base_s[:1].isdigit() else None
        a_side = (r.get("arr_side") or "").strip()
        a_height = (r.get("arr_height") or "").strip()
        common = {"log_id": (r.get("log_id") or "").split(".")[0], "share_url": "", "inning": r.get("inning") or "",
                  "game_date": (r.get("game_date") or "").strip(),
                  "arrival_side": "" if a_side.lower() in _NONE else a_side,
                  "arrival_height": "" if a_height.lower() in _NONE else a_height,
                  "flag": ""}
        pfm, rfm, mitt, bag = _mark(r, "pfm"), _mark(r, "rfm"), _mark(r, "mitt"), _mark(r, "bag")
        res = (r.get("result") or "").strip().lower()
        # plain "out" / "safe" too, so a hand-typed result is never silently dropped (Dec 13 2026)
        result = ("out" if res in ("cs", "out", "out (pickoff)", "picked off")
                  else ("safe" if res in ("sb", "safe", "safe (pickoff)", "safe back") else ""))
        if typ == "throw":
            kind = (r.get("kind") or "").lower()
            ttype = "throwdown" if "between" in kind else ("pickoff" if "pickoff" in kind else "steal")
            rel, glove = _mark(r, "rel"), _mark(r, "glove")
            cteam = (r.get("cteam") or "").strip()
            c_team = OUR_TEAM if cteam == "PSU" else ("Opponent" if cteam == "Opponent" else "")
            r_team = "" if not c_team else ("Opponent" if c_team == OUR_TEAM else OUR_TEAM)
            out.append({**common, "thrower": "catcher", "throw_type": ttype, "base": str(to or 2),
                        "catcher_name": r.get("catcher") or "", "catcher_team": c_team,
                        "transfer": r.get("exch") or _diff(mitt, rel), "throw": r.get("flight") or _diff(rel, glove),
                        "result": result if ttype != "throwdown" else "",
                        "runner_name": r.get("runner") or "", "runner_team": r_team,
                        "runner_first_move": rfm, "runner_arrival": bag, "runner_lead": r.get("lead"), "runner_lead_at_release": r.get("leadrel"),
                        "pitcher_name": r.get("pitcher") or "", "pitcher_team": r_team if ttype != "throwdown" else "",
                        "pitcher_first_move": pfm, "time_to_plate": r.get("ttp") or _diff(pfm, mitt)})
        elif typ == "steal":
            event = (r.get("event") or "").lower()
            team = (r.get("team") or "").strip()
            r_team = OUR_TEAM if team == "PSU" else ("Opponent" if team == "Opponent" else "")
            d_team = "" if not r_team else ("Opponent" if r_team == OUR_TEAM else OUR_TEAM)
            prel, crel, glove = _mark(r, "rel"), _mark(r, "crel"), _mark(r, "glove")
            if "pickoff" in event:
                frm = (to - 1) if to in (2, 3) else 1          # "Stealing 2B" -> he's on 1st
                out.append({**common, "thrower": "pitcher", "throw_type": "pickoff", "base": str(frm),
                            "pitcher_name": r.get("pitcher") or "", "pitcher_team": d_team,
                            "move": _diff(pfm, prel), "throw": _diff(prel, glove), "pickoff_first_move": pfm,
                            "result": result, "runner_name": r.get("runner") or "", "runner_team": r_team,
                            "runner_first_move": rfm, "runner_arrival": bag, "runner_lead": r.get("lead"), "runner_lead_at_release": r.get("leadrel"), "from_base": str(frm),
                            "catcher_name": "", "catcher_team": ""})
            elif crel is not None:                              # steal attempt where the catcher threw
                out.append({**common, "thrower": "catcher", "throw_type": "steal", "base": str(to or 2),
                            "catcher_name": r.get("catcher") or "", "catcher_team": d_team,
                            "transfer": _diff(mitt, crel), "throw": _diff(crel, glove), "result": result,
                            "runner_name": r.get("runner") or "", "runner_team": r_team,
                            "runner_first_move": rfm, "runner_arrival": bag, "runner_lead": r.get("lead"), "runner_lead_at_release": r.get("leadrel"),
                            "pitcher_name": r.get("pitcher") or "", "pitcher_team": d_team,
                            "pitcher_first_move": pfm, "time_to_plate": r.get("ttp") or _diff(pfm, mitt)})
    return out


def build_records(rows, game_date):
    """Tracker rows -> dicts for catcher_throw_timing (no DB access)."""
    recs, seen = [], Counter()
    for i, r in enumerate(rows):
        ttype = THROW_TYPES.get((r.get("throw_type") or "steal").strip().lower(), "steal")
        thrower = "pitcher" if (r.get("thrower") or "").strip().lower() in ("pitcher", "p") else "catcher"
        if thrower == "pitcher":
            ttype = "pickoff"
        transfer, throw = _num(r.get("transfer")), _num(r.get("throw"))
        pop = _num(r.get("pop"))
        if pop is None and transfer is not None and throw is not None:
            pop = round(transfer + throw, 3)
        team = (r.get("catcher_team") or "").strip() or None
        name = (r.get("catcher_name") or "").strip() or None
        game = _int(r.get("game_id"))
        log = _int(r.get("log_id"))
        if log is not None:
            uid = f"{game or game_date}-{log}-{ttype}" + ("-p" if thrower == "pitcher" else "")
        else:
            who = name if thrower == "catcher" else ((r.get("pitcher_name") or "").strip() or None)
            k = (game or str(game_date), _inning(r.get("inning")), _name_key(who), ttype + ("-p" if thrower == "pitcher" else ""))
            seen[k] += 1
            uid = f"{k[0]}-{k[1]}-{k[2].replace(' ', '_')}-{ttype}-{seen[k]}"
        res = (r.get("result") or "").strip().lower() or None
        flag = (r.get("flag") or "").strip() or None
        if pop is not None and not (1.5 <= pop <= 3.0) and (r.get("thrower") or "").strip().lower() not in ("pitcher", "p"):
            flag = (flag + "; " if flag else "") + f"pop {pop:.2f} s looks off"
        # runner clock (optional): first move -> bag
        r_first, r_arr = _num(r.get("runner_first_move")), _num(r.get("runner_arrival"))
        r_time = _num(r.get("runner_time"))
        if r_time is None and r_first is not None and r_arr is not None:
            r_time = round(r_arr - r_first, 3)
        lead, lead_rel = _num(r.get("runner_lead")), _num(r.get("runner_lead_at_release"))
        lead = lead if lead is not None and 2 <= lead <= 35 else None          # feet; anything else is a mis-tag
        lead_rel = lead_rel if lead_rel is not None and 2 <= lead_rel <= 45 else None
        r_name = (r.get("runner_name") or "").strip() or None
        r_team = (r.get("runner_team") or "").strip() or None
        base_to = _int(r.get("base")) or (2 if ttype != "pickoff" else 1)
        if r_time is not None and ttype == "steal" and not (2.6 <= r_time <= 4.8):
            flag = (flag + "; " if flag else "") + f"runner {r_time:.2f} s looks off"
        # where the throw got to the bag
        a_side = ARRIVAL_SIDES.get((r.get("arrival_side") or "").strip().lower())
        a_height = ARRIVAL_HEIGHTS.get((r.get("arrival_height") or "").strip().lower())
        # pitcher pickoff: thrower = pitcher, move = first move -> release; no pop time
        p_name = (r.get("pitcher_name") or "").strip() or None
        p_team = (r.get("pitcher_team") or "").strip() or None
        move = _num(r.get("move"))
        if thrower == "pitcher":
            pop = None
            if move is not None and not (0.6 <= move <= 2.0):
                flag = (flag + "; " if flag else "") + f"pickoff move {move:.2f} s looks off"
        recs.append({
            "thrower": thrower, "pitcher_name": p_name, "pitcher_team": p_team, "is_our_pitcher": p_team == OUR_TEAM,
            "move_s": move, "pickoff_first_move_s": _num(r.get("pickoff_first_move")) if thrower == "pitcher" else None,
            "pitcher_first_move_s": _num(r.get("pitcher_first_move")) if thrower == "catcher" else None,
            "time_to_plate": _num(r.get("time_to_plate")) if thrower == "catcher" else None,
            "arrival_side": a_side, "arrival_height": a_height,
            "arrival_x_in": _num(r.get("arrival_x")), "arrival_z_in": _num(r.get("arrival_z")),
            "runner_name": r_name, "runner_team": r_team, "is_our_runner": r_team == OUR_TEAM,
            "from_base": _int(r.get("from_base")) or (base_to - 1 if ttype == "steal" and base_to in (2, 3) else
                                                     (base_to if ttype == "pickoff" else None)),
            "runner_first_move_s": r_first, "runner_arrival_s": r_arr, "runner_time": r_time,
            "runner_lead_ft": lead, "runner_lead_at_release_ft": lead_rel,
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


_UNSET = object()


def link(db, recs, game_date, opponent=None, game=_UNSET):
    """game: pass the GBO Game (or None) when it's already known (timer imports)."""
    if game is _UNSET:
        games = db.query(Game).filter(Game.game_date == game_date, Game.is_intrasquad.isnot(True)).all()
        if opponent and len(games) > 1:
            games = [g for g in games if opponent.lower() in (g.opponent_name or "").lower()]
        game = games[0] if len(games) == 1 else None
    else:
        games = [game] if game else []
    players = {_name_key(f"{p.first_name} {p.last_name}"): p.player_id for p in db.query(Player).all()}
    roster = {}
    if game and game.opponent_team_id:
        roster = {_name_key(o.player_name): o for o in
                  db.query(OpponentPlayer).filter(OpponentPlayer.team_id == game.opponent_team_id).all()}
    added_names = []
    for r in recs:
        r["game_id"] = game.game_id if game else None
        key = _name_key(r["catcher_name"])
        if key and not r.get("catcher_team") and key in players:      # timer rows without a team: PSU if he's on our roster
            r["is_our_catcher"] = True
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
        # pitcher (pickoffs): PSU roster by name, else their roster
        pkey = _name_key(r.get("pitcher_name"))
        if pkey and not r.get("pitcher_team") and pkey in players:
            r["is_our_pitcher"] = True
        if pkey and r.get("is_our_pitcher"):
            r["pitcher_player_id"] = players.get(pkey)
        elif pkey and game and game.opponent_team_id:
            pop_ = roster.get(pkey)
            if pop_ is None:
                pop_ = OpponentPlayer(team_id=game.opponent_team_id, player_name=pkey.title(), position="P")
                db.add(pop_)
                db.flush()
                roster[pkey] = pop_
                added_names.append(pop_.player_name)
            r["pitcher_opponent_player_id"] = pop_.opponent_player_id
        # runner: PSU roster by name, else their roster (position left blank)
        rkey = _name_key(r.get("runner_name"))
        if rkey and not r.get("runner_team") and rkey in players:
            r["is_our_runner"] = True
        if rkey and r.get("is_our_runner"):
            r["runner_player_id"] = players.get(rkey)
        elif rkey and game and game.opponent_team_id:
            rop = roster.get(rkey)
            if rop is None:
                rop = OpponentPlayer(team_id=game.opponent_team_id, player_name=rkey.title())
                db.add(rop)
                db.flush()
                roster[rkey] = rop
                added_names.append(rop.player_name)
            r["runner_opponent_player_id"] = rop.opponent_player_id
    return {"game_id": game.game_id if game else None, "games_found": len(games),
            "our_unmatched": sorted({r["catcher_name"] for r in recs if r["is_our_catcher"] and not r.get("player_id")} - {None}),
            "added_to_roster": added_names}


def save(db, recs):
    existing = {v.source_uid: v for v in db.query(CatcherThrowTiming)
                .filter(CatcherThrowTiming.source_uid.in_([r["source_uid"] for r in recs])).all()}
    added = updated = 0
    for rec in recs:
        v = existing.get(rec["source_uid"])
        if rec.get("transfer_s") is not None:
            rec["exch_source"] = "hand"
        elif v is not None and v.exch_source == "model":
            rec.pop("transfer_s", None)      # no hand exchange in this export: keep the model's
        else:
            rec["exch_source"] = None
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


EXCHANGE_OK = (0.45, 1.20)      # s
_EXCHANGE_BLOCKED = ("no 1_1 clip", "throw to ", "throw not found on 1_1", "pitch not found on 1_1", "transfer ")


def fill_exchange(db, rows, dry_run=False):
    """The model's exchange time (gbo-tracker output/pop_time/pop_time.csv), only on throws to 2nd already in GBO with no
    hand exchange (Dec 31 2026, tracker #81). A hand time always wins. The file writes a value even when the model wasn't
    sure, so its flags are checked here. The model's pop time isn't approved, so pop_time is left alone."""
    rep = Counter()
    for r in rows:
        log, base, val = _int((r.get("log_id") or "").split(".")[0]), (r.get("base") or "").strip()[:1], _num(r.get("transfer"))
        flags = [f.strip() for f in (r.get("flags") or "").split(" | ") if f.strip()]
        if log is None or base != "2" or val is None or not EXCHANGE_OK[0] <= val <= EXCHANGE_OK[1] or any(f.startswith(_EXCHANGE_BLOCKED) for f in flags):
            rep["not usable"] += 1
            continue
        hits = (db.query(CatcherThrowTiming).filter(CatcherThrowTiming.awre_log_id == log, CatcherThrowTiming.base == 2, CatcherThrowTiming.thrower != "pitcher",
                                                    CatcherThrowTiming.active.is_(True)).all())
        if len(hits) != 1:
            rep["no matching throw in GBO" if not hits else "two throws on that pitch"] += 1
        elif hits[0].transfer_s is not None and hits[0].exch_source != "model":
            rep["already timed by hand"] += 1
        else:
            hits[0].transfer_s, hits[0].exch_source, hits[0].updated_at = val, "model", datetime.utcnow()
            rep["filled in"] += 1
    if dry_run:
        db.rollback()
    else:
        db.commit()
    return rep


def import_file(db, path, game_date, opponent=None, dry_run=False):
    with open(path, newline="") as fh:
        rows = list(csv.DictReader(fh))
    if rows and "play_type" in rows[0] and "mark_mitt_s" in rows[0]:      # Game Video Timer export
        rows = from_timer_rows(rows)
    recs = build_records(rows, game_date)
    report = link(db, recs, game_date, opponent)
    report["rows"] = len(recs)
    report["flagged"] = sum(1 for r in recs if r.get("flag"))
    if dry_run:
        db.rollback()
    else:
        report["added"], report["updated"] = save(db, recs)
    return report


def import_timer_file(db, path, pitchlogs="~/Movies/gbo-tracker/output/pitchlogs", dry_run=False):
    """A Game Video Timer export that can span many games: each play is put in
    its game by its AWRE clip id (services/awre_game_match), or by the export's
    game date when it has one. -> report with a line per game."""
    from datetime import date as _date
    from services.awre_game_match import load_pitchlogs, match_games
    with open(path, newline="") as fh:
        rows = from_timer_rows(list(csv.DictReader(fh)))
    clip_game, ainfo = load_pitchlogs(pitchlogs)
    groups, no_game = {}, []
    for r in rows:
        ag = clip_game.get(r["log_id"])
        if ag is not None:
            r["game_id"] = str(ag)                       # AWRE game id column
            psu_def = ainfo[ag]["defense"].get(r["log_id"])
            if psu_def is not None:                      # older exports have no team: AWRE says who was in the field
                d_team, o_team = (OUR_TEAM, "Opponent") if psu_def else ("Opponent", OUR_TEAM)
                if r.get("thrower") == "catcher" and not r.get("catcher_team"):
                    r["catcher_team"] = d_team
                if r.get("pitcher_name") and not r.get("pitcher_team"):
                    r["pitcher_team"] = d_team
                if not r.get("runner_team") and (r.get("runner_name") or r.get("runner_first_move") is not None):
                    r["runner_team"] = o_team
            groups.setdefault(("awre", ag), []).append(r)
        elif r.get("game_date"):
            groups.setdefault(("date", r["game_date"]), []).append(r)
        else:
            no_game.append(r)
    gmap = match_games(db, {ag: ainfo[ag] for kind, ag in groups if kind == "awre"})
    report = {"games": [], "rows": 0, "flagged": 0, "added": 0, "updated": 0,
              "no_game": len(no_game), "our_unmatched": set(), "added_to_roster": []}
    for (kind, key), grp in sorted(groups.items(), key=lambda t: str(t[0])):
        if kind == "awre":
            d, game = ainfo[key]["date"], gmap.get(key)
            recs = build_records(grp, d)
            rep = link(db, recs, d, game=game)
            label = f"AWRE {key} · {d} vs {ainfo[key]['opponent']}"
        else:
            d = _date.fromisoformat(key)
            recs = build_records(grp, d)
            rep = link(db, recs, d)
            label = f"{d}"
        if not dry_run:
            a, u = save(db, recs)
            report["added"] += a
            report["updated"] += u
        report["rows"] += len(recs)
        report["flagged"] += sum(1 for r in recs if r.get("flag"))
        report["our_unmatched"] |= set(rep["our_unmatched"])
        report["added_to_roster"] += rep["added_to_roster"]
        report["games"].append((label, rep["game_id"], len(recs)))
    if dry_run:
        db.rollback()
    report["our_unmatched"] = sorted(report["our_unmatched"])
    return report
