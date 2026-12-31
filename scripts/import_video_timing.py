"""
Import a gbo-tracker video timing run into GBO (Nov 2026).

    python3 -m scripts.import_video_timing ~/Movies/gbo-tracker/output/807577_v2/delivery.csv --date 2026-05-17 --opponent "Augustana"
    (add --dry-run to see the matching report without saving)
    Game day (Dec 22 2026): add --model .../output/<game>/pitcher.csv to take timing from the locked pitcher model
    (gbo-tracker runs this for you: python game_day.py <game> --upload)
"""

import argparse
from datetime import date

from database import get_session
from services.video_timing_import import import_file


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--date", required=True, help="game date, YYYY-MM-DD")
    ap.add_argument("--opponent", help="opponent name (needed when GBO has two games that day)")
    ap.add_argument("--game-id", type=int, help="GBO game number, for a doubleheader the pitchers can't settle")
    ap.add_argument("--model", help="locked pitcher model output (gbo-tracker output/<game>/pitcher.csv): timing + review flags come from it")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    db = get_session()
    try:
        rep = import_file(db, a.csv, date.fromisoformat(a.date), a.opponent, a.dry_run, model_path=a.model, game_id=a.game_id)
    except ValueError as e:
        raise SystemExit(f"STOPPED: {e}")
    finally:
        db.close()
    print(f"{rep['rows']} pitches, {rep['flagged']} flagged for review")
    print(f"GBO game: {rep['game_id'] or 'not in GBO (timing kept on the pitchers only)'}; pitches linked: {rep['pitches_linked']}")
    if rep["our_pitchers_unmatched"]:
        print("PSU pitchers not found in GBO by name:", ", ".join(rep["our_pitchers_unmatched"]))
    if not a.dry_run:
        print(f"saved: {rep['added']} new, {rep['updated']} updated")


if __name__ == "__main__":
    main()
