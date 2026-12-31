"""
GBO -- Running Game Replay plays (Dec 12 2026, Ryker).

Builds the plays the running-game replay draws (shiny_app/run_replay.py) from
real timing only -- Ryker's call: a play shows only when every clock piece is
timed, no estimates:

  steal          time to plate (video_pitch_timing, same AWRE pitch) + catcher
                 exchange + throw, vs the runner's jump (his first move minus
                 the pitcher's first move, both clip seconds) + runner time
  throwdown      catcher exchange + throw (pop time)
  back-pick      catcher pickoff: pitch to mitt + exchange + throw, vs the
                 runner's read (first move back minus the pitcher's first
                 move) + time back to the bag
  pitcher pickoff  move to release + throw, vs the runner's read (his first
                 move back minus the pickoff's first move) + time back

Result: the charted out/safe when given, else whichever clock won. Throw
arrival (side / height) rides along when tagged. Lead distance comes from the
Game Video Timer's lead tag when there is one; otherwise the drawing uses a
standard lead and says so.

Pure-ish: one query function (timed_plays) + plain dict building.
"""

from models import CatcherThrowTiming, VideoPitchTiming, Player, OpponentPlayer, Game

STD_LEAD = {1: 12, 2: 18}     # ft off the bag, drawing only (lead isn't tracked)
PICK_LEAD = {"catcher": 22, "pitcher": 11}


def _f(v):
    return None if v is None else float(v)


def _names(db, rows):
    pids, oids = set(), set()
    for r in rows:
        pids.update(x for x in (r.player_id, r.runner_player_id, r.pitcher_player_id) if x)
        oids.update(x for x in (r.opponent_player_id, r.runner_opponent_player_id, r.pitcher_opponent_player_id) if x)
    roster = {p.player_id: f"{p.first_name} {p.last_name}" for p in
              db.query(Player).filter(Player.player_id.in_(pids))} if pids else {}
    opp = {o.opponent_player_id: o.player_name for o in
           db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id.in_(oids))} if oids else {}
    return roster, opp


def _ord(n):
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(n, f"{n}th")


def build_play(r, vpt, names, game_label):
    """One CatcherThrowTiming row (+ its pitch timing) -> replay dict, or None
    when a clock piece is missing."""
    roster, opp = names
    who = lambda pid, oid, nm: roster.get(pid) or opp.get(oid) or nm  # noqa: E731
    catcher = who(r.player_id, r.opponent_player_id, r.catcher_name)
    runner = who(r.runner_player_id, r.runner_opponent_player_id, r.runner_name)
    pitcher = who(r.pitcher_player_id, r.pitcher_opponent_player_id, r.pitcher_name)
    if r.thrower != "pitcher" and not pitcher and vpt is not None:
        pitcher = vpt.pitcher_name
    # the model's exchange isn't used to race the clock: its pop time isn't approved yet (Dec 31 2026)
    tr, th = (None if getattr(r, "exch_source", None) == "model" else _f(r.transfer_s)), _f(r.throw_s)
    base = dict(id=r.throw_id, game=game_label, game_id=r.game_id, date=r.game_date.isoformat() if r.game_date else None,
                inning=r.inning_number, catcher=catcher, runner=runner, pitcher=pitcher,
                our_catcher=bool(r.is_our_catcher), our_runner=bool(r.is_our_runner),
                # pitcher: on the row when tagged there (pickoffs, Game Video Timer steals), else the pitch timing
                our_pitcher=bool(r.is_our_pitcher if (r.thrower == "pitcher" or r.pitcher_name) else (vpt.is_our_pitcher if vpt is not None else False)),
                catcher_id=r.player_id, runner_id=r.runner_player_id,
                pitcher_id=(r.pitcher_player_id if (r.thrower == "pitcher" or r.pitcher_name) else (vpt.player_id if vpt is not None else None)),
                arr=[r.arrival_side, r.arrival_height] if (r.arrival_side and r.arrival_height) else None,
                result=r.result, review=r.review_status, link=r.awre_share_url,
                lead_tracked=getattr(r, "runner_lead_ft", None) is not None,
                lead_rel=_f(getattr(r, "runner_lead_at_release_ft", None)))
    tagged_lead = _f(getattr(r, "runner_lead_ft", None))
    if r.throw_type == "throwdown":
        if tr is None or th is None:
            return None
        return {**base, "type": "throwdown", "to": r.base or 2, "transfer": tr, "throw": th,
                "title": f"Throwdown to {_ord(r.base or 2)}"}
    # the pitch's clock: tagged on this row (Game Video Timer), else the pitch timing for the same AWRE pitch
    ttp = _f(getattr(r, "time_to_plate", None)) if getattr(r, "time_to_plate", None) is not None else (_f(vpt.time_to_plate) if vpt is not None else None)
    pfm = _f(getattr(r, "pitcher_first_move_s", None)) if getattr(r, "pitcher_first_move_s", None) is not None else (_f(vpt.first_move_s) if vpt is not None else None)
    if r.throw_type == "steal":
        if None in (tr, th, _f(r.runner_time), _f(r.runner_first_move_s), ttp, pfm):
            return None
        to = r.base if r.base in (2, 3) else 2
        jump = round(float(r.runner_first_move_s) - pfm, 3)
        play = {**base, "type": "steal", "to": to, "ttp": ttp, "transfer": tr, "throw": th,
                "jump": jump, "rtime": float(r.runner_time), "lead": tagged_lead or STD_LEAD.get(to - 1, 12)}
    elif r.thrower == "pitcher":
        if None in (_f(r.move_s), th, _f(r.runner_time), _f(r.runner_first_move_s), _f(r.pickoff_first_move_s)):
            return None
        react = round(float(r.runner_first_move_s) - float(r.pickoff_first_move_s), 3)
        play = {**base, "type": "ppick", "to": r.base or 1, "move": float(r.move_s), "throw": th, "react": max(react, 0.0),
                "rtime": float(r.runner_time), "lead": tagged_lead or PICK_LEAD["pitcher"]}
    else:   # catcher back-pick
        if None in (tr, th, _f(r.runner_time), _f(r.runner_first_move_s), ttp, pfm):
            return None
        react = round(float(r.runner_first_move_s) - pfm, 3)
        play = {**base, "type": "pickoff", "to": r.base or 1, "ttp": ttp, "transfer": tr, "throw": th,
                "react": max(react, 0.0), "rtime": float(r.runner_time), "lead": tagged_lead or PICK_LEAD["catcher"]}
    # result: charted, else the clocks
    d = play.get("ttp", 0) + (play.get("transfer") or 0) + play["throw"] if play["type"] != "ppick" else play["move"] + play["throw"]
    rr = (play.get("jump", 0) + play["rtime"]) if play["type"] == "steal" else (play["react"] + play["rtime"])
    if play["result"] not in ("out", "safe"):
        play["result"] = "out" if rr > d else "safe"
    kind = {"steal": f"Steal of {_ord(play['to'])}", "ppick": "Pitcher pickoff at 1st" if play["to"] == 1 else f"Pitcher pickoff at {_ord(play['to'])}",
            "pickoff": f"Catcher back-pick at {_ord(play['to'])}"}[play["type"]]
    play["title"] = f"{kind}, {'thrown out' if play['type'] == 'steal' and play['result'] == 'out' else play['result']}"
    return play


def timed_plays(db, date_from=None, date_to=None, game_id=None):
    """Every fully timed play in range (or one game), newest first."""
    q = db.query(CatcherThrowTiming).filter(CatcherThrowTiming.active.is_(True),
                                            CatcherThrowTiming.review_status != "rejected")
    if game_id is not None:
        q = q.filter(CatcherThrowTiming.game_id == game_id)
    if date_from is not None:
        q = q.filter(CatcherThrowTiming.game_date >= date_from)
    if date_to is not None:
        q = q.filter(CatcherThrowTiming.game_date <= date_to)
    rows = q.order_by(CatcherThrowTiming.game_date.desc(), CatcherThrowTiming.inning_number, CatcherThrowTiming.throw_id).all()
    if not rows:
        return []
    logs = [r.awre_log_id for r in rows if r.awre_log_id is not None]
    vpts = {v.awre_log_id: v for v in db.query(VideoPitchTiming).filter(VideoPitchTiming.awre_log_id.in_(logs),
                                                                         VideoPitchTiming.active.is_(True),   # same rule as video_timing.base_query
                                                                         VideoPitchTiming.review_status.notin_(("rejected", "flagged")))} if logs else {}
    gids = {r.game_id for r in rows if r.game_id}
    games = {g.game_id: g for g in db.query(Game).filter(Game.game_id.in_(gids))} if gids else {}
    names = _names(db, rows)
    out = []
    for r in rows:
        g = games.get(r.game_id)
        label = (f"{r.game_date:%b %-d} vs {g.opponent_name}" if g is not None and g.opponent_name else f"{r.game_date:%b %-d}")
        p = build_play(r, vpts.get(r.awre_log_id), names, label)
        if p is not None:
            out.append(p)
    return out


def for_player(plays, player_id):
    """Plays a PSU player was part of: as the runner, the catcher or the pitcher."""
    return [p for p in plays if player_id in (p.get("runner_id"), p.get("catcher_id"), p.get("pitcher_id"))]
