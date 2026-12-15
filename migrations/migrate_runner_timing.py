"""
GBO -- Migration: runner times, throw arrival and pitcher pickoffs on
catcher_throw_timing (Dec 12 2026, Ryker).

Run once, after pulling this update:
    python3 -m migrations.migrate_runner_timing

Adds runner fields to catcher_throw_timing (nothing existing changes), so a
steal / pickoff play carries the runner clock next to the catcher's pop time
and the pitcher's time to plate (video_pitch_timing, matched on the AWRE
pitch) -- the steal replay races the two:
  - runner_name / runner_team / is_our_runner, runner_player_id (PSU) or
    runner_opponent_player_id (their roster)
  - from_base (1 = stealing 2nd, 2 = stealing 3rd; the base he started on for a pickoff)
  - runner_first_move_s / runner_arrival_s: seconds into the AWRE clip
  - runner_time: first move -> bag (arrival - first move when not given)
  - runner_lead_ft / runner_lead_at_release_ft: lead off the bag, feet (Dec 15 2026)
Throw arrival (where the throw got to the bag):
  - arrival_side: runner side / on line / away side
  - arrival_height: high / chest / tag height / short hop / in dirt
  - arrival_x_in / arrival_z_in: optional measured spot (inches; x + = runner
    side, z = height above the bag)
Pitcher pickoffs (same table, thrower = 'pitcher'):
  - thrower: catcher (default) / pitcher
  - pitcher_name / pitcher_team / is_our_pitcher, pitcher_player_id or
    pitcher_opponent_player_id
  - move_s: pitcher's first move -> release on the pickoff throw
  - pickoff_first_move_s: seconds into the clip of that first move (starts the
    pickoff replay's clock, so the runner's read lines up with it)
  Pitcher rows leave pop_time empty, so they never mix into catcher pop times.
Steal / back-pick clocks tagged on the same clip (Game Video Timer):
  - pitcher_first_move_s: clip seconds of the pitcher's first move to the plate
  - time_to_plate: first move -> ball in the mitt
  (used before falling back to video_pitch_timing on the same AWRE pitch)
Safe to re-run.
"""

from sqlalchemy import text
from database import engine

SQL = [
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS runner_name VARCHAR(120)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS runner_team VARCHAR(120)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS is_our_runner BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS runner_player_id INTEGER REFERENCES players(player_id) ON DELETE SET NULL",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS runner_opponent_player_id INTEGER REFERENCES opponent_players(opponent_player_id) ON DELETE SET NULL",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS from_base INTEGER",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS runner_first_move_s NUMERIC(7, 3)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS runner_arrival_s NUMERIC(7, 3)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS runner_time NUMERIC(5, 3)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS runner_lead_ft NUMERIC(5, 1)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS runner_lead_at_release_ft NUMERIC(5, 1)",
    "CREATE INDEX IF NOT EXISTS ix_catcher_throw_runner_player ON catcher_throw_timing (runner_player_id)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS arrival_side VARCHAR(12)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS arrival_height VARCHAR(12)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS arrival_x_in NUMERIC(5, 1)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS arrival_z_in NUMERIC(5, 1)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS thrower VARCHAR(10) NOT NULL DEFAULT 'catcher'",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS pitcher_name VARCHAR(120)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS pitcher_team VARCHAR(120)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS is_our_pitcher BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS pitcher_player_id INTEGER REFERENCES players(player_id) ON DELETE SET NULL",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS pitcher_opponent_player_id INTEGER REFERENCES opponent_players(opponent_player_id) ON DELETE SET NULL",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS move_s NUMERIC(5, 3)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS pickoff_first_move_s NUMERIC(7, 3)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS pitcher_first_move_s NUMERIC(7, 3)",
    "ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS time_to_plate NUMERIC(5, 3)",
]


def main():
    with engine.begin() as conn:
        for stmt in SQL:
            conn.execute(text(stmt))
    print("catcher_throw_timing: runner time, throw arrival and pitcher pickoff columns ready.")


if __name__ == "__main__":
    main()
