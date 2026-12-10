"""
GBO -- Migration: catcher throw timing (pop time) from AWRE game video (Dec 2026, Ryker).

Run once, after pulling this update:
    python3 -m migrations.migrate_catcher_throws

Creates (nothing existing changes):
  - catcher_throw_timing: one row per timed catcher throw -- steal attempts
    and between-inning throwdowns -- with transfer, throw and pop time.
  - Row Level Security ON with no policies (same as every public table since
    the Oct 31 2026 lockdown).

Safe to re-run.
"""

from sqlalchemy import text
from database import engine

SQL = [
    """
    CREATE TABLE IF NOT EXISTS catcher_throw_timing (
        throw_id SERIAL PRIMARY KEY,
        source_uid VARCHAR(80) NOT NULL UNIQUE,
        awre_game_id INTEGER,
        awre_log_id BIGINT,
        awre_share_url VARCHAR(300),
        game_id INTEGER REFERENCES games(game_id) ON DELETE SET NULL,
        game_date DATE NOT NULL,
        catcher_name VARCHAR(120),
        catcher_team VARCHAR(120),
        is_our_catcher BOOLEAN NOT NULL DEFAULT FALSE,
        player_id INTEGER REFERENCES players(player_id) ON DELETE CASCADE,
        opponent_player_id INTEGER REFERENCES opponent_players(opponent_player_id) ON DELETE SET NULL,
        throw_type VARCHAR(12) NOT NULL DEFAULT 'steal',
        base INTEGER,
        inning_number INTEGER,
        transfer_s NUMERIC(5,3),
        throw_s NUMERIC(5,3),
        pop_time NUMERIC(5,3),
        result VARCHAR(10),
        source VARCHAR(12) NOT NULL DEFAULT 'tracker',
        flag VARCHAR(80),
        review_status VARCHAR(12) NOT NULL DEFAULT 'auto',
        is_beta BOOLEAN NOT NULL DEFAULT TRUE,
        active BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMP NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMP NOT NULL DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_catcher_throw_opp ON catcher_throw_timing (opponent_player_id)",
    "CREATE INDEX IF NOT EXISTS ix_catcher_throw_player ON catcher_throw_timing (player_id)",
    "ALTER TABLE catcher_throw_timing ENABLE ROW LEVEL SECURITY",
]


def main():
    with engine.begin() as conn:
        for s in SQL:
            conn.execute(text(s))
    print("catcher_throw_timing ready.")


if __name__ == "__main__":
    main()
