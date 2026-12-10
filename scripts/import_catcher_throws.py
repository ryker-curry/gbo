"""
Import catcher throw timing (pop time) from AWRE game video into GBO (Dec 2026).

    python3 -m scripts.import_catcher_throws ~/Movies/gbo-tracker/output/807577/throws.csv --date 2026-05-17 --opponent "Augustana"
    (add --dry-run to see the matching report without saving)

CSV format: see services/catcher_throw_import.py.
"""

import argparse
from datetime import date

from database import get_session
from services.catcher_throw_import import import_file


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--date", required=True, help="game date, YYYY-MM-DD")
    ap.add_argument("--opponent", help="opponent name (needed when GBO has two games that day)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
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
