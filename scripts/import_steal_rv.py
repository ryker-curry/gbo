"""
Import a season of basestealing run value into GBO (Dec 31 2026, tracker #82).

    python3 -m scripts.import_steal_rv ~/Movies/gbo-tracker/output/baserunning --season 2026
    (add --dry-run to check the files without saving)

Reads steal_rv_<season>_runners.csv and steal_rv_<season>_teams.csv (made by gbo-tracker's tools/defense/steal_rv.py).
The whole season is replaced, all or nothing, so run it again whenever the files are rebuilt.
"""

import argparse
import csv
import os
import re
from collections import Counter

from database import get_session
from models import Player, StealRunRunner, StealRunTeam

NEED_RUNNER = ("team", "d2_team", "runner", "opps", "SB", "CS", "PO", "steal_att_pct", "sb_pct", "base_adv_gained", "steal_runs", "d2_rank")
NEED_TEAM = ("team", "d2_team", "run_opps", "run_SB", "run_CS", "run_PO", "run_steal_att_pct", "run_sb_pct", "run_steal_runs", "run_rank",
             "def_opps", "def_SB", "def_CS", "def_PO", "def_sb_pct", "def_runs_saved", "def_rank")
PSU = "Pittsburg State"


def _read(path, need):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    missing = [c for c in need if not rows or c not in rows[0]]
    if missing:
        raise ValueError(f"{os.path.basename(path)} is empty or missing columns: {', '.join(missing)}")
    return rows


def _i(v):
    return None if v in (None, "") else int(float(v))


def _f(v):
    return None if v in (None, "") else float(v)


def _name(s):
    return re.sub(r"[^a-z]", "", (s or "").lower())


def full_name_matcher(db):
    """Box-score name -> player_id, only when the whole name matches one player. A player sees his own steal numbers, so an
    initial and a last name isn't enough: last year's A. Sample could be somebody else."""
    ids = {}
    for p in db.query(Player).all():
        ids.setdefault(_name(f"{p.first_name}{p.last_name}"), []).append(p.player_id)
    return lambda n: ids[_name(n)][0] if len(ids.get(_name(n), ())) == 1 else None


def build(runner_rows, team_rows, season, match):
    """(StealRunRunner list, StealRunTeam list). match: box-score name -> player_id or None (PSU only)."""
    runners = [StealRunRunner(season=season, team=r["team"], is_d2=r["d2_team"] == "1", runner=r["runner"],
                              player_id=match(r["runner"]) if r["team"] == PSU else None, opps=_i(r["opps"]), sb=_i(r["SB"]), cs=_i(r["CS"]),
                              po=_i(r["PO"]), att_pct=_f(r["steal_att_pct"]), sb_pct=_f(r["sb_pct"]), bases_gained=_f(r["base_adv_gained"]),
                              steal_runs=_f(r["steal_runs"]), d2_rank=_i(r["d2_rank"])) for r in runner_rows]
    teams = [StealRunTeam(season=season, team=t["team"], is_d2=t["d2_team"] == "1",
                          run_opps=_i(t["run_opps"]), run_sb=_i(t["run_SB"]), run_cs=_i(t["run_CS"]), run_po=_i(t["run_PO"]),
                          run_att_pct=_f(t["run_steal_att_pct"]), run_sb_pct=_f(t["run_sb_pct"]), run_steal_runs=_f(t["run_steal_runs"]),
                          run_rank=_i(t["run_rank"]), def_opps=_i(t["def_opps"]), def_sb=_i(t["def_SB"]), def_cs=_i(t["def_CS"]),
                          def_po=_i(t["def_PO"]), def_sb_pct=_f(t["def_sb_pct"]), def_runs_saved=_f(t["def_runs_saved"]),
                          def_rank=_i(t["def_rank"])) for t in team_rows]
    twice = {p for p, n in Counter(r.player_id for r in runners if r.player_id).items() if n > 1}
    for r in runners:                      # two lines for one player: we can't tell which is his
        if r.player_id in twice:
            r.player_id = None
    if not any(t.team == PSU for t in teams):
        raise ValueError(f"{PSU} isn't in the team file")
    return runners, teams


def load(db, runners, teams, season, dry_run=False):
    """Replace the season. Nothing changes if any row is refused."""
    try:
        for M in (StealRunRunner, StealRunTeam):
            db.query(M).filter(M.season == season).delete()
        db.add_all(runners + teams)
        db.flush()
    except Exception:
        db.rollback()
        raise
    rep = {"runners": len(runners), "teams": len(teams), "psu": [r.runner for r in runners if r.team == PSU],
           "linked": [r.runner for r in runners if r.player_id]}
    if dry_run:
        db.rollback()
    else:
        db.commit()
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", help="gbo-tracker output/baserunning")
    ap.add_argument("--season", type=int, required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    f = lambda kind: os.path.join(os.path.expanduser(a.folder), f"steal_rv_{a.season}_{kind}.csv")
    db = get_session()
    try:
        runners, teams = build(_read(f("runners"), NEED_RUNNER), _read(f("teams"), NEED_TEAM), a.season, full_name_matcher(db))
        rep = load(db, runners, teams, a.season, a.dry_run)
    finally:
        db.close()
    print(f"{a.season}: {rep['runners']} runners, {rep['teams']} teams.")
    print(f"PSU runners linked to GBO players (they'll see their own): {', '.join(rep['linked']) or 'none'}")
    print(f"PSU runners not linked: {', '.join(sorted(set(rep['psu']) - set(rep['linked']))) or 'none'}")
    print("Dry run, nothing saved." if a.dry_run else "Saved.")


if __name__ == "__main__":
    main()
