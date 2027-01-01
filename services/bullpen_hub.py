"""
GBO -- data behind the Bullpen Dashboard / My Bullpens tabs (Dec 2026,
Ryker: "make the bullpen dashboard the best that it can be").

Pulls one pitcher's bullpens together whatever was recorded that day: phone
clips, Rapsodo, the Command Tracker (velo, called vs actual spot), or pitches
logged on Bullpen Tracking. Returns plain dicts, so nothing here holds a
database session open. Callers decide which player the user may see.
"""

from sqlalchemy.orm import joinedload

from analytics import bullpen_metrics, command_metrics
from models import BullpenFeedback, BullpenPitch, BullpenSession, CommandPitch, RapsodoPitch, Video
from services.bullpen_log import spot_stats
from services.bullpen_video import video_by_date

MIN_RATE = 5   # GBO-wide rule: averages and rates show a dash under 5 chances
FASTBALLS = ("4-Seam Fastball", "Fastball", "2-Seam Fastball", "Sinker")
# Lower-effort or shorter-distance work: velo and misses don't compare with a full bullpen.
LIGHT_TYPES = ("Short Box", "Touch & Feel", "Recovery")
AUTO_NOTES = ("Created from Google Drive video.", "Created from bullpen video.")

METRICS = {   # key: (label, unit, decimals)
    "velo": ("Average velo", "mph", 1), "velo_max": ("Top velo", "mph", 1),
    "miss": ("Average miss", "in", 1), "exec": ("Command Execution %", "%", 0),
    "hit": ("Hit spot %", "%", 0), "exec_score": ("Execution score", "%", 0),
    "ivb": ("Induced vertical break", "in", 1), "hb": ("Horizontal break", "in", 1), "spin": ("Spin rate", "rpm", 0),
}


def _num(v):
    return float(v) if v is not None else None


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def flat_clips(db, player_id):
    """Every clip, newest bullpen first: video_by_date() rows plus "key" and "date"."""
    out = []
    for day, clips in video_by_date(db, player_id):
        for c in clips:
            ident = c["video_id"] or c["pitch_id"] or c["bullpen_id"]
            out.append({**c, "key": f"{c['kind']}_{ident}", "date": day})
    return out


def sessions(db, player_id, clips=()):
    """One dict per bullpen, newest first, with its pitches grouped by type.
    clips: flat_clips() for the same pitcher, so counts match the Video tab."""
    rows = (db.query(BullpenSession).options(joinedload(BullpenSession.bullpen_type))
            .filter(BullpenSession.player_id == player_id)
            .order_by(BullpenSession.session_date.desc(), BullpenSession.bullpen_id.desc()).all())
    ids = [b.bullpen_id for b in rows]
    if not ids:
        return []

    def by_session(model):
        out = {}
        for p in db.query(model).options(joinedload(model.pitch_type)).filter(model.bullpen_id.in_(ids)).all():
            out.setdefault(p.bullpen_id, []).append(p)
        return out

    rap, cmd, logged = by_session(RapsodoPitch), by_session(CommandPitch), by_session(BullpenPitch)
    clip_count = {}
    for c in clips:
        clip_count[c["bullpen_id"]] = clip_count.get(c["bullpen_id"], 0) + 1
    out = []
    for b in rows:
        r, c, g = rap.get(b.bullpen_id, []), cmd.get(b.bullpen_id, []), logged.get(b.bullpen_id, [])
        types = {}
        # Velo comes from one device per bullpen: whichever has more readings (Rapsodo on a tie),
        # so an average never blends a Rapsodo and a radar gun.
        rap_n, radar_n = (sum(p.velocity is not None for p in x) for x in (r, c))
        source = None if not (rap_n or radar_n) else ("Rapsodo" if rap_n >= radar_n else "Radar")
        for p in r:
            t = types.setdefault(bullpen_metrics.pitch_type_label(p), {"rap": [], "cmd": []})
            t["rap"].append(p)
        for p in c:
            t = types.setdefault(command_metrics.pitch_type_label(p), {"rap": [], "cmd": []})
            t["cmd"].append(p)
        summary = {}
        for name, t in types.items():
            velos = [_num(p.velocity) for p in (t["rap"] if source == "Rapsodo" else t["cmd"]) if p.velocity is not None]
            located = [p for p in t["cmd"] if p.miss_distance is not None]
            scored = spot_stats(t["cmd"])
            enough = len(located) >= MIN_RATE
            summary[name] = {
                "n": max(len(t["rap"]), len(t["cmd"])), "velo_n": len(velos), "located": len(located),
                "velo": _mean(velos), "velo_max": max(velos) if velos else None,
                "miss": _mean([_num(p.miss_distance) for p in located]) if enough else None,
                "exec": command_metrics.session_command_scorecard(located)["execution_pct"] if enough else None,
                **scored, "hit": scored["hit_pct"],
                **{f"{k}_n": sum(getattr(p, col) is not None for p in t["rap"]) for k, col in (("ivb", "vb_spin"), ("hb", "hb_spin"), ("spin", "total_spin"))},
                "ivb": _mean([_num(p.vb_spin) for p in t["rap"]]), "hb": _mean([_num(p.hb_spin) for p in t["rap"]]),
                "spin": _mean([_num(p.total_spin) for p in t["rap"]]),
            }
        located = [p for p in c if p.miss_distance is not None]
        fb = [s for n, s in summary.items() if n in FASTBALLS and s["velo_n"]]
        fb_n = sum(s["velo_n"] for s in fb)
        note = (b.overall_notes or "").strip()
        out.append({
            "bullpen_id": b.bullpen_id, "date": b.session_date,
            "type": b.bullpen_type.type_name if b.bullpen_type else "Bullpen",
            "focus": None if note in AUTO_NOTES else (note or None),
            "pitches": max(len(r), len(c), len(g)), "clips": clip_count.get(b.bullpen_id, 0),
            "velo_source": source,
            "fb_velo": sum(s["velo"] * s["velo_n"] for s in fb) / fb_n if fb_n else None,
            "fb_max": max((s["velo_max"] for s in fb), default=None),
            "miss": _mean([_num(p.miss_distance) for p in located]) if len(located) >= MIN_RATE else None,
            **spot_stats(c), "hit": spot_stats(c)["hit_pct"],
            "by_type": summary,
        })
    return out


def progress_points(session_rows, pitch_type, metric, full_only=True):
    """[(date, value, pitches, velo source)] oldest first for one pitch type and
    metric. pitches = how many went into that number."""
    out = []
    for s in reversed(session_rows):
        if full_only and s["type"] in LIGHT_TYPES:
            continue
        t = s["by_type"].get(pitch_type)
        if t and t[metric] is not None:
            n = t["located"] if metric in ("miss", "exec") else t["scored"] if metric in ("hit", "exec_score") else (t["velo_n"] if metric.startswith("velo") else t[f"{metric}_n"])
            out.append((s["date"], round(float(t[metric]), METRICS[metric][2]), n, s["velo_source"] if metric.startswith("velo") else None))
    return out


def execution_lines(session_rows, full_only=True):
    """[(pitch type, [(date, execution score)])] oldest first, most-thrown pitch
    first, with "All pitches" on top."""
    rows = [s for s in reversed(session_rows) if not (full_only and s["type"] in LIGHT_TYPES)]
    lines = [("All pitches", [(s["date"], s["exec_score"]) for s in rows if s["exec_score"] is not None])]
    for t in progress_options(session_rows, full_only):
        lines.append((t, [(d, v) for d, v, _n, _src in progress_points(session_rows, t, "exec_score", full_only)]))
    return [(t, pts) for t, pts in lines if pts]


def progress_options(session_rows, full_only=True):
    """{pitch_type: [metric keys with any data]}, most-thrown pitch first."""
    counts, found = {}, {}
    for s in session_rows:
        if full_only and s["type"] in LIGHT_TYPES:
            continue
        for name, t in s["by_type"].items():
            counts[name] = counts.get(name, 0) + t["n"]
            found.setdefault(name, set()).update(m for m in METRICS if t[m] is not None)
    return {n: [m for m in METRICS if m in found[n]] for n in sorted(counts, key=lambda n: -counts[n]) if found[n]}


# --- feedback and stars -------------------------------------------------

def notes(db, player_id):
    """Active notes for this pitcher, newest first."""
    rows = (db.query(BullpenFeedback)
            .options(joinedload(BullpenFeedback.author), joinedload(BullpenFeedback.bullpen).joinedload(BullpenSession.bullpen_type),
                     joinedload(BullpenFeedback.video).joinedload(Video.pitch_type))
            .filter(BullpenFeedback.player_id == player_id, BullpenFeedback.active.is_(True))
            .order_by(BullpenFeedback.created_at.desc(), BullpenFeedback.bullpen_feedback_id.desc()).all())
    out = []
    for n in rows:
        a = n.author
        out.append({
            "id": n.bullpen_feedback_id, "bullpen_id": n.bullpen_id, "video_id": n.video_id, "text": n.note_text,
            "at": n.created_at, "author_user_id": n.author_user_id,
            "author": f"{a.first_name} {a.last_name}" if a else "Former staff",
            "by_pitcher": bool(a and a.player_id == player_id),
            "session_date": n.bullpen.session_date if n.bullpen else (n.video.recorded_date if n.video else None),
        })
    return out


def add_note(db, player_id, author_user_id, text, bullpen_id=None, video_id=None):
    """Saves a note on this pitcher's clip or bullpen. Returns False if the
    text is empty or the clip / bullpen isn't his."""
    text = (text or "").strip()
    if not text or (bullpen_id is None and video_id is None):
        return False
    if video_id is not None:
        if db.query(Video.video_id).filter(Video.video_id == video_id, Video.player_id == player_id).first() is None:
            return False
        bullpen_id = None   # a clip outlives its bullpen, so its notes don't hang off the bullpen
    elif db.query(BullpenSession.bullpen_id).filter(BullpenSession.bullpen_id == bullpen_id,
                                                    BullpenSession.player_id == player_id).first() is None:
        return False
    db.add(BullpenFeedback(player_id=player_id, bullpen_id=bullpen_id, video_id=video_id,
                           author_user_id=author_user_id, note_text=text[:2000]))
    db.commit()
    return True


def remove_note(db, player_id, note_id, user_id, is_admin=False):
    """Hide a note. Only its author or an Administrator can."""
    n = db.query(BullpenFeedback).filter(BullpenFeedback.bullpen_feedback_id == note_id,
                                         BullpenFeedback.player_id == player_id, BullpenFeedback.active.is_(True)).first()
    if n is None or not (is_admin or (user_id is not None and n.author_user_id == user_id)):
        return False
    n.active = False
    db.commit()
    return True


def set_star(db, player_id, video_id, starred):
    v = db.query(Video).filter(Video.video_id == video_id, Video.player_id == player_id).first()
    if v is None:
        return False
    v.starred = bool(starred)
    db.commit()
    return True
