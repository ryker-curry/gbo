"""
GBO -- Running Game page (Nov 2026, Ryker). Staff only. Every pitcher's times
from the stretch (time to release, time to plate), hold time and tempo, from
AWRE video timing. Slowest to the plate first: those are the steal risks.
Math: analytics/video_timing.py. Display: video_timing_display.py.
"""

from datetime import date

from shiny import module, ui, render, req, reactive

from database import get_session
from analytics import video_timing as vt
from analytics.weekly_report import season_start
import video_timing_display as vtd
import play_race_panel
import ui_helpers
import run_replay
import xbt_display


def _season_of(play):
    """'2026-03-20' -> 'Spring 2026'; Aug-Dec -> 'Fall'."""
    d = play.get("date") or ""
    if len(d) < 7:
        return "Unknown"
    return f"{'Fall' if int(d[5:7]) >= 8 else 'Spring'} {d[:4]}"
from analytics import play_race

STAFF_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst", "Video Coordinator")


@module.ui
def running_game_ui():
    return ui.div(
        ui_helpers.page_header("Running Game", "Times to the plate, holds and tempo from game video"),
        ui.output_ui("rg_filters"),
        ui.output_ui("rg_body"),
        # Dec 31 2026, Ryker: base stealing run value from box scores, vs all of D2.
        ui.output_ui("rg_steals"),
        # Dec 20 2026, Ryker: Extra Bases Taken from box-score play-by-play, vs all of D2.
        ui.output_ui("rg_xbt"),
        # Dec 12 2026, Ryker: Running Game Replay -- real, fully timed steals,
        # pickoffs and throwdowns (catcher view = pick a catcher).
        ui.output_ui("rg_run_replay"),
        # Dec 2026, Ryker: Play Races (UAB-style 2D tracking) -- defense clock vs runner clock.
        ui.output_ui("rg_play_races"),
        ui_helpers.page_footer(),
    )


@module.server
def running_game_server(input, output, session, app_state):
    def _allowed():
        return app_state.is_authenticated() and app_state.role_name() in STAFF_ROLES

    @render.ui
    def rg_filters():
        if not app_state.is_authenticated():
            return None
        if not _allowed():
            return ui.p("You don't have access to this page.", class_="text-danger")
        return ui.layout_columns(
            ui.input_date("rg_from", "From", value=season_start()),
            ui.input_date("rg_to", "To", value=date.today()),
            ui.input_select("rg_team", "Pitchers", choices={"ours": "PSU", "opp": "Opponents", "all": "Both"}),
            col_widths=[4, 4, 4],
        )

    # Sample plays until the video timing models are locked; then this becomes
    # the real plays for the page's date range.
    play_race_panel.play_race_panel_server("rg_pr", get_plays=play_race.sample_plays)

    @render.ui
    def rg_run_replay():
        if not _allowed():
            return None
        from analytics import run_game_plays
        db = get_session()
        try:
            plays = run_game_plays.timed_plays(db)            # every season -- not the page's date range
        finally:
            db.close()
        # player picker: everyone in these plays (catchers / pitchers / runners), PSU first
        people = {}
        for pl in plays:
            for role, key, ours in (("C", "catcher", "our_catcher"), ("P", "pitcher", "our_pitcher"), ("R", "runner", "our_runner")):
                nm = pl.get(key)
                if nm and not (role == "C" and pl["type"] == "ppick") and not (role == "P" and pl["type"] == "throwdown"):
                    people.setdefault(nm, [set(), bool(pl.get(ours))])[0].add(role)
        order = sorted(people.items(), key=lambda kv: (not kv[1][1], kv[0]))
        words = {"C": "catcher", "P": "pitcher", "R": "runner"}
        pchoices = {"__all__": "Everyone"} | {nm: f"{nm} ({'/'.join(words[r] for r in sorted(v[0]))}){'' if v[1] else ' -- opp'}"
                                               for nm, v in order}
        return ui.div(
            ui.h5("Running Game Replay", class_="gbo-section-title", style="margin-top:28px;"),
            ui.p("Every fully timed steal, pickoff and catcher throwdown from every season, drawn to scale: the "
                 "defense clock racing the runner, the margin, and where the throw arrived. Pick a catcher to see just "
                 "his throws.", class_="text-muted small"),
            ui.layout_columns(
                ui.input_select("rg_rr_who", "Plays", choices={"all": "All", "def": "PSU on defense (our catchers / pitchers)",
                                                               "run": "PSU runners", "opp": "Opponent catchers & pitchers"}),
                ui.input_select("rg_rr_player", "Player", choices=pchoices),
                ui.input_select("rg_rr_season", "Season", choices={"__all__": "All seasons"} | {
                    s_: s_ for s_ in sorted({_season_of(p) for p in plays}, reverse=True)}),
                col_widths=[4, 5, 3],
            ) if plays else None,
            ui.output_ui("rg_run_replay_body") if plays else
            ui_helpers.empty_state("No fully timed running-game plays in this range yet. They show once catcher throws "
                                   "(with runner times) and pitch timing are imported."),
        )

    @render.ui
    def rg_run_replay_body():
        if not _allowed():
            return None
        req("rg_rr_who" in input)
        from analytics import run_game_plays
        db = get_session()
        try:
            plays = run_game_plays.timed_plays(db)
        finally:
            db.close()
        who, person = input.rg_rr_who(), (input.rg_rr_player() if "rg_rr_player" in input else "__all__")
        if who == "def":
            plays = [p for p in plays if (p.get("our_catcher") and p["type"] != "ppick") or (p.get("our_pitcher") and p["type"] != "throwdown")]
        elif who == "run":
            plays = [p for p in plays if p.get("our_runner")]
        elif who == "opp":
            plays = [p for p in plays if not (p.get("our_catcher") or p.get("our_pitcher"))]
        if person != "__all__":
            plays = [p for p in plays if person in (p.get("catcher"), p.get("pitcher"), p.get("runner"))]
        season = input.rg_rr_season() if "rg_rr_season" in input else "__all__"
        if season != "__all__":
            plays = [p for p in plays if _season_of(p) == season]
        return run_replay.replay_ui(plays, empty="No plays for these filters.")

    @render.ui
    def rg_steals():
        """Dec 31 2026: steal run value -- the newest season loaded, not the page's date range."""
        if not _allowed():
            return None
        from analytics import steal_rv
        import steal_rv_display
        db = get_session()
        try:
            ss = steal_rv.seasons(db)
            s = ss[0] if ss else None
            return steal_rv_display.running_game_section(s, steal_rv.team(db, s, steal_rv.PSU) if s else None,
                                                         steal_rv.runners(db, s) if s else [], *(steal_rv.ranked(db, s) if s else (0, 0)))
        except Exception:  # noqa: BLE001 -- table not created yet: the rest of the page still shows
            import sys as _sys, error_log as _el
            db.rollback()
            _el.record(*_sys.exc_info(), output_name="rg_steals")
            return None
        finally:
            db.close()

    # ---- Extra Bases Taken (Dec 20 2026, Ryker). Box-score plays (analytics/xbt_import.py),
    # numbers and D2 comparison (analytics/xbt_stats.py), display (xbt_display.py). Not tied to the
    # page's date range: a season picker of its own. ----
    xbt_tick = reactive.Value(0)
    xbt_msg = reactive.Value(None)

    @render.ui
    def rg_xbt():
        if not _allowed():
            return None
        xbt_tick()
        from analytics import xbt_stats as xs
        db = get_session()
        try:
            seasons = xs.seasons(db)
            with reactive.isolate():
                picked = input.rg_xbt_season() if "rg_xbt_season" in input else None
            season = int(picked) if picked and picked.isdigit() and int(picked) in seasons else (seasons[0] if seasons else None)
            rows = xs.load(db, season) if season else []
            review = xs.needs_review(db)
        finally:
            db.close()
        return xbt_display.running_game_section(rows, review, seasons, season, xbt_msg())

    @reactive.effect
    @reactive.event(input.rg_xbt_season, ignore_init=True)
    def _xbt_season():
        xbt_tick.set(xbt_tick() + 1)

    @reactive.effect
    @reactive.event(input.rg_xbt_update)
    def _xbt_update():
        if not _allowed():
            return
        from analytics import xbt_import
        db = get_session()
        try:
            ui.notification_show("Reading PSU box scores...", duration=4)
            res = xbt_import.update_from_site(db)
        except Exception as e:
            db.rollback()
            res = {"message": f"Update failed ({type(e).__name__}: {str(e)[:150]})."}
        finally:
            db.close()
        xbt_msg.set(res["message"])
        xbt_tick.set(xbt_tick() + 1)

    def _xbt_set(status):
        if not _allowed() or "rg_xbt_pick" not in input or not input.rg_xbt_pick():
            return
        from analytics import xbt_stats as xs
        db = get_session()
        try:
            xs.set_review(db, int(input.rg_xbt_pick()), status, app_state.user_id())
        finally:
            db.close()
        xbt_msg.set(None)
        xbt_tick.set(xbt_tick() + 1)

    @reactive.effect
    @reactive.event(input.rg_xbt_keep)
    def _xbt_keep():
        _xbt_set("confirmed")

    @reactive.effect
    @reactive.event(input.rg_xbt_drop)
    def _xbt_drop():
        _xbt_set("dropped")

    @render.ui
    def rg_play_races():
        if not _allowed():
            return None
        return ui.div(
            ui.h5("Play Races", class_="gbo-section-title", style="margin-top:28px;"),
            ui.p("Defense clock vs runner clock on grounders, double plays, steals and bunts, with every "
                 "fielder's path drawn to scale.", class_="text-muted small"),
            play_race_panel.play_race_panel_ui("rg_pr"),
        )

    @render.ui
    def rg_body():
        if not _allowed():
            return None
        req("rg_team" in input)
        db = get_session()
        try:
            rows = vt.staff_table(db, input.rg_from(), input.rg_to(), input.rg_team())
        finally:
            db.close()
        if not rows:
            return ui_helpers.empty_state("No video timing in this range yet. Import a game with scripts/import_video_timing.py.")
        return ui.div(
            ui.div(ui.h5("Pitchers", class_="gbo-section-title", style="margin-bottom:0;"),
                   ui_helpers.how_to_link("running_game"),
                   style="display:flex; justify-content:space-between; align-items:baseline; gap:10px;"),
            ui.p("Slowest to the plate first. Time to plate = first move to the ball reaching the catcher; "
                 "under about 1.3 s gives the catcher a real chance on a steal.", class_="text-muted small"),
            vtd.staff_table(rows),
            ui.p(vtd.BETA_NOTE, class_="text-muted small"),
        )
