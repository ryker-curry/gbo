"""
GBO -- Migration: bullpen reports (Jan 2027).

Run once, BEFORE redeploying the app:
    python3 -m migrations.migrate_bullpen_reports

Adds bullpen_reports: one row per bullpen, saying when it was finished and
what the coach wrote. The numbers on a report are worked out live from the
pitches, so nothing is copied here. Row Level Security on, no policies (app
only). Safe to re-run.
"""

from sqlalchemy import text
from database import engine

SQL = [
    """
    CREATE TABLE IF NOT EXISTS bullpen_reports (
        bullpen_id INTEGER PRIMARY KEY REFERENCES bullpen_sessions(bullpen_id) ON DELETE CASCADE,
        finished_at TIMESTAMP,
        finished_by_user_id INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
        went_well TEXT,
        next_focus TEXT,
        notes_by_user_id INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
        updated_at TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
    )
    """,
    "ALTER TABLE bullpen_reports ENABLE ROW LEVEL SECURITY",
]


def main():
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))   # give up rather than hold up the app; just run it again
        for sql in SQL:
            conn.execute(text(sql))
    print("Done: bullpen_reports is ready.")


if __name__ == "__main__":
    main()
