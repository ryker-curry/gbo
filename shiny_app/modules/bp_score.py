"""
GBO -- BP Score (Dec 10 2026, Ryker).

"Each guy has a focus for the day and then we analyze how he did looking at
his BP numbers from SmartPark." A coach sets each hitter's focus for the
day; after BP the SmartPark BP file is uploaded (date + BP type: machine /
coach throwing / live arm) and every hitter gets a 0-100 score on his focus,
where 50 = his normal BP of that type. Logic: analytics/bp_score.py (metrics,
scoring), analytics/bp_report.py (queries), services/bp_import.py (file).

Ryker's choices: coach sets the focus, player can view; staff + the player
see scores (a player sees only his own); any kind of focus -- built-ins plus
custom focuses built from the metric library.

Tables: python3 -m migrations.migrate_bp_score
"""
from datetime import date

from shiny import module, ui, render, reactive, req

from database import get_session
from datetime import datetime, timedelta

from models import Player, User, BPFocus, BPDailyFocus, BPSession, PitchType, BPGroup, BPGroupMember, BPExtraSwings, Game
from analytics import bp_game, bp_research
from analytics.bp_situations import SITUATIONS
from models import BPRoundTag, OpponentPlayer, BPSwing
from analytics import bp_score as bp, bp_report
from services import bp_import
from services.smartpark_import import SmartParkError, source_keys

import ui_helpers
from visualizations.bp_summary_sheet import render_coach, render_player, plane_svg, plane_legend

STAFF_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst", "Video Coordinator")
TABS = {"practice": "Practice BP", "pregame": "Pregame BP", "focus": "Set focus", "import": "Import BP",
        "swings": "Swings & workload", "games": "BP vs games", "plane": "Swing plane", "transfer": "Transfer (research)",
        "groups": "BP groups", "focuses": "Focus library"}
VIEW_TABS = {"practice": "Practice BP", "pregame": "Pregame BP", "swings": "Swings & workload", "games": "BP vs games",
             "plane": "Swing plane", "transfer": "Transfer (research)", "focuses": "Focus library"}
RATIO_HIGH, RATIO_LOW = 1.3, 0.8   # 7-day swings vs his 28-day weekly average


def _time(v):
    """'6:00 PM' / '18:00' / '6pm' -> time, else None."""
    t = (v or "").strip().upper().replace(".", "")
    for fmt in ("%I:%M %p", "%I:%M%p", "%I %p", "%I%p", "%H:%M"):
        try:
            return datetime.strptime(t, fmt).time()
        except ValueError:
            pass
    return None


def _workload_rows(db, players, d):
    rows = []
    for p in players:
        w = bp_game.workload(db, p.player_id, d)
        if not (w["last7"] or w["today"]):
            continue
        flag = ""
        if w["ratio"] is not None and w["ratio"] >= RATIO_HIGH:
            flag = "Spike vs his normal week"
        elif w["ratio"] is not None and w["ratio"] <= RATIO_LOW:
            flag = "Well under his normal week"
        rows.append({"Hitter": f"{p.first_name} {p.last_name}", "Today (SmartPark + extra)": f"{w['today']} ({w['tracked_today']} + {w['extra_today']})",
                     "Last 7 days": w["last7"], "28-day weekly avg": "—" if w["weekly_avg"] is None else w["weekly_avg"],
                     "7-day vs normal": "—" if w["ratio"] is None else f"{w['ratio']:.2f}", "Flag": flag})
    return rows


def _fmt_res(r, k):
    v = (r or {}).get(k)
    if v is None:
        return "—"
    if k in ("wOBA",) or k == "OPS":
        s_ = f"{v:.3f}"
        return s_[1:] if s_.startswith("0.") else s_
    if k == "Avg EV":
        return f"{v:.1f}"
    return f"{v:.0f}%"


def games_view(a, name):
    """BP vs games for one hitter: the swing-count lean, then one table per BP choice."""
    if not a["days"]:
        return ui_helpers.empty_state(f"No pregame BP linked to games for {name} yet. Mark BP as pregame and pick the game on Import BP.")
    parts = [ui.p(ui.strong(a["lean"])),
             ui.p(f"{a['games']} games with pregame BP. Groups with under {bp_game.MIN_GAMES} games are shown but "
                  f"shouldn't be trusted; treat everything as an early trend until {bp_game.FIRM_GAMES}+ games. "
                  "Hard-hit % / exit velo come from home games (SmartPark) only.", class_="text-muted small")]
    cols = ("PA", "wOBA", "OPS", "QAB %", "Hard-hit %", "Avg EV", "Chase %", "Whiff %", "Zone Swing %")
    for f, label in bp_game.FACTORS.items():
        rows = []
        for l, n, r in a["tables"].get(f, []):
            row = {label: l, "Games": f"{n}" + ("" if n >= bp_game.MIN_GAMES else " (small)")}
            for c in cols:
                row[c] = (r or {}).get(c, "—") if c == "PA" else _fmt_res(r, c)
            rows.append(row)
        if rows:
            parts += [ui.p(ui.strong(label), style="margin:12px 0 2px;"), ui_helpers.render_dict_table(rows)]
    log = [{"Date": f"{d['date']:%b %d}", "Swings": f"{d['swings']} ({d['tracked']} + {d['extra']})", "BP": d["type"],
            "Focus": d["focus"], "Score": "—" if d["score"] is None else d["score"], "Group": d["group"],
            "Min before 1st pitch": "—" if d["minutes"] is None else d["minutes"], "BP vs normal": d["bp_quality"]}
           for d in reversed(a["days"])]
    parts += [ui.p(ui.strong("Pregame BP log"), style="margin:12px 0 2px;"), ui_helpers.render_dict_table(log)]
    return ui.div(*parts)


def plane_view(pl):
    if pl["n_bp"] < pl["min"]:
        return ui_helpers.empty_state(f"Needs {pl['min']}+ BP balls with launch angle and pitch height (has {pl['n_bp']}).")
    return ui.div(ui.HTML(f'<div class="gbo-opr" style="box-shadow:none;padding:8px;max-width:520px">{plane_svg(pl)}{plane_legend()}</div>'),
                  *[ui.p(ui.strong(r)) for r in pl["read"]],
                  ui.p(f"{pl['n_bp']} BP balls · {pl['n_game']} game balls (SmartPark home games). Uphill = launch angle rises with "
                       "pitch height less than the park (does damage down); flat = handles the high pitch.", class_="text-muted small"))


def extra_swings_form(prefix, with_player=None):
    """Inputs to log swings SmartPark can't see. with_player = {id: name} for the coach version."""
    bits = []
    if with_player is not None:
        bits.append(ui.input_select(f"{prefix}_pid", "Hitter", choices=with_player, width="200px"))
    bits += [ui.input_date(f"{prefix}_date", "Date", value=date.today(), width="150px"),
             ui.input_select(f"{prefix}_kind", "Kind", choices=list(bp_game.EXTRA_KINDS), width="170px"),
             ui.input_text(f"{prefix}_n", "Swings", placeholder="e.g. 25", width="100px"),
             ui.input_checkbox(f"{prefix}_pre", "Pregame", False),
             ui.input_action_button(f"{prefix}_save", "Add swings", class_="btn-primary btn-sm")]
    return ui.div(*bits, style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;")

PRINT_JS = """
(function(){var el=document.querySelector('.gbo-opr');if(!el){return;}
var w=window.open('','_blank');if(!w){alert('Allow pop-ups for this site to print the summary.');return;}
w.document.write('<!doctype html><html><head><meta charset="utf-8"><title>BP Summary</title><style>@page{size:letter landscape;margin:.35in} body{margin:0;background:#fff}</style></head><body>'+el.outerHTML+'</body></html>');
w.document.close();w.focus();setTimeout(function(){w.print();},300);})();
"""


def _print_button():
    return ui.tags.button("Print / save as PDF", type="button", class_="btn btn-primary btn-sm", onclick=PRINT_JS)


def _fmt(v, unit):
    if v is None:
        return "—"
    return f"{v:.0f}%" if unit == "%" else f"{v:.1f} {unit}"


def _session_label(s, pt_names):
    """'Dec 10, 2026 · Machine (LHP Slider, 78 mph) · label'"""
    t = bp.BP_TYPES.get(s.bp_type, s.bp_type)
    if s.bp_type == "Machine" and (s.machine_pitch_type_id or s.machine_hand):
        bits = " ".join(x for x in ((f"{s.machine_hand}HP" if s.machine_hand else None),
                                    pt_names.get(s.machine_pitch_type_id)) if x)
        if s.machine_speed:
            bits += f", {s.machine_speed:.0f} mph"
        t += f" ({bits})"
    return f"{s.session_date:%b %d, %Y} · {t}" + (f" · {s.label}" if s.label else "")


def _num(v):
    try:
        return float(str(v).strip()) if v not in (None, "") else None
    except ValueError:
        return None


def _pt_names(db):
    return {t.pitch_type_id: t.type_name for t in db.query(PitchType).all()}


def _hitters(db):
    return (db.query(Player).filter(Player.active.isnot(False), Player.is_pitcher.is_(False))
            .order_by(Player.last_name, Player.first_name).all())


def _focuses(db):
    return db.query(BPFocus).filter(BPFocus.active.is_(True)).order_by(BPFocus.display_order, BPFocus.focus_name).all()


def detail_view(r, name, when, bp_type, setting=None):
    """One hitter's BP day: score ring, focus metrics vs his baseline, every metric, EV by round."""
    head = ui.div(ui.h4(f"{name} -- {setting or f'{when:%b %d, %Y} · ' + bp.BP_TYPES.get(bp_type, bp_type)}", style="margin:0 0 4px;"),
                  ui.p(f"Focus: {r['focus'] or 'none set'}" + (f" · {r['note']}" if r.get("note") else ""), class_="text-muted"))
    parts = [head]
    if r["score"] is not None:
        parts.append(ui.div(ui_helpers.score_ring(r["score"], "Focus score", sublabel="50 = his normal"),
                            ui.p(f"Compared to {r['baseline']} · "
                                 f"{r['balls']} batted balls", class_="text-muted small"),
                            style="display:flex;gap:16px;align-items:center;"))
    elif r.get("reason"):
        parts.append(ui.p(r["reason"], class_="text-muted"))
    if r.get("metrics"):
        bars = []
        for m in r["metrics"]:
            better = "higher is better" if m["higher_better"] else "lower is better"
            cap = (f"His normal: {_fmt(m['base'], m['unit'])} · {better}" if m["base"] is not None else "No baseline yet")
            bars.append(ui_helpers.metric_bar(m["label"], _fmt(m["value"], m["unit"]), m["score"],
                                              percentile_text=cap + (f" · score {m['score']}" if m["score"] is not None else "")))
        parts.append(ui.div(ui.p(ui.strong("Focus numbers")), *bars))
    allm = [{"Metric": bp.METRICS[k][0], "Today": _fmt(v, bp.METRICS[k][1])} for k, v in r["all"].items() if v is not None]
    parts.append(ui.p(ui.strong("Everything from today"), style="margin-top:12px;"))
    parts.append(ui_helpers.render_dict_table(allm, "No batted balls with readings."))
    if r.get("rounds"):
        parts.append(ui.p(ui.strong("Exit velo by round"), ui.span(" -- does he fade late?", class_="text-muted small"),
                          style="margin-top:12px;"))
        parts.append(ui_helpers.render_dict_table([{"Round": rd, "Avg EV": f"{ev:.1f} mph", "Balls": n}
                                                   for rd, ev, n in r["rounds"]]))
    return ui.div(*parts)


@module.ui
def bp_score_ui():
    return ui.div(
        ui_helpers.page_header("BP Score", "Each hitter's BP focus for the day, scored from SmartPark against his own normal BP."),
        ui.output_ui("body"),
        ui_helpers.page_footer(),
    )


@module.server
def bp_score_server(input, output, session, app_state):
    tick = reactive.Value(0)
    upload_key = reactive.Value(0)
    msg = reactive.Value(None)

    def bump():
        tick.set(tick() + 1)

    def role():
        return app_state.role_name() if app_state.is_authenticated() else None

    def staff():
        return role() in STAFF_ROLES

    def can_edit():
        return staff() and not app_state.is_guest() and (
            app_state.can_edit_sessions() or role() in ("Administrator", "Head Coach", "Coach"))

    def my_player_id(db):
        me = db.query(User).filter(User.user_id == app_state.user_id()).first()
        return me.player_id if me else None

    @render.ui
    def body():
        if not app_state.is_authenticated():
            return None
        if role() == "Player":
            return ui.div(ui.output_ui("flash"), ui.output_ui("player_view"), ui.output_ui("my_extras"))
        if not staff():
            return ui.p("You don't have access to this page.", class_="text-danger")
        tabs = TABS if can_edit() else VIEW_TABS
        return ui.div(ui.input_radio_buttons("bp_tab", None, tabs, selected="practice", inline=True),
                      ui.output_ui("flash"), ui.output_ui("tab_body"))

    @render.ui
    def flash():
        m = msg()
        if not m:
            return None
        return ui.p(m[1], class_="text-success" if m[0] else "text-danger")

    @render.ui
    def tab_body():
        req("bp_tab" in input)
        t = input.bp_tab()
        if t in ("practice", "pregame"):
            # Ryker: practice and pregame BP are separate (own sheets, own baselines).
            return ui.div(ui.div(ui.output_ui("scores_pickers"),
                                 ui.input_radio_buttons("bp_sub", None, {"summary": "Summary sheet", "scores": "Scores",
                                                                         **({"tags": "Tag situational rounds"} if can_edit() else {})},
                                                        selected="summary", inline=True),
                                 style="display:flex;gap:16px;align-items:flex-end;flex-wrap:wrap;"),
                          ui.output_ui("sub_body"))
        if t == "focus":
            return ui.div(ui.input_date("bp_focus_date", "BP date", value=date.today()), ui.output_ui("focus_table"))
        if t == "import":
            return ui.div(ui.output_ui("import_form"), ui.output_ui("import_check"), ui.output_ui("sessions_list"))
        if t == "swings":
            return ui.div(ui.output_ui("extra_form"), ui.input_date("bp_wl_date", "Workload as of", value=date.today()),
                          ui.output_ui("workload_table"))
        if t == "games":
            return ui.div(ui.output_ui("games_picker"), ui.output_ui("games_body"))
        if t == "groups":
            return ui.output_ui("groups_body")
        if t == "plane":
            return ui.div(ui.output_ui("plane_picker"), ui.output_ui("plane_body"))
        if t == "transfer":
            return ui.output_ui("transfer_body")
        return ui.output_ui("focus_library")

    # ------------------------------------------------------------------ scores
    @render.ui
    def scores_pickers():
        tick()
        db = get_session()
        try:
            pre = "bp_tab" in input and input.bp_tab() == "pregame"
            ss = (db.query(BPSession).filter(BPSession.is_pregame.is_(pre))
                  .order_by(BPSession.session_date.desc(), BPSession.bp_session_id.desc()).limit(60).all())
            pts = _pt_names(db)
            choices = {str(s.bp_session_id): _session_label(s, pts) for s in ss}
        finally:
            db.close()
        if not choices:
            kind = "pregame" if pre else "practice"
            return ui_helpers.empty_state(f"No {kind} BP sessions imported yet. Set focuses, then import the SmartPark BP file"
                                          + (" with 'Pregame BP' checked." if pre else "."))
        return ui.input_select("bp_session", "BP session", choices=choices)

    @render.ui
    def sub_body():
        req("bp_sub" in input)
        if input.bp_sub() == "summary":
            return ui.output_ui("summary_sheet")
        if input.bp_sub() == "tags":
            return ui.output_ui("tag_rounds")
        return ui.div(ui.output_ui("scores_board"), ui.output_ui("scores_detail"))

    @render.ui
    def summary_sheet():
        tick()
        req("bp_session" in input and input.bp_session())
        db = get_session()
        try:
            data = bp_report.session_summary(db, int(input.bp_session()))
        finally:
            db.close()
        if not data or not data["hitters"]:
            return ui.p("No matched hitters in this session.", class_="text-muted")
        return ui.div(_print_button(), ui.div(ui.HTML(render_coach(data)), style="padding:8px 0 24px;overflow-x:auto;"))

    @render.ui
    def scores_board():
        tick()
        req("bp_session" in input and input.bp_session())
        db = get_session()
        try:
            s, rows = bp_report.session_board(db, int(input.bp_session()))
        finally:
            db.close()
        if s is None or not rows:
            return ui.p("No matched hitters in this session.", class_="text-muted")
        table = [{"Hitter": r["name"], "Focus": r["focus"] or "—",
                  "Score": "—" if r["score"] is None else r["score"], "Balls": r["balls"],
                  "Hard-hit %": _fmt(r["hard"], "%"), "EV 90th": _fmt(r["ev90"], "mph"),
                  "Note": r["reason"] or ""} for r in rows]
        return ui.div(ui_helpers.render_dict_table(table),
                      ui.input_select("bp_hitter", "Hitter detail", choices={str(r["player_id"]): r["name"] for r in rows}))

    @render.ui
    def scores_detail():
        tick()
        req("bp_session" in input and input.bp_session() and "bp_hitter" in input and input.bp_hitter())
        sid, pid = int(input.bp_session()), int(input.bp_hitter())
        db = get_session()
        try:
            s = db.query(BPSession).filter(BPSession.bp_session_id == sid).first()
            days = bp_report._hitter_days(db, s.bp_type, player_id=pid) if s else {}
            if s is None or (sid, pid) not in days:
                return None
            r = bp_report.score_hitter_day(db, s, pid, days[(sid, pid)][1])
            p = db.query(Player).filter(Player.player_id == pid).first()
            hist = bp_report.player_history(db, pid)
            setting = _session_label(s, _pt_names(db))
        finally:
            db.close()
        return ui.div(ui.hr(), detail_view(r, f"{p.first_name} {p.last_name}", s.session_date, s.bp_type, setting),
                      _history_table(hist))

    def _history_table(hist):
        if len(hist) < 2:
            return None
        rows = [{"Date": f"{h['date']:%b %d}", "BP": bp.BP_TYPES.get(h["type"], h["type"]), "Focus": h["focus"] or "—",
                 "Score": "—" if h["score"] is None else h["score"], "Balls": h["balls"]} for h in reversed(hist)]
        return ui.div(ui.p(ui.strong("His BP days"), style="margin-top:12px;"), ui_helpers.render_dict_table(rows))

    # ------------------------------------------------------------------ set focus
    @render.ui
    def focus_table():
        tick()
        req("bp_focus_date" in input and input.bp_focus_date())
        d = input.bp_focus_date()
        db = get_session()
        try:
            hitters = _hitters(db)
            fs = _focuses(db)
            cur = {f.player_id: f for f in db.query(BPDailyFocus).filter(BPDailyFocus.focus_date == d).all()}
        finally:
            db.close()
        if not fs:
            return ui.p("No focuses yet -- run python3 -m migrations.migrate_bp_score.", class_="text-danger")
        choices = {"": "— none —", **{str(f.focus_id): f.focus_name for f in fs}}
        rows = []
        for h in hitters:
            c = cur.get(h.player_id)
            rows.append(ui.div(
                ui.div(f"{h.first_name} {h.last_name}", style="width:180px;padding-top:6px;font-weight:600;"),
                ui.input_select(f"fx_{h.player_id}", None, choices=choices, selected=str(c.focus_id) if c else "", width="220px"),
                ui.input_text(f"fn_{h.player_id}", None, value=(c.coach_note or "") if c else "", placeholder="Note (optional)", width="260px"),
                style="display:flex;gap:10px;align-items:flex-start;flex-wrap:wrap;"))
        return ui.div(ui.p(f"{len(hitters)} position players. Players see their focus on this page.", class_="text-muted small"),
                      *rows, ui.input_action_button("bp_save_focus", "Save focuses", class_="btn-primary"))

    @reactive.effect
    @reactive.event(input.bp_save_focus)
    def _save_focus():
        if not can_edit():
            return
        d = input.bp_focus_date()
        db = get_session()
        try:
            n = 0
            for h in _hitters(db):
                fid = input[f"fx_{h.player_id}"]() if f"fx_{h.player_id}" in input else ""
                note = (input[f"fn_{h.player_id}"]() if f"fn_{h.player_id}" in input else "").strip() or None
                row = db.query(BPDailyFocus).filter(BPDailyFocus.player_id == h.player_id, BPDailyFocus.focus_date == d).first()
                if not fid:
                    if row:
                        db.delete(row)
                    continue
                if row is None:
                    row = BPDailyFocus(player_id=h.player_id, focus_date=d)
                    db.add(row)
                row.focus_id, row.coach_note, row.set_by_user_id = int(fid), note, app_state.user_id()
                n += 1
            db.commit()
            msg.set((True, f"Saved {n} focuses for {d:%b %d}."))
        except Exception as e:  # noqa: BLE001
            db.rollback()
            msg.set((False, f"Couldn't save: {e}"))
        finally:
            db.close()
        bump()

    # ------------------------------------------------------------------ import
    def _file():
        k = f"bp_file_{upload_key()}"
        if k not in input or not input[k]():
            return None, None
        f = input[k]()[0]
        with open(f["datapath"], "rb") as fh:
            return fh.read(), f["name"]

    @render.ui
    def import_form():
        return ui.div(
            ui.input_file(f"bp_file_{upload_key()}", "SmartPark BP file (.csv)", accept=[".csv"]),
            ui.div(ui.input_date("bp_imp_date", "BP date", value=date.today()),
                   ui.input_radio_buttons("bp_imp_type", "BP type", bp.BP_TYPES, selected="Coach", inline=True),
                   ui.input_text("bp_imp_label", "Label (optional)", placeholder="e.g. Pre-game BP"),
                   style="display:flex;gap:16px;flex-wrap:wrap;"),
            ui.output_ui("machine_fields"),
            ui.input_checkbox("bp_imp_matchup", "Matchup BP (machine set to look like an opposing pitcher)", False),
            ui.output_ui("matchup_fields"),
            ui.input_checkbox("bp_imp_pre", "Pregame BP (link to that day's game)", False),
            ui.output_ui("pregame_fields"))

    @render.ui
    def matchup_fields():
        req("bp_imp_matchup" in input)
        if not input.bp_imp_matchup():
            return None
        db = get_session()
        try:
            ops = (db.query(OpponentPlayer).filter(OpponentPlayer.throws.in_(("R", "L")))
                   .order_by(OpponentPlayer.player_name).all())
            choices = {"": "— pick a pitcher —", **{str(o.opponent_player_id): f"{o.player_name} ({o.throws}HP)" + (f" · {o.team.team_name}" if getattr(o, "team", None) else "")
                                                    for o in ops}}
        finally:
            db.close()
        return ui.div(ui.input_select("bp_imp_opp", "Opposing pitcher", choices=choices, width="320px"), ui.output_ui("matchup_profile"))

    @render.ui
    def matchup_profile():
        req("bp_imp_opp" in input and input.bp_imp_opp())
        db = get_session()
        try:
            prof = bp_research.pitcher_profile(db, int(input.bp_imp_opp()))
        finally:
            db.close()
        return ui.p("Set the machine to: " + bp_research.profile_text(prof), class_="small")

    @render.ui
    def pregame_fields():
        req("bp_imp_pre" in input)
        if not input.bp_imp_pre():
            return None
        d = input.bp_imp_date()
        db = get_session()
        try:
            gs = (db.query(Game).filter(Game.game_date >= d - timedelta(days=1), Game.game_date <= d + timedelta(days=1),
                                        Game.status != "Cancelled").order_by(Game.game_date).all())
            choices = {str(g.game_id): f"{g.game_date:%b %d} vs {g.opponent_team.team_name if g.opponent_team else (g.opponent_name or 'Intrasquad')}"
                       for g in gs}
        finally:
            db.close()
        if not choices:
            return ui.p("No game in GBO on that date -- add it on Game Tracking first.", class_="text-danger small")
        return ui.div(ui.input_select("bp_imp_game", "Game", choices=choices),
                      ui.input_text("bp_imp_fp", "First pitch time", placeholder="e.g. 6:00 PM", width="140px"),
                      ui.p("First pitch time lets GBO work out how long before the game each hitter finished BP.",
                           class_="text-muted small"),
                      style="display:flex;gap:16px;flex-wrap:wrap;align-items:flex-end;")

    @render.ui
    def machine_fields():
        req("bp_imp_type" in input)
        if input.bp_imp_type() != "Machine":
            return None
        db = get_session()
        try:
            pts = {str(k): v for k, v in sorted(_pt_names(db).items(), key=lambda kv: kv[1])}
        finally:
            db.close()
        return ui.div(
            ui.input_select("bp_mc_pt", "Machine pitch type", choices={"": "— not set —", **pts}),
            ui.input_radio_buttons("bp_mc_hand", "Set to look like", {"R": "RHP", "L": "LHP"}, selected="R", inline=True),
            ui.input_text("bp_mc_speed", "Speed (mph, optional)", placeholder="e.g. 78", width="140px"),
            ui.p("Machine days compare a hitter to his days on the same setting once he has 3.", class_="text-muted small"),
            style="display:flex;gap:16px;flex-wrap:wrap;align-items:flex-end;")

    @render.ui
    def import_check():
        data, name = _file()
        if data is None:
            return ui.p("Export the day's BP from SmartPark as a CSV and upload it. "
                        "Pick the BP type so each hitter is only compared to the same kind of BP.", class_="text-muted small")
        db = get_session()
        try:
            info = bp_import.check_file(data)
            miss = bp_import.unmatched(db, info)
            roster = {str(p.player_id): f"{p.first_name} {p.last_name}" for p in _hitters(db)}
        except SmartParkError as e:
            return ui.p(str(e), class_="text-danger")
        finally:
            db.close()
        parts = [ui.p(f"{info['row_count']} swings · {len(info['batters'])} hitters · {info['has_ev']} with exit velo"
                      + (f" · file date {info['dates'][0]:%b %d, %Y}" if info["dates"] else ""), class_="text-success")]
        if info["unmapped"]:
            parts.append(ui.p("Columns not used: " + ", ".join(map(str, info["unmapped"])), class_="text-muted small"))
        if miss:
            parts.append(ui.p(ui.strong("Match these names to the roster (saved for next time):")))
            for i, (n, sid, c) in enumerate(miss):
                parts.append(ui.input_select(f"bp_link_{i}", f"{n} ({c} swings)", choices={"": "— skip —", **roster}))
        parts.append(ui.input_action_button("bp_do_import", "Import BP session", class_="btn-primary"))
        return ui.div(*parts)

    @reactive.effect
    @reactive.event(input.bp_do_import)
    def _do_import():
        if not can_edit():
            return
        data, name = _file()
        if data is None:
            return
        db = get_session()
        try:
            info = bp_import.check_file(data)
            links = {}
            for i, (n, sid, c) in enumerate(bp_import.unmatched(db, info)):
                v = input[f"bp_link_{i}"]() if f"bp_link_{i}" in input else ""
                if v:
                    for k in source_keys(n, sid):
                        links[k] = (n, int(v))
            mc = {}
            if input.bp_imp_type() == "Machine":
                pt = input.bp_mc_pt() if "bp_mc_pt" in input else ""
                sp_ = input.bp_mc_speed() if "bp_mc_speed" in input else None
                mc = {"machine_pitch_type_id": int(pt) if pt else None,
                      "machine_hand": input.bp_mc_hand() if "bp_mc_hand" in input else None,
                      "machine_speed": _num(sp_)}
            if "bp_imp_matchup" in input and input.bp_imp_matchup() and "bp_imp_opp" in input and input.bp_imp_opp():
                mc["matchup_opponent_player_id"] = int(input.bp_imp_opp())
            if "bp_imp_pre" in input and input.bp_imp_pre():
                g = input.bp_imp_game() if "bp_imp_game" in input else ""
                mc.update({"is_pregame": True, "game_id": int(g) if g else None,
                           "first_pitch_time": _time(input.bp_imp_fp() if "bp_imp_fp" in input else "")})
            s = bp_import.import_session(db, data, name, input.bp_imp_date(), input.bp_imp_type(),
                                         input.bp_imp_label(), app_state.user_id(), links, **mc)
            db.commit()
            msg.set((True, f"Imported {s.row_count} swings for {s.session_date:%b %d}." + (f" {s.warnings}" if s.warnings else "")))
            upload_key.set(upload_key() + 1)
        except SmartParkError as e:
            db.rollback()
            msg.set((False, str(e)))
        except Exception as e:  # noqa: BLE001
            db.rollback()
            msg.set((False, f"Import failed: {e}"))
        finally:
            db.close()
        bump()

    @render.ui
    def sessions_list():
        tick()
        db = get_session()
        try:
            ss = db.query(BPSession).order_by(BPSession.session_date.desc()).limit(20).all()
            pts = _pt_names(db)
            rows = [{"Session": _session_label(s, pts),
                     "Swings": s.row_count, "File": s.original_filename or ""} for s in ss]
            choices = {str(s.bp_session_id): _session_label(s, pts) for s in ss}
        finally:
            db.close()
        if not rows:
            return None
        return ui.div(ui.hr(), ui.p(ui.strong("Imported BP sessions")), ui_helpers.render_dict_table(rows),
                      ui.div(ui.input_select("bp_del_pick", None, choices=choices),
                             ui.input_action_button("bp_del", "Delete session", class_="btn-outline-danger btn-sm"),
                             style="display:flex;gap:10px;align-items:flex-start;"))

    @reactive.effect
    @reactive.event(input.bp_del)
    def _delete():
        if not can_edit() or "bp_del_pick" not in input or not input.bp_del_pick():
            return
        db = get_session()
        try:
            bp_import.delete_session(db, int(input.bp_del_pick()))
            db.commit()
            msg.set((True, "BP session deleted."))
        finally:
            db.close()
        bump()

    # ------------------------------------------------------------------ focus library
    @render.ui
    def focus_library():
        tick()
        db = get_session()
        try:
            fs = _focuses(db)
            rows = [{"Focus": f.focus_name, "Scored on": ", ".join(bp.METRICS[m["key"]][0] for m in f.metrics if m["key"] in bp.METRICS),
                     "Type": "Custom" if f.is_custom else "Built-in"} for f in fs]
        finally:
            db.close()
        parts = [ui_helpers.render_dict_table(rows, "No focuses yet -- run the migration.")]
        if can_edit():
            parts += [ui.hr(), ui.p(ui.strong("Build a custom focus")),
                      ui.input_text("bp_new_name", "Name", placeholder="e.g. Stay inside the ball"),
                      ui.input_text("bp_new_desc", "What it means (optional)"),
                      ui.input_checkbox_group("bp_new_metrics", "Score it on",
                                              {k: v[0] for k, v in bp.METRICS.items()}),
                      ui.input_action_button("bp_new_save", "Add focus", class_="btn-primary")]
        return ui.div(*parts)

    @reactive.effect
    @reactive.event(input.bp_new_save)
    def _new_focus():
        if not can_edit():
            return
        name = (input.bp_new_name() or "").strip()
        keys = list(input.bp_new_metrics() or [])
        if not name or not keys:
            msg.set((False, "Give the focus a name and at least one metric."))
            return
        db = get_session()
        try:
            if db.query(BPFocus).filter(BPFocus.focus_name == name).first():
                msg.set((False, f"A focus named '{name}' already exists."))
                return
            db.add(BPFocus(focus_name=name, description=(input.bp_new_desc() or "").strip() or None,
                           metrics=[{"key": k, "weight": 1} for k in keys], is_custom=True, active=True,
                           display_order=500, created_by_user_id=app_state.user_id()))
            db.commit()
            msg.set((True, f"Added focus '{name}'."))
        finally:
            db.close()
        bump()

    # ------------------------------------------------------------------ situational round tags
    @render.ui
    def tag_rounds():
        tick()
        req("bp_session" in input and input.bp_session())
        sid = int(input.bp_session())
        db = get_session()
        try:
            rounds = sorted({r for (r,) in db.query(BPSwing.round_no).filter(BPSwing.bp_session_id == sid,
                                                                             BPSwing.round_no.isnot(None)).distinct()})
            cur = {t.round_no: t.situation for t in db.query(BPRoundTag).filter(BPRoundTag.bp_session_id == sid).all()}
        finally:
            db.close()
        if not rounds:
            return ui.p("No rounds in this session.", class_="text-muted")
        choices = {"": "Regular round", **SITUATIONS}
        rows = [ui.div(ui.div(f"Round {r}", style="width:90px;padding-top:6px;font-weight:600;"),
                       ui.input_select(f"tag_{r}", None, choices=choices, selected=cur.get(r, ""), width="260px"),
                       style="display:flex;gap:10px;") for r in rounds]
        return ui.div(ui.p("Rounds are each hitter's trips into the cage, in order. Tag the situational ones and GBO "
                           "scores every swing in them.", class_="text-muted small"),
                      *rows, ui.input_action_button("bp_tag_save", "Save rounds", class_="btn-primary"))

    @reactive.effect
    @reactive.event(input.bp_tag_save)
    def _save_tags():
        if not can_edit() or "bp_session" not in input:
            return
        sid = int(input.bp_session())
        db = get_session()
        try:
            rounds = sorted({r for (r,) in db.query(BPSwing.round_no).filter(BPSwing.bp_session_id == sid,
                                                                             BPSwing.round_no.isnot(None)).distinct()})
            for r in rounds:
                v = input[f"tag_{r}"]() if f"tag_{r}" in input else ""
                t = db.query(BPRoundTag).filter(BPRoundTag.bp_session_id == sid, BPRoundTag.round_no == r).first()
                if not v:
                    if t:
                        db.delete(t)
                    continue
                if t is None:
                    db.add(BPRoundTag(bp_session_id=sid, round_no=r, situation=v))
                else:
                    t.situation = v
            db.commit()
            msg.set((True, "Situational rounds saved."))
        finally:
            db.close()
        bump()

    # ------------------------------------------------------------------ swing plane
    @render.ui
    def plane_picker():
        db = get_session()
        try:
            hs = {str(h.player_id): f"{h.first_name} {h.last_name}" for h in _hitters(db)}
        finally:
            db.close()
        return ui.input_select("bp_pl_pid", "Hitter", choices=hs)

    @render.ui
    def plane_body():
        tick()
        req("bp_pl_pid" in input and input.bp_pl_pid())
        db = get_session()
        try:
            pl = bp_research.bp_swing_plane(db, int(input.bp_pl_pid()))
        finally:
            db.close()
        return plane_view(pl)

    # ------------------------------------------------------------------ transfer (staff research only)
    @render.ui
    def transfer_body():
        tick()
        if not staff():
            return None
        db = get_session()
        try:
            hs = _hitters(db)
            t = bp_research.transfer(db, [h.player_id for h in hs])
            names = {h.player_id: f"{h.first_name} {h.last_name}" for h in hs}
        finally:
            db.close()
        if not t["hitters"]:
            return ui_helpers.empty_state("No BP swings yet.")
        rows = []
        for r in t["hitters"]:
            row = {"Hitter": names.get(r["player_id"], ""), "BP balls": r["bp_balls"], "Game balls": r["game_balls"]}
            for k in ("hard_hit_pct", "avg_ev", "sweet_spot_pct"):
                lab, unit = bp.METRICS[k][0].split(" (")[0], bp.METRICS[k][1]
                row[f"{lab} BP"] = _fmt(r["bp"].get(k), unit)
                row[f"{lab} game"] = _fmt(r["game"].get(k), unit) if r["game"] else "—"
                g = r["gap"].get(k)
                row[f"{lab} gap"] = "—" if g is None else (f"{g:+.0f}" if unit == "%" else f"{g:+.1f}")
            rows.append(row)
        preds = [{"BP number": p["label"], "Hitters": p["n"],
                  "Lines up with game wOBA (r)": "—" if p["r_woba"] is None else f"{p['r_woba']:+.2f}",
                  "Lines up with game hard-hit % (r)": "—" if p["r_hard"] is None else f"{p['r_hard']:+.2f}"} for p in t["predictors"]]
        return ui.div(
            ui.p("Staff-only research view -- hitters don't see this.", class_="text-muted small"),
            ui.p(ui.strong("BP vs games, by hitter")), ui_helpers.render_dict_table(rows),
            ui.p(f"Gap = game minus BP. Game numbers need {bp_research.MIN_GAME_BALLS}+ SmartPark batted balls (home games). "
                 "A big negative gap usually points to approach or timing against live pitching, not the swing itself.",
                 class_="text-muted small"),
            ui.p(ui.strong("Which BP number tracks game results?"), style="margin-top:12px;"),
            ui_helpers.render_dict_table(preds),
            ui.p(f"r = correlation across hitters (-1 to +1; closer to 1 = BP number goes with better games). Needs "
                 f"{bp_research.MIN_HITTERS}+ hitters with enough game balls ({t['usable']} so far). A research read, not a grade.",
                 class_="text-muted small"))

    # ------------------------------------------------------------------ swings & workload
    @render.ui
    def extra_form():
        if not can_edit():
            return ui.p("Swings = SmartPark BP swings + extra swings (tee, flips, cage) a coach or player logs.", class_="text-muted small")
        db = get_session()
        try:
            hs = {str(h.player_id): f"{h.first_name} {h.last_name}" for h in _hitters(db)}
        finally:
            db.close()
        return ui.div(ui.p(ui.strong("Log swings SmartPark can't see"), class_="mb-1"), extra_swings_form("bp_x", hs),
                      ui.hr())

    def _save_extra(prefix, pid):
        n = _num(input[f"{prefix}_n"]())
        if pid is None or n is None or n <= 0:
            msg.set((False, "Enter a swing count."))
            return
        db = get_session()
        try:
            db.add(BPExtraSwings(player_id=pid, swing_date=input[f"{prefix}_date"](), kind=input[f"{prefix}_kind"](),
                                 swings=int(n), is_pregame=bool(input[f"{prefix}_pre"]()), entered_by_user_id=app_state.user_id()))
            db.commit()
            msg.set((True, f"Added {int(n)} swings."))
        finally:
            db.close()
        bump()

    @reactive.effect
    @reactive.event(input.bp_x_save)
    def _staff_extra():
        if can_edit() and "bp_x_pid" in input and input.bp_x_pid():
            _save_extra("bp_x", int(input.bp_x_pid()))

    @render.ui
    def workload_table():
        tick()
        req("bp_wl_date" in input and input.bp_wl_date())
        db = get_session()
        try:
            rows = _workload_rows(db, _hitters(db), input.bp_wl_date())
        finally:
            db.close()
        return ui.div(ui_helpers.render_dict_table(rows, "No swings logged in the last 28 days."),
                      ui.p(f"7-day vs normal = his last 7 days of swings / his 28-day weekly average. Flags at "
                           f"{RATIO_HIGH} and above or {RATIO_LOW} and below.", class_="text-muted small"))

    # ------------------------------------------------------------------ BP vs games
    @render.ui
    def games_picker():
        tick()
        db = get_session()
        try:
            hs = {str(h.player_id): f"{h.first_name} {h.last_name}" for h in _hitters(db)}
        finally:
            db.close()
        return ui.input_select("bp_g_pid", "Hitter", choices=hs)

    @render.ui
    def games_body():
        tick()
        req("bp_g_pid" in input and input.bp_g_pid())
        pid = int(input.bp_g_pid())
        db = get_session()
        try:
            a = bp_game.hitter_analysis(db, pid)
            p = db.query(Player).filter(Player.player_id == pid).first()
            name = f"{p.first_name} {p.last_name}" if p else ""
        finally:
            db.close()
        return games_view(a, name)

    # ------------------------------------------------------------------ BP groups
    @render.ui
    def groups_body():
        tick()
        db = get_session()
        try:
            gs = db.query(BPGroup).filter(BPGroup.active.is_(True)).order_by(BPGroup.hit_order, BPGroup.group_name).all()
            mem = {m.player_id: m.bp_group_id for m in db.query(BPGroupMember).all()}
            hitters = _hitters(db)
        finally:
            db.close()
        gchoices = {"": "— none —", **{str(g.bp_group_id): f"{g.hit_order}. {g.group_name}" for g in gs}}
        parts = [ui.p("Set at the start of the season. Each BP swing keeps the group the hitter was in that day, "
                      "so moving a hitter later doesn't change past BP.", class_="text-muted small"),
                 ui.div(ui.input_text("bp_grp_name", "New group", placeholder="e.g. Group 1"),
                        ui.input_text("bp_grp_order", "Hits", placeholder="1 = first", width="100px"),
                        ui.input_action_button("bp_grp_add", "Add group", class_="btn-sm"),
                        style="display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap;")]
        if gs:
            parts.append(ui.p(ui.strong("Hitters"), style="margin-top:12px;"))
            for h in hitters:
                parts.append(ui.div(ui.div(f"{h.first_name} {h.last_name}", style="width:180px;padding-top:6px;font-weight:600;"),
                                    ui.input_select(f"gm_{h.player_id}", None, choices=gchoices,
                                                    selected=str(mem.get(h.player_id, "")), width="220px"),
                                    style="display:flex;gap:10px;"))
            parts.append(ui.input_action_button("bp_grp_save", "Save groups", class_="btn-primary"))
        return ui.div(*parts)

    @reactive.effect
    @reactive.event(input.bp_grp_add)
    def _add_group():
        if not can_edit():
            return
        name = (input.bp_grp_name() or "").strip()
        order = _num(input.bp_grp_order())
        if not name:
            msg.set((False, "Give the group a name."))
            return
        db = get_session()
        try:
            if db.query(BPGroup).filter(BPGroup.group_name == name).first():
                msg.set((False, f"There's already a group named '{name}'."))
                return
            db.add(BPGroup(group_name=name, hit_order=int(order) if order else 1))
            db.commit()
            msg.set((True, f"Added {name}."))
        finally:
            db.close()
        bump()

    @reactive.effect
    @reactive.event(input.bp_grp_save)
    def _save_groups():
        if not can_edit():
            return
        db = get_session()
        try:
            for h in _hitters(db):
                k = f"gm_{h.player_id}"
                if k not in input:
                    continue
                v = input[k]()
                m = db.query(BPGroupMember).filter(BPGroupMember.player_id == h.player_id).first()
                if not v:
                    if m:
                        db.delete(m)
                    continue
                if m is None:
                    m = BPGroupMember(player_id=h.player_id, bp_group_id=int(v))
                    db.add(m)
                m.bp_group_id, m.updated_at = int(v), datetime.utcnow()
            db.commit()
            msg.set((True, "Groups saved."))
        finally:
            db.close()
        bump()

    # ------------------------------------------------------------------ player view
    @render.ui
    def player_view():
        tick()
        db = get_session()
        try:
            pid = my_player_id(db)
            if pid is None:
                return ui.p("Your login isn't linked to a player.", class_="text-muted")
            upcoming = (db.query(BPDailyFocus).filter(BPDailyFocus.player_id == pid, BPDailyFocus.focus_date >= date.today())
                        .order_by(BPDailyFocus.focus_date).first())
            up = (upcoming.focus_date, upcoming.focus.focus_name, upcoming.coach_note, upcoming.focus.description) if upcoming else None
            hist = bp_report.player_history(db, pid)
        finally:
            db.close()
        parts = []
        if up:
            parts.append(ui_helpers.card(ui.h4(up[1], style="margin:0;"), ui.p(up[3] or "", class_="text-muted"),
                                         ui.p(up[2]) if up[2] else None,
                                         title=f"Your BP focus · {up[0]:%a %b %d}"))
        if not hist:
            parts.append(ui_helpers.empty_state("No BP sessions for you yet."))
            return ui.div(*parts)
        parts += [ui.input_radio_buttons("bp_my_kind", None, {"practice": "Practice BP", "pregame": "Pregame BP"},
                                         selected="practice", inline=True), ui.output_ui("my_days")]
        return ui.div(*parts)

    @render.ui
    def my_days():
        tick()
        req("bp_my_kind" in input)
        pre = input.bp_my_kind() == "pregame"
        db = get_session()
        try:
            pid = my_player_id(db)
            hist = [h for h in bp_report.player_history(db, pid) if h["pregame"] == pre] if pid else []
        finally:
            db.close()
        if not hist:
            return ui_helpers.empty_state(f"No {'pregame' if pre else 'practice'} BP for you yet.")
        choices = {f"{h['session_id']}": f"{h['date']:%b %d} · {bp.BP_TYPES.get(h['type'], h['type'])}"
                                         + (f" · {h['score']}" if h["score"] is not None else "") for h in reversed(hist)}
        return ui.div(_history_table(hist), ui.input_select("bp_my_day", "Look at a day", choices=choices), ui.output_ui("my_day"))

    @render.ui
    def my_extras():
        """Player: log his own tee / flips / cage swings, see his workload and BP vs games."""
        tick()
        db = get_session()
        try:
            pid = my_player_id(db)
            if pid is None:
                return None
            me = db.query(Player).filter(Player.player_id == pid).first()
            wl = _workload_rows(db, [me], date.today()) if me else []
            a = bp_game.hitter_analysis(db, pid)
            pl = bp_research.bp_swing_plane(db, pid)
        finally:
            db.close()
        return ui.div(ui.hr(), ui.p(ui.strong("Log swings SmartPark didn't see (tee, flips, cage)")), extra_swings_form("bp_my"),
                      ui.p(ui.strong("My swing plane"), style="margin-top:12px;"), plane_view(pl),
                      ui.p(ui.strong("My swing workload"), style="margin-top:12px;"),
                      ui_helpers.render_dict_table(wl, "No swings logged in the last 28 days."),
                      ui.p(ui.strong("My pregame BP vs my games"), style="margin-top:12px;"),
                      games_view(a, "you"))

    @reactive.effect
    @reactive.event(input.bp_my_save)
    def _my_extra():
        if role() != "Player":
            return
        db = get_session()
        try:
            pid = my_player_id(db)
        finally:
            db.close()
        _save_extra("bp_my", pid)

    @render.ui
    def my_day():
        req("bp_my_day" in input and input.bp_my_day())
        db = get_session()
        try:
            pid = my_player_id(db)
            hist = {str(h["session_id"]): h for h in bp_report.player_history(db, pid)} if pid else {}
            me = db.query(Player).filter(Player.player_id == pid).first() if pid else None
        finally:
            db.close()
        h = hist.get(input.bp_my_day())
        if h is None or me is None:
            return None
        db = get_session()
        try:
            data = bp_report.session_summary(db, h["session_id"], only_player_id=me.player_id)
        finally:
            db.close()
        if not data or not data["hitters"]:
            return None
        # Ryker: a player sees only his own page -- no teammates, no coach flags.
        return ui.div(_print_button(), ui.div(ui.HTML(render_player(data)), style="padding:8px 0 24px;overflow-x:auto;"))
