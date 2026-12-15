"""
GBO -- Migration: add game_pitches.exit_velo and game_pitches.launch_angle
(Dec 14 2026, Ryker: batted-ball stats come from SmartPark once it's in).

The SmartPark import copies each ball in play's exit velo (mph) and launch
angle (deg) onto its GamePitch, so every page can grade contact the
Statcast way (batted_ball.py) without joining SmartPark rows. Old rows stay
NULL and keep using the charter's clicked contact quality.

Additive only -- nothing existing changes.

Run once, after pulling this update:
    python3 -m migrations.migrate_measured_batted_ball
"""

from sqlalchemy import text
from database import engine


def main():
    print("Adding game_pitches.exit_velo / launch_angle...")
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE game_pitches ADD COLUMN IF NOT EXISTS exit_velo NUMERIC(5, 1)"))
        conn.execute(text("ALTER TABLE game_pitches ADD COLUMN IF NOT EXISTS launch_angle NUMERIC(5, 1)"))
    print("Done.")


if __name__ == "__main__":
    main()
