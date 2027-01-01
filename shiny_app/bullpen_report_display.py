"""
GBO -- one bullpen's report on screen (Jan 2027), shared by Bullpen Dashboard
and My Bullpens through bullpen_hub_display.py. The sheet itself is
visualizations/bullpen_report_sheet.py; everything around it is here: finish,
print, coach notes, and every pitch with its clip.

register_bullpen_report(...) returns a fragment. get_report() gives
services/bullpen_report.build() for the open bullpen, or None.
"""

import json

from shiny import reactive, render, ui

from database import get_session
from models import BullpenSession
from services import bullpen_log, bullpen_report
from video_helpers import render_video_clip
from visualizations.bullpen_report_sheet import SHEET_ID, render_sheet

PRINT_JS = """
(function(){
  var el = document.getElementById('%s');
  if(!el){ return; }
  var w = window.open('', '_blank');
  if(!w){ alert('Allow pop-ups for this site to print the report.'); return; }
  w.document.write('<!doctype html><html><head><meta charset="utf-8"><title>Bullpen Report</title>'
    + '<style>@page{size:letter;margin:.4in} body{margin:0;background:#fff}</style></head><body>'
    + el.outerHTML + '</body></html>');
  w.document.close();
  var s = w.document.getElementById('%s');
  if(s){ var max = 10.15 * 96, h = s.scrollHeight; if(h > max){ s.style.zoom = (max / h).toFixed(3); } }
  w.focus();
  setTimeout(function(){ w.print(); }, 300);
})();
""" % (SHEET_ID, SHEET_ID)


def call_box(call, throws, size=30):
    """Small pitcher's-view grid with the called spot filled in."""
    cells = []
    for lv in (4, 3, 2, 1):
        for z in (5, 4, 3, 2, 1):
            on = call == f"{lv}{z}"
            inside = lv > 1 and 1 < z < 5
            cells.append(ui.div(call if on else "", style=(
                f"height:{size}px;display:flex;align-items:center;justify-content:center;border-radius:4px;font-weight:700;font-size:.8rem;"
                f"border:1px solid var({'--gbo-text-muted' if inside else '--gbo-border'});"
                + ("background:var(--gbo-crimson);color:var(--gbo-text-on-crimson);" if on else ""))))
    b, a = bullpen_log.side_labels(throws)   # zone 1 is on the right from the mound
    return ui.div(ui.div(*cells, style="display:grid;grid-template-columns:repeat(5,1fr);gap:3px;"),
                  ui.div(ui.span(a), ui.span(b), class_="text-muted small d-flex justify-content-between"), style="max-width:220px;")


def register_bullpen_report(input, output, session, app_state, get_report, can_note, get_own_player_id, close, changed, show_details=None):
    """can_note(): staff who write coach notes. close(): back to the list.
    changed(): data was saved. show_details(bullpen_id): open the Rapsodo tab, if the page has one."""
    _clip = reactive.Value(None)

    def _may_finish(db, bullpen_id):
        """Pitching staff, or the pitcher when he charted it himself."""
        if can_note():
            return True
        own = get_own_player_id()
        if own is None:
            return False
        b = db.query(BullpenSession).filter(BullpenSession.bullpen_id == bullpen_id).first()
        return bullpen_log.can_log(db, b, app_state.user_id(), False, own)

    @reactive.calc
    def _state():
        """(report, may finish, may open)"""
        r = get_report()
        if r is None:
            return None, False, False
        db = get_session()
        try:
            may = _may_finish(db, r["bullpen_id"])
        finally:
            db.close()
        # may: he charted it himself (can_log is False once anyone else logged in it)
        return r, may, app_state.role_name() != "Player" or bullpen_report.player_can_open(r, may)

    @reactive.calc
    def _bullpen_id():
        r = get_report()
        return r["bullpen_id"] if r else None

    _open = reactive.Value(None)

    @reactive.effect
    def _sync_open():
        """Only changes with the bullpen, so saving doesn't wipe the note boxes or stop a clip."""
        bid = _bullpen_id()
        with reactive.isolate():
            if _open() != bid:
                _clip.set(None)
                _open.set(bid)

    @render.ui
    def rep_top():
        r, may, can_open = _state()
        if r is None:
            return None
        done = r["finished_at"] is not None
        buttons = [ui.input_action_button("rep_back", "Back to all bullpens", class_="btn-outline-secondary btn-sm")]
        if r["charted"] and can_open:
            buttons.append(ui.tags.button("Print or save as PDF", type="button", class_="btn btn-outline-secondary btn-sm", onclick=PRINT_JS))
        if r["charted"] and may:
            buttons.append(ui.input_action_button("rep_reopen", "Mark not finished", class_="btn-outline-secondary btn-sm") if done
                           else ui.input_action_button("rep_finish", "Finish report", class_="btn-primary btn-sm"))
        if show_details is not None and any(t["velo_n"] or t["located"] for t in r["types"]) and (r["row"]["velo_source"] == "Rapsodo" or r["row"]["miss"] is not None):
            buttons.append(ui.input_action_button("rep_details", "Rapsodo and charts", class_="btn-outline-secondary btn-sm"))
        if not r["charted"]:
            said = "No pitches charted by hand for this one yet."
        elif not can_open:
            said = f"{r['date'].strftime('%b %-d')}: your coach is still charting this bullpen. The report opens once it's finished."
        elif done:
            said = "Finished. The pitcher can open this report." if app_state.role_name() != "Player" else None
        else:
            said = "Not finished yet. The pitcher can't open it until you finish it." if can_note() else "Not finished yet. Finish it when every pitch is in."
        return ui.div(ui.div(*buttons, class_="d-flex flex-wrap gap-2 mb-2"), ui.p(said, class_="text-muted small") if said else None)

    @render.ui
    def rep_sheet():
        r, _may, can_open = _state()
        if r is None or not can_open:
            return None
        if app_state.role_name() == "Player" and r["finished_at"] is None:
            r = {**r, "went_well": "", "next_focus": ""}   # the coach may still be writing
        return ui.HTML(render_sheet(r))

    @render.ui
    def rep_notes():
        """Draws once per bullpen, with what's saved."""
        bid = _open()
        if bid is None:
            return None
        with reactive.isolate():   # a data refresh must not redraw half-typed notes
            if not can_note():
                return None
            r = get_report()
        if r is None or r["bullpen_id"] != bid or not r["charted"]:
            return None
        return ui.div(
            ui.h5("Coach notes", class_="gbo-section-title mt-4"),
            ui.layout_columns(ui.input_text_area("rep_good", "What was good", value=r["went_well"], rows=3, width="100%"),
                              ui.input_text_area("rep_focus", "Next focus", value=r["next_focus"], rows=3, width="100%"), col_widths={"sm": 12, "md": 6}),
            ui.input_action_button("rep_save", "Save notes", class_="btn-primary btn-sm"),
            ui.span("These print on the report, and the pitcher reads them once it's finished.", class_="text-muted small ms-2"),
        )

    @render.ui
    def rep_pitches():
        r, _may, can_open = _state()
        if r is None or not can_open or not r["pitches"] or not any(p["clip"] for p in r["pitches"]):
            return None
        rows = []
        for p in r["pitches"]:
            bits = " · ".join(x for x in (f"call {p['call']}" if p["call"] else None, f"{p['velo']:.1f} mph" if p["velo"] is not None else None, p["result"]) if x)
            watch = ui.tags.button("Watch", type="button", class_="btn btn-sm " + ("btn-primary" if _clip() == p["clip"] else "btn-outline-secondary"), onclick=(
                f"Shiny.setInputValue({json.dumps(session.ns('rep_watch'))}, {json.dumps(p['clip'])}, {{priority:'event'}});"
                f"document.getElementById({json.dumps(session.ns('rep_player_box'))}).scrollIntoView({{behavior:'smooth',block:'center'}})")) if p["clip"] else None
            rows.append(ui.div(ui.div(ui.tags.b(f"#{p['n']} {p['type']}"), ui.div(bits, class_="small") if bits else None, style="flex:1;min-width:0;"), watch, class_="gbo-li"))
        return ui.div(*rows)

    @render.ui
    def rep_player():
        key, r = _clip(), get_report()
        url = next((c["url"] for c in (r or {}).get("clips", []) if c["key"] == key), None) if key else None
        return render_video_clip(url, big=True) if url else None

    @reactive.effect
    @reactive.event(input.rep_watch)
    def _watch():
        _clip.set(input.rep_watch())

    @reactive.effect
    @reactive.event(input.rep_back)
    def _back():
        close()

    @reactive.effect
    @reactive.event(input.rep_details)
    def _details():
        r = get_report()
        if r is not None and show_details is not None:
            show_details(r["bullpen_id"])

    def _write(fn, said):
        r = get_report()
        if r is None:
            return
        db = get_session()
        try:
            ok = _may_finish(db, r["bullpen_id"]) and fn(db, r["bullpen_id"]) is not False
        finally:
            db.close()
        ui.notification_show(said if ok else "Couldn't save that.", type="message" if ok else "error", duration=5)
        if ok:
            changed()

    @reactive.effect
    @reactive.event(input.rep_finish)
    def _finish():
        def finish(db, bid):
            # Notes typed but not saved yet go out with the report.
            if can_note() and "rep_good" in input and _open() == bid:
                bullpen_report.save_notes(db, bid, app_state.user_id(), input.rep_good(), input.rep_focus())
            return bullpen_report.finish(db, bid, app_state.user_id())
        _write(finish, "Report finished.")

    @reactive.effect
    @reactive.event(input.rep_reopen)
    def _reopen():
        _write(bullpen_report.reopen, "Marked not finished.")

    @reactive.effect
    @reactive.event(input.rep_save)
    def _save():
        if can_note() and _open() == _bullpen_id():
            _write(lambda db, bid: bullpen_report.save_notes(db, bid, app_state.user_id(), input.rep_good(), input.rep_focus()), "Notes saved.")

    return ui.div(ui.output_ui("rep_top"), ui.output_ui("rep_sheet"), ui.output_ui("rep_notes"),
                  ui.div(ui.output_ui("rep_player"), id=session.ns("rep_player_box"), class_="mt-3"), ui.output_ui("rep_pitches"))
