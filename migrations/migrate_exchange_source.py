"""
GBO -- Migration: where a catcher's exchange time came from (Dec 31 2026).

Run once, after pulling this update (safe to run again):
    python3 -m migrations.migrate_exchange_source

Adds catcher_throw_timing.exch_source ('hand' / 'model'). Times already there were all marked by hand.
"""

from sqlalchemy import text

from database import engine


def main():
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("ALTER TABLE catcher_throw_timing ADD COLUMN IF NOT EXISTS exch_source VARCHAR(8)"))
        conn.execute(text("UPDATE catcher_throw_timing SET exch_source = 'hand' WHERE transfer_s IS NOT NULL AND exch_source IS NULL"))
    print("Done. Exchange times say whether they were marked by hand or by the model.")


if __name__ == "__main__":
    main()
