"""
Import one game's catcher stance at release into GBO (Dec 31 2026, tracker #81).

    python3 -m scripts.import_catcher_stance ~/Movies/gbo-tracker/output/catcher_stance/793900/stance_gbo.csv --awre-game 793900 --date 2027-02-12 --opponent "Rogers State"
    (add --dry-run to see the matching report without saving)

Run it after the same game's pitcher timing (scripts/import_video_timing.py). See services/catcher_stance_import.py.
"""

import argparse
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shiny_app"))

from database import get_session  # noqa: E402
from services.catcher_stance_import import import_file  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--awre-game", type=int, required=True)
    ap.add_argument("--date", help="game date, YYYY-MM-DD")
    ap.add_argument("--game-id", type=int, help="GBO game number, instead of the date (needed for a doubleheader)")
    ap.add_argument("--opponent", help="opponent name (needed when GBO has two games that day)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not (a.date or a.game_id):
        ap.error("give --date or --game-id")
    db = get_session()
    try:
        r = import_file(db, os.path.expanduser(a.csv), a.awre_game, date.fromisoformat(a.date) if a.date else None, a.opponent, a.dry_run, a.game_id)
    finally:
        db.close()
    print(f"GBO game {r['game_id']}: {r['rows']} pitches, stance measured on {r['measured']}.")
    print(f"Our catchers named on {r['ours_named']} pitches, no name on {r['ours_unnamed']}. Theirs: {r['theirs_named']} named, {r['theirs_unnamed']} not.")
    if r["ours_unnamed"] or r["theirs_unnamed"]:
        print("No name = the lineup doesn't have one catcher for that pitch. Fix the lineup in Game Tracking and run this again.")
    if not r["timed"]:
        print("This game's pitcher timing isn't in GBO yet, so runners on and pitch type are blank. Import that first, then run this again.")
    if r["side_disagrees"]:
        print(f"Check the home/away setting: {r['side_disagrees']} pitches had the other team in the field.")
    if r["left_handed"]:
        print(f"Left out {r['left_handed']} pitches caught by a left-handed catcher.")
    print("Dry run, nothing saved." if a.dry_run else "Saved.")


if __name__ == "__main__":
    main()
