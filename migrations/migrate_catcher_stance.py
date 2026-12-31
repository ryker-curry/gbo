"""
GBO -- Migration: catcher stance at release (Dec 31 2026).

Run once, after pulling this update (safe to run again):
    python3 -m migrations.migrate_catcher_stance

Creates catcher_stance (models.py). Games load with scripts/import_catcher_stance.py.
"""

from sqlalchemy import text

import models
from database import engine

TABLES = [models.CatcherStance.__table__]


def main():
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        for t in TABLES:
            t.create(conn, checkfirst=True)
            conn.execute(text(f"ALTER TABLE {t.name} ENABLE ROW LEVEL SECURITY"))
    print("Done:", ", ".join(t.name for t in TABLES))


if __name__ == "__main__":
    main()
