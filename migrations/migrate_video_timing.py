"""
GBO -- Migration: video pitch timing from AWRE game video (Nov 2026, Ryker).

Run once, after pulling this update:
    python3 -m migrations.migrate_video_timing

Creates (nothing existing changes):
  - video_pitch_timing: one row per AWRE pitch clip timed by gbo-tracker
    (hold start, first move, release, hold time, time to release, time to
    plate, tempo inputs). Linked to the GBO game / pitch when the game is in
    GBO, and to the PSU pitcher when it's one of ours.
  - Row Level Security ON with no policies (same as every public table since
    the Oct 31 2026 lockdown): the anon API key can't read it; the app's own
    database login is unaffected.

Safe to re-run.
"""

from sqlalchemy import text
from database import engine

SQL = [
    """
    CREATE TABLE IF NOT EXISTS video_pitch_timing (
        timing_id SERIAL PRIMARY KEY,
        awre_game_id INTEGER NOT NULL,
        awre_log_id BIGINT NOT NULL UNIQUE,
        awre_atbat_id BIGINT,
        awre_share_url VARCHAR(300),
        game_id INTEGER REFERENCES games(game_id) ON DELETE SET NULL,
        game_pitch_id INTEGER REFERENCES game_pitches(game_pitch_id) ON DELETE SET NULL,
        player_id INTEGER REFERENCES players(player_id) ON DELETE CASCADE,
        pitcher_name VARCHAR(120),
        pitcher_team VARCHAR(120),
        awre_pitcher_id INTEGER,
        is_our_pitcher BOOLEAN NOT NULL DEFAULT FALSE,
        pitcher_throws VARCHAR(1),
        game_date DATE NOT NULL,
        opponent_name VARCHAR(120),
        inning_number INTEGER,
        is_top BOOLEAN,
        outs_before INTEGER,
        balls_before INTEGER,
        strikes_before INTEGER,
        bases VARCHAR(12),
        runners_on BOOLEAN NOT NULL DEFAULT FALSE,
        delivery VARCHAR(10),
        hold_start_s NUMERIC(7,3),
        first_move_s NUMERIC(7,3),
        release_s NUMERIC(7,3),
        hold_time NUMERIC(6,3),
        time_to_release NUMERIC(5,3),
        flight_s NUMERIC(5,3),
        flight_source VARCHAR(12),
        time_to_plate NUMERIC(5,3),
        release_epoch NUMERIC(14,3),
        release_epoch_synced NUMERIC(14,3),
        camera VARCHAR(20),
        camera_offset NUMERIC(5,3),
        leg_lift NUMERIC(5,2),
        flag VARCHAR(80),
        review_status VARCHAR(12) NOT NULL DEFAULT 'auto',
        reviewed_by_user_id INTEGER REFERENCES users(user_id),
        reviewed_at TIMESTAMP,
        model_version VARCHAR(20),
        is_beta BOOLEAN NOT NULL DEFAULT TRUE,
        active BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMP NOT NULL DEFAULT now(),
        updated_at TIMESTAMP NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_video_pitch_timing_player ON video_pitch_timing (player_id, game_date)",
    "CREATE INDEX IF NOT EXISTS ix_video_pitch_timing_game ON video_pitch_timing (game_id)",
    "CREATE INDEX IF NOT EXISTS ix_video_pitch_timing_review ON video_pitch_timing (review_status)",
    "ALTER TABLE video_pitch_timing ENABLE ROW LEVEL SECURITY",
]


def main():
    with engine.begin() as conn:
        for stmt in SQL:
            conn.execute(text(stmt))
    print("video_pitch_timing ready (RLS on).")


if __name__ == "__main__":
    main()
