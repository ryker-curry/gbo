"""
GBO -- Migration: extra bases taken (Dec 20 2026, Ryker).

Run once, after pulling this update:
    python3 -m migrations.migrate_xbt

Creates xbt_chances: one row per extra-base chance in PSU's games (PSU runners
and opponent runners), from the box-score play-by-play. Rules in
analytics/xbt.py, numbers in analytics/xbt_stats.py. Then loads spring 2026
from data/xbt_psu_2026.csv (built by scripts/build_xbt.py; local only) if the
file is there. Safe to re-run: plays already loaded are left as they are.
"""
import os

from sqlalchemy import text

from database import engine, get_session

SQL = [
    """CREATE TABLE IF NOT EXISTS xbt_chances (
        xbt_chance_id SERIAL PRIMARY KEY,
        season INTEGER NOT NULL,
        game_date DATE,
        box_score_url VARCHAR(200) NOT NULL,
        half_no INTEGER NOT NULL,
        row_no INTEGER NOT NULL,
        inning VARCHAR(20),
        bat_team VARCHAR(120),
        field_team VARCHAR(120),
        is_psu_batting BOOLEAN NOT NULL DEFAULT FALSE,
        runner_name VARCHAR(120) NOT NULL,
        player_id INTEGER REFERENCES players(player_id) ON DELETE SET NULL,
        chance VARCHAR(2) NOT NULL,
        result VARCHAR(1) NOT NULL,
        hit_to VARCHAR(40),
        flags VARCHAR(200),
        play_text TEXT,
        review_status VARCHAR(14) NOT NULL DEFAULT 'auto',
        reviewed_by_user_id INTEGER REFERENCES users(user_id),
        reviewed_at TIMESTAMP,
        created_at TIMESTAMP NOT NULL DEFAULT now(),
        CONSTRAINT uq_xbt_play UNIQUE (box_score_url, half_no, row_no, runner_name, chance)
    )""",
    "CREATE INDEX IF NOT EXISTS ix_xbt_player ON xbt_chances (player_id)",
    "CREATE INDEX IF NOT EXISTS ix_xbt_season ON xbt_chances (season)",
    "ALTER TABLE xbt_chances ENABLE ROW LEVEL SECURITY",
]


def main():
    with engine.begin() as conn:
        for stmt in SQL:
            conn.execute(text(stmt))
    print("xbt_chances is in place.")
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "xbt_psu_2026.csv")
    if os.path.exists(path):
        from analytics import xbt_import
        db = get_session()
        try:
            n = xbt_import.load_csv(db, path)
            db.commit()
            print(f"Spring 2026: {n} plays added from {os.path.relpath(path)}.")
        finally:
            db.close()
    else:
        print("data/xbt_psu_2026.csv not found -- run python3 scripts/build_xbt.py first to load spring 2026.")


if __name__ == "__main__":
    main()
