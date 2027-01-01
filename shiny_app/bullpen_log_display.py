"""
GBO -- log a bullpen pitch by pitch (Jan 2027). Shared by Bullpen Tracking
(staff) and My Bullpens (a pitcher logging his own).

register_bullpen_log(...) is called once from a page's @module.server and
returns {"entry", "log", "summary"}: fragments for that page. Rules and
saving live in services/bullpen_log.py.

The entry form only redraws when the bullpen changes, so the pitch type
stays put and nothing half-typed is lost after a save. Buttons send their
value with Shiny.setInputValue, so there's one handler per kind of button.
"""

import json
import time

from shiny import reactive, render, ui
from shinywidgets import output_widget, render_plotly
from sqlalchemy.orm import joinedload

import click_widgets
import strike_zone
import ui_helpers
from database import get_session
from models import BullpenSession, CommandPitch
from services import bullpen_log as blog, bullpen_report

# theme.py turns any block with several inputs into a 2-column grid; this form
# sets its own layout so the grid and score buttons get the full width.
CSS = """
.gbo-bl-form { display:block !important; max-width:440px; }
.gbo-bl-two { display:flex !important; gap:10px; }
.gbo-bl-two > * { flex:1 1 0; min-width:0; }
.gbo-bl-grid { display:grid; grid-template-columns:repeat(5, 1fr); gap:4px; max-width:420px; }
.gbo-bl-btn { min-height:44px; border:1px solid var(--gbo-border-strong); border-radius:8px; background:var(--gbo-bg-raised);
  color:var(--gbo-text); font-weight:600; padding:4px 6px; }
.gbo-bl-btn.out { background:transparent; color:var(--gbo-text-muted); }
.gbo-bl-btn.on { background:var(--gbo-crimson); border-color:var(--gbo-crimson); color:var(--gbo-text-on-crimson); }
.gbo-bl-btn:focus-visible { outline:2px solid var(--gbo-focus); outline-offset:2px; }
.gbo-bl-row { display:flex; gap:8px; flex-wrap:wrap; max-width:420px; }
.gbo-bl-row .gbo-bl-btn { flex:1 1 0; min-width:68px; }
.gbo-bl-score .gbo-bl-btn { min-height:60px; line-height:1.2; }
.gbo-bl-score b { display:block; font-size:1.25rem; }
.gbo-bl-ends { display:flex; justify-content:space-between; max-width:420px; }
"""


def _fmt(v, dp=1, unit=""):
    return "—" if v is None else f"{v:.{dp}f}{unit}"


def summary_ui(pitches, title="Session summary"):
    """Execution score, hit spot % and velo, overall and by pitch type. None with no pitches."""
    if not pitches:
        return None
    s = blog.summary(pitches)
    a = s["all"]
    tiles = [{"label": "Pitches", "value": str(a["n"])}]
    if a["scored"]:
        tiles += [{"label": "Execution score", "value": f"{a['points']} of {a['possible']}" + (f" ({a['exec_score']:.0f}%)" if a["exec_score"] is not None else "")},
                  {"label": "Hit spot", "value": f"{a['hits']} of {a['scored']}" + (f" ({a['hit_pct']:.0f}%)" if a["hit_pct"] is not None else "")}]
    if a["velo_n"]:
        tiles.append({"label": "Top velo", "value": _fmt(a["velo_max"], 1, " mph")})
    rows = []
    for name, r in s["types"]:
        row = {"Pitch": name, "Pitches": r["n"]}
        if a["scored"]:
            row |= {"Execution score": _fmt(r["exec_score"], 0, "%"), "Hit spot %": _fmt(r["hit_pct"], 0, "%"),
                    "Hit / close / not close": f"{r['hits']} / {r['close']} / {r['off']}" if r["scored"] else "—"}
        if a["velo_n"]:
            row |= {"Avg velo": _fmt(r["velo"]), "Top velo": _fmt(r["velo_max"])}
        if any(t["miss"] for _n, t in s["types"]):
            row["Usual miss"] = r["miss"] or "—"
        rows.append(row)
    return ui.div(
        ui.h5(title, class_="gbo-section-title"),
        ui_helpers.render_kpi_cards(tiles),
        ui.div(ui_helpers.render_dict_table(rows), class_="mt-3"),
        ui.p(f"Execution score: 2 points for hit spot, 1 for close, out of 2 per scored pitch. Both percentages need {blog.MIN_RATE} scored pitches.", class_="text-muted small") if a["scored"] else None,
    )


def pitch_line(p, show_notes=True):
    """One pitch as text, for a list."""
    code = blog.call_code(p)
    bits = [f"call {code}" if code else None, f"{float(p.velocity):.1f} mph" if p.velocity is not None else None, blog.result_text(p)]
    return ui.div(
        ui.tags.b(f"#{p.pitch_number} {p.pitch_type.type_name if p.pitch_type else 'Pitch'}"),
        ui.div(" · ".join(b for b in bits if b) or "count only", class_="small"),
        ui.div(p.notes, class_="text-muted small") if p.notes and show_notes else None,
        style="flex:1;min-width:0;",
    )


def _numeric(tag, mode="decimal"):
    """Number pad on phones, no autofill."""
    for child in tag.children:
        if getattr(child, "name", None) == "input":
            child.attrs.update({"inputmode": mode, "autocomplete": "off"})
    return tag


def register_bullpen_log(input, output, session, app_state, get_bullpen_id, get_own_player_id=lambda: None, on_change=lambda: None, on_finish=None):
    """get_bullpen_id(): the open bullpen, already checked against who this user
    may see, or None. get_own_player_id(): his player id when a pitcher is
    logging, else None. on_change(): called after every save, edit or delete.
    on_finish(bullpen_id): show the report, after "Finish bullpen" is pressed."""
    _tick = reactive.Value(0)
    _score = reactive.Value(None)
    _miss = reactive.Value((None, None))
    _editing = reactive.Value(None)      # command_pitch_id
    _deleting = reactive.Value(None)
    _e_score = reactive.Value(None)
    _e_miss = reactive.Value((None, None))
    _last_save, _last_undo = {"at": 0.0}, {"at": 0.0}
    _filled = {"for": None}   # the (bullpen, pitch number) the script last filled in

    def _changed():
        with reactive.isolate():
            _tick.set(_tick() + 1)
        on_change()

    def _get(name, default=None):
        return input[name]() if name in input else default

    def _staff():
        return app_state.role_name() != "Player" and bool(app_state.can_edit_sessions())

    def _open(db):
        """(bullpen, may log) for the open bullpen."""
        bid = get_bullpen_id()
        if bid is None or not app_state.is_authenticated():
            return None, False
        b = db.query(BullpenSession).options(joinedload(BullpenSession.player)).filter(BullpenSession.bullpen_id == bid).first()
        return b, blog.can_log(db, b, app_state.user_id(), _staff(), get_own_player_id())

    @reactive.calc
    def _info():
        """What the form needs about the pitcher, or None when this user can't log here."""
        db = get_session()
        try:
            b, ok = _open(db)
            if not ok:
                return None
            return {"bullpen_id": b.bullpen_id, "throws": b.player.throws if b.player else None, "types": blog.arsenal(db, b.player_id)}
        finally:
            db.close()

    @reactive.calc
    def _pitches():
        _tick()
        bid = get_bullpen_id()
        if bid is None:
            return []
        db = get_session()
        try:
            return (db.query(CommandPitch).options(joinedload(CommandPitch.pitch_type)).filter(CommandPitch.bullpen_id == bid)
                    .order_by(CommandPitch.pitch_number, CommandPitch.command_pitch_id).all())
        finally:
            db.close()

    def _send(name, value):
        return f"Shiny.setInputValue({json.dumps(session.ns(name))}, {json.dumps(value)}, {{priority: 'event'}})"

    def _btn(label, name, value, on=False, extra="", aria=None):
        return ui.tags.button(label, type="button", class_=f"gbo-bl-btn {extra}{' on' if on else ''}", onclick=_send(name, value),
                              **{"aria-pressed": "true" if on else "false", **({"aria-label": aria} if aria else {})})

    # --- pieces shared by the new-pitch form and the edit form ---
    def _score_buttons(name, now):
        return ui.div(*[_btn([ui.tags.b(str(n)), blog.SCORES[n]], name, n, now == n) for n in (0, 1, 2)], class_="gbo-bl-row gbo-bl-score")

    def _miss_buttons(name, now, throws):
        up_down, side = now
        sides = blog.side_labels(throws)
        return ui.div(
            ui.p("Where it missed (optional)", class_="small mb-1 mt-2"),
            ui.div(*[_btn(v, name, v, up_down == v) for v in blog.VERTICAL], *[_btn(s, name, s, side == s) for s in sides], class_="gbo-bl-row"),
        )

    def _toggle_miss(value, word):
        up_down, side = value()
        if word in blog.VERTICAL:
            value.set((None if up_down == word else word, side))
        else:
            value.set((up_down, None if side == word else word))

    # ------------------------------------------------------------ new pitch
    @render.ui
    def bl_entry():
        info = _info()
        if info is None:
            return None
        return ui.div(
            ui.tags.style(CSS),
            ui.output_ui("bl_number"),
            ui.div(ui.input_select("bl_type", "Pitch type", choices=info["types"]),
                   _numeric(ui.input_text("bl_call", "Pitch call", placeholder="24 or 214"), "numeric"), class_="gbo-bl-two"),
            ui.output_ui("bl_call_says"),
            ui.output_ui("bl_grid"),
            ui.input_radio_buttons("bl_view", None, {"pitcher": "Pitcher's view", "catcher": "Catcher's view"}, inline=True),
            _numeric(ui.input_text("bl_velo", "Velo (mph, optional)", placeholder="88.4")),
            ui.input_radio_buttons("bl_mode", "Result", {"score": "Score it 0, 1 or 2", "spot": "Mark the actual spot"}, inline=True),
            ui.output_ui("bl_result"),
            ui.input_text("bl_notes", "Notes (optional)"),
            ui.div(ui.input_action_button("bl_save", "Save pitch", class_="btn-primary"),
                   ui.input_action_button("bl_undo", "Undo last pitch", class_="btn-outline-secondary"), class_="d-flex gap-2 mt-2"),
            class_="gbo-bl-form",
        )

    @reactive.effect
    def _new_bullpen():
        """A different bullpen starts with nothing carried over."""
        get_bullpen_id()
        _filled["for"] = None
        _score.set(None)
        _miss.set((None, None))
        _editing.set(None)
        _deleting.set(None)

    @reactive.calc
    def _plan():
        ps = _pitches()
        info = _info()
        if info is None:
            return 1, None
        n = (ps[-1].pitch_number if ps else 0) + 1
        db = get_session()
        try:
            return n, blog.planned_pitch(db, info["bullpen_id"], n)
        finally:
            db.close()

    @render.ui
    def bl_number():
        n, plan = _plan()
        said = " ".join(x for x in plan if x) if plan else None
        return ui.div(ui.h5(f"Pitch #{n}", class_="gbo-section-title"), ui.p(f"Script: {said}", class_="text-muted small") if said else None)

    @reactive.effect
    def _fill_plan():
        """Fills in the script's next pitch once, so fixing an older pitch
        doesn't overwrite what's being typed."""
        n, plan = _plan()
        if plan and "bl_type" in input:
            with reactive.isolate():
                spot = (get_bullpen_id(), n)
            if _filled["for"] == spot:
                return
            _filled["for"] = spot
            with reactive.isolate():
                types = (_info() or {}).get("types", [])
            if plan[0] in types:
                ui.update_select("bl_type", selected=plan[0])
            if plan[1]:
                ui.update_text("bl_call", value=plan[1])

    def _read_call(name, type_name):
        """((level, digit, zone) or None, pitch type it means, problem or None)."""
        info, now = _info(), _get(type_name)
        try:
            call = blog.parse_call(_get(name, ""))
            return call, blog.type_for_call(call[1], now, info["types"]) if call and info else now, None
        except blog.LogError as e:
            return None, now, str(e)

    @render.ui
    def bl_call_says():
        info = _info()
        if info is None:
            return None
        raw = (_get("bl_call", "") or "").strip()
        call, kind, problem = _read_call("bl_call", "bl_type")
        if problem:
            return ui.p("Keep typing the call." if len(raw) < 2 else problem, class_="small " + ("text-muted" if len(raw) < 2 else "text-warning"))
        if call is None:
            return ui.p("Level 1-4, then zone 1-5. Add the pitch in the middle if you want (214), or tap a spot below.", class_="text-muted small")
        return ui.p(ui.tags.b(kind), f", {blog.call_text(call[0], call[2], info['throws'])}", class_="small")

    @render.ui
    def bl_grid():
        info = _info()
        if info is None:
            return None
        call, _kind, _problem = _read_call("bl_call", "bl_type")
        zones = [1, 2, 3, 4, 5]
        ends = list(blog.side_labels(info["throws"]))
        if _get("bl_view", "pitcher") == "pitcher":
            zones.reverse()
            ends.reverse()
        cells = [_btn(f"{lv}{z}", "bl_cell", f"{lv}{z}", bool(call) and (call[0], call[2]) == (lv, z), "" if lv > 1 and 1 < z < 5 else "out",
                      aria=f"{lv}{z}, {blog.call_text(lv, z, info['throws'])}") for lv in (4, 3, 2, 1) for z in zones]
        return ui.div(ui.div(*cells, class_="gbo-bl-grid"), ui.div(*[ui.span(e, class_="text-muted small") for e in ends], class_="gbo-bl-ends"), class_="mb-2")

    @reactive.effect
    @reactive.event(input.bl_cell)
    def _tap_cell():
        ui.update_text("bl_call", value=str(input.bl_cell()))

    @render.ui
    def bl_result():
        info = _info()
        if info is None:
            return None
        if _get("bl_mode", "score") == "spot":
            return ui.div(
                ui.p(f"Tap where the pitch crossed ({_get('bl_view', 'pitcher')}'s view).", class_="small mb-1"),
                click_widgets.click_target(output_widget("bl_spot"), "bl_x", "bl_z"),
                ui.layout_columns(ui.input_numeric("bl_x", "Side (ft, 0 = middle)", value=None, step=0.1),
                                  ui.input_numeric("bl_z", "Height (ft)", value=None, step=0.1), col_widths=[6, 6]),
            )
        return ui.output_ui("bl_score_ui")

    @render.ui
    def bl_score_ui():
        info = _info()
        if info is None:
            return None
        return ui.div(_score_buttons("bl_score", _score()), _miss_buttons("bl_miss", _miss(), info["throws"]) if _score() in (0, 1) else None, class_="mb-2")

    @render_plotly
    def bl_spot():
        if _info() is None:
            return None
        view = _get("bl_view", "pitcher")
        fig = strike_zone.build_zone_selector_figure(marker_x=_get("bl_x"), marker_z=_get("bl_z"), view=view)
        if view == "pitcher":   # mirror the picture; a tap still reads the real plate position
            fig.update_xaxes(range=[strike_zone.X_MAX, strike_zone.X_MIN])
        return click_widgets.build_clickable_widget(fig)

    @reactive.effect
    @reactive.event(input.bl_score)
    def _pick_score():
        n = int(input.bl_score())
        _score.set(None if _score() == n else n)

    @reactive.effect
    @reactive.event(input.bl_miss)
    def _pick_miss():
        _toggle_miss(_miss, input.bl_miss())

    def _stop(msg):
        ui.notification_show(msg, type="warning", duration=7)

    @reactive.effect
    @reactive.event(input.bl_save)
    def _save():
        if time.monotonic() - _last_save["at"] < 1:   # a double tap isn't two pitches
            return
        call, spot_mode = (input.bl_call() or "").strip(), input.bl_mode() == "spot"
        spot = (_get("bl_x"), _get("bl_z")) if spot_mode else None
        if call and not spot_mode and _score() is None:
            return _stop("Score it 0, 1 or 2, then save.")
        if call and spot_mode and spot == (None, None):
            return _stop("Tap where the pitch went, then save.")
        db = get_session()
        try:
            b, ok = _open(db)
            if not ok:
                return _stop("You can't log pitches in this bullpen.")
            p = blog.add_pitch(db, b, app_state.user_id(), pitch_type=input.bl_type(), call=call, velo=input.bl_velo(),
                               score=None if spot_mode else _score(), miss=_miss(), spot=spot, notes=input.bl_notes())
            said, kind = blog.result_text(p), p.pitch_type.type_name
            note = f"Pitch #{p.pitch_number} saved: {kind}" + (f", {float(p.velocity):.1f} mph" if p.velocity is not None else "") + (f", {said}" if said else "") + "."
        except blog.LogError as e:
            return _stop(str(e))
        finally:
            db.close()
        _last_save["at"] = time.monotonic()
        ui.update_select("bl_type", selected=kind)
        for name in ("bl_call", "bl_velo", "bl_notes"):
            ui.update_text(name, value="")
        if spot_mode:
            ui.update_numeric("bl_x", value="")
            ui.update_numeric("bl_z", value="")
        _score.set(None)
        _miss.set((None, None))
        ui.notification_show(note, type="message", duration=4)
        _changed()

    def _for_pitch(pitch_id, fn):
        """Runs fn(db, pitch) if this user may change that pitch in the open bullpen."""
        db = get_session()
        try:
            p = db.query(CommandPitch).filter(CommandPitch.command_pitch_id == pitch_id).first()
            if p is None or p.bullpen_id != get_bullpen_id() or not blog.can_change(db, p, app_state.user_id(), _staff(), get_own_player_id()):
                _stop("That pitch can't be changed.")
                return None
            return fn(db, p)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.bl_undo)
    def _undo():
        if time.monotonic() - _last_undo["at"] < 1:   # a double tap removes one pitch
            return
        ps = _pitches()
        if not ps:
            return _stop("No pitches to undo.")
        n = _for_pitch(ps[-1].command_pitch_id, blog.delete_pitch)
        if n is not None:
            _last_undo["at"] = time.monotonic()
            _editing.set(None)
            _deleting.set(None)
            ui.notification_show(f"Removed pitch #{n}.", type="message", duration=5)
            _changed()

    # ------------------------------------------------------------ pitch log
    @render.ui
    def bl_log():
        if get_bullpen_id() is None:
            return None
        ps, can_edit = _pitches(), _info() is not None
        if not ps:
            return ui.div(ui.hr(), ui_helpers.empty_state("No pitches logged yet.")) if can_edit else None
        rows = []
        for p in reversed(ps):
            pid = p.command_pitch_id
            if can_edit and pid == _editing():
                rows.append(_edit_form(p))
                continue
            # A player reads his own notes here; staff write theirs for staff.
            mine = app_state.role_name() != "Player" or p.logged_by_user_id == app_state.user_id()
            if can_edit and pid == _deleting():
                tools = ui.div(ui.tags.button("Delete it", type="button", class_="btn btn-danger btn-sm", onclick=_send("bl_delete_yes", pid)),
                               ui.tags.button("Keep", type="button", class_="btn btn-outline-secondary btn-sm ms-1", onclick=_send("bl_cancel", pid)))
            elif can_edit:
                tools = ui.div(ui.tags.button("Edit", type="button", class_="btn btn-outline-secondary btn-sm", onclick=_send("bl_edit", pid)),
                               ui.tags.button("Delete", type="button", class_="btn btn-outline-secondary btn-sm ms-1", onclick=_send("bl_delete", pid)))
            else:
                tools = None
            rows.append(ui.div(pitch_line(p, mine), tools, class_="gbo-li"))
        return ui.div(ui.tags.style(CSS), ui.hr(), ui.h5(f"Pitch log ({len(ps)})", class_="gbo-section-title"),
                      ui.p("Newest first. Deleting a pitch renumbers the ones after it.", class_="text-muted small") if can_edit else None, *rows)

    def _edit_form(p):
        with reactive.isolate():
            info = _info()
        types, now = list(info["types"]), p.pitch_type.type_name if p.pitch_type else None
        if now and now not in types:
            types.append(now)
        marked = p.actual_x is not None
        return ui.div(
            ui.h6(f"Edit pitch #{p.pitch_number}"),
            ui.input_select("bl_e_type", "Pitch type", choices=types, selected=now),
            _numeric(ui.input_text("bl_e_call", "Pitch call", value=blog.call_code(p) or ""), "numeric"),
            _numeric(ui.input_text("bl_e_velo", "Velo (mph)", value=f"{float(p.velocity):.1f}" if p.velocity is not None else "")),
            ui.layout_columns(ui.input_numeric("bl_e_x", "Actual side (ft)", value=float(p.actual_x), step=0.1),
                              ui.input_numeric("bl_e_z", "Actual height (ft)", value=float(p.actual_z), step=0.1), col_widths=[6, 6])
            if marked else ui.output_ui("bl_e_score_ui"),
            ui.input_text("bl_e_notes", "Notes" if p.logged_by_user_id in (None, app_state.user_id()) else "Notes (whoever logged this pitch can see them)", value=p.notes or ""),
            ui.tags.button("Save changes", type="button", class_="btn btn-primary btn-sm", onclick=_send("bl_edit_save", p.command_pitch_id)),
            ui.tags.button("Cancel", type="button", class_="btn btn-outline-secondary btn-sm ms-2", onclick=_send("bl_cancel", p.command_pitch_id)),
            class_="border rounded p-2 my-2",
        )

    @render.ui
    def bl_e_score_ui():
        info = _info()
        if info is None or _editing() is None:
            return None
        return ui.div(_score_buttons("bl_e_score", _e_score()), _miss_buttons("bl_e_miss", _e_miss(), info["throws"]) if _e_score() in (0, 1) else None, class_="mb-2")

    @reactive.effect
    @reactive.event(input.bl_e_score)
    def _pick_e_score():
        n = int(input.bl_e_score())
        _e_score.set(None if _e_score() == n else n)

    @reactive.effect
    @reactive.event(input.bl_e_miss)
    def _pick_e_miss():
        _toggle_miss(_e_miss, input.bl_e_miss())

    @reactive.effect
    @reactive.event(input.bl_edit)
    def _start_edit():
        p = next((x for x in _pitches() if x.command_pitch_id == int(input.bl_edit())), None)
        if p is None:
            return
        words = p.miss_direction or ""
        info = _info()
        _e_score.set(p.spot_score)
        _e_miss.set((next((v for v in blog.VERTICAL if v in words), None),
                     next((s for s in blog.side_labels(info["throws"] if info else None) if s in words), None)))
        _deleting.set(None)
        _editing.set(p.command_pitch_id)

    @reactive.effect
    @reactive.event(input.bl_edit_save)
    def _save_edit():
        pid = int(input.bl_edit_save())
        if pid != _editing():
            return

        def save(db, p):
            marked = p.actual_x is not None
            blog.edit_pitch(db, p, pitch_type=input.bl_e_type(), call=input.bl_e_call(), velo=input.bl_e_velo(),
                            score=None if marked else _e_score(), miss=_e_miss(),
                            spot=(input.bl_e_x(), input.bl_e_z()) if marked else None, notes=input.bl_e_notes())
            return p.pitch_number
        try:
            n = _for_pitch(pid, save)
        except blog.LogError as e:
            return _stop(str(e))
        if n is not None:
            _editing.set(None)
            ui.notification_show(f"Pitch #{n} updated.", type="message", duration=4)
            _changed()

    @reactive.effect
    @reactive.event(input.bl_delete)
    def _ask_delete():
        _editing.set(None)
        _deleting.set(int(input.bl_delete()))

    @reactive.effect
    @reactive.event(input.bl_cancel)
    def _cancel():
        _editing.set(None)
        _deleting.set(None)

    @reactive.effect
    @reactive.event(input.bl_delete_yes)
    def _delete():
        pid = int(input.bl_delete_yes())
        if pid != _deleting():
            return
        n = _for_pitch(pid, blog.delete_pitch)
        _deleting.set(None)
        if n is not None:
            ui.notification_show(f"Removed pitch #{n}.", type="message", duration=5)
            _changed()

    @render.ui
    def bl_summary():
        found = summary_ui(_pitches())
        if found is None:
            return None
        done = ui.input_action_button("bl_finish", "Finish bullpen and open the report", class_="btn-primary mt-3") if on_finish and _info() else None
        return ui.div(ui.hr(), found, done)

    @reactive.effect
    @reactive.event(input.bl_finish)
    def _finish():
        db = get_session()
        try:
            b, ok = _open(db)
            if not ok or not bullpen_report.finish(db, b.bullpen_id, app_state.user_id()):
                return _stop("Log at least one pitch first.")
            bullpen_id = b.bullpen_id
        finally:
            db.close()
        on_finish(bullpen_id)

    return {"entry": ui.output_ui("bl_entry"), "log": ui.output_ui("bl_log"), "summary": ui.output_ui("bl_summary"), "pitches": _pitches}
