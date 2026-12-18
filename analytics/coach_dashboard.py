"""
GBO -- Coach Dashboard data (Dec 2026, Ryker: "too much on it, wrong
things on it"). One shared layout for Head Coach and both Coach
specialties, role-tuned order (see shiny_app/modules/dashboard.py):

  * Next game card -- opponent, date, home/away, the next few games right
    after it, the opponent's 2026 D2 season line, link to Advance Scouting.
  * Team snapshot -- record + team pitching and hitting line, each with
    its plus stat vs the 2026 D2 average (league_baselines). Outside
    games only: an intrasquad is the team playing itself.
  * Who's hot / cold -- each player's last 5 games vs his own season.
    Hitters by wOBA, pitchers by FIP, with sample minimums so one
    at-bat or one inning never makes the list.

The season is picked on the page; default = the season of the most
recent Final game, so the board shows the latest real data in the
offseason and flips to the new season after its first game.
"""

import json
import os
import re
from collections import defaultdict
from datetime import date

from sqlalchemy.orm import contains_eager, joinedload

from gbo_cache import cached
from models import Game, GamePitch, OpponentTeam, Season

# Every coach lands here, so the season-wide pulls are cached (gbo_cache:
# 10 min, cleared right away when this process saves to these tables).
_GAME_TABLES = {"games", "game_pitches", "game_runner_events", "game_pitching_official",
                "game_forced_half_inning_ends"}

# --- hot / cold rules ------------------------------------------------------
LAST_N_GAMES = 5
HITTER_MIN_RECENT_PA = 10
HITTER_MIN_SEASON_PA = 30
HITTER_WOBA_GAP = 0.040        # last-5 wOBA this far above / below his season
PITCHER_MIN_RECENT_IP = 3.0
PITCHER_MIN_SEASON_IP = 9.0
PITCHER_FIP_GAP = 0.75         # last-5 FIP this far below (hot) / above (cold) his season
MAX_PER_LIST = 4

UPCOMING_STATUSES = ("Scheduled", "In Progress", "Paused")
FOLLOW_ON_DAYS = 3             # games within this many days of the next game show as "then"

# --- 2026 D2 team lines (scripts/build_d2_team_lines.py) -------------------
_D2_TEAMS_PATH = os.path.join(os.path.dirname(__file__), "d2_team_lines_2026.json")
_d2_cache = None

# GBO opponent name -> name in the D2 conference stats, where the two differ
# beyond spacing/punctuation.
D2_NAME_ALIASES = {
    "metro state": "MSU Denver",
    "colorado - colorado springs": "UCCS",
    "colorado-colorado springs": "UCCS",
    "minnesota state - mankato": "Minnesota State",
    "minnesota state-mankato": "Minnesota State",
    "truman state": "Truman",
    "southeastern oklahoma": "Southeastern Oklahoma State",
    "augustana (s.d.)": "Augustana",
    "maryville (mo.)": "Maryville",
    "csu-pueblo": "CSU Pueblo",
    "colorado state - pueblo": "CSU Pueblo",
    "mary": "UMary",
    "wayne state": "Wayne State College",
}


def _norm(name):
    s = (name or "").lower().strip()
    s = re.sub(r"\s*-\s*", "-", s)
    s = re.sub(r"\(.*?\)", "", s)
    s = s.replace(".", "")
    return re.sub(r"\s+", " ", s).strip()


def d2_team_lines():
    global _d2_cache
    if _d2_cache is None:
        try:
            with open(_D2_TEAMS_PATH) as f:
                _d2_cache = json.load(f).get("teams", {})
        except (OSError, ValueError):
            _d2_cache = {}
    return _d2_cache


def opponent_d2_line(team_name):
    """(matched D2 name, its 2026 team line) or (None, None) -- JUCO teams
    and anyone not in the 2026 D2 stats come back empty."""
    teams = d2_team_lines()
    if not team_name or not teams:
        return None, None
    raw = team_name.strip().lower()
    alias = D2_NAME_ALIASES.get(raw) or D2_NAME_ALIASES.get(re.sub(r"\s*-\s*", "-", raw))
    if alias and alias in teams:
        return alias, teams[alias]
    by_norm = {_norm(k): k for k in teams}
    key = by_norm.get(_norm(team_name))
    return (key, teams[key]) if key else (None, None)


# --- who's on which side of a pitch ----------------------------------------
def batter_of(p):
    return p.our_player_id if p.is_our_team_batting else p.opponent_our_player_id


def pitcher_of(p):
    return p.opponent_our_player_id if p.is_our_team_batting else p.our_player_id


# --- seasons ---------------------------------------------------------------
def dashboard_seasons(db):
    """[(season_id, season_name)] for seasons with at least one Final game,
    newest game first -- the first one is the default."""
    rows = (db.query(Season.season_id, Season.season_name, Game.game_date)
            .join(Game, Game.season_id == Season.season_id)
            .filter(Game.status == "Final").all())
    latest = {}
    for sid, name, d in rows:
        if sid not in latest or d > latest[sid][1]:
            latest[sid] = (name, d)
    return [(sid, name) for sid, (name, _d) in sorted(latest.items(), key=lambda kv: kv[1][1], reverse=True)]


def _season_pitches(db, season_id, outside_only=False):
    q = (db.query(GamePitch)
         .join(Game, GamePitch.game_id == Game.game_id)
         .options(joinedload(GamePitch.pitch_type),
                  contains_eager(GamePitch.game).load_only(Game.game_id, Game.game_date, Game.is_intrasquad))
         .filter(Game.season_id == season_id, Game.status == "Final"))
    if outside_only:
        q = q.filter(Game.is_intrasquad.is_(False))
    return q.all()


# --- next game -------------------------------------------------------------
def _opp_name(g, team_names):
    if g.is_intrasquad:
        return "Intrasquad"
    return team_names.get(g.opponent_team_id) or g.opponent_name or "Opponent TBD"


def next_game(db, today=None):
    """The next scheduled game plus the games right after it, or None."""
    today = today or date.today()
    games = (db.query(Game)
             .filter(Game.game_date >= today, Game.status.in_(UPCOMING_STATUSES))
             .order_by(Game.game_date, Game.game_id).limit(6).all())
    if not games:
        return None
    team_names = {t.team_id: t.team_name for t in db.query(OpponentTeam.team_id, OpponentTeam.team_name).all()}
    g = games[0]
    opp = _opp_name(g, team_names)
    d2_name, d2_line = (None, None) if g.is_intrasquad else opponent_d2_line(opp)
    follow = [{"opponent": _opp_name(x, team_names), "date": x.game_date,
               "home": x.is_home}
              for x in games[1:] if (x.game_date - g.game_date).days <= FOLLOW_ON_DAYS]
    return {
        "game_id": g.game_id, "date": g.game_date, "opponent": opp, "home": g.is_home,
        "status": g.status, "opponent_team_id": g.opponent_team_id, "intrasquad": g.is_intrasquad,
        "d2_name": d2_name, "d2_line": d2_line, "then": follow,
        "days_away": (g.game_date - today).days,
    }


def home_away_label(is_home):
    return {True: "Home", False: "Away"}.get(is_home, "Site TBD")


# --- team snapshot ---------------------------------------------------------
@cached("coach_team_snapshot", _GAME_TABLES)
def team_snapshot(db, season_id):
    """Record, team pitching line and team hitting line for the season's
    outside (non-intrasquad) Final games. Lines are None with no data."""
    from game_stats import (compute_batting_line, compute_pitching_line, extras_for_pitch_set,
                            official_only_line, _add_official_counts)
    games = (db.query(Game).filter(Game.season_id == season_id, Game.status == "Final",
                                   Game.is_intrasquad.is_(False)).all())
    w = sum(1 for g in games if (g.our_score or 0) > (g.opponent_score or 0))
    l = sum(1 for g in games if (g.our_score or 0) < (g.opponent_score or 0))
    t = len(games) - w - l
    pitches = _season_pitches(db, season_id, outside_only=True)
    ours_pitching = [p for p in pitches if not p.is_our_team_batting and p.our_player_id is not None]
    ours_batting = [p for p in pitches if p.is_our_team_batting]

    pitching = None
    if ours_pitching:
        xer, xouts, xue = extras_for_pitch_set(db, ours_pitching)
        pitching = compute_pitching_line(ours_pitching, extra_earned_runs=xer, extra_outs=xouts, extra_unearned_runs=xue)
        pairs = {(p.game_id, p.our_player_id) for p in ours_pitching}
        _add_official_counts(pitching, official_only_line(db, pairs))
    batting = compute_batting_line(ours_batting) if ours_batting else None
    return {"games": len(games), "w": w, "l": l, "t": t, "pitching": pitching, "batting": batting}


# --- hot / cold ------------------------------------------------------------
def _last_n_game_ids(pitches, n=LAST_N_GAMES):
    by_game = {}
    for p in pitches:
        by_game[p.game_id] = (p.game.game_date if p.game is not None else date.min, p.game_id)
    return {gid for _d, gid in sorted(by_game.values(), reverse=True)[:n]}


def hitter_hot_cold_rows(by_batter):
    """by_batter: {player_id: [GamePitch]} for one season.
    -> [{"player_id", "recent", "season", "gap", "recent_pa", "season_pa", "recent_line"}] for qualified hitters."""
    from game_stats import compute_batting_line
    rows = []
    for pid, ps in by_batter.items():
        season = compute_batting_line(ps)
        if (season.get("PA") or 0) < HITTER_MIN_SEASON_PA or season.get("wOBA") is None:
            continue
        last = _last_n_game_ids(ps)
        recent = compute_batting_line([p for p in ps if p.game_id in last])
        if (recent.get("PA") or 0) < HITTER_MIN_RECENT_PA or recent.get("wOBA") is None:
            continue
        rows.append({"player_id": pid, "recent": recent["wOBA"], "season": season["wOBA"],
                     "gap": round(recent["wOBA"] - season["wOBA"], 3),
                     "recent_pa": recent["PA"], "season_pa": season["PA"], "games": len(last),
                     "recent_line": f'{recent["H"]}-for-{recent["AB"]}, {recent["HR"]} HR, {recent["BB"]} BB, {recent["K"]} K'})
    return rows


def pitcher_hot_cold_rows(by_pitcher, extra_outs_by_pair=None):
    """by_pitcher: {player_id: [GamePitch]} for one season. extra_outs_by_pair:
    {(game_id, pitcher_id): outs from runner events} (game_run_charges) so
    pickoffs / caught stealing count toward IP. -> rows like the hitters'."""
    from game_stats import compute_pitching_line
    extra = extra_outs_by_pair or {}
    rows = []
    for pid, ps in by_pitcher.items():
        games = {p.game_id for p in ps}
        season = compute_pitching_line(ps, extra_outs=sum(extra.get((g, pid), 0) for g in games))
        if (season.get("IP (decimal)") or 0) < PITCHER_MIN_SEASON_IP or season.get("FIP") is None:
            continue
        last = _last_n_game_ids(ps)
        recent = compute_pitching_line([p for p in ps if p.game_id in last],
                                       extra_outs=sum(extra.get((g, pid), 0) for g in last))
        if (recent.get("IP (decimal)") or 0) < PITCHER_MIN_RECENT_IP or recent.get("FIP") is None:
            continue
        rows.append({"player_id": pid, "recent": recent["FIP"], "season": season["FIP"],
                     "gap": round(recent["FIP"] - season["FIP"], 2),
                     "recent_ip": recent.get("IP"), "season_ip": season.get("IP"), "games": len(last),
                     "recent_line": f'{recent.get("IP")} IP, {recent.get("K", 0)} K, {recent.get("BB", 0)} BB, {recent.get("HR Allowed", 0)} HR'})
    return rows


def split_hot_cold(rows, kind):
    """kind "hitter": higher wOBA = hot. kind "pitcher": lower FIP = hot."""
    if kind == "hitter":
        hot = sorted([r for r in rows if r["gap"] >= HITTER_WOBA_GAP], key=lambda r: -r["gap"])
        cold = sorted([r for r in rows if r["gap"] <= -HITTER_WOBA_GAP], key=lambda r: r["gap"])
    else:
        hot = sorted([r for r in rows if r["gap"] <= -PITCHER_FIP_GAP], key=lambda r: r["gap"])
        cold = sorted([r for r in rows if r["gap"] >= PITCHER_FIP_GAP], key=lambda r: -r["gap"])
    return hot[:MAX_PER_LIST], cold[:MAX_PER_LIST]


def hot_cold(db, season_id, player_ids):
    return _hot_cold(db, season_id, tuple(sorted(set(player_ids))))


@cached("coach_hot_cold", _GAME_TABLES)
def _hot_cold(db, season_id, player_ids):
    """{"hitters": (hot, cold), "pitchers": (hot, cold), "qualified": {...}}
    for the given (visible, active) players. Every game in the season counts,
    intrasquads included -- they're real at-bats and innings for a player."""
    from game_stats import game_run_charges
    allowed = set(player_ids)
    pitches = _season_pitches(db, season_id)
    by_batter, by_pitcher = defaultdict(list), defaultdict(list)
    for p in pitches:
        b, pt = batter_of(p), pitcher_of(p)
        if b in allowed:
            by_batter[b].append(p)
        if pt in allowed:
            by_pitcher[pt].append(p)
    charges = game_run_charges(db, {p.game_id for ps in by_pitcher.values() for p in ps}) if by_pitcher else {}
    extra_outs = {k: v["outs"] for k, v in charges.items()}
    h_rows = hitter_hot_cold_rows(by_batter)
    p_rows = pitcher_hot_cold_rows(by_pitcher, extra_outs)
    return {"hitters": split_hot_cold(h_rows, "hitter"), "pitchers": split_hot_cold(p_rows, "pitcher"),
            "qualified": {"hitters": len(h_rows), "pitchers": len(p_rows)}}
