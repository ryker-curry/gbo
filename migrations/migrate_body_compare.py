"""
GBO -- Migration: pitch-type body comparison (Dec 2026).

Run once, BEFORE redeploying the app:
    python3 -m migrations.migrate_body_compare

Adds pitch_body_compare: one row per pitcher and pitch, his body on that
pitch next to his main fastball (side camera, from the gbo-tracker project).
Filled by scripts/import_body_compare.py. Row Level Security on, no policies
(app only). Safe to re-run.
"""

from sqlalchemy import text
from database import engine

SQL = [
    """
    CREATE TABLE IF NOT EXISTS pitch_body_compare (
        pitch_body_compare_id SERIAL PRIMARY KEY,
        player_id INTEGER NOT NULL REFERENCES players(player_id) ON DELETE CASCADE,
        pitch_type_id INTEGER NOT NULL REFERENCES pitch_types(pitch_type_id),
        fastball_type_id INTEGER NOT NULL REFERENCES pitch_types(pitch_type_id),
        n_fastball INTEGER NOT NULL,
        n_pitch INTEGER NOT NULL,
        games INTEGER NOT NULL,
        first_date DATE NOT NULL,
        last_date DATE NOT NULL,
        payload JSON NOT NULL,
        updated_at TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
        CONSTRAINT uq_pitch_body_compare UNIQUE (player_id, pitch_type_id)
    )
    """,
    "ALTER TABLE pitch_body_compare ENABLE ROW LEVEL SECURITY",
]


def main():
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        for sql in SQL:
            conn.execute(text(sql))
    print("Done: pitch_body_compare is ready.")


if __name__ == "__main__":
    main()
