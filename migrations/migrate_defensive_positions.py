"""
GBO -- Migration: who is at every position on every play (Dec 21 2026, Ryker).

Run once, after pulling this update:
    python3 -m migrations.migrate_defensive_positions

- opponent_lineup_slots.starting_position_id: their starting defensive position.
- opponent_lineup_substitutions.new_position_id: position a sub takes (NULL = same spot's position).
- defensive_position_switches: a player already in the game moves positions with no sub (either team).
Safe to re-run.
"""
from sqlalchemy import text

from database import engine

SQL = [
    "ALTER TABLE opponent_lineup_slots ADD COLUMN IF NOT EXISTS starting_position_id INTEGER REFERENCES positions(position_id)",
    "ALTER TABLE opponent_lineup_substitutions ADD COLUMN IF NOT EXISTS new_position_id INTEGER REFERENCES positions(position_id)",
    """CREATE TABLE IF NOT EXISTS defensive_position_switches (
        position_switch_id SERIAL PRIMARY KEY,
        game_id INTEGER NOT NULL REFERENCES games(game_id) ON DELETE CASCADE,
        lineup_slot_id INTEGER REFERENCES game_lineup_slots(lineup_slot_id) ON DELETE CASCADE,
        opponent_lineup_slot_id INTEGER REFERENCES opponent_lineup_slots(opponent_lineup_slot_id) ON DELETE CASCADE,
        new_position_id INTEGER NOT NULL REFERENCES positions(position_id),
        inning INTEGER NOT NULL,
        outs_at_entry INTEGER NOT NULL,
        pitch_sequence_at_entry INTEGER NOT NULL,
        created_by_user_id INTEGER REFERENCES users(user_id),
        created_at TIMESTAMP NOT NULL DEFAULT now(),
        CONSTRAINT ck_position_switch_one_side CHECK ((lineup_slot_id IS NULL) <> (opponent_lineup_slot_id IS NULL))
    )""",
    "CREATE INDEX IF NOT EXISTS ix_position_switches_game ON defensive_position_switches (game_id)",
    "ALTER TABLE defensive_position_switches ENABLE ROW LEVEL SECURITY",
    "REVOKE ALL ON defensive_position_switches FROM anon, authenticated",
]


def main():
    with engine.begin() as conn:
        for stmt in SQL:
            conn.execute(text(stmt))
    print("Defensive position tracking is in place.")


if __name__ == "__main__":
    main()
