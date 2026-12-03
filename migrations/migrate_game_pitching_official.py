"""
GBO -- Migration: official per-pitcher runs / earned runs (Dec 2026, Ryker).

Run once:
    python3 -m migrations.migrate_game_pitching_official

Creates game_pitching_official (nothing existing changes): one row per
pitcher per game with the school's official R and ER. game_stats.
game_run_charges() uses it in place of its own replay, so runs, earned
runs, unearned runs and ERA match the official box scores. Row Level
Security ON with no policies, like every public table. Safe to re-run.
(Already applied to the live database on Dec 2 2026.)
"""

from sqlalchemy import text
from database import engine

SQL = [
    """
    CREATE TABLE IF NOT EXISTS game_pitching_official (
        game_id INTEGER NOT NULL REFERENCES games(game_id) ON DELETE CASCADE,
        player_id INTEGER NOT NULL REFERENCES players(player_id) ON DELETE CASCADE,
        runs INTEGER NOT NULL,
        earned_runs INTEGER NOT NULL,
        source_url VARCHAR(300),
        updated_at TIMESTAMP NOT NULL DEFAULT now(),
        PRIMARY KEY (game_id, player_id)
    )
    """,
    "ALTER TABLE game_pitching_official ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE game_pitching_official ADD COLUMN IF NOT EXISTS ip_outs INTEGER",
    *[f"ALTER TABLE game_pitching_official ADD COLUMN IF NOT EXISTS {c} INTEGER"
      for c in ("h", "bb", "so", "wp", "bk", "hbp", "ibb", "ab", "bf", "np", "hr")],
]


def main():
    with engine.begin() as conn:
        for stmt in SQL:
            conn.execute(text(stmt))
    print("game_pitching_official ready.")


if __name__ == "__main__":
    main()
