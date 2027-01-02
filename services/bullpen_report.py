"""
GBO -- the report for one bullpen (Jan 2027, Ryker: "create a bullpen report
after each bullpen"), and the staff list of everyone's recent bullpens.

Numbers come live from the pitches, so fixing a pitch fixes the report. The
bullpen_reports row only holds "finished" and the coach's notes. Plain dicts
out, no Shiny. Callers decide which pitcher the user may see.
"""

from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import joinedload

from analytics import command_metrics
from models import BullpenReport, BullpenSession, CommandPitch, Player, RapsodoPitch, Video
from services import bullpen_hub as hub, bullpen_log as blog


def call_grid(pitches):
    """{(level, zone): {"n", "points", "possible"}} for pitches with a call and a 0/1/2 score."""
    out = {}
    for p in pitches:
        code = blog.call_code(p)
        if code is None or p.spot_score is None:
            continue
        c = out.setdefault((int(code[0]), int(code[1])), {"n": 0, "points": 0, "possible": 0})
        c["n"] += 1
        c["points"] += p.spot_score
        c["possible"] += 2
    return out


def _like(row, other):
    """Bullpens worth comparing: full with full, short box with short box."""
    light = hub.LIGHT_TYPES
    return other["type"] == row["type"] if row["type"] in light or other["type"] in light else True


def _pooled(rows, pitch_type=None):
    """Execution score over several bullpens together: all points / all possible."""
    rows = [r for r in (x if pitch_type is None else x["by_type"].get(pitch_type) for x in rows) if r]
    possible = sum(r["possible"] for r in rows)
    return 100 * sum(r["points"] for r in rows) / possible if possible >= 2 * blog.MIN_RATE else None


def _compare(row, before):
    """[(label, unit, decimals, this, last, last date, average before, bullpens averaged)], only what both have."""
    def line(label, unit, dp, key, rows, average):
        rows = [r for r in rows if r[key] is not None]
        if row[key] is None or not rows:
            return None
        return label, unit, dp, row[key], rows[0][key], rows[0]["date"], average(rows), len(rows)

    def mean(key):
        return lambda rows: sum(r[key] for r in rows) / len(rows)
    same_gun = [r for r in before if r["velo_source"] == row["velo_source"]]   # Rapsodo and a radar gun read differently
    lines = [line("Execution score", "%", 0, "exec_score", before, _pooled),
             line("Hit spot %", "%", 0, "hit", before, lambda rows: 100 * sum(r["hits"] for r in rows) / sum(r["scored"] for r in rows)),
             line("Fastball avg", " mph", 1, "fb_velo", same_gun, mean("fb_velo")),
             line("Top fastball", " mph", 1, "fb_max", same_gun, mean("fb_max"))]
    return [x for x in lines if x]


def build(db, player_id, bullpen_id, clips=(), rows=None):
    """Everything on the report, or None if the bullpen isn't this pitcher's.
    clips: bullpen_hub.flat_clips() for him. rows: bullpen_hub.sessions() if already loaded."""
    rows = hub.sessions(db, player_id, clips) if rows is None else rows
    at = next((i for i, r in enumerate(rows) if r["bullpen_id"] == bullpen_id), None)
    if at is None:
        return None
    row, before = rows[at], [r for r in rows[at + 1:] if _like(rows[at], r)]
    player = db.query(Player).filter(Player.player_id == player_id).first()
    pitches = (db.query(CommandPitch).options(joinedload(CommandPitch.pitch_type)).filter(CommandPitch.bullpen_id == bullpen_id)
               .order_by(CommandPitch.pitch_number, CommandPitch.command_pitch_id).all())
    saved = db.query(BullpenReport).filter(BullpenReport.bullpen_id == bullpen_id).first()
    clip_for, charted_as = {}, {p.pitch_number: command_metrics.pitch_type_label(p) for p in pitches}
    for c in clips:
        # Same rule as the Video tab: a clip labeled one pitch and charted as another isn't matched.
        if c["bullpen_id"] == bullpen_id and c.get("pitch_number") and c["pitch_type"] in (None, charted_as.get(c["pitch_number"])):
            clip_for.setdefault(c["pitch_number"], c["key"])
    misses = {name: r["miss"] for name, r in blog.summary(pitches)["types"]}
    types = [{"name": name, **t, "miss_dir": misses.get(name), "before": _pooled(before, name)}
             for name, t in sorted(row["by_type"].items(), key=lambda kv: -kv[1]["n"])]
    return {
        "bullpen_id": bullpen_id, "name": f"{player.first_name} {player.last_name}", "throws": player.throws,
        "date": row["date"], "type": row["type"], "focus": row["focus"], "row": row, "types": types,
        "grid": call_grid(pitches), "compare": _compare(row, before), "charted": len(pitches),
        "before_reports": bool(pitches) and all(p.logged_by_user_id is None for p in pitches),
        "pitches": [{"n": p.pitch_number, "type": command_metrics.pitch_type_label(p), "call": blog.full_call(p),
                     "velo": float(p.velocity) if p.velocity is not None else None, "score": p.spot_score,
                     "result": blog.result_text(p), "clip": clip_for.get(p.pitch_number)} for p in pitches],
        "clips": [{"key": c["key"], "url": c["url"]} for c in clips if c["bullpen_id"] == bullpen_id],
        "finished_at": saved.finished_at if saved else None,
        "went_well": (saved.went_well if saved else None) or "", "next_focus": (saved.next_focus if saved else None) or "",
    }


def _row(db, bullpen_id):
    r = db.query(BullpenReport).filter(BullpenReport.bullpen_id == bullpen_id).first()
    if r is None:
        r = BullpenReport(bullpen_id=bullpen_id)
        db.add(r)
    r.updated_at = datetime.utcnow()
    return r


def finish(db, bullpen_id, user_id):
    """Marks a charted bullpen finished, so the pitcher can open its report.
    False if nothing is charted."""
    if db.query(CommandPitch.command_pitch_id).filter(CommandPitch.bullpen_id == bullpen_id).first() is None:
        return False
    r = _row(db, bullpen_id)
    if r.finished_at is None:
        r.finished_at, r.finished_by_user_id = datetime.utcnow(), user_id
    db.commit()
    return True


def reopen(db, bullpen_id):
    r = _row(db, bullpen_id)
    r.finished_at = r.finished_by_user_id = None
    db.commit()


def save_notes(db, bullpen_id, user_id, went_well, next_focus):
    r = _row(db, bullpen_id)
    r.went_well, r.next_focus = ((t or "").strip()[:2000] or None for t in (went_well, next_focus))
    r.notes_by_user_id = user_id
    db.commit()


def finished_ids(db, bullpen_ids):
    if not bullpen_ids:
        return set()
    return {b for (b,) in db.query(BullpenReport.bullpen_id).filter(BullpenReport.bullpen_id.in_(list(bullpen_ids)),
                                                                    BullpenReport.finished_at.isnot(None))}


def player_can_open(report, user_logged_it):
    """A pitcher opens a charted bullpen once it's finished, or any time if he
    charted it himself. One that was never charted has nothing to wait for, and
    one from before reports existed (nobody recorded as logging it) was always open to him."""
    return bool(report["finished_at"]) or report["before_reports"] or user_logged_it or not report["charted"]


def recent(db, player_ids, limit=40):
    """Newest bullpens across these pitchers, for the staff list."""
    if not player_ids:
        return []
    pens = (db.query(BullpenSession).options(joinedload(BullpenSession.player), joinedload(BullpenSession.bullpen_type))
            .filter(BullpenSession.player_id.in_(list(player_ids)))
            .order_by(BullpenSession.session_date.desc(), BullpenSession.bullpen_id.desc()).limit(limit).all())
    ids = [b.bullpen_id for b in pens]
    if not ids:
        return []
    by_pen = {}
    for p in db.query(CommandPitch).filter(CommandPitch.bullpen_id.in_(ids)):
        by_pen.setdefault(p.bullpen_id, []).append(p)
    rap = {b: (n, top) for b, n, top in db.query(RapsodoPitch.bullpen_id, func.count(RapsodoPitch.rapsodo_pitch_id), func.max(RapsodoPitch.velocity))
           .filter(RapsodoPitch.bullpen_id.in_(ids)).group_by(RapsodoPitch.bullpen_id)}
    clips = dict(db.query(Video.bullpen_id, func.count(Video.video_id)).filter(Video.bullpen_id.in_(ids)).group_by(Video.bullpen_id).all())
    done = finished_ids(db, ids)
    out = []
    for b in pens:
        ps = by_pen.get(b.bullpen_id, [])
        rap_n, rap_top = rap.get(b.bullpen_id, (0, None))
        tops = [float(p.velocity) for p in ps if p.velocity is not None] or ([float(rap_top)] if rap_top is not None else [])
        stats = blog.spot_stats(ps)
        out.append({"bullpen_id": b.bullpen_id, "player_id": b.player_id, "date": b.session_date,
                    "pitcher": f"{b.player.first_name} {b.player.last_name}" if b.player else "—",
                    "type": b.bullpen_type.type_name if b.bullpen_type else "Bullpen", "pitches": max(len(ps), rap_n, len(b.pitches) if not ps and not rap_n else 0),
                    "exec_score": stats["exec_score"], "hit": stats["hit_pct"], "top": max(tops) if tops else None,
                    "clips": clips.get(b.bullpen_id, 0), "charted": len(ps), "finished": b.bullpen_id in done})
    return out
