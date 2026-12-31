"""
GBO -- load pitch-type body comparisons (Dec 2026).

    python3 -m scripts.import_body_compare ~/Movies/gbo-tracker/tools/pitch_overlay/body_compare.json

The file comes from gbo-tracker's tools/pitch_overlay/build_cards.py. It
replaces every row for the pitchers in it, so running it again is safe. Stops
without saving anything if a name or pitch type doesn't match GBO.
"""

import json
import re
import sys
from datetime import date
from pathlib import Path

from models import PitchBodyCompare, PitchType, Player


def _words(s):
    return re.sub(r"[^a-z ]", "", (s or "").lower()).split()


def match_player(players, name):
    """AWRE adds initials and changes capitals ("J. Carl Mctest"). Last name and
    first name must both match, and only one pitcher can fit."""
    w = _words(name)
    hits = [p for p in players if _words(p.last_name) and _words(p.last_name)[-1] == w[-1]]
    hits = [p for p in hits if _words(p.first_name) and _words(p.first_name)[0] in w[:-1]]
    return hits[0] if len(hits) == 1 else None


def load(db, rows):
    players = db.query(Player).filter(Player.is_pitcher.is_(True)).all()
    types = {t.type_name: t.pitch_type_id for t in db.query(PitchType).all()}
    new, problems = [], []
    for r in rows:
        p = match_player(players, r["pitcher"])
        if p is None:
            problems.append(f"no single match for pitcher {r['pitcher']}")
        elif p.throws in ("L", "R") and (p.throws == "L") != bool(r["lefty"]):
            problems.append(f"{r['pitcher']} throws {p.throws} in GBO but the file has him {'left' if r['lefty'] else 'right'}-handed")
        for t in (r["pitch"], r["fastball"]):
            if t not in types:
                problems.append(f"unknown pitch type {t}")
        if p is None or r["pitch"] not in types or r["fastball"] not in types:
            continue
        new.append(PitchBodyCompare(
            player_id=p.player_id, pitch_type_id=types[r["pitch"]], fastball_type_id=types[r["fastball"]],
            n_fastball=r["n_fastball"], n_pitch=r["n_pitch"], games=r["games"],
            first_date=date.fromisoformat(r["first_date"]), last_date=date.fromisoformat(r["last_date"]),
            payload={k: r[k] for k in ("lefty", "stats", "at", "fb", "alt")}))
    if problems:
        raise ValueError("; ".join(sorted(set(problems))))
    ids = {n.player_id for n in new}
    if ids:
        db.query(PitchBodyCompare).filter(PitchBodyCompare.player_id.in_(ids)).delete(synchronize_session=False)
    db.add_all(new)
    db.commit()
    return len(new), len(ids)


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    from database import get_session
    db = get_session()
    try:
        n, who = load(db, json.loads(Path(sys.argv[1]).expanduser().read_text()))
    finally:
        db.close()
    print(f"Saved {n} comparisons for {who} pitchers.")


if __name__ == "__main__":
    main()
