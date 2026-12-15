"""
GBO -- Migration: D2-wide run expectancy (Dec 15 2026, Ryker: "should we
try and get run expectancy and woba for a d2 rather than miaa? i think
they need to be the same" -> 2026, 11 D2 conferences, one source for both).

Replaces the 288 run_expectancy rows (outs x bases x count) -- until now
the MIAA 2023-2026 table from CollegeBaseballDB -- with the D2-wide 2026
table built by scripts/build_d2_run_env.py from school box-score
play-by-play (3,677 D2-vs-D2 games, about 277,000 plate appearances,
lifted about 4% for the innings that didn't parse cleanly). The same
games produced game_stats.WOBA_WEIGHTS, so run values and wOBA now share
one run environment.

Then recomputes re_before / re_after / run_value on every charted pitch
from the before-pitch state already stored on the row -- the exact rule
game_tracking.compute_re_and_rv uses when a pitch is saved:
  re_before = RE(outs_before, bases_before, count before)
  re_after  = 0 if the PA ended the inning, RE(outs_after, bases_after,
              "0-0") if it ended the PA, else RE(same outs/bases, new count)
  run_value = re_after + runs scored on the play - re_before
Nothing else on game_pitches changes.

Run once, after pulling this update:
    python3 -m migrations.migrate_run_expectancy_d2wide --dry-run   # preview
    python3 -m migrations.migrate_run_expectancy_d2wide             # apply
Safe to run twice (it writes the same values again).
"""

import json
import os
import sys

from sqlalchemy import text
from database import engine

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLE = os.path.join(ROOT, "analytics", "d2_run_env_2026.json")

# Same strings as shiny_app/modules/game_tracking.py (kept inline so this
# migration doesn't import the Shiny app).
CLOCK_BALL = "Clock Violation - Pitcher"
CLOCK_STRIKE = "Clock Violation - Batter"


def count_after(outcome, balls, strikes):
    balls, strikes = balls or 0, strikes or 0
    if outcome in ("Ball", CLOCK_BALL):
        balls += 1
    elif outcome in ("Called Strike", "Swing and Miss", CLOCK_STRIKE):
        strikes += 1
    elif outcome == "Foul" and strikes < 2:
        strikes += 1
    return balls, strikes


def compute(re, p):
    rb = re.get((p.outs_before, p.bases_before, f"{p.balls_before or 0}-{p.strikes_before or 0}"))
    if p.ends_plate_appearance:
        if p.outs_after is not None and p.outs_after >= 3:
            ra = 0.0
        else:
            ra = re.get((p.outs_after, p.bases_after, "0-0"))
        runs = p.runs_scored_on_play or 0
    else:
        nb, ns = count_after(p.pitch_outcome, p.balls_before, p.strikes_before)
        ra = re.get((p.outs_before, p.bases_before, f"{nb}-{ns}"))
        runs = 0
    rv = round(ra + runs - rb, 3) if rb is not None and ra is not None else None
    return rb, ra, rv


def main(dry_run=False):
    data = json.load(open(TABLE))
    rows = data["re288"]
    if len(rows) != 288:
        raise SystemExit(f"Expected 288 RE rows in {TABLE}, found {len(rows)}")
    re = {(r["outs"], r["bases"], r["count"]): float(r["re"]) for r in rows}
    print(f"D2 table: {data['meta']['games_used']} games, {data['meta']['pas']} PAs, "
          f"start of inning = {re[(0, '000', '0-0')]:.3f}")

    with engine.begin() as conn:
        old = conn.execute(text(
            "SELECT re_value FROM run_expectancy WHERE outs = 0 AND bases = '000' AND count = '0-0'")).scalar()
        print(f"Current start of inning = {float(old):.3f}" if old is not None else "run_expectancy is empty")

        pitches = conn.execute(text("""
            SELECT game_pitch_id, balls_before, strikes_before, outs_before, bases_before,
                   pitch_outcome, ends_plate_appearance, outs_after, bases_after,
                   runs_scored_on_play, run_value
              FROM game_pitches
             WHERE outs_before IS NOT NULL AND bases_before IS NOT NULL
        """)).fetchall()
        updates, old_total, new_total, nulls = [], 0.0, 0.0, 0
        for p in pitches:
            rb, ra, rv = compute(re, p)
            if rv is None:
                nulls += 1
            old_total += float(p.run_value or 0)
            new_total += rv or 0
            updates.append({"id": p.game_pitch_id, "rb": rb, "ra": ra, "rv": rv})
        print(f"{len(updates)} charted pitches to recompute ({nulls} fall outside the table -> NULL, same as before)")
        print(f"Sum of run values: {old_total:+.1f} -> {new_total:+.1f}")

        if dry_run:
            print("Dry run -- nothing written.")
            return

        conn.execute(text("DELETE FROM run_expectancy"))
        conn.execute(text(
            "INSERT INTO run_expectancy (outs, bases, count, re_value) VALUES (:outs, :bases, :count, :re)"),
            [{"outs": r["outs"], "bases": r["bases"], "count": r["count"], "re": r["re"]} for r in rows])
        if updates:
            conn.execute(text(
                "UPDATE game_pitches SET re_before = :rb, re_after = :ra, run_value = :rv WHERE game_pitch_id = :id"),
                updates)
    print("Done: run_expectancy replaced and every charted pitch's RE / run value recomputed.")


if __name__ == "__main__":
    main(dry_run="--dry-run" in sys.argv)
