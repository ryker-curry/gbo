"""My Stats shows the player's college career (Dec 2026, Ryker) -- the same
tables as the Player Profile Career tab (college_career_display.career_sections)."""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shiny_app"))


def test_career_sections_shared(seeded):
    db, _info = seeded
    from models import Player, CollegeSeasonStat
    import college_career_display as ccd
    p = db.query(Player).filter(Player.is_pitcher.is_(False)).first()
    db.add_all([
        CollegeSeasonStat(player_id=p.player_id, side="batting", season_year=2024, school="Prior JUCO", level="NJCAA D1", ab=120, h=36),
        CollegeSeasonStat(player_id=p.player_id, side="batting", season_year=2025, school="Pittsburg State", level="NCAA D2", ab=150, h=48),
    ])
    db.flush()
    html = "".join(str(s) for s in ccd.career_sections(db, p.player_id))
    assert "Prior JUCO" in html and "Pittsburg State" in html and "Batting" in html
    db.rollback()
