"""Video pitch timing (Nov 2026): import matching + summary math, no database."""
from datetime import date
from types import SimpleNamespace as NS

from services.video_timing_import import align_counts, build_records
from analytics import video_timing as vt


def test_align_counts_skips_missing_pitches():
    awre = [(1, 0, 0), (2, 1, 0), (3, 1, 1), (4, 0, 0)]
    gbo = [(10, 0, 0), (11, 1, 0), (12, 1, 1), (13, 2, 1), (14, 0, 0)]   # GBO has one extra pitch
    assert align_counts(awre, gbo) == {1: 10, 2: 11, 3: 12, 4: 14}


def test_build_records_windup_keeps_release_only():
    rows = [
        {"game_id": "807577", "log_id": "1", "atbat_id": "5", "inning": "Bot 3", "count": "1-0", "bases": "1B",
         "pitcher_team": "Pittsburg State University", "pitcher_name": "Cason Long", "pitcher_lefty": "False",
         "hold_time": "1.7", "time_to_release": "0.97", "time_to_plate": "1.42", "release_s": "8.1",
         "release_epoch": "1779040700.1", "flight": "0.45", "flight_source": "default"},
        {"game_id": "807577", "log_id": "2", "atbat_id": "6", "inning": "Top 4", "count": "0-0", "bases": "Empty",
         "pitcher_team": "Augustana (SD)", "pitcher_name": "", "pitcher_lefty": "True",
         "hold_time": "3.0", "time_to_release": "1.2", "release_s": "9.0", "flag": "time to release too short: check picture"},
    ]
    a, b = build_records(rows, date(2026, 5, 17), "Augustana")
    assert a["delivery"] == "Stretch" and a["time_to_release"] == 0.97 and a["is_our_pitcher"]
    assert a["inning_number"] == 3 and a["is_top"] is False and a["balls_before"] == 1
    assert b["delivery"] == "Windup" and b.get("time_to_release") is None and b.get("hold_time") is None
    assert b["release_s"] == 9.0 and b["pitcher_throws"] == "L" and b["flag"].startswith("time to release")


def _r(ep, ab, on, ttr=None, hold=None, d=date(2026, 5, 17)):
    return NS(release_epoch=ep, awre_atbat_id=ab, runners_on=on, delivery="Stretch" if on else "Windup",
              time_to_release=ttr, time_to_plate=(ttr + 0.45) if ttr else None, hold_time=hold,
              flight_source="default", game_date=d, opponent_name="Augustana")


def test_tempo_and_summary():
    rows = [_r(100, 1, False), _r(115, 1, False), _r(131, 1, False), _r(146, 1, False),
            _r(300, 2, True, 1.0, 1.5), _r(322, 2, True, 1.1, 2.5), _r(345, 2, True, 0.95, 1.2), _r(369, 2, True, 1.05, 3.0),
            _r(900, 2, True, 1.0, 2.0)]        # 531 s gap: a break, not tempo
    s = vt.summarize(rows)
    assert s["tempo_empty"] == 15.0 and s["tempo_empty_pairs"] == 3
    assert s["tempo_on"] == 23.0 and s["tempo_on_pairs"] == 3
    assert s["stretch_pitches"] == 5 and s["time_to_release"] == 1.0 and s["fastest_to_release"] == 0.95
    assert s["plate_default_flight"] is True and len(s["trend"]) == 1


def test_build_model_records_takes_locked_model_timing_and_flags():
    """Dec 22 2026 game-day upload: timing from pitcher.csv, facts from delivery.csv."""
    from services.video_timing_import import build_model_records
    rows = [
        {"game_id": "793900", "log_id": "11", "atbat_id": "5", "inning": "Top 2", "count": "1-1", "bases": "1B",
         "pitcher_team": "Pittsburg State University", "pitcher_name": "Ty Blecha", "pitcher_lefty": "False",
         "hold_time": "9.9", "time_to_release": "9.9", "release_s": "1.0", "flag": "old rule flag"},
        {"game_id": "793900", "log_id": "12", "atbat_id": "6", "inning": "Top 2", "count": "0-0", "bases": "Empty",
         "pitcher_team": "Pittsburg State University", "pitcher_name": "Ty Blecha", "pitcher_lefty": "False",
         "release_s": "2.0"},
        {"game_id": "793900", "log_id": "13", "atbat_id": "7", "inning": "Bot 2", "count": "0-1", "bases": "1B-2B",
         "pitcher_team": "Rogers State", "pitcher_name": "M Klein", "pitcher_lefty": "True", "release_s": "3.0"},
        {"game_id": "793900", "log_id": "14", "atbat_id": "8", "inning": "Bot 3", "count": "0-0", "bases": "1B",
         "pitcher_team": "Rogers State", "pitcher_name": "S Hatch", "pitcher_lefty": "True", "release_s": "4.0"},
    ]
    model = [
        {"log_id": "11", "lefty": "False", "delivery": "Stretch", "release_s": "14.2", "first_move_s": "13.1",
         "time_to_release": "1.1", "time_to_plate": "1.55", "flight": "0.45", "flight_source": "velo",
         "hold_start_s": "11.0", "hold_time": "2.1", "knee_lift": "0.8", "review": "False", "flag_reasons": "",
         "model_version": "pitcher-2026-12-21"},
        {"log_id": "12", "lefty": "False", "delivery": "Windup", "release_s": "12.0", "time_to_release": "",
         "review": "False", "model_version": "pitcher-2026-12-21"},
        {"log_id": "13", "lefty": "True", "delivery": "Stretch", "release_s": "15.0", "first_move_s": "14.0",
         "time_to_release": "1.0", "time_to_plate": "1.5", "hold_time": "", "review": "True",
         "flag_reasons": "first move unsure", "model_version": "pitcher-2026-12-21"},
    ]
    a, b, c, d = build_model_records(rows, model, date(2027, 2, 12), "Rogers State")
    assert a["time_to_release"] == 1.1 and a["hold_time"] == 2.1 and a["release_s"] == 14.2 and a["flag"] is None
    assert a["camera"] == "pittstate_1_3" and a["leg_lift"] == 0.8 and a["model_version"] == "pitcher-2026-12-21"
    assert b["delivery"] == "Windup" and b["release_s"] == 12.0 and b.get("time_to_release") is None
    assert c["flag"] == "first move unsure" and c["hold_time"] is None and c["camera"] == "pittstate_1_4"
    assert d["flag"] == "not in the pitcher model run" and d.get("time_to_release") is None


def test_model_records_move_release_clock_and_clear_old_numbers():
    from services.video_timing_import import build_model_records
    rows = [{"game_id": "1", "log_id": "21", "inning": "Top 1", "count": "0-0", "bases": "1B",
             "pitcher_team": "Pittsburg State University", "pitcher_name": "A B", "pitcher_lefty": "False",
             "release_s": "1.267", "release_epoch": "1000.000", "time_to_release": "0.9"},
            {"game_id": "1", "log_id": "22", "inning": "Top 1", "count": "0-0", "bases": "Empty",
             "pitcher_team": "Pittsburg State University", "pitcher_name": "A B", "pitcher_lefty": "False",
             "release_s": "5.0", "release_epoch": "2000.000"}]
    model = [{"log_id": "21", "delivery": "Stretch", "release_s": "13.268", "time_to_release": "1.0",
              "review": "False", "model_version": "pitcher locked_2026-12-10 / entry 2026-12-20"},
             {"log_id": "22", "delivery": "Windup", "release_s": "5.5", "review": "False"}]
    a, b = build_model_records(rows, model, date(2027, 2, 12))
    assert a["release_epoch"] == 1012.001 and a["model_version"] == "pitcher-2026-12-20"
    assert b["release_epoch"] == 2000.5 and "time_to_release" in b and b["time_to_release"] is None


def test_reupload_sends_changed_confirmed_pitch_back_to_review():
    """Dec 24 2026: a confirmed pitch whose numbers change on re-upload goes
    back to 'flagged'; unchanged stays confirmed; rejected stays rejected."""
    from datetime import date
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import models
    from models import VideoPitchTiming
    from services.video_timing_import import build_model_records, save
    eng = create_engine("sqlite://")
    models.Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    rows = [{"game_id": "1", "log_id": str(i), "inning": "Top 1", "count": "0-0", "bases": "1B",
             "pitcher_team": "Pittsburg State University", "pitcher_name": "A B", "pitcher_lefty": "False",
             "release_s": "1.0"} for i in (21, 22, 23)]
    def model(ttp21, ttp23):
        return [{"log_id": "21", "delivery": "Stretch", "release_s": "13.0", "time_to_release": "1.0",
                 "time_to_plate": ttp21, "review": "False"},
                {"log_id": "22", "delivery": "Stretch", "release_s": "13.0", "time_to_release": "1.0",
                 "time_to_plate": "1.4", "knee_lift": "0.8333", "review": "False"},
                {"log_id": "23", "delivery": "Stretch", "release_s": "13.0", "time_to_release": "1.0",
                 "time_to_plate": ttp23, "review": "False"}]
    day = date(2027, 2, 12)
    save(db, build_model_records(rows, model("1.4", "1.4"), day))
    by = {v.awre_log_id: v for v in db.query(VideoPitchTiming)}
    by[21].review_status = "confirmed"; by[22].review_status = "confirmed"; by[23].review_status = "rejected"
    db.commit()
    save(db, build_model_records(rows, model("3.6", "2.0"), day))
    by = {v.awre_log_id: v for v in db.query(VideoPitchTiming)}
    assert by[21].review_status == "flagged" and float(by[21].time_to_plate) == 3.6
    assert by[21].flag == "numbers changed after review"
    assert by[22].review_status == "confirmed"
    assert by[23].review_status == "rejected"


def test_align_counts_uses_outs_when_a_pitch_is_missing():
    """Dec 24 2026: GBO is missing the first batter's 2nd pitch and the 2nd batter's 1st."""
    awre = [(1, 0, 0, 0), (2, 0, 1, 0), (3, 0, 0, 1), (4, 0, 1, 1), (5, 0, 0, 2)]
    gbo = [(10, 0, 0, 0), (13, 0, 1, 1), (14, 0, 0, 2)]
    assert align_counts(awre, gbo) == {1: 10, 4: 13, 5: 14}


def _link_game(innings, our_batting_too, smartpark=False):
    """A game in a throwaway database, then link() on its AWRE rows.
    innings: GBO inning number for each real inning, {side_is_ours_batting: {real: gbo}}."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import models
    from models import Game, GamePitch, SmartParkImport, SmartParkPitch
    from services.video_timing_import import build_records, link
    eng = create_engine("sqlite://")
    models.Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    day = date(2027, 2, 12)
    db.add(Game(game_id=1, game_date=day, opponent_name="Metro State", is_intrasquad=False, created_by_user_id=1))
    if smartpark:
        db.add(SmartParkImport(import_id=1, game_id=1, original_filename="a.csv", file_hash="x", uploaded_by_user_id=1))
    db.flush()
    rows, truth, n = [], {}, 0
    for real in range(1, 10):
        for batting in ((False, True) if our_batting_too else (False,)):
            for b, s, o in ((0, 0, 0), (0, 1, 0), (1, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1)):
                n += 1
                db.add(GamePitch(game_pitch_id=n, game_id=1, pitch_sequence=n, inning=innings[batting][real],
                                 is_our_team_batting=batting, is_pitch=True, pa_pitch_number=b + s + 1, balls_before=b,
                                 strikes_before=s, outs_before=o, bases_before="000"))
                if smartpark:
                    db.flush()
                    db.add(SmartParkPitch(import_id=1, game_id=1, game_pitch_id=n, inning=real))
                rows.append({"game_id": "1", "log_id": str(1000 + n), "inning": f"{'Bot' if batting else 'Top'} {real}",
                             "count": f"{b}-{s}", "outs": str(o), "bases": "Empty", "pitcher_name": "A B",
                             "pitcher_team": "Metro State" if batting else "Pittsburg State University"})
                truth[1000 + n] = n
    db.commit()
    recs = build_records(rows, day, "Metro State")
    report = link(db, recs, day, "Metro State")
    assert report["pitches_linked"] == len(rows)
    assert {r["awre_log_id"]: r["game_pitch_id"] for r in recs} == truth


def test_link_half_inning_games():
    """Live-charted games count half-innings; AWRE counts real innings."""
    _link_game({False: {i: 2 * i - 1 for i in range(1, 10)}, True: {i: 2 * i for i in range(1, 10)}}, True)
    _link_game({False: {i: 2 * i - 1 for i in range(1, 10)}}, False)      # only our pitching charted


def test_link_spring_2026_real_innings():
    """The imported spring 2026 games store real innings, PSU pitching only."""
    _link_game({False: {i: i for i in range(1, 10)}}, False)


def test_link_smartpark_file_inning_wins():
    """A half ended early with the same side batting again shifts GBO's half count; the file's inning doesn't move."""
    off = lambda i: 1 if i > 4 else 0
    _link_game({False: {i: 2 * i - 1 + off(i) for i in range(1, 10)}, True: {i: 2 * i + off(i) for i in range(1, 10)}},
               True, smartpark=True)


def test_relink_clears_a_link_that_no_longer_holds():
    from services.video_timing_import import link
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import models
    eng = create_engine("sqlite://")
    models.Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    day = date(2027, 2, 12)
    db.add(models.Game(game_id=1, game_date=day, opponent_name="Metro State", is_intrasquad=False, created_by_user_id=1))
    db.commit()
    recs = [{"awre_log_id": 1, "is_our_pitcher": True, "pitcher_name": "A B", "inning_number": 1,
             "balls_before": 0, "strikes_before": 0, "outs_before": 0}]
    link(db, recs, day)
    assert recs[0]["game_pitch_id"] is None and recs[0]["game_id"] == 1


def test_doubleheader_goes_to_the_right_game():
    import pytest
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import models as m
    from services.video_timing_import import link, save
    eng = create_engine("sqlite://")
    m.Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    day = date(2027, 2, 12)
    for i, last in ((1, "One"), (2, "Two"), (3, "Both")):
        db.add(m.Player(player_id=i, first_name="P", last_name=last, team_id=1))
    for g in (1, 2):
        db.add(m.Game(game_id=g, game_date=day, opponent_name="Metro State", is_intrasquad=False, created_by_user_id=1))

    def chart(g, pid, n):
        db.add(m.GamePitch(game_pitch_id=n, game_id=g, pitch_sequence=n, inning=1, is_our_team_batting=False, is_pitch=True, our_player_id=pid,
                           pa_pitch_number=1, balls_before=0, strikes_before=0, outs_before=0, bases_before="000"))
        db.commit()

    def file(awre, *who):
        return [{"awre_game_id": awre, "awre_log_id": awre * 10 + i, "game_date": day, "is_our_pitcher": True, "pitcher_name": w, "inning_number": 1,
                 "balls_before": 0, "strikes_before": 0, "outs_before": 0} for i, w in enumerate(who)]
    chart(1, 1, 1), chart(1, 3, 2)
    with pytest.raises(ValueError, match="1, 2"):              # game 2 not charted yet: don't guess
        link(db, file(71, "P One"), day, "Metro State")
    chart(2, 2, 3), chart(2, 3, 4)
    first, second = file(71, "P One", "P Both"), file(72, "P Two", "P Both")
    assert link(db, first, day, "Metro State")["game_id"] == 1 and link(db, second, day, "Metro State")["game_id"] == 2
    save(db, first)
    both = file(73, "P Both")                                  # pitched in both: needs the number
    with pytest.raises(ValueError, match="--game-id"):
        link(db, both, day, "Metro State")
    with pytest.raises(ValueError, match="already has"):
        link(db, both, day, "Metro State", game_id=1)
    with pytest.raises(ValueError, match="isn't a game on"):
        link(db, both, day, "Metro State", game_id=9)
    assert link(db, both, day, "Metro State", game_id=2)["game_id"] == 2
    save(db, both)
    assert link(db, file(73, "P Both"), day, "Metro State")["game_id"] == 2      # remembered on the next upload
    for f, g in ((file(71, "P One", "P Both"), 2), (file(73, "P Both"), 1)):                # the wrong way round can be put right
        link(db, f, day, game_id=g)
        save(db, f)
    assert dict(db.query(m.VideoPitchTiming.awre_game_id, m.VideoPitchTiming.game_id)) == {71: 2, 73: 1}


def test_second_game_never_lands_in_the_only_game():
    import pytest
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    import models as m
    from services.video_timing_import import link, save
    eng = create_engine("sqlite://")
    m.Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng)()
    day = date(2027, 2, 12)
    db.add_all([m.Player(player_id=i, first_name="P", last_name=n, team_id=1) for i, n in ((1, "One"), (2, "Two"))])
    db.add(m.Game(game_id=1, game_date=day, opponent_name="Metro State", is_intrasquad=False, created_by_user_id=1))
    db.add(m.GamePitch(game_pitch_id=1, game_id=1, pitch_sequence=1, inning=1, is_our_team_batting=False, is_pitch=True, our_player_id=1,
                       pa_pitch_number=1, balls_before=0, strikes_before=0, outs_before=0, bases_before="000"))
    db.commit()
    file = lambda awre, who: [{"awre_game_id": awre, "awre_log_id": awre, "game_date": day, "is_our_pitcher": True, "pitcher_name": who,
                               "inning_number": 1, "balls_before": 0, "strikes_before": 0, "outs_before": 0}]
    with pytest.raises(ValueError, match="none of this file"):       # game 2's file first
        link(db, file(72, "P Two"), day)
    one = file(71, "P One")
    assert link(db, one, day)["game_id"] == 1
    save(db, one)
    with pytest.raises(ValueError, match="already has"):              # same pitcher again, game 2 not in GBO
        link(db, file(72, "P One"), day)


def test_time_to_plate_counts_pitches_without_a_hold():
    from analytics import hold_mix as hm
    row = lambda hold, ttp, on=True: {"runners_on": on, "hold_time": hold, "time_to_plate": ttp, "time_to_release": ttp - .4}
    r = hm.report([row(1.0, 1.50), row(None, 1.30), row(None, 1.20), row(None, 1.0, on=False)])
    assert (r["pitches"], r["ttp_median"], r["ttp_fastest"], r["ttr_median"]) == (1, 1.30, 1.20, .90)
