"""
GBO -- Catcher pop time (Dec 2026, Ryker). Data: catcher_throw_timing, from
AWRE video (services/catcher_throw_import.py). Steal attempts and
between-inning throwdowns are both used (Ryker: throwdowns count toward pop
time), but shown separately -- a game throw is the one that matters, a
throwdown fills in when he hasn't had many attempts.

Pop time = transfer (mitt to release) + throw (release to the bag).
The quick / slow cutoffs below are a rough guide; tune them once there's a
season of D2 throws in GBO.
"""

from collections import defaultdict
from statistics import median

from models import CatcherThrowTiming

QUICK_POP = 1.95
SLOW_POP = 2.10
STEAL_WINDOW = 3.3      # time to plate + pop under this usually beats an average runner (rule of thumb)


def _f(x):
    return None if x is None else float(x)


def _med(v):
    v = [x for x in v if x is not None]
    return round(median(v), 2) if v else None


def summarize(rows):
    """One catcher's throws (not rejected) -> numbers for the report."""
    to2 = [r for r in rows if (r.base or 2) == 2]
    games = [r for r in to2 if r.throw_type == "steal"]
    downs = [r for r in to2 if r.throw_type == "throwdown"]
    pops_game = [_f(r.pop_time) for r in games]
    pops_down = [_f(r.pop_time) for r in downs]
    both = [x for x in pops_game + pops_down if x is not None]
    use_game = len([x for x in pops_game if x is not None]) >= 2
    pop = _med(pops_game) if use_game else _med(both)
    att = [r for r in rows if r.throw_type == "steal" and r.result in ("out", "safe")]
    read = None
    if pop is not None:
        read = ("strong arm -- pick your spots" if pop <= QUICK_POP else
                "slow pop -- be aggressive" if pop >= SLOW_POP else "about average")
    return {
        "throws": len(rows), "game_throws": len(games), "throwdowns": len(downs),
        "pop": pop, "pop_from": "game throws" if use_game else "game throws + throwdowns",
        "pop_game": _med(pops_game), "pop_down": _med(pops_down), "best": round(min(both), 2) if both else None,
        "transfer": _med([_f(r.transfer_s) for r in to2]), "throw": _med([_f(r.throw_s) for r in to2]),
        "exch_model": sum(1 for r in to2 if r.transfer_s is not None and getattr(r, "exch_source", None) == "model"),
        "attempts": len(att), "caught": sum(1 for r in att if r.result == "out"),
        "pickoffs": sum(1 for r in rows if r.throw_type == "pickoff"), "read": read,
        "last": max((r.game_date for r in rows), default=None),
    }


def base_query(db):
    # Dec 12 2026: pitcher pickoffs share the table (thrower = 'pitcher') -- keep them out of catcher stats
    return db.query(CatcherThrowTiming).filter(CatcherThrowTiming.active.is_(True),
                                                CatcherThrowTiming.review_status != "rejected",
                                                CatcherThrowTiming.thrower != "pitcher")


def team_catchers(db, opponent_team_id):
    """Their catchers with any timed throws: [{id, name, s}], most throws first."""
    from models import OpponentPlayer
    rows = (base_query(db).join(OpponentPlayer, CatcherThrowTiming.opponent_player_id == OpponentPlayer.opponent_player_id)
            .filter(OpponentPlayer.team_id == opponent_team_id).all())
    g = defaultdict(list)
    for r in rows:
        g[r.opponent_player_id].append(r)
    names = {o.opponent_player_id: o.player_name for o in
             db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id.in_(list(g))).all()} if g else {}
    out = [{"id": k, "name": names.get(k, "?"), "s": summarize(v)} for k, v in g.items()]
    out.sort(key=lambda c: -c["s"]["throws"])
    return out


def steal_window(time_to_plate, pop):
    """Pitcher time to plate + catcher pop -> (total, words) or None."""
    if time_to_plate is None or pop is None:
        return None
    t = round(time_to_plate + pop, 2)
    return t, ("runnable" if t >= STEAL_WINDOW + 0.1 else "tough to run on" if t < STEAL_WINDOW - 0.1 else "close")
