"""
GBO -- Migration: team colors + opponent heights for the scouting-report figure (Dec 2026, Ryker).

Run once, after pulling this update:
    python3 -m migrations.migrate_team_colors

Adds (nothing existing changes):
  - opponent_teams.primary_color  -- cap / socks / piping color, hex
  - opponent_teams.uniform_color  -- jersey + pants color, hex (blank = road gray)
  - opponent_players.height_in    -- listed height, inches
Then fills primary_color for the Spring 2027 opponents that don't have one yet
(school colors -- fix any of them on the Opponent Teams page).

Safe to re-run: it never overwrites a color someone already set.
"""

from sqlalchemy import text
from database import engine

SQL = [
    "ALTER TABLE opponent_teams ADD COLUMN IF NOT EXISTS primary_color VARCHAR(7)",
    "ALTER TABLE opponent_teams ADD COLUMN IF NOT EXISTS uniform_color VARCHAR(7)",
    "ALTER TABLE opponent_players ADD COLUMN IF NOT EXISTS height_in NUMERIC(5,2)",
]

# Spring 2027 schedule opponents -> cap/sock color.
SCHOOL_COLORS = {
    "Arkansas - Fort Smith": "#002D56",
    "Central Missouri": "#CF202E",
    "Central Oklahoma": "#004B8D",
    "Emporia State": "#FFC72C",
    "Fort Hays State": "#FFC72C",
    "Missouri Southern": "#00703C",
    "Missouri Western": "#111111",
    "Newman": "#002F6C",
    "Northeastern State": "#006A4E",
    "Northwest Missouri": "#006747",
    "Rogers State": "#002244",
    "Washburn": "#003DA5",
    "Minnesota State - Mankato": "#4F2D7F",
    "Oklahoma Baptist": "#00563F",
    "Truman State": "#510C76",
    "Adams State": "#00693E",
    "Colorado - Colorado Springs": "#CFB87C",
    "Colorado Christian": "#002855",
    "Drury": "#C8102E",
    "East Central": "#F0421E",
    "Metro State": "#00447C",
    "Missouri S&T": "#00853F",
    "Southeastern Oklahoma": "#003DA5",
}


def main():
    with engine.begin() as conn:
        for s in SQL:
            conn.execute(text(s))
        n = 0
        for team, color in SCHOOL_COLORS.items():
            n += conn.execute(text("UPDATE opponent_teams SET primary_color = :c "
                                   "WHERE team_name = :t AND primary_color IS NULL"),
                              {"c": color, "t": team}).rowcount
    print(f"Team colors ready ({n} team color(s) filled in).")


if __name__ == "__main__":
    main()
