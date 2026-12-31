"""
GBO -- Advance Scouting page (Oct 2026). See analytics/advance_scouting.py
for where the numbers come from and visualizations/advance_report_sheet.py
for the layout.

Staff: pick an opponent, open or create a report for a series, set each
of their pitchers' expected role, write scouting notes per pitcher
(saved on the opponent's roster so they carry over), edit the auto-
drafted series plan, and publish. Players: read-only list of published
reports -- hitters see the opposing pitchers (the report), pitchers see the
opposing hitters (hitter breakdown), two-way players pick either
(Dec 20 2026, Ryker).
"""

from datetime import date

from shiny import module, ui, render, reactive, req
from sqlalchemy.orm import joinedload

from database import get_session
from models import OpponentTeam, OpponentPlayer, AdvanceReport, Player
from analytics import advance_scouting as adv
from analytics import hitter_scouting, catcher_pop
from visualizations.hitter_scouting_sheet import render as render_hitter_breakdown, render_psu as render_psu_hitters
from visualizations.advance_report_sheet import render_sheet, render_card, render_self_scout, render_series_check

import deep_link
import ui_helpers

STAFF_ROLES = ("Administrator", "Head Coach", "Coach", "Sports Scientist", "Data Analyst", "Video Coordinator")
EDIT_ROLES = ("Administrator", "Head Coach", "Coach", "Data Analyst", "Video Coordinator")
NEW = "__new__"

PRINT_JS = """
(function(){var el=document.querySelector('.gbo-adv, .gbo-opr');if(!el){return;}
var w=window.open('','_blank');if(!w){alert('Allow pop-ups for this site to print the report.');return;}
w.document.write('<!doctype html><html><head><meta charset="utf-8"><title>Advance Report</title><style>@page{size:letter landscape;margin:.35in} body{margin:0;background:#fff}</style></head><body>'+el.outerHTML+'</body></html>');
w.document.close();w.focus();setTimeout(function(){w.print();},300);})();
"""


@module.ui
def advance_scouting_ui():
    return ui.div(
        ui_helpers.page_header("Advance Scouting", "Their staff from our own charting, plus your notes and a series plan.",
                               actions=ui_helpers.how_to_link("approach_panel", "How to read the approach panel")),
        ui.output_ui("view_picker"),
        ui.div(
            ui.output_ui("pickers"),
            ui.tags.button("Print / save as PDF", type="button", class_="btn btn-primary btn-sm", onclick=PRINT_JS,
                           style="align-self:flex-end;margin-bottom:16px;"),
            style="display:flex;gap:16px;flex-wrap:wrap;align-items:flex-start;",
        ),
        ui.output_ui("editor"),
        ui.output_ui("sheet"),
    )


@module.server
def advance_scouting_server(input, output, session, app_state):
    tick = reactive.Value(0)
    selected_report = reactive.Value(None)
    # Dec 2026: the coach Dashboard's "Scouting report" button opens this
    # page on the next opponent (Report view).
    _dl = deep_link.Pending(app_state, "Advance Scouting", on_arrive=lambda p: [
        ui.update_radio_buttons("adv_view", selected="report"),
        ui.update_select("adv_team", selected=str(p["team_id"])) if "team_id" in p else None])

    def _role():
        return app_state.role_name() if app_state.is_authenticated() else None

    def _staff():
        return _role() in STAFF_ROLES

    def _can_edit():
        return _role() in EDIT_ROLES

    # Dec 2026, Ryker: "Hitter breakdown" -- their hitters page by page (timing from fouls,
    # where we pitched them, chase after the pitch before, is the plan working) + their catchers' pop times.
    # Dec 9 2026: "Our hitters" -- the same hitter breakdown on PSU hitters (January intrasquads).
    VIEWS = {"report": "Report", "hitters": "Hitter breakdown", "card": "Dugout card", "check": "Post-series check",
             "self": "Self-scout", "psu_hitters": "Our hitters"}

    # Dec 20 2026, Ryker: what a player may open -- hitting side = the report
    # (their pitchers), pitching side = the hitter breakdown (their hitters).
    PLAYER_VIEWS = {"pitching": ("hitters", "Their hitters"), "hitting": ("report", "Their pitchers")}

    @reactive.calc
    def _player_views():
        if _role() != "Player":
            return {}
        from models import User
        from analytics import player_dashboard as pdash
        db = get_session()
        try:
            me = db.query(User).filter(User.user_id == app_state.user_id()).first()
            p = db.query(Player).filter(Player.player_id == me.player_id).first() if me and me.player_id else None
            sides = pdash.sides(db, p) if p else ["hitting"]
        finally:
            db.close()
        return dict(PLAYER_VIEWS[s] for s in sides)

    def _view():
        if not _staff():
            pv = _player_views()
            if not pv:
                return "report"
            v = input.adv_view() if "adv_view" in input else None
            return v if v in pv else next(iter(pv))
        return input.adv_view() if "adv_view" in input else "report"

    @render.ui
    def view_picker():
        # Oct 2026: dugout card, post-series check and self-scout are staff views.
        if not _staff():
            pv = _player_views()
            if len(pv) < 2:
                return None
            return ui.input_radio_buttons("adv_view", None, pv, selected=next(iter(pv)), inline=True)
        return ui.input_radio_buttons("adv_view", None, VIEWS, selected="report", inline=True)

    @render.ui
    def pickers():
        if not app_state.is_authenticated():
            return None
        tick()
        if _view() == "psu_hitters":
            db = get_session()
            try:
                hs_list = hitter_scouting.psu_hitters(db)
            finally:
                db.close()
            if not hs_list:
                return ui_helpers.empty_state("No charted plate appearances for our hitters yet.")
            ch = {str(h["id"]): f'{h["name"]} ({h["pa"]} PA)' for h in hs_list}
            ch["__all__"] = "All our hitters (two pages each)"
            return ui.input_select("adv_psu_hitter", "Our hitter", ch)
        if _view() == "self":
            db = get_session()
            try:
                ps = (db.query(Player).filter(Player.is_pitcher.is_(True), Player.active.is_(True))
                      .order_by(Player.last_name, Player.first_name).all())
            finally:
                db.close()
            if not ps:
                return ui_helpers.empty_state("No active pitchers on the roster.")
            return ui.input_select("adv_self_pid", "Our pitcher", {str(p.player_id): f"{p.first_name} {p.last_name}" for p in ps})
        db = get_session()
        try:
            try:
                if _staff():
                    teams = db.query(OpponentTeam).order_by(OpponentTeam.team_name).all()
                    if not teams:
                        return ui_helpers.empty_state("Add opponent teams on the Opponent Teams page first.")
                    team_ids = [str(t.team_id) for t in teams]
                    team_sel = (_dl.take("team_id", team_ids)
                                or (input.adv_team() if "adv_team" in input else team_ids[0]))
                    reps = (db.query(AdvanceReport).filter(AdvanceReport.opponent_team_id == int(team_sel))
                            .order_by(AdvanceReport.updated_at.desc()).all())
                    rchoices = {str(r.report_id): r.title + ("" if r.published else " (draft)") for r in reps}
                    if _can_edit():
                        rchoices[NEW] = "+ New report"
                    cur = input.adv_report() if "adv_report" in input and input.adv_report() in rchoices else next(iter(rchoices), NEW)
                    if selected_report() and str(selected_report()) in rchoices:
                        cur = str(selected_report())
                    return ui.div(
                        ui.input_select("adv_team", "Opponent", {str(t.team_id): t.team_name for t in teams}, selected=team_sel),
                        ui.input_select("adv_report", "Report", rchoices, selected=cur) if rchoices else ui.p("No reports yet.", class_="text-muted"),
                        style="display:flex;gap:16px;flex-wrap:wrap;",
                    )
                reps = (db.query(AdvanceReport).options(joinedload(AdvanceReport.opponent_team))
                        .filter(AdvanceReport.published.is_(True)).order_by(AdvanceReport.updated_at.desc()).all())
            except Exception:
                db.rollback()
                return ui.p("Advance Scouting isn't set up yet -- run migrations.migrate_advance_reports.", class_="text-muted")
            if not reps:
                return ui_helpers.empty_state("No scouting reports have been published yet.")
            return ui.input_select("adv_report", "Report", {str(r.report_id): f"{r.title} ({r.opponent_team.team_name})" for r in reps})
        finally:
            db.close()

    def _report_id():
        req("adv_report" in input)
        v = input.adv_report()
        req(v and v != NEW)
        return int(v)

    @render.ui
    def editor():
        if not _can_edit() or _view() != "report":
            return None
        req("adv_team" in input and "adv_report" in input)
        team_id = int(input.adv_team())
        tick()
        db = get_session()
        try:
            if input.adv_report() == NEW:
                team = db.query(OpponentTeam).filter(OpponentTeam.team_id == team_id).first()
                return ui_helpers.card(
                    ui.layout_columns(
                        ui.input_text("adv_new_title", "Title", value=f"vs {team.team_name}" if team else ""),
                        ui.input_date("adv_new_date", "Series starts", value=date.today()),
                        col_widths=[8, 4],
                    ),
                    ui.input_action_button("adv_create", "Create report", class_="btn-sm btn-primary"),
                    title="New advance report",
                )
            rep_row = db.query(AdvanceReport).filter(AdvanceReport.report_id == _report_id()).first()
            if rep_row is None:
                return None
            lines = rep_row.lines or {}
            data = adv.build(db, team_id, rep_row.roles or {}, lines)
            hitters = adv.build_hitters(db, team_id, lines)
            prow = []
            for p in data["pitchers"]:
                seen = f'{p["profile"]["n"]} pitches seen' if p["profile"] else "not seen yet"
                prow.append(ui.div(
                    ui.div(ui.strong(p["name"]), ui.span(f' {p["hand"] or "?"}HP · {seen}', class_="text-muted small"),
                           style="min-width:220px;"),
                    ui.input_select(f"role_{p['id']}", None, {r: (r or "Role") for r in adv.ROLES}, selected=p["role"], width="140px"),
                    ui.div(
                        ui.input_text(f"pline_{p['id']}", None, value=p["line"] or "", width="100%",
                                      placeholder="One-line plan for our hitters (auto-drafted once we've seen him)"),
                        ui.input_text_area(f"pnote_{p['id']}", None, value=p["notes"] or "", rows=1, width="100%",
                                           placeholder="Scouting notes (velo, tells, holds runners...) -- saved to his roster entry"),
                        style="flex:1;min-width:0;",
                    ),
                    style="display:flex;gap:10px;align-items:flex-start;border-bottom:1px solid rgba(255,255,255,.08);padding:6px 0;",
                ))
            hrow = []
            for h in hitters:
                pr = h["profile"]
                hrow.append(ui.div(
                    ui.div(ui.strong(h["name"]), ui.span(f' bats {h["bats"] or "?"} · {pr["pa"]} PA', class_="text-muted small"),
                           style="min-width:220px;"),
                    ui.input_text(f"hline_{h['id']}", None, value=h["line"] or "", width="100%",
                                  placeholder="Small sample -- write your own plan" if h["small"] else "Get him out with..."),
                    style="display:flex;gap:10px;align-items:center;border-bottom:1px solid rgba(255,255,255,.08);padding:4px 0;",
                ))
            plan = rep_row.plan_text if rep_row.plan_text else adv.draft_series_plan(data)
            return ui_helpers.card(
                ui.layout_columns(
                    ui.input_text("adv_title", "Title", value=rep_row.title),
                    ui.input_date("adv_date", "Series starts", value=rep_row.series_date),
                    ui.input_switch("adv_published", "Published (players can see it)", value=bool(rep_row.published)),
                    col_widths=[6, 3, 3],
                ),
                ui.p(ui.strong("Their pitchers"), class_="mb-1 mt-2"),
                *(prow or [ui.p("No pitchers on their roster yet -- add them on Opponent Teams, or they'll appear as we chart them.",
                               class_="text-muted small")]),
                ui.p(ui.strong("Their hitters"), " ", ui.span("one-line plan for our pitchers", class_="text-muted small"),
                     class_="mb-1 mt-3"),
                *(hrow or [ui.p("None of their hitters charted yet -- they appear once we've pitched to them.",
                               class_="text-muted small")]),
                ui.p(ui.strong("Series plan"), class_="mb-1 mt-3"),
                ui.input_text_area("adv_plan", None, value=plan, rows=6, width="100%"),
                ui.div(
                    ui.input_action_button("adv_save", "Save", class_="btn-sm btn-primary"),
                    ui.input_action_button("adv_redraft", "Redraft plan from the numbers", class_="btn-sm btn-outline-light",
                                           style="margin-left:8px;"),
                ),
                ui.p("The plan is drafted from the numbers and the roles you set (starters first) -- edit it before publishing. "
                     "Roles only change the report after Save.", class_="text-muted small", style="margin-top:6px;"),
                title="Edit report",
            )
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.adv_create)
    def _create():
        if not _can_edit():
            return
        db = get_session()
        try:
            team_id = int(input.adv_team())
            data = adv.build(db, team_id, {})
            r = AdvanceReport(opponent_team_id=team_id, title=(input.adv_new_title() or "Advance report").strip(),
                              series_date=input.adv_new_date(), roles={}, plan_text=adv.draft_series_plan(data),
                              published=False, created_by_user_id=app_state.user_id())
            db.add(r)
            db.commit()
            selected_report.set(r.report_id)
            ui.notification_show("Report created -- set roles, edit the plan, then publish.", type="message", duration=6)
        except Exception as e:
            db.rollback()
            ui.notification_show(f"Couldn't create -- has migrate_advance_reports been run? ({e})", type="error", duration=10)
        finally:
            db.close()
        tick.set(tick() + 1)

    @reactive.effect
    @reactive.event(input.adv_save)
    def _save():
        if not _can_edit():
            return
        db = get_session()
        try:
            r = db.query(AdvanceReport).filter(AdvanceReport.report_id == _report_id()).first()
            if r is None:
                return
            roster = db.query(OpponentPlayer).filter(OpponentPlayer.team_id == r.opponent_team_id).all()
            roles = {}
            lines = dict(r.lines or {})
            # Auto drafts, so a line left as drafted isn't frozen as custom.
            auto = {f"p:{p['id']}": p.get("auto_line") for p in adv.build(db, r.opponent_team_id, r.roles or {}, {}).get("pitchers", [])}
            auto.update({f"h:{h['id']}": h.get("auto_line") for h in adv.build_hitters(db, r.opponent_team_id, {})})
            for op in roster:
                oid = op.opponent_player_id
                rid, nid = f"role_{oid}", f"pnote_{oid}"
                if rid in input and input[rid]():
                    roles[str(oid)] = input[rid]()
                if nid in input:
                    op.notes = (input[nid]() or "").strip() or None
                # One-line plans: kept only when the coach changed the draft,
                # so an untouched line keeps updating with new games.
                for kind, key in (("p", f"pline_{oid}"), ("h", f"hline_{oid}")):
                    if key in input:
                        val = (input[key]() or "").strip()
                        lines.pop(f"{kind}:{oid}", None)
                        if val and val != (auto.get(f"{kind}:{oid}") or "").strip():
                            lines[f"{kind}:{oid}"] = val
            r.lines = lines
            r.roles = roles
            r.title = (input.adv_title() or r.title).strip()
            r.series_date = input.adv_date()
            r.plan_text = input.adv_plan()
            r.published = bool(input.adv_published())
            db.commit()
            selected_report.set(r.report_id)
            ui.notification_show("Saved." + (" Players can see it." if r.published else " (Draft -- not visible to players.)"),
                                 type="message", duration=5)
        except Exception as e:
            db.rollback()
            ui.notification_show(f"Couldn't save ({e})", type="error", duration=10)
        finally:
            db.close()
        tick.set(tick() + 1)

    @reactive.effect
    @reactive.event(input.adv_redraft)
    def _redraft():
        if not _can_edit():
            return
        db = get_session()
        try:
            r = db.query(AdvanceReport).filter(AdvanceReport.report_id == _report_id()).first()
            if r is None:
                return
            roles = {}
            for op in db.query(OpponentPlayer).filter(OpponentPlayer.team_id == r.opponent_team_id).all():
                rid = f"role_{op.opponent_player_id}"
                if rid in input and input[rid]():
                    roles[op.opponent_player_id] = input[rid]()
            ui.update_text_area("adv_plan", value=adv.draft_series_plan(adv.build(db, r.opponent_team_id, roles)))
        finally:
            db.close()

    @render.ui
    def sheet():
        if not (_staff() or _role() == "Player"):
            return None
        view = _view()
        if view == "psu_hitters":
            req("adv_psu_hitter" in input and input.adv_psu_hitter())
            db = get_session()
            try:
                sel = input.adv_psu_hitter()
                ids = [h["id"] for h in hitter_scouting.psu_hitters(db)] if sel == "__all__" else [int(sel)]
                data = hitter_scouting.build_psu(db, ids, expected=_staff())
            finally:
                db.close()
            if not data["hitters"]:
                return ui_helpers.empty_state("No charted pitches for him yet.")
            return ui.div(ui.HTML(render_psu_hitters(data)), style="padding:8px 0 24px;overflow-x:auto;")
        if view == "self":
            req("adv_self_pid" in input)
            db = get_session()
            try:
                ss = adv.self_scout(db, int(input.adv_self_pid()))
            finally:
                db.close()
            if ss is None or ss["profile"]["n"] < adv.MIN_PLAN_PITCHES:
                return ui_helpers.empty_state("Not enough charted pitches for him yet.")
            return ui.div(ui.HTML(render_self_scout(ss)), style="padding:8px 0 24px;overflow-x:auto;")
        rid = _report_id()
        tick()
        db = get_session()
        try:
            r = db.query(AdvanceReport).filter(AdvanceReport.report_id == rid).first()
            if r is None or (not _staff() and not r.published):
                return None
            lines = r.lines or {}
            if view == "check":
                if not _staff():
                    return None
                html = render_series_check(adv.series_check(db, r.opponent_team_id, r.series_date, lines))
                return ui.div(ui.HTML(html), style="padding:8px 0 24px;overflow-x:auto;")
            if view == "hitters":
                if not _staff() and "hitters" not in _player_views():
                    return None
                shown = adv.build_hitters(db, r.opponent_team_id, lines)
                data = hitter_scouting.build(db, r.opponent_team_id, {h["id"]: h["line"] for h in shown}, r.series_date,
                                             expected=_staff())
                if not data["hitters"]:
                    return ui_helpers.empty_state("No pitches charted against their hitters yet.")
                try:
                    catchers = catcher_pop.team_catchers(db, r.opponent_team_id)
                except Exception:
                    db.rollback()   # table not created yet -- run migrations.migrate_catcher_throws
                    catchers = []
                team = db.query(OpponentTeam).filter(OpponentTeam.team_id == r.opponent_team_id).first()
                # Dec 20 2026 (Ryker): their runners' extra bases taken, vs all of D2 and vs PSU.
                try:
                    from analytics import xbt_stats
                    import xbt_display
                    xbt_html = xbt_display.scouting_block(xbt_stats.scouting_team_line(db, team.team_name)) if team else ""
                except Exception:
                    db.rollback(); xbt_html = ""
                # Dec 31 2026 (Ryker): stealing (their runners, and running on them) and their catchers' stance.
                # Staff only: this page can be published to our pitchers.
                if _staff() and team:
                    from analytics import catcher_stance, steal_rv
                    import catcher_stance_display, steal_rv_display
                    for block in (lambda: steal_rv_display.scouting_block(steal_rv.scouting(db, team.team_name)),
                                  lambda: catcher_stance_display.scouting_block(catcher_stance.opponent_catchers(db, r.opponent_team_id))):
                        try:
                            xbt_html = block() + xbt_html
                        except Exception:
                            db.rollback()
                html = render_hitter_breakdown(data, catchers, team.team_name if team else "", xbt_html)
                return ui.div(ui.HTML(html), style="padding:8px 0 24px;overflow-x:auto;")
            data = adv.build(db, r.opponent_team_id, r.roles or {}, lines)
            # Their-hitter pages are for our pitchers/staff; hitters reading a
            # published report see their pitchers only.
            hitters = adv.build_hitters(db, r.opponent_team_id, lines) if _staff() else None
            if view == "card":
                return ui.div(ui.HTML(render_card(data, r, hitters)), style="padding:8px 0 24px;overflow-x:auto;")
            return ui.div(ui.HTML(render_sheet(data, r, hitters=hitters)), style="padding:8px 0 24px;overflow-x:auto;")
        finally:
            db.close()
