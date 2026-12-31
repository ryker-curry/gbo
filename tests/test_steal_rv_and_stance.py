"""Steal run value and catcher stance imports (tracker #81, #82). In-memory SQLite, made-up people."""
import csv
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import catcher_stance_display as csd
import models as m
import steal_rv_display as srd
from analytics import catcher_stance as cs, steal_rv
from scripts import import_steal_rv as isr
from services import catcher_stance_import as csi


@pytest.fixture
def db():
    e = create_engine("sqlite://")
    m.Base.metadata.create_all(e)
    s = sessionmaker(bind=e)()
    for i, f, l, t in ((1, "Al", "Quick", "R"), (2, "Cal", "Catcher", "R"), (3, "Lee", "Lefty", "L")):
        s.add(m.Player(player_id=i, team_id=1, first_name=f, last_name=l, active=True, throws=t))
    s.commit()
    yield s
    s.close()


# ---- steals ----
def runner(team, name, runs, rank="1", opps=100, sb=10):
    return dict(team=team, d2_team="1", runner=name, opps=opps, SB=sb, CS=2, PO=1, steal_att_pct=12, sb_pct=83.3, base_adv_gained=3.1, steal_runs=runs, d2_rank=rank)


def team(name, run_rank, def_rank):
    return dict(team=name, d2_team="1", run_opps=500, run_SB=50, run_CS=10, run_PO=2, run_steal_att_pct=12, run_sb_pct=83, run_steal_runs=4.2, run_rank=run_rank,
                def_opps=400, def_SB=30, def_CS=15, def_PO=1, def_sb_pct=67, def_runs_saved=-2.0, def_rank=def_rank)


def load(db, rs, ts, season=2026, **k):
    match = lambda n: 1 if n == "Al Quick" else None
    return isr.load(db, *isr.build(rs, ts, season, match), season, **k)


TEAMS = [team("Pittsburg State", 1, 3), team("Sample State", 2, 2), team("UCCS", 3, 1)]


def test_steals_load_replaces_the_season_and_links_only_psu(db):
    rows = [runner("Pittsburg State", "Al Quick", 5.0), runner("Sample State", "Al Quick", 1.0, "9"), runner("Sample State", "Sam Slow", -3.0, "", 10, 0)]
    assert load(db, rows, TEAMS, dry_run=True)["runners"] == 3 and db.query(m.StealRunRunner).count() == 0
    load(db, rows, TEAMS)
    load(db, rows, TEAMS)
    load(db, rows[:1], TEAMS, season=2027)
    assert db.query(m.StealRunRunner).count() == 4
    assert [(r.season, r.team) for r, _ in steal_rv.player_lines(db, 1)] == [(2027, "Pittsburg State"), (2026, "Pittsburg State")]
    assert "+5.0" in str(srd.hitter_section(steal_rv.player_lines(db, 1))) and srd.hitter_section(steal_rv.player_lines(db, 2)) is None


def test_a_bad_file_changes_nothing(db):
    load(db, [runner("Pittsburg State", "Al Quick", 5.0)], TEAMS)
    with pytest.raises(Exception):
        load(db, [runner("Pittsburg State", "Al Quick", 1.0)] * 2, TEAMS)      # same runner twice
    with pytest.raises(ValueError):
        load(db, [], TEAMS[1:])                                                # PSU missing
    assert db.query(m.StealRunRunner).one().steal_runs == 5.0


def test_only_a_full_name_links_a_player_and_never_two_lines(db):
    match = isr.full_name_matcher(db)
    assert match("Al Quick") == 1 and match("A. Quick") is None and match("Alan Quick") is None
    rows, _ = isr.build([runner("Pittsburg State", "Al Quick", 1), runner("Pittsburg State", "al quick", 2)], TEAMS, 2026, match)
    assert [r.player_id for r in rows] == [None, None]


def test_opponents_match_the_right_school():
    t = ["Minnesota State", "Lincoln", "Lee", "Northwest Missouri", "Truman", "Northwest Missouri (non-D2)", "Hastings (non-D2)"]
    got = {n: steal_rv.match_team(n, t) for n in ("Minnesota State - Mankato", "Minnesota State Moorhead", "Lincoln Memorial", "Lees-McRae", "Northwest Missouri", "Truman State", "Hastings")}
    assert got == {"Minnesota State - Mankato": "Minnesota State", "Minnesota State Moorhead": None, "Lincoln Memorial": None, "Lees-McRae": None,
                   "Northwest Missouri": "Northwest Missouri", "Truman State": "Truman", "Hastings": "Hastings (non-D2)"}


def test_steal_scouting(db):
    load(db, [runner("Sample State", "<b>Sam</b>", 1.0, "9"), runner("Sample State", "Few", 1.0, "", 5)], TEAMS)
    sc = steal_rv.scouting(db, "Sample State")
    assert [r.runner for r in sc["runners"]] == ["<b>Sam</b>"] and "&lt;b&gt;Sam" in srd.scouting_block(sc)
    assert steal_rv.scouting(db, "Colorado - Colorado Springs")["def_read"] == "Hard to run on"
    assert steal_rv.scouting(db, "Nobody Tech") is None and srd.scouting_block(None) == ""


# ---- stance ----
@pytest.fixture
def game(db):
    db.add(m.Season(season_id=1, season_name="Spring 2027", created_by_user_id=1))
    db.add(m.OpponentTeam(team_id=9, team_name="Sample State", created_by_user_id=1))
    db.add(m.OpponentPlayer(opponent_player_id=50, team_id=9, player_name="Their Guy"))
    db.add_all([m.Position(position_id=1, position_name="C"), m.Position(position_id=2, position_name="1B")])
    db.add(m.Game(game_id=1, opponent_name="Sample State", opponent_team_id=9, game_date=date(2027, 2, 12), is_home=True, status="Final", season_id=1,
                  is_intrasquad=False, created_by_user_id=1))
    db.add(m.GameLineupSlot(lineup_slot_id=1, game_id=1, batting_order=1, player_id=2, starting_position_id=1, squad="A"))
    db.add(m.OpponentLineupSlot(game_id=1, batting_order=1, opponent_player_id=50, starting_position_id=1))
    # charted: 12 pitches with us in the field in the 1st, 12 with them; then a lefty takes over behind the plate for the 2nd
    for i in range(1, 37):
        inning, batting = (1, i > 12) if i <= 24 else (2, False)
        db.add(m.GamePitch(game_pitch_id=i, game_id=1, pitch_sequence=i, inning=inning, our_player_id=1, is_our_team_batting=batting, is_pitch=True))
        db.add(m.VideoPitchTiming(awre_game_id=7, awre_log_id=1000 + i, game_id=1, game_pitch_id=i, is_our_pitcher=not batting, game_date=date(2027, 2, 12), runners_on=i % 2 == 0))
    db.add(m.LineupSubstitution(game_id=1, lineup_slot_id=1, player_id=3, inning=2, outs_at_entry=0, pitch_sequence_at_entry=24))
    db.commit()
    return db.get(m.Game, 1)


def rows(stance=lambda i: "L knee down" if i % 2 else "squat"):
    half = lambda i: "Top 1" if i <= 12 else "Bot 1" if i <= 24 else "Top 2"
    return [{"log_id": str(1000 + i), "inning": half(i), "count": "1-2", "pitcher": "P", "batter": "B", "batter_box": "R", "result": "Ball",
             "stance_release": stance(i), "review_flags": "hip_ht_ft differs" if i == 1 else "", "hip_ht_ft": "1.2"} for i in range(1, 37)]


def test_catcher_comes_from_the_lineup_on_that_pitch_and_lefties_are_left_out(db, game):
    recs, rep = csi.build(db, rows(), 7, game)
    assert rep["left_handed"] == 12 and rep["ours_named"] == 12 and rep["theirs_named"] == 12 and rep["side_disagrees"] == 0
    assert {r["player_id"] for r in recs if r["is_our_catcher"]} == {2} and {r["opponent_player_id"] for r in recs if not r["is_our_catcher"]} == {50}
    assert recs[0]["knee_down"] and recs[0]["review_flags"] and recs[0]["detail"] == {"hip_ht_ft": "1.2"} and recs[1]["knee_down"] is False


def test_without_pitcher_timing_only_a_sure_half_inning_gets_a_name(db, game):
    db.query(m.VideoPitchTiming).delete()
    sub = db.query(m.LineupSubstitution).one()
    sub.player_id, sub.pitch_sequence_at_entry = 1, 6           # a second catcher mid-1st
    db.commit()
    recs, rep = csi.build(db, rows(), 7, game)
    assert rep["timed"] == 0 and rep["ours_unnamed"] == 12 and rep["theirs_named"] == 12 and recs[0]["runners_on"] is None


def test_save_reruns_keep_rejected_and_drop_missing(db, game):
    recs, _ = csi.build(db, rows(), 7, game)
    csi.save(db, recs, 1)
    db.query(m.CatcherStance).filter_by(awre_log_id=1001).update({"review_status": "rejected"})
    db.commit()
    csi.save(db, recs[:20], 1)
    assert db.query(m.CatcherStance).count() == 20 and db.query(m.CatcherStance).filter_by(awre_log_id=1001).one().review_status == "rejected"


def test_numbers_and_sections(db, game):
    csi.save(db, csi.build(db, rows(lambda i: "" if i == 1 else "L leg out, R knee down" if i % 2 else "squat"), 7, game)[0], 1)
    me = cs.catcher_season(db, 2)
    assert (me["season"], me["summary"]["n"], me["summary"]["knee_down"], me["summary"]["knee_pct"]) == ("Spring 2027", 11, 5, 45)
    assert me["summary"]["mix"] == {"One knee": 0, "Both knees": 0, "Leg out": 45, "Squat": 55}
    assert cs.catcher_season(db, 1) is None and csd.catcher_section(None) is None
    sec = cs.game_section(db, game)
    assert [r[0] for r in sec["rows"]] == ["Cal Catcher", "Their Guy (them)"] and sec["rows"][0][1] == "45% (11)" and sec["rows"][0][2] == "— (5)"
    assert cs.opponent_catchers(db, 9)[0]["summary"]["n"] == 12 and "Their Guy" in csd.scouting_block(cs.opponent_catchers(db, 9))


def test_unknown_stance_or_missing_column_is_refused(tmp_path):
    def write(rs):
        p = tmp_path / "s.csv"
        with open(p, "w", newline="") as f:
            w = csv.DictWriter(f, rs[0].keys()); w.writeheader(); w.writerows(rs)
        return p
    with pytest.raises(ValueError, match="kneeling"):
        csi.read(write(rows(lambda i: "kneeling")))
    with pytest.raises(ValueError, match="missing"):
        csi.read(write([{"log_id": "1"}]))
    assert len(csi.read(write(rows()))) == 36


def test_wrong_date_is_refused_and_a_doubleheader_takes_a_game_id(db, game, tmp_path):
    for gid in (2, 3):
        db.add(m.Game(game_id=gid, opponent_name="Sample State", game_date=date(2027, 2, 13), is_home=True, is_intrasquad=False, created_by_user_id=1))
    db.commit()
    with pytest.raises(ValueError, match="already in GBO as game 1"):
        csi.build(db, rows(), 7, db.get(m.Game, 2))
    p = tmp_path / "s.csv"
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, rows()[0].keys()); w.writeheader(); w.writerows(rows())
    with pytest.raises(ValueError, match="--game-id"):
        csi.import_file(db, p, 7, date(2027, 2, 13), "Sample State")
    assert csi.import_file(db, p, 7, game_id=1)["game_id"] == 1


def test_model_exchange_only_fills_blanks(db, game):
    from services.catcher_throw_import import fill_exchange, save
    def rec(uid, log, transfer=None, base=2):
        return dict(source_uid=uid, awre_log_id=log, game_id=1, game_date=date(2027, 2, 12), throw_type="steal", base=base, transfer_s=transfer, throw_s=1.3,
                    pop_time=None if transfer is None else transfer + 1.3)
    save(db, [rec("a", 1), rec("b", 2, .70), rec("c", 3), rec("d", 4, base=3), rec("e", 5)])
    f = lambda log, t, flags="", base="2B": {"log_id": log, "base": base, "transfer": t, "flags": flags}
    rows = [f("1", "0.801", "no saved camera sync: pop needs the 1_1 nudge"), f("2", "0.9"), f("3", "0.8", "x | pitch not found on 1_1"), f("4", "0.8", base="3B"),
            f("5", "1.9"), f("99", "0.8")]
    assert fill_exchange(db, rows, dry_run=True)["filled in"] == 1 and db.query(m.CatcherThrowTiming).filter_by(exch_source="model").count() == 0
    assert dict(fill_exchange(db, rows)) == {"filled in": 1, "already timed by hand": 1, "not usable": 3, "no matching throw in GBO": 1}
    get = lambda u: db.query(m.CatcherThrowTiming).filter_by(source_uid=u).one()
    assert (float(get("a").transfer_s), get("a").exch_source, get("a").pop_time) == (.801, "model", None) and get("b").exch_source == "hand"
    save(db, [rec("a", 1)])                       # the same export again keeps it
    assert float(get("a").transfer_s) == .801
    save(db, [rec("a", 1, .75)])                  # a hand time replaces it
    assert (float(get("a").transfer_s), get("a").exch_source) == (.75, "hand")
