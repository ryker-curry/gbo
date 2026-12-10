"""
GBO -- SmartPark BP file import (Dec 10 2026, Ryker). Pure data logic.

A BP file is one practice day, any number of hitters. Reuses the game
importer's column mapping (services/smartpark_columns.py) plus a few BP-only
headers below; the only column it needs is the batter. The coach picks the
date and BP type (Machine / Coach throwing / Live arm) on upload -- scores
only compare a hitter to his own BP days of the same type.

Not yet checked against a real SmartPark BP export (built before install).
"""

from collections import defaultdict
from datetime import date as _date

from models import BPSession, BPSwing, BPDailyFocus, BPFocus, BPGroupMember
from services import smartpark_columns as cols
from services.smartpark_import import (
    read_csv_bytes, norm, compute_file_hash, _to_float, _to_int, _to_str, _blank, load_matcher, source_keys,
    save_links, SmartParkValidationError,
)
import pandas as pd

BP_EXTRA_ALIASES = {
    "attackangle": "attack_angle", "aa": "attack_angle",
    "round": "round_no", "bpround": "round_no", "roundno": "round_no", "set": "round_no",
}
BP_FLOAT = {"attack_angle"}
BP_INT = {"round_no"}
KEEP = {"batter_name", "batter_source_id", "batter_side", "pitch_call", "rel_speed", "zone_speed", "plate_loc_side",
        "plate_loc_height", "exit_speed", "launch_angle", "direction", "distance", "bat_speed", "attack_angle",
        "round_no", "date", "time", "pitch_no"}


class DuplicateBPFile(SmartParkValidationError):
    pass


def infer_rounds(rows):
    """Fill round_no when the file has none (Ryker, Dec 10 2026): hitters rotate in BP, so a
    hitter's new round starts whenever someone else has swung since his last swing. Rows must
    be in file (swing) order. Rows that already have a round keep it."""
    if any(r.get("round_no") is not None for r in rows):
        return rows
    last_batter, rnd = None, {}
    for r in rows:
        b = r.get("batter_name")
        if b != last_batter:
            rnd[b] = rnd.get(b, 0) + 1
        r["round_no"] = rnd[b]
        last_batter = b
    return rows


def _map(columns):
    header_map, unmapped, taken = {}, [], set()
    for c in columns:
        k = norm(c)
        field = BP_EXTRA_ALIASES.get(k) or cols.COLUMN_ALIASES.get(k)
        if field in KEEP and field not in taken:
            header_map[c] = field
            taken.add(field)
        else:
            unmapped.append(c)
    return header_map, unmapped


def check_file(file_bytes):
    df = read_csv_bytes(file_bytes)
    header_map, unmapped = _map(df.columns)
    if "batter_name" not in header_map.values():
        raise SmartParkValidationError("This BP file has no batter column. If SmartPark names it differently, "
                                       "add the name to services/smartpark_columns.py.")
    rows = []
    for i, rec in enumerate(df.to_dict("records")):
        r = {"row_index": i, "raw_extra": {}}
        for col, val in rec.items():
            f = header_map.get(col)
            if f is None:
                if not _blank(val):
                    r["raw_extra"][str(col)] = str(val)
            elif f in cols.FLOAT_FIELDS or f in BP_FLOAT:
                r[f] = _to_float(val)
            elif f in cols.INT_FIELDS or f in BP_INT:
                r[f] = _to_int(val)
            else:
                r[f] = _to_str(val)
        if not r.get("batter_name"):
            continue
        rows.append(r)
    if not rows:
        raise SmartParkValidationError("No swings with a batter name found in the file.")
    if all(r.get("pitch_no") is not None for r in rows):
        rows.sort(key=lambda r: (r["pitch_no"], r["row_index"]))
    for r in rows:   # swing time from the file's date + time columns
        when = " ".join(x for x in (r.get("date"), r.get("time")) if x)
        t = pd.to_datetime(when, errors="coerce") if r.get("time") else None
        r["swing_time"] = None if t is None or pd.isna(t) else t.to_pydatetime()
    rounds_in_file = any(r.get("round_no") is not None for r in rows)
    infer_rounds(rows)
    dates = set()
    for r in rows:
        if r.get("date"):
            d = pd.to_datetime(r["date"], errors="coerce")
            if not pd.isna(d):
                dates.add(d.date())
    batters = defaultdict(int)
    for r in rows:
        batters[(r["batter_name"], r.get("batter_source_id"))] += 1
    return {"rows": rows, "unmapped": unmapped, "dates": sorted(dates), "batters": dict(batters),
            "file_hash": compute_file_hash(file_bytes), "row_count": len(rows),
            "has_ev": sum(1 for r in rows if r.get("exit_speed") is not None), "rounds_in_file": rounds_in_file}


def unmatched(db, info):
    """[(name, source_id, swings)] the roster matcher can't place."""
    m = load_matcher(db)
    return [(n, sid, c) for (n, sid), c in info["batters"].items() if m.match(n, sid) is None]


def import_session(db, file_bytes, filename, session_date, bp_type, label, user_id, links=None,
                   machine_pitch_type_id=None, machine_hand=None, machine_speed=None,
                   is_pregame=False, game_id=None, first_pitch_time=None, matchup_opponent_player_id=None):
    """Writes the session + swings. links = {source_key: (name, player_id)} picked by the coach
    (saved for next time, shared with game imports). Caller commits."""
    info = check_file(file_bytes)
    if db.query(BPSession).filter(BPSession.file_hash == info["file_hash"]).first():
        raise DuplicateBPFile("This exact BP file was already imported.")
    if links:
        save_links(db, links)
    m = load_matcher(db)
    warnings = []
    sess = BPSession(session_date=session_date, bp_type=bp_type, label=label or None, original_filename=filename,
                     file_hash=info["file_hash"], row_count=info["row_count"], uploaded_by_user_id=user_id)
    sess.is_pregame, sess.game_id, sess.first_pitch_time = bool(is_pregame), (game_id if is_pregame else None), first_pitch_time
    sess.matchup_opponent_player_id = matchup_opponent_player_id
    groups = {m.player_id: m.bp_group_id for m in db.query(BPGroupMember).all()}
    if bp_type == "Machine":
        sess.machine_pitch_type_id, sess.machine_hand, sess.machine_speed = machine_pitch_type_id, machine_hand, machine_speed
    db.add(sess)
    db.flush()
    count = defaultdict(int)
    skipped = defaultdict(int)
    for r in info["rows"]:
        pid = m.match(r["batter_name"], r.get("batter_source_id"))
        if pid is None:
            skipped[r["batter_name"]] += 1
            continue
        count[pid] += 1
        px = r.get("plate_loc_side")
        side = cols.HAND_MAP.get(norm(r.get("batter_side") or ""))
        db.add(BPSwing(
            bp_session_id=sess.bp_session_id, player_id=pid, batter_name=r["batter_name"], batter_side=side,
            swing_no=count[pid], round_no=r.get("round_no"), pitch_call=r.get("pitch_call"),
            rel_speed=r.get("rel_speed"), zone_speed=r.get("zone_speed"),
            plate_x_ft=round(px * cols.PLATE_SIDE_SIGN, 3) if px is not None else None,
            plate_z_ft=r.get("plate_loc_height"), exit_speed=r.get("exit_speed"), launch_angle=r.get("launch_angle"),
            direction=r["direction"] * cols.DIRECTION_SIGN if r.get("direction") is not None else None,
            distance=r.get("distance"), bat_speed=r.get("bat_speed"), attack_angle=r.get("attack_angle"),
            swing_time=r.get("swing_time"), bp_group_id=groups.get(pid),
            raw_extra=r["raw_extra"] or None))
    for n, c in skipped.items():
        warnings.append(f"{c} swings by '{n}' skipped -- not matched to a roster player.")
    if info["dates"] and session_date not in info["dates"]:
        warnings.append(f"The file is dated {info['dates'][0]:%b %d, %Y} but the session was saved as {session_date:%b %d, %Y}.")
    if not info["has_ev"]:
        warnings.append("No exit velo in this file -- nothing can be scored.")
    sess.warnings = "\n".join(warnings) or None
    db.flush()
    return sess


def delete_session(db, bp_session_id):
    s = db.query(BPSession).filter(BPSession.bp_session_id == bp_session_id).first()
    if s:
        db.delete(s)
        db.flush()
