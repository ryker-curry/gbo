"""
GBO -- Migration: daily BP score (Dec 10 2026, Ryker).

Run once, after pulling this update:
    python3 -m migrations.migrate_bp_score

Creates (nothing existing changes):
  - bp_focuses: focus lookup (built-ins seeded below; coaches can add custom ones)
  - bp_daily_focus: one hitter's focus for one BP day
  - bp_sessions: one uploaded SmartPark BP file (date + BP type: Machine / Coach / Live,
    plus the machine's pitch type / hand / speed on machine days)
  - bp_swings: every swing in it
  - Row Level Security ON with no policies on all four (same as every public
    table since the Oct 31 2026 lockdown).

  - bp_groups / bp_group_members: BP groups (set at the start of the season) and each hitter's group
  - bp_extra_swings: tee / flips / cage swings SmartPark can't see (swing workload)
  - pregame BP: bp_sessions.is_pregame + game_id + first_pitch_time, so BP lines up with that game

  - matchup BP: bp_sessions.matchup_opponent_player_id (machine set to look like an opposing pitcher)
  - bp_round_tags: situational rounds a coach tags after import (runner on 3rd, hit-and-run...)

Player rows cascade-delete their BP focus days and swings.
Safe to re-run (built-in focuses are only inserted when missing).
"""

import json

from sqlalchemy import text
from database import engine
from analytics.bp_score import BUILT_IN_FOCUSES

SQL = [
    """
    CREATE TABLE IF NOT EXISTS bp_groups (
        bp_group_id SERIAL PRIMARY KEY,
        group_name VARCHAR(60) NOT NULL,
        hit_order INTEGER NOT NULL DEFAULT 1,
        active BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMP NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_bp_group_name UNIQUE (group_name)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS bp_group_members (
        member_id SERIAL PRIMARY KEY,
        player_id INTEGER NOT NULL REFERENCES players(player_id) ON DELETE CASCADE,
        bp_group_id INTEGER NOT NULL REFERENCES bp_groups(bp_group_id) ON DELETE CASCADE,
        updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_bp_group_member_player UNIQUE (player_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS bp_extra_swings (
        extra_id SERIAL PRIMARY KEY,
        player_id INTEGER NOT NULL REFERENCES players(player_id) ON DELETE CASCADE,
        swing_date DATE NOT NULL,
        kind VARCHAR(20) NOT NULL DEFAULT 'Tee',
        swings INTEGER NOT NULL,
        is_pregame BOOLEAN NOT NULL DEFAULT FALSE,
        note VARCHAR(200),
        entered_by_user_id INTEGER REFERENCES users(user_id),
        created_at TIMESTAMP NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_bp_extra_swings_player_id ON bp_extra_swings (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_bp_extra_swings_swing_date ON bp_extra_swings (swing_date)",
    """
    CREATE TABLE IF NOT EXISTS bp_focuses (
        focus_id SERIAL PRIMARY KEY,
        focus_name VARCHAR(80) NOT NULL,
        description TEXT,
        metrics JSON NOT NULL,
        is_custom BOOLEAN NOT NULL DEFAULT FALSE,
        active BOOLEAN NOT NULL DEFAULT TRUE,
        display_order INTEGER NOT NULL DEFAULT 100,
        created_by_user_id INTEGER REFERENCES users(user_id),
        created_at TIMESTAMP NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_bp_focus_name UNIQUE (focus_name)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS bp_daily_focus (
        daily_focus_id SERIAL PRIMARY KEY,
        player_id INTEGER NOT NULL REFERENCES players(player_id) ON DELETE CASCADE,
        focus_date DATE NOT NULL,
        focus_id INTEGER NOT NULL REFERENCES bp_focuses(focus_id),
        coach_note TEXT,
        set_by_user_id INTEGER REFERENCES users(user_id),
        created_at TIMESTAMP NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_bp_daily_focus_player_date UNIQUE (player_id, focus_date)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_bp_daily_focus_player_id ON bp_daily_focus (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_bp_daily_focus_focus_date ON bp_daily_focus (focus_date)",
    """
    CREATE TABLE IF NOT EXISTS bp_sessions (
        bp_session_id SERIAL PRIMARY KEY,
        session_date DATE NOT NULL,
        bp_type VARCHAR(20) NOT NULL DEFAULT 'Coach',
        machine_pitch_type_id INTEGER REFERENCES pitch_types(pitch_type_id),
        machine_hand VARCHAR(1),
        machine_speed DOUBLE PRECISION,
        is_pregame BOOLEAN NOT NULL DEFAULT FALSE,
        game_id INTEGER REFERENCES games(game_id) ON DELETE SET NULL,
        first_pitch_time TIME,
        matchup_opponent_player_id INTEGER REFERENCES opponent_players(opponent_player_id) ON DELETE SET NULL,
        label VARCHAR(150),
        original_filename VARCHAR(255),
        file_hash VARCHAR(64) NOT NULL,
        row_count INTEGER NOT NULL DEFAULT 0,
        warnings TEXT,
        uploaded_by_user_id INTEGER REFERENCES users(user_id),
        uploaded_at TIMESTAMP NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_bp_session_hash UNIQUE (file_hash)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_bp_sessions_session_date ON bp_sessions (session_date)",
    """
    CREATE TABLE IF NOT EXISTS bp_swings (
        bp_swing_id SERIAL PRIMARY KEY,
        bp_session_id INTEGER NOT NULL REFERENCES bp_sessions(bp_session_id) ON DELETE CASCADE,
        player_id INTEGER REFERENCES players(player_id) ON DELETE CASCADE,
        batter_name VARCHAR(150),
        batter_side VARCHAR(1),
        swing_no INTEGER,
        round_no INTEGER,
        pitch_call VARCHAR(40),
        rel_speed DOUBLE PRECISION,
        zone_speed DOUBLE PRECISION,
        plate_x_ft DOUBLE PRECISION,
        plate_z_ft DOUBLE PRECISION,
        exit_speed DOUBLE PRECISION,
        launch_angle DOUBLE PRECISION,
        direction DOUBLE PRECISION,
        distance DOUBLE PRECISION,
        bat_speed DOUBLE PRECISION,
        attack_angle DOUBLE PRECISION,
        video_url VARCHAR(500),
        swing_time TIMESTAMP,
        bp_group_id INTEGER REFERENCES bp_groups(bp_group_id) ON DELETE SET NULL,
        raw_extra JSON,
        created_at TIMESTAMP NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_bp_swings_bp_session_id ON bp_swings (bp_session_id)",
    "CREATE INDEX IF NOT EXISTS ix_bp_swings_player_id ON bp_swings (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_bp_sessions_game_id ON bp_sessions (game_id)",
    # columns added after the first version of this script (safe if already there)
    "ALTER TABLE bp_sessions ADD COLUMN IF NOT EXISTS machine_pitch_type_id INTEGER REFERENCES pitch_types(pitch_type_id)",
    "ALTER TABLE bp_sessions ADD COLUMN IF NOT EXISTS machine_hand VARCHAR(1)",
    "ALTER TABLE bp_sessions ADD COLUMN IF NOT EXISTS machine_speed DOUBLE PRECISION",
    "ALTER TABLE bp_sessions ADD COLUMN IF NOT EXISTS is_pregame BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE bp_sessions ADD COLUMN IF NOT EXISTS game_id INTEGER REFERENCES games(game_id) ON DELETE SET NULL",
    "ALTER TABLE bp_sessions ADD COLUMN IF NOT EXISTS first_pitch_time TIME",
    "ALTER TABLE bp_sessions ADD COLUMN IF NOT EXISTS matchup_opponent_player_id INTEGER REFERENCES opponent_players(opponent_player_id) ON DELETE SET NULL",
    """
    CREATE TABLE IF NOT EXISTS bp_round_tags (
        tag_id SERIAL PRIMARY KEY,
        bp_session_id INTEGER NOT NULL REFERENCES bp_sessions(bp_session_id) ON DELETE CASCADE,
        round_no INTEGER NOT NULL,
        situation VARCHAR(30) NOT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT NOW(),
        CONSTRAINT uq_bp_round_tag UNIQUE (bp_session_id, round_no)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_bp_round_tags_bp_session_id ON bp_round_tags (bp_session_id)",
    "ALTER TABLE bp_round_tags ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE bp_swings ADD COLUMN IF NOT EXISTS video_url VARCHAR(500)",
    "ALTER TABLE bp_swings ADD COLUMN IF NOT EXISTS swing_time TIMESTAMP",
    "ALTER TABLE bp_swings ADD COLUMN IF NOT EXISTS bp_group_id INTEGER REFERENCES bp_groups(bp_group_id) ON DELETE SET NULL",
    "ALTER TABLE bp_groups ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE bp_group_members ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE bp_extra_swings ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE bp_focuses ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE bp_daily_focus ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE bp_sessions ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE bp_swings ENABLE ROW LEVEL SECURITY",
]


def main():
    with engine.begin() as conn:
        for stmt in SQL:
            conn.execute(text(stmt))
        for i, (name, desc, metrics) in enumerate(BUILT_IN_FOCUSES, start=1):
            conn.execute(text(
                "INSERT INTO bp_focuses (focus_name, description, metrics, is_custom, active, display_order) "
                "VALUES (:n, :d, CAST(:m AS JSON), FALSE, TRUE, :o) ON CONFLICT (focus_name) DO NOTHING"),
                {"n": name, "d": desc, "m": json.dumps([{"key": k, "weight": w} for k, w in metrics]), "o": i * 10})
    print("BP score tables ready; built-in focuses seeded.")


if __name__ == "__main__":
    main()
