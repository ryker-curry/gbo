"""
GBO -- Migration: bullpen spot score (Jan 2027, bullpens without Rapsodo).

Run once, BEFORE redeploying the app:
    python3 -m migrations.migrate_bullpen_spot_score

Changes command_pitches only:
  - spot_score         -- 0 not close, 1 close, 2 hit the spot
  - logged_by_user_id  -- who entered the pitch (blank = before this update)
  - intended_x / intended_z may now be blank, for a pitch thrown with no call
No existing row changes, and the app that's live now keeps working. Safe to re-run.
"""

from sqlalchemy import text
from database import engine

SQL = [
    "ALTER TABLE command_pitches ADD COLUMN IF NOT EXISTS spot_score SMALLINT CHECK (spot_score BETWEEN 0 AND 2)",
    "ALTER TABLE command_pitches ADD COLUMN IF NOT EXISTS logged_by_user_id INTEGER REFERENCES users(user_id) ON DELETE SET NULL",
    "ALTER TABLE command_pitches ALTER COLUMN intended_x DROP NOT NULL",
    "ALTER TABLE command_pitches ALTER COLUMN intended_z DROP NOT NULL",
]


def main():
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))   # give up rather than hold up the app; just run it again
        for sql in SQL:
            conn.execute(text(sql))
    print("Done: bullpen pitches can now be scored 0, 1 or 2.")


if __name__ == "__main__":
    main()
