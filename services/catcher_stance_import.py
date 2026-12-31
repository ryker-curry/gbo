"""
GBO -- Import catcher stance at release (Dec 31 2026, Ryker; tracker #81).

Reads gbo-tracker's output/catcher_stance/<AWRE game>/stance_gbo.csv: one row
per pitch, both teams' catchers, no catcher column. The catcher is whoever the
game's lineup has at C when that pitch was thrown.

Import the game's pitcher timing first (scripts/import_video_timing.py): it
ties each AWRE pitch to the charted one, which gives the exact pitch for the
lineup, plus runners on and pitch type. Without that tie, the catcher is filled
in only when one man caught that whole half-inning.

The model is for right-handed catchers only, so a lefty's rows are left out.
"""

import csv
import re
from collections import Counter, defaultdict

import defense_positions as dp
from models import CatcherStance, Game, GamePitch, OpponentPlayer, Player, Position, VideoPitchTiming

STANCES = ("L knee down", "R knee down", "L knee down, R knee down", "squat", "L leg out", "L leg out, R knee down")
NEED = ("log_id", "inning", "count", "stance_release")
SHOWN = {"log_id", "inning", "count", "pitcher", "batter", "batter_box", "result", "stance_release", "review_flags"}


def read(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    missing = [c for c in NEED if not rows or c not in rows[0]]
    if missing:
        raise ValueError(f"stance file is empty or missing columns: {', '.join(missing)}")
    odd = sorted({r["stance_release"] for r in rows if r["stance_release"]} - set(STANCES))
    if odd:
        raise ValueError(f"stance file has values GBO doesn't know: {', '.join(odd)}")
    return rows


def find_game(db, game_date, opponent=None):
    games = db.query(Game).filter(Game.game_date == game_date, Game.is_intrasquad.isnot(True)).all()
    if opponent and len(games) > 1:
        games = [g for g in games if opponent.lower() in (g.opponent_name or "").lower()]
    return games[0] if len(games) == 1 else None


class _Lineups:
    """Who's catching, by charted pitch."""

    def __init__(self, db, game):
        self.names = {p.position_id: p.position_name for p in db.query(Position).all()}
        self.slots = {True: [s for s in game.lineup_slots if (s.squad or "A") == "A"], False: list(game.opponent_lineup_slots)}
        self.seq, self.half = {}, defaultdict(set)
        for pid, seq, inning, batting in db.query(GamePitch.game_pitch_id, GamePitch.pitch_sequence, GamePitch.inning, GamePitch.is_our_team_batting).filter(GamePitch.game_id == game.game_id):
            self.seq[pid] = seq
            self.half[(not batting, inning)].add(seq)

    def at(self, ours, seq):
        return dp.defense_at(self.slots[ours], self.names, seq)["by_position"].get("C")

    def catcher(self, ours, game_pitch_id, inning):
        if game_pitch_id in self.seq:
            return self.at(ours, self.seq[game_pitch_id])
        who = {self.at(ours, s) for s in self.half.get((ours, inning), ())}
        return who.pop() if len(who) == 1 else None


def build(db, rows, awre_game_id, game):
    """(records, report). Nothing is saved here."""
    logs = [int(r["log_id"]) for r in rows]
    timing = {v.awre_log_id: v for v in db.query(VideoPitchTiming).filter(VideoPitchTiming.awre_log_id.in_(logs))}
    other = {v.game_id for v in timing.values() if v.game_id} - {game.game_id}
    if other:
        raise ValueError(f"these pitches are already in GBO as game {', '.join(map(str, sorted(other)))}, not game {game.game_id}. Check the date.")
    lineups = _Lineups(db, game)
    lefty = {("p", p.player_id) for p in db.query(Player).filter(Player.throws == "L")} | \
            {("o", o.opponent_player_id) for o in db.query(OpponentPlayer).filter(OpponentPlayer.throws == "L")}
    recs, left_out, disagree = [], 0, 0
    for r in rows:
        m = re.match(r"(Top|Bot)\w*\s+(\d+)", r["inning"] or "")
        top, inning = (m.group(1) == "Top", int(m.group(2))) if m else (None, None)
        v = timing.get(int(r["log_id"]))
        fielding = None if top is None else top == bool(game.is_home)     # home team catches in the top
        if v is not None:
            disagree += fielding is not None and fielding != bool(v.is_our_pitcher)
            fielding = bool(v.is_our_pitcher)                              # the pitcher's team is the catcher's team
        if fielding is None:
            continue
        who = lineups.catcher(fielding, v.game_pitch_id if v is not None else None, inning)
        if who is not None and (("p" if fielding else "o"), who) in lefty:
            left_out += 1
            continue
        b, _, s = (r["count"] or "").partition("-")
        st = r["stance_release"] or None
        recs.append({
            "awre_game_id": awre_game_id, "awre_log_id": int(r["log_id"]), "game_id": game.game_id, "game_date": game.game_date,
            "is_our_catcher": fielding, "player_id": who if fielding else None, "opponent_player_id": None if fielding else who,
            "game_pitch_id": v.game_pitch_id if v is not None else None, "inning_number": inning, "is_top": top,
            "balls_before": int(b) if b.isdigit() else None, "strikes_before": int(s) if s.isdigit() else None,
            "runners_on": v.runners_on if v is not None else None, "pitcher_name": r.get("pitcher") or None, "batter_name": r.get("batter") or None,
            "batter_side": (r.get("batter_box") or None), "pitch_result": (r.get("result") or None), "stance": st,
            "knee_down": None if st is None else "knee down" in st, "review_flags": r.get("review_flags") or None,
            "detail": {k: x for k, x in r.items() if k not in SHOWN and x not in ("", None)},
        })
    count = Counter((x["is_our_catcher"], bool(x["player_id"] or x["opponent_player_id"])) for x in recs)
    return recs, {"rows": len(rows), "measured": sum(1 for x in recs if x["stance"]), "timed": len(timing), "left_handed": left_out,
                  "side_disagrees": disagree, "ours_named": count[(True, True)], "ours_unnamed": count[(True, False)],
                  "theirs_named": count[(False, True)], "theirs_unnamed": count[(False, False)]}


def save(db, recs, game_id):
    """Add or update by AWRE pitch, and drop this game's pitches that aren't in the file any more. Rejected stays rejected."""
    old = {x.awre_log_id: x for x in db.query(CatcherStance).filter(CatcherStance.game_id == game_id)}
    old.update({x.awre_log_id: x for x in db.query(CatcherStance).filter(CatcherStance.awre_log_id.in_([r["awre_log_id"] for r in recs]))})
    try:
        for r in recs:
            x = old.pop(r["awre_log_id"], None)
            if x is None:
                db.add(CatcherStance(**r))
            else:
                for k, val in r.items():
                    setattr(x, k, val)
        for x in old.values():
            db.delete(x)
        db.commit()
    except Exception:
        db.rollback()
        raise


def import_file(db, path, awre_game_id, game_date=None, opponent=None, dry_run=False, game_id=None):
    """game_id: the GBO game, for a doubleheader (date and opponent can't tell the two apart)."""
    game = db.get(Game, game_id) if game_id else find_game(db, game_date, opponent)
    if game is None:
        raise ValueError(f"no single GBO game on {game_date}{f' vs {opponent}' if opponent else ''} (not entered yet, a doubleheader, or another opponent name). For a doubleheader, give the GBO game number with --game-id.")
    recs, rep = build(db, read(path), awre_game_id, game)
    if not dry_run:
        save(db, recs, game.game_id)
    return {**rep, "game_id": game.game_id}
