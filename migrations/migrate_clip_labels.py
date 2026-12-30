"""
GBO -- Migration: pitch number and type on bullpen clips (Dec 2026).

Run once, BEFORE redeploying the app:
    python3 -m migrations.migrate_clip_labels

Adds videos.pitch_number and videos.pitch_type_id (both optional). They label
the clip only: no pitch is logged, so pitch counts and workload don't change.
Safe to re-run.
"""

from sqlalchemy import text
from database import engine

SQL = [
    "ALTER TABLE videos ADD COLUMN IF NOT EXISTS pitch_number INTEGER",
    "ALTER TABLE videos ADD COLUMN IF NOT EXISTS pitch_type_id INTEGER REFERENCES pitch_types(pitch_type_id) ON DELETE SET NULL",
]


def main():
    with engine.begin() as conn:
        for sql in SQL:
            conn.execute(text(sql))
    print("Done: videos.pitch_number and videos.pitch_type_id are ready.")


if __name__ == "__main__":
    main()
