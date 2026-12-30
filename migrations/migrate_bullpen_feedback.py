"""
GBO -- Migration: bullpen feedback and starred clips (Dec 2026).

Run once, BEFORE redeploying the app:
    python3 -m migrations.migrate_bullpen_feedback

Adds:
  - bullpen_feedback  -- notes on a clip or a whole bullpen, written by a
                         pitching coach or the pitcher himself; both can read
  - videos.starred    -- clips worth coming back to
Row Level Security on, no policies (app only). Safe to re-run.
"""

from sqlalchemy import text
from database import engine

SQL = [
    "ALTER TABLE videos ADD COLUMN IF NOT EXISTS starred BOOLEAN NOT NULL DEFAULT FALSE",
    """
    CREATE TABLE IF NOT EXISTS bullpen_feedback (
        bullpen_feedback_id SERIAL PRIMARY KEY,
        player_id INTEGER NOT NULL REFERENCES players(player_id) ON DELETE CASCADE,
        bullpen_id INTEGER REFERENCES bullpen_sessions(bullpen_id) ON DELETE CASCADE,
        video_id INTEGER REFERENCES videos(video_id) ON DELETE CASCADE,
        author_user_id INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
        note_text TEXT NOT NULL,
        active BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_bullpen_feedback_player ON bullpen_feedback (player_id)",
    "ALTER TABLE bullpen_feedback ENABLE ROW LEVEL SECURITY",
]


def main():
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))   # give up rather than hold up the app; just run it again
        for sql in SQL:
            conn.execute(text(sql))
    print("Done: bullpen_feedback and videos.starred are ready.")


if __name__ == "__main__":
    main()
