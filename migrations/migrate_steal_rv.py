"""
GBO -- Migration: basestealing run value (Dec 31 2026).

Run once, after pulling this update (safe to run again):
    python3 -m migrations.migrate_steal_rv

Creates steal_run_runners and steal_run_teams (models.py). Then load a season with
    python3 -m scripts.import_steal_rv ~/Movies/gbo-tracker/output/baserunning --season 2026
"""

from sqlalchemy import text

import models
from database import engine

TABLES = [models.StealRunRunner.__table__, models.StealRunTeam.__table__]


def main():
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        for t in TABLES:
            t.create(conn, checkfirst=True)
            conn.execute(text(f"ALTER TABLE {t.name} ENABLE ROW LEVEL SECURITY"))
    print("Done:", ", ".join(t.name for t in TABLES))


if __name__ == "__main__":
    main()
