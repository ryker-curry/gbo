"""
GBO -- Migration: looks at the runner on video_pitch_timing (Dec 18 2026, Ryker).

Run once, after pulling this update:
    python3 -m migrations.migrate_timing_looks

Adds two nullable columns to video_pitch_timing (nothing existing changes):
  - looks: how many times the pitcher looked at the runner before the pitch,
    tagged in the Game Video Timer (Holding Runners report).
  - leg_lift_label: a hand label, 'normal' or 'slide', set in Video Timing
    Review; it wins over the automatic label (analytics/leg_lift.py).
Safe to re-run.
"""

from sqlalchemy import text
from database import engine

SQL = ["ALTER TABLE video_pitch_timing ADD COLUMN IF NOT EXISTS looks INTEGER",
       "ALTER TABLE video_pitch_timing ADD COLUMN IF NOT EXISTS leg_lift_label VARCHAR(12)"]


def main():
    with engine.begin() as conn:
        for stmt in SQL:
            conn.execute(text(stmt))
    print("video_pitch_timing.looks and leg_lift_label are in place.")


if __name__ == "__main__":
    main()
