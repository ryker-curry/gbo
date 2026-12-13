"""
Import catcher throw timing (pop time) from AWRE game video into GBO (Dec 2026).

    python3 -m scripts.import_catcher_throws ~/Movies/gbo-tracker/output/807577/throws.csv --date 2026-05-17 --opponent "Augustana"
    (add --dry-run to see the matching report without saving)

Game Video Timer exports (handtimes_*.csv) can cover many games -- no --date needed,
each play is matched to its game from its AWRE clip id via the tracker's pitch logs:

    python3 -m scripts.import_catcher_throws ~/Movies/gbo-tracker/handtimes_basestealers_2026-12-07_named.csv --dry-run
    (--pitchlogs DIR if the pitch logs aren't in ~/Movies/gbo-tracker/output/pitchlogs)

CSV format: see services/catcher_throw_import.py.
"""

import argparse
from datetime import date

from database import get_session
import csv

from services.catcher_throw_import import import_file, import_timer_file


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--date", help="game date, YYYY-MM-DD (not needed for Game Video Timer exports)")
    ap.add_argument("--pitchlogs", default="~/Movies/gbo-tracker/output/pitchlogs")
    ap.add_argument("--opponent", help="opponent name (needed when GBO has two games that day)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    with open(a.csv, newline="") as fh:
        head = next(csv.reader(fh), [])
    if "play_type" in head and "mark_mitt_s" in head and not a.date:
        db = get_session()
        try:
            rep = import_timer_file(db, a.csv, a.pitchlogs, a.dry_run)
        finally:
            db.close()
        print(f"{rep['rows']} plays, {rep['flagged']} flagged for review, {rep['no_game']} with no game (left out)")
        for label, gid, n in rep["games"]:
            print(f"  {label}: {n} plays -> GBO game {gid or 'NOT FOUND (kept by name)'}")
        if rep["our_unmatched"]:
            print("PSU catchers not found in GBO by name:", ", ".join(rep["our_unmatched"]))
        if rep["added_to_roster"]:
            print("Added to their roster:", ", ".join(sorted(set(rep["added_to_roster"]))))
        if not a.dry_run:
            print(f"saved: {rep['added']} new, {rep['updated']} updated")
        return
    if not a.date:
        ap.error("--date is required for this file")
    db = get_session()
    try:
        rep = import_file(db, a.csv, date.fromisoformat(a.date), a.opponent, a.dry_run)
    finally:
        db.close()
    print(f"{rep['rows']} throws, {rep['flagged']} flagged for review")
    print(f"GBO game: {rep['game_id'] or 'not in GBO (throws kept on the catchers by name)'}")
    if rep["our_unmatched"]:
        print("PSU catchers not found in GBO by name:", ", ".join(rep["our_unmatched"]))
    if rep["added_to_roster"]:
        print("Added to their roster:", ", ".join(rep["added_to_roster"]))
    if not a.dry_run:
        print(f"saved: {rep['added']} new, {rep['updated']} updated")


if __name__ == "__main__":
    main()
