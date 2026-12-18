"""
GBO -- Import looks at the runner from a Game Video Timer export (Dec 18 2026).

    python3 -m scripts.import_timer_looks ~/Movies/gbo-tracker/handtimes_looks.csv --dry-run
    python3 -m scripts.import_timer_looks ~/Movies/gbo-tracker/handtimes_looks.csv

The CSV needs a log_id column (the AWRE pitch id) and a looks column. Each
value goes onto that pitch's video timing row, so import the video timing for
the game first (scripts/import_video_timing.py).
"""

import argparse
import os

from database import get_session
from services.video_timing_import import import_looks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    db = get_session()
    try:
        res = import_looks(db, os.path.expanduser(a.path), dry_run=a.dry_run)
    finally:
        db.close()
    print(("DRY RUN -- nothing saved. " if a.dry_run else "") +
          f"{res['updated']} pitches got looks, {res['not_found']} not in GBO yet, {res['blank']} blank.")


if __name__ == "__main__":
    main()
