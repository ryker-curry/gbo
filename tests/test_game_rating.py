"""Game Rating (Dec 15 2026): process vs. result stars -- analytics/game_rating.py,
shiny_app/game_rating_display.py."""

from types import SimpleNamespace as NS

from analytics import game_rating as gr


def test_cutoffs_map_to_stars():
    assert gr.rating_from_pct(0.0) == 1.0
    assert gr.rating_from_pct(0.10) == 2.0
    assert gr.rating_from_pct(0.30) == 3.0
    assert gr.rating_from_pct(0.50) == 3.5
    assert gr.rating_from_pct(0.70) == 4.0
    assert gr.rating_from_pct(0.90) == 5.0
    assert gr.rating_from_pct(1.0) == 5.0


def test_shrink_full_outing_untouched_short_pulled_in():
    assert gr.shrink(0.95, 40, 30) == 0.95
    short = gr.shrink(0.95, 15, 30)
    assert 0.5 < short < 0.95


def test_tags_split_at_three_and_a_half():
    assert gr.tag_for(3.5, 3.5) == "Earned"
    assert gr.tag_for(4.0, 2.0) == "Unlucky"
    assert gr.tag_for(2.0, 4.0) == "Lucky"
    assert gr.tag_for(3.4, 3.4) == "Needs work"
    assert gr.tag_for(None, 3.0) is None


def test_prank_ties_share_lowest_rank():
    assert gr.prank([3, 1, 3, 2]) == [2 / 3, 0.0, 2 / 3, 1 / 3]


def _prow(i, hard, bip, csw, rv):
    return {"role": "RP", "game_type": "Intrasquad", "pitches": 40, "bf": 10, "bip": bip,
            "strike": 0.6, "csw": csw, "miss": None, "stuff": None, "hard": hard, "rv": rv}


def test_guardrail_turns_unlucky_into_needs_work():
    rows = [_prow(i, 0.2, 5, 0.25 + i * 0.01, 0.1) for i in range(10)]
    rows.append(_prow(99, 0.8, 5, 0.60, -0.5))   # great CSW, hit hard, bad result
    gr.rate_pitchers(rows)
    hit = rows[-1]
    assert hit["result"] < 3.5
    if hit["process"] >= 3.5:
        assert hit["tag"] == "Needs work" and hit["guardrail"] is True
    for r in rows:
        assert r["process"] is None or 1.0 <= r["process"] <= 5.0
        assert 1.0 <= r["result"] <= 5.0


def test_hitter_needs_two_inputs():
    rows = [{"role": "H", "game_type": "Intrasquad", "pitches": 15, "pa": 4, "decision": None,
             "zone_contact": None, "whiff": 0.2 + i / 100, "hard": None, "rv": i / 10} for i in range(5)]
    gr.rate_hitters(rows)
    assert all(r["process"] is None and r["tag"] is None for r in rows)
    assert all(r["result"] is not None for r in rows)


def test_miss_inches_zero_inside_called_cell():
    p = NS(actual_plate_x=0.0, actual_plate_z=2.5, location_source="rapsodo",
           intended_plate_x=0.0, intended_plate_z=2.5, intended_zone=5)
    assert gr.miss_inches(p) == 0.0
    p.actual_plate_x = 1.0
    assert gr.miss_inches(p) > 0
    p.location_source = "video"   # hand-clicked locations never count
    assert gr.miss_inches(p) is None


def test_stars_fill_matches_rating():
    import game_rating_display as grd
    html = str(grd.stars(3.3))
    assert "width:66.0%" in html
    assert grd.can_see("Head Coach") is True
    assert grd.can_see("Player") is grd.PLAYERS_SEE_RATINGS


def test_season_ratings_on_seeded_db(seeded):
    from models import Game
    db, _info = seeded
    sids = {g.season_id for g in db.query(Game).all() if g.season_id is not None}
    for sid in sids:
        out = gr._season_ratings_uncached(db, sid)
        for r in list(out["pitchers"].values()) + list(out["hitters"].values()):
            assert r["result"] is None or 1.0 <= r["result"] <= 5.0
            assert r["process"] is None or 1.0 <= r["process"] <= 5.0
            assert r["tag"] in (None,) + gr.TAGS


def test_drivers_name_best_and_worst():
    row = {"process": 3.8, "p_strike": 0.9, "strike": 0.7, "p_csw": 0.5, "csw": 0.3,
           "p_hard": 0.15, "hard": 0.6, "miss": None, "stuff": None}
    d = gr.drivers(row, "pitcher")
    assert d["best"]["key"] == "strike" and d["best"]["pct"] == 90
    assert d["worst"]["key"] == "hard" and d["worst"]["value"] == "60%"
    assert gr.drivers({"process": None}, "pitcher") is None
    import game_rating_display as grd
    assert grd.drivers_text(row, "pitcher", short=True) == "+ Strike % · − Hard contact allowed"
    assert "better than 90%" in grd.drivers_text(row, "pitcher")


def test_guide_has_game_rating_entries():
    import guide_content
    assert guide_content.BY_KEY["game_rating"]["who"] == "all"
    assert guide_content.BY_KEY["game_rating_tags"]["who"] == "staff"
    assert "Lucky" not in " ".join(guide_content.BY_KEY["game_rating"]["use"])   # tags stay off the player guide
