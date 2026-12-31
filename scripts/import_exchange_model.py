"""
Fill in catcher exchange times from the model where Ryker didn't mark them by hand (Dec 31 2026, tracker #81).

    python3 -m scripts.import_exchange_model ~/Movies/gbo-tracker/output/pop_time/pop_time.csv
    (add --dry-run to see what would change)

Run it after the game's throws are in GBO (scripts/import_catcher_throws.py). Throws to 2nd only; a hand time always wins;
the model's pop time isn't used. See services/catcher_throw_import.fill_exchange.
"""

import argparse
import csv
import os

from database import get_session
from services.catcher_throw_import import fill_exchange


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    with open(os.path.expanduser(a.csv), newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    missing = [c for c in ("log_id", "base", "transfer", "flags") if not rows or c not in rows[0]]
    if missing:
        raise SystemExit(f"That file is empty or missing columns: {', '.join(missing)}")
    db = get_session()
    try:
        rep = fill_exchange(db, rows, a.dry_run)
    finally:
        db.close()
    print(f"{len(rows)} throws in the file: " + ", ".join(f"{n} {k}" for k, n in rep.most_common()) + ".")
    print("Dry run, nothing saved." if a.dry_run else "Saved.")


if __name__ == "__main__":
    main()
