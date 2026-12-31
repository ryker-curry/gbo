"""
GBO -- Catcher stance at release: the numbers (Dec 31 2026, Ryker; tracker #81).

Knee-down % = pitches with a knee under 9 in off the ground when the pitcher
let go (Savant's rule), out of pitches where the stance could be measured.
Every rate carries its count. Used by the Hitter Deep Dive (a catcher sees his
own), the post-game coach report and the opponent scouting sheet.
"""

from collections import defaultdict

from models import CatcherStance, Game, GamePitch, OpponentPlayer, PitchType, Player

MIN_SPLIT = 10          # measured pitches before a split shows a rate
GROUPS = (("One knee", ("L knee down", "R knee down")), ("Both knees", ("L knee down, R knee down",)),
          ("Leg out", ("L leg out", "L leg out, R knee down")), ("Squat", ("squat",)))


def base_query(db):
    return db.query(CatcherStance).filter(CatcherStance.review_status != "rejected")


def summarize(rows):
    """{n, knee_down, knee_pct, mix: {group: pct}} over the measured pitches; pcts are None with none measured."""
    m = [r for r in rows if r.stance]
    n = len(m)
    pct = lambda k: round(100 * k / n) if n else None
    down = sum(1 for r in m if r.knee_down)
    return {"n": n, "pitches": len(rows), "knee_down": down, "knee_pct": pct(down),
            "mix": {g: pct(sum(r.stance in vals for r in m)) for g, vals in GROUPS}}


def _count(r):
    if r.balls_before is None or r.strikes_before is None:
        return None
    return "2 strikes" if r.strikes_before == 2 else "Under 2 strikes"


def splits(rows, pitch_type):
    """[(heading, [(label, summary)])]. pitch_type: {game_pitch_id: name}."""
    def by(f, order=None):
        g = defaultdict(list)
        for r in rows:
            k = f(r)
            if k is not None:
                g[k].append(r)
        keys = order or sorted(g, key=lambda k: -len(g[k]))
        return [(k, summarize(g[k])) for k in keys if k in g and summarize(g[k])["n"] >= MIN_SPLIT]
    out = [("Runners", by(lambda r: None if r.runners_on is None else "Runners on" if r.runners_on else "Bases empty", ("Bases empty", "Runners on"))),
           ("Count", by(_count, ("Under 2 strikes", "2 strikes"))),
           ("Pitch", by(lambda r: pitch_type.get(r.game_pitch_id)))]
    return [(h, s) for h, s in out if s]


def pitch_types(db, rows):
    ids = [r.game_pitch_id for r in rows if r.game_pitch_id]
    return dict(db.query(GamePitch.game_pitch_id, PitchType.type_name).join(PitchType, GamePitch.pitch_type_id == PitchType.pitch_type_id)
                .filter(GamePitch.game_pitch_id.in_(ids))) if ids else {}


def catcher_season(db, player_id):
    """The newest season with stance numbers for one of our catchers: {season, games, summary, splits}, or None."""
    from models import Season
    rows = base_query(db).filter(CatcherStance.player_id == player_id, CatcherStance.is_our_catcher.is_(True)).all()
    if not rows:
        return None
    season_of = dict(db.query(Game.game_id, Game.season_id).filter(Game.game_id.in_({r.game_id for r in rows})))
    newest = max(rows, key=lambda r: r.game_date)
    sid = season_of.get(newest.game_id)
    rows = [r for r in rows if season_of.get(r.game_id) == sid]
    s = db.get(Season, sid) if sid is not None else None
    return {"season": s.season_name if s else None, "games": len({r.game_id for r in rows}), "summary": summarize(rows), "splits": splits(rows, pitch_types(db, rows))}


def _runners(rows):
    on, off = summarize([r for r in rows if r.runners_on]), summarize([r for r in rows if r.runners_on is False])
    return on, off


def opponent_catchers(db, opponent_team_id):
    """Their catchers with measured stances, most pitches first: [{name, summary, on, off, last}]."""
    rows = (base_query(db).join(OpponentPlayer, CatcherStance.opponent_player_id == OpponentPlayer.opponent_player_id)
            .filter(OpponentPlayer.team_id == opponent_team_id).all())
    names = dict(db.query(OpponentPlayer.opponent_player_id, OpponentPlayer.player_name).filter(OpponentPlayer.team_id == opponent_team_id))
    g = defaultdict(list)
    for r in rows:
        g[r.opponent_player_id].append(r)
    out = []
    for k, rs in g.items():
        s, (on, off) = summarize(rs), _runners(rs)
        if s["n"]:
            out.append({"name": names[k], "summary": s, "on": on, "off": off, "last": max(r.game_date for r in rs)})
    return sorted(out, key=lambda c: -c["summary"]["n"])


def game_section(db, game):
    """The Catching section of the post-game coach report (analytics/video_game_report.MORE_SECTIONS), or None."""
    rows = [r for r in base_query(db).filter(CatcherStance.game_id == game.game_id)]
    if not any(r.stance for r in rows):
        return None
    ours = {p.player_id: f"{p.first_name} {p.last_name}" for p in db.query(Player).filter(Player.player_id.in_({r.player_id for r in rows if r.player_id}))}
    theirs = {o.opponent_player_id: o.player_name for o in db.query(OpponentPlayer).filter(OpponentPlayer.opponent_player_id.in_({r.opponent_player_id for r in rows if r.opponent_player_id}))}
    g = defaultdict(list)
    for r in rows:
        name = ours.get(r.player_id, "Our catcher (not known)") if r.is_our_catcher else f"{theirs.get(r.opponent_player_id, 'Not known')} (them)"
        g[(not r.is_our_catcher, name)].append(r)
    cell = lambda s: f"{s['knee_pct']}% ({s['n']})" if s["n"] >= MIN_SPLIT else f"— ({s['n']})"
    body = []
    for (_, name), rs in sorted(g.items(), key=lambda kv: (kv[0][0], -len(kv[1]))):
        s, (on, off) = summarize(rs), _runners(rs)
        if s["n"]:
            mix = s["mix"] if s["n"] >= MIN_SPLIT else {}
            body.append([name, cell(s), cell(off), cell(on)] + [f"{mix[k]}%" if k in mix else "—" for k, _ in GROUPS])
    return {"head": ["Catcher", "Knee down", "Bases empty", "Runners on"] + [k for k, _ in GROUPS], "rows": body,
            "note": f"Where he was when the pitcher let go. Knee down = a knee within 9 inches of the ground; (pitches measured), {MIN_SPLIT}+ needed. "
                    "Leg out = left leg stretched to the side, sometimes with the right knee down too; it can be missed (about 2 of 3 were caught when we checked)."}
