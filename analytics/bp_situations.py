"""
GBO -- Situational BP rounds (Dec 10 2026, Ryker). A coach tags a round after
import (bp_round_tags), e.g. "round 3 = runner on 3rd, less than 2 outs", and
every swing in that round is judged by the situation's rule. Pure logic.

Rules (Ryker's picks, Dec 10 2026):
  r3_lt2   Runner on 3rd, <2 outs -- a fly ball deep enough to score him (20+ deg and
           250+ ft, or 90+ mph without a distance) or a hard ball (95+) that isn't a
           ground ball to the pull side.
  hit_run  Hit-and-run / move the runner -- ground ball or line drive (under 25 deg) to
           the right side of the field (direction > 0, behind the runner).
  two_k    Two-strike -- put it in play middle or opposite field and not a weak pulled
           ground ball; whiffs fail, fouls stay alive (not counted either way).
  r2_0out  Runner on 2nd, nobody out -- ball in play to the right side.
A swing with no batted-ball reading (and no whiff call) is left out.
"""
from analytics import bp_score as bp
from services.smartpark_import import norm
from services import smartpark_columns as cols

SITUATIONS = {
    "r3_lt2": "Runner on 3rd, <2 outs",
    "hit_run": "Hit-and-run / move the runner",
    "two_k": "Two-strike approach",
    "r2_0out": "Runner on 2nd, 0 outs",
}


def _outcome(s):
    return cols.PITCH_CALL_MAP.get(norm(s.get("call") or "")) if s.get("call") else None


def judge(situation, s):
    """True (job done) / False (not) / None (can't tell from this swing)."""
    out = _outcome(s)
    ev, la, d = s.get("ev"), s.get("la"), s.get("dir")
    if situation == "two_k":
        if out == "Swing and Miss":
            return False
        if out == "Foul":
            return None
        if ev is None:
            return None
        sp = bp.spray(s)
        weak_pull_gb = sp == "pull" and la is not None and la < 10 and ev < 85
        return sp in ("center", "oppo") and not weak_pull_gb
    if out == "Swing and Miss":
        return False
    if ev is None:
        return None
    if situation == "r3_lt2":
        dist = s.get("dist")
        fly = la is not None and la >= 20 and ((dist is not None and dist >= 250) or (dist is None and ev >= 90))
        hard = ev >= 95 and not (la is not None and la < 10 and bp.spray(s) == "pull")
        return fly or hard
    if situation == "hit_run":
        return d is not None and d > 0 and la is not None and la < 25 and abs(d) <= 45
    if situation == "r2_0out":
        return d is not None and 0 < d <= 45
    return None


def score(situation, swings):
    """{'done', 'n', 'pct'} for one hitter's swings in rounds tagged with this situation."""
    j = [judge(situation, s) for s in swings]
    j = [x for x in j if x is not None]
    return {"done": sum(j), "n": len(j), "pct": round(100 * sum(j) / len(j)) if j else None}


def by_situation(swings, tags):
    """tags = {round_no: situation}. -> {situation: score} for this hitter's swings."""
    out = {}
    for sit in set(tags.values()):
        rounds = {r for r, t in tags.items() if t == sit}
        sw = [s for s in swings if s.get("round") in rounds]
        if sw:
            out[sit] = score(sit, sw)
    return out
