"""
GBO -- Basestealing run value: what the pages show (Dec 31 2026, Ryker).

Runs a runner (or a team) added by stealing, next to an average D2 runner with
the same chances against the same pitchers and catchers. From gbo-tracker's
steal_rv.py: a chance is a plate appearance with him on 1st and 2nd open
(first-and-third counts) or on 2nd with 3rd open. SB or balk = advance, CS or
pickoff = out. Season numbers for every D2 team we have
box scores for (135 in 2026, not all of D2); players see only their own line.
"""

import re

from models import StealRunRunner, StealRunTeam

PSU = "Pittsburg State"
MIN_RANK = 60           # chances before a runner is ranked (set in the model)
MIN_LISTED = 15         # chances before an opponent runner is listed on the scouting sheet
MAX_LISTED = 6
# GBO opponent -> its box-score name, where the two differ. Anything else has to match exactly: "Lincoln Memorial" is not "Lincoln".
BOX_NAME = {"Colorado - Colorado Springs": "UCCS", "Metro State": "MSU Denver", "Augustana (S.D.)": "Augustana", "Maryville (Mo.)": "Maryville",
            "Minnesota State - Mankato": "Minnesota State", "Southeastern Oklahoma": "Southeastern Oklahoma State", "Truman State": "Truman"}
NON_D2 = " (non-D2)"


def seasons(db):
    return [s for (s,) in db.query(StealRunTeam.season).distinct().order_by(StealRunTeam.season.desc())]


def team(db, season, name):
    return db.query(StealRunTeam).filter_by(season=season, team=name).first()


def ranked(db, season):
    """(teams ranked, runners ranked) that season -- the 'of N' beside a rank."""
    return (db.query(StealRunTeam).filter(StealRunTeam.season == season, StealRunTeam.run_rank.isnot(None)).count(),
            db.query(StealRunRunner).filter(StealRunRunner.season == season, StealRunRunner.d2_rank.isnot(None)).count())


def runners(db, season, name=PSU):
    return (db.query(StealRunRunner).filter_by(season=season, team=name)
            .order_by(StealRunRunner.steal_runs.desc(), StealRunRunner.opps.desc(), StealRunRunner.runner).all())


def player_lines(db, player_id):
    """One player's seasons, newest first: [(StealRunRunner, runners ranked that season)]."""
    rows = db.query(StealRunRunner).filter(StealRunRunner.player_id == player_id).order_by(StealRunRunner.season.desc()).all()
    return [(r, ranked(db, r.season)[1]) for r in rows]


def match_team(name, teams):
    """A GBO opponent -> its name in the steal file. D2 teams first, then the ones we only have as somebody's opponent."""
    key = lambda x: re.sub(r"[^a-z&]", "", x.lower())
    want = key(BOX_NAME.get(name, name))
    for pool in ([t for t in teams if not t.endswith(NON_D2)], [t for t in teams if t.endswith(NON_D2)]):
        hit = [t for t in pool if key(t.removesuffix(NON_D2)) == want]
        if len(hit) == 1:
            return hit[0]
    return None


def scouting(db, opponent_name):
    """Their team line and most active base stealers, newest season we have. None when they aren't in the file."""
    ss = seasons(db)
    if not ss or not opponent_name:
        return None
    names = [n for (n,) in db.query(StealRunTeam.team).filter(StealRunTeam.season == ss[0])]
    name = match_team(opponent_name, names)
    if name is None:
        return None
    t = team(db, ss[0], name)
    n_teams, n_runners = ranked(db, ss[0])
    active = [r for r in runners(db, ss[0], name) if r.opps >= MIN_LISTED and r.sb + r.cs + r.po > 0]
    active.sort(key=lambda r: (-(r.sb + r.cs), -r.steal_runs))
    third = lambda rank, lo, mid, hi: None if rank is None else lo if rank <= n_teams / 3 else hi if rank > 2 * n_teams / 3 else mid
    return {"season": ss[0], "team": t, "runners": active[:MAX_LISTED], "teams_ranked": n_teams, "runners_ranked": n_runners,
            "run_read": third(t.run_rank, "One of D2's better base-stealing teams", "About average on the bases", "Doesn't get much from stealing"),
            "def_read": third(t.def_rank, "Hard to run on", "About average at stopping steals", "Can be run on")}
