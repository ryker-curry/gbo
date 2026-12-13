"""
GBO -- Match AWRE games / clips to GBO games (Dec 12 2026, Ryker).

The Game Video Timer exports only carry an AWRE clip id (log_id). The tracker's
pitch logs (~/Movies/gbo-tracker/output/pitchlogs/<awre game>.csv, one row per
AWRE pitch) say which AWRE game each clip is from, when it was played (stamp)
and who the opponent was. From that:

  log_id -> AWRE game -> game date + opponent -> GBO game

Doubleheaders (two GBO games that day vs the same team) are settled by which
PSU pitchers threw in which innings in each game.
"""

import csv
import glob
import os
import re
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

from models import Game, GamePitch, Player

OUR = "Pittsburg State"
TZ = ZoneInfo("America/Chicago")


def _last(name):
    parts = (name or "").strip().split()
    return re.sub("[^a-z]", "", parts[-1].lower()) if parts else ""


def _opp_word(name):
    """First real word of a team name: 'Maryville (Mo.)' -> 'maryville', 'Augustana (SD)' -> 'augustana'."""
    w = re.sub(r"\(.*?\)", "", (name or "").lower()).split()
    return w[0] if w else ""


def load_pitchlogs(folder):
    """-> (clip_game {log_id: awre game}, games {awre game: {date, opponent, psu, defense}}),
    psu = Counter of (inning, pitcher last name) for PSU pitches,
    defense = {log_id: True if PSU was in the field on that pitch}."""
    clip_game, games = {}, {}
    for path in glob.glob(os.path.join(os.path.expanduser(folder), "*.csv")):
        with open(path, newline="") as fh:
            rows = list(csv.DictReader(fh))
        if not rows:
            continue
        ag = int(rows[0]["game_id"])
        stamps = [float(r["stamp"]) for r in rows if (r.get("stamp") or "0").replace(".", "", 1).isdigit() and float(r["stamp"]) > 0]
        teams = Counter(t for r in rows for t in (r.get("pitcher_team"), r.get("batter_team")) if t and OUR not in t)
        psu = Counter((int(r["inning_number"]), _last(r.get("pitcher_name")))
                      for r in rows if OUR in (r.get("pitcher_team") or "") and (r.get("inning_number") or "").isdigit())
        games[ag] = {"date": datetime.fromtimestamp(min(stamps), TZ).date() if stamps else None,
                     "opponent": teams.most_common(1)[0][0] if teams else "", "psu": psu,
                     "defense": {(r.get("log_id") or "").split(".")[0]: OUR in (r.get("pitcher_team") or "")
                                 for r in rows if r.get("log_id") and r.get("pitcher_team")}}
        for r in rows:
            lid = (r.get("log_id") or "").split(".")[0]
            if lid:
                clip_game[lid] = ag
    return clip_game, games


def _gbo_psu(db, game_id, names):
    rows = db.query(GamePitch.inning, GamePitch.our_player_id).filter(
        GamePitch.game_id == game_id, GamePitch.is_our_team_batting.is_(False)).all()
    return Counter((inn, names.get(pid, "")) for inn, pid in rows)


def match_games(db, games):
    """{awre game: info} -> {awre game: GBO Game or None}. Within one call a GBO game is used once."""
    names = {p.player_id: _last(p.last_name) for p in db.query(Player).all()}
    out, used = {}, set()
    by_date = {}
    for ag, info in sorted(games.items()):
        by_date.setdefault(info["date"], []).append(ag)
    for d, ags in by_date.items():
        if d is None:
            out.update({ag: None for ag in ags})
            continue
        cands = db.query(Game).filter(Game.game_date == d, Game.is_intrasquad.isnot(True)).all()
        for ag in ags:
            word = _opp_word(games[ag]["opponent"])
            c = [g for g in cands if g.game_id not in used and (not word or word in (g.opponent_name or "").lower())]
            if len(c) > 1:                                   # doubleheader: who pitched which inning
                psu = games[ag]["psu"]
                scored = sorted(((sum((psu & _gbo_psu(db, g.game_id, names)).values()), g) for g in c),
                                key=lambda t: -t[0])
                c = [scored[0][1]] if scored[0][0] > (scored[1][0] if len(scored) > 1 else -1) else []
            out[ag] = c[0] if len(c) == 1 else None
            if out[ag] is not None:
                used.add(out[ag].game_id)
    return out
