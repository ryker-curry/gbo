"""
GBO -- the Bullpen Dashboard's tabs, shared with My Bullpens (Dec 2026,
Ryker: watch by pitch type, compare two clips, see progress, coach feedback,
tunnel overlay).

register_bullpen_hub(input, output, session, app_state, get_player_id) is
called once from a page's @module.server and returns {"overview", "video",
"compare", "progress"}: fragments to place in that page's tabs, plus
"refresh", which reloads them, and "open_report", which opens one bullpen's
report on Overview. "tick" changes on every save.
get_player_id() returns the pitcher to show -- already checked against what
this user may see -- or None.

Works with whatever a bullpen has. Clips alone fill Video and Compare; velo,
command and shape appear in Progress once a bullpen has them.
"""

from datetime import timezone
from zoneinfo import ZoneInfo

from shiny import reactive, render, req, ui

import bullpen_report_display
import scout_mode
import ui_helpers
from pitch_type_config import get_pitch_color
from database import get_session
from models import CommandPitch, Player
from services import bullpen_hub as hub, bullpen_log, bullpen_report
from services.drive_clip_links import clip_link, signing_key
from video_helpers import drive_file_id, render_video_clip
from video_overlay import overlay_ui
from visualizations import multi_line_chart, pitch_spot, progress_chart

CENTRAL = ZoneInfo("America/Chicago")


def _set_if_changed(value, new):
    """reactive.Value only skips a set for the very same object, and every
    data refresh builds new ones. Comparing keeps a video playing and a
    half-typed note in place when a clip is starred or a note is saved."""
    with reactive.isolate():
        if value() != new:
            value.set(new)


def _day(d):
    return d.strftime("%b\u00a0%-d,\u00a0%Y") if d else "No date"   # non-breaking, so dates don't wrap on phones


def _fmt(v, unit="", dp=1):
    return "—" if v is None else f"{v:.{dp}f}" + (unit if unit in ("%", "") else f" {unit}")


def can_write_feedback(app_state, player_id, my_player_id):
    """Pitching side staff, or the pitcher on his own page."""
    role = app_state.role_name()
    if role == "Player":
        return my_player_id is not None and my_player_id == player_id
    return role in ("Administrator", "Head Coach") or (role == "Coach" and app_state.coach_specialty() != "Hitting")


def clip_choices(clips):
    """Clips for a dropdown, grouped by bullpen."""
    out = {}
    for c in clips:
        group = _day(c["date"]) + (f" · {c['session_type']}" if c["session_type"] else "")
        out.setdefault(group, {})[c["key"]] = ("★ " if c["starred"] else "") + (c["date"].strftime("%b %-d") + " · " if c["date"] else "") + c["label"]
    return out


def pen_key(clip):
    """Which bullpen a clip belongs to: its session, or its date if it has none."""
    return f"b{clip['bullpen_id']}" if clip["bullpen_id"] else f"d{clip['date'] or ''}"


def pen_choices(clips):
    """{key: "Jan 1, 2027 · Standard Bullpen (25)"}, newest first."""
    out, count = {}, {}
    for c in clips:
        k = pen_key(c)
        count[k] = count.get(k, 0) + 1
        out.setdefault(k, _day(c["date"]) + (f" · {c['session_type']}" if c["session_type"] else ""))
    return {k: f"{label} ({count[k]})" for k, label in out.items()}


RESULTS = {"2": "Hit spot", "1": "Close", "0": "Not close", "miss": "Every miss (0 or 1)"}


def _has_result(clip, result):
    score = (clip.get("chart") or {}).get("score")
    return score is not None and (score < 2 if result == "miss" else str(score) == result)


def filter_clips(clips, pitch_type="", session_type="", starred=False, pen="", result=""):
    return [c for c in clips if (not pitch_type or c["pitch_type"] == pitch_type) and (not pen or pen_key(c) == pen) and (not result or _has_result(c, result))
            and (not session_type or c["session_type"] == session_type) and (not starred or c["starred"])]


def register_bullpen_hub(input, output, session, app_state, get_player_id, show_details=None):
    """show_details(bullpen_id): opens the page's Rapsodo tab, if it has one."""
    _report_id = reactive.Value(None)   # the bullpen whose report is open on Overview

    _tick = reactive.Value(0)

    def _bump():
        with reactive.isolate():
            _tick.set(_tick() + 1)

    def _get(name, default=""):
        return input[name]() if name in input else default

    def _keep(name, choices, default):
        """The current pick if it's still offered, so refreshing data doesn't reset a filter."""
        with reactive.isolate():
            now = _get(name, None)
        return now if now in choices else default

    _main = session.root_scope().input

    @reactive.effect
    @reactive.event(lambda: _main.main_nav() if "main_nav" in _main else None)
    def _page_opened():
        """Coming back to the page picks up new clips, labels and notes."""
        if _main.main_nav() in ("Bullpen Dashboard", "My Bullpens"):
            _bump()

    @reactive.calc
    def _data():
        _tick()
        if not app_state.is_authenticated():
            return None
        pid = get_player_id()
        if pid is None:
            return None
        db = get_session()
        try:
            guest = scout_mode._is_scout_session(db)   # Guest login: video links and notes are hidden
            clips = [] if guest else hub.flat_clips(db, pid)
            return {"player_id": pid, "guest": guest, "sessions": hub.sessions(db, pid, clips),
                    "clips": clips, "notes": [] if guest else hub.notes(db, pid),
                    "can_write": not guest and can_write_feedback(app_state, pid, pid if app_state.role_name() == "Player" else None)}
        finally:
            db.close()

    # ---------------------------------------------------------------- Report
    @reactive.calc
    def _report():
        d, bid = _data(), _report_id()
        if d is None or bid is None:
            return None
        db = get_session()
        try:
            return bullpen_report.build(db, d["player_id"], bid, d["clips"], d["sessions"])
        finally:
            db.close()

    @reactive.effect
    def _drop_other_pitchers_report():
        d, bid = _data(), _report_id()
        if d is not None and bid is not None and bid not in {s["bullpen_id"] for s in d["sessions"]}:
            _report_id.set(None)

    _report_ui = bullpen_report_display.register_bullpen_report(
        input, output, session, app_state, _report,
        can_note=lambda: app_state.role_name() != "Player" and bool((_data() or {}).get("can_write")),
        get_own_player_id=lambda: get_player_id() if app_state.role_name() == "Player" else None,
        close=lambda: _report_id.set(None), changed=_bump, show_details=show_details)

    @reactive.effect
    @reactive.event(input.hub_open)
    def _open_row():
        _report_id.set(int(input.hub_open()))

    @reactive.calc
    def _showing_report():
        d, bid = _data(), _report_id()
        return d is not None and bid is not None and bid in {s["bullpen_id"] for s in d["sessions"]}

    _view = reactive.Value("list")

    @reactive.effect
    def _sync_view():
        _set_if_changed(_view, "report" if _showing_report() else "list")

    @render.ui
    def hub_home():
        return _report_ui if _view() == "report" else ui.output_ui("hub_overview")

    def _note_card(n, d, show_about=False):
        when = n["at"].replace(tzinfo=timezone.utc).astimezone(CENTRAL).strftime("%b %-d") if n["at"] else ""
        mine = n["author_user_id"] is not None and n["author_user_id"] == app_state.user_id()
        remove = None
        if d["can_write"] and (mine or app_state.role_name() == "Administrator"):
            remove = ui.tags.button("Remove", type="button", class_="btn btn-link btn-sm p-0",
                                    onclick=f"Shiny.setInputValue('{session.ns('hub_note_remove')}', {n['id']}, {{priority: 'event'}})")
        about = None
        if show_about:
            clip = next((c for c in d["clips"] if n["video_id"] and c["video_id"] == n["video_id"]), None)
            about = " · ".join(x for x in (_day(n["session_date"]) if n["session_date"] else None, clip["label"] if clip else "whole bullpen") if x)
        return ui.div(
            ui.div(when, class_="gbo-li-dt"),
            ui.div(ui.tags.b(n["author"]), ui.span(" (pitcher)", class_="text-muted small") if n["by_pitcher"] else None,
                   ui.div(about, class_="text-muted small") if about else None,
                   ui.div(n["text"], style="white-space:pre-wrap;"), remove, style="flex:1;min-width:0;"),
            class_="gbo-li",
        )

    # ---------------------------------------------------------------- Overview
    @render.ui
    def hub_overview():
        d = _data()
        if d is None:
            return None
        rows = d["sessions"]
        if not rows and not d["clips"]:
            return ui_helpers.empty_state("No bullpens yet.")
        cards = []
        if rows:
            last = rows[0]
            tiles = [{"label": "Date", "value": last["date"].strftime("%b %-d")}]
            if last["pitches"]:
                tiles.append({"label": "Pitches", "value": str(last["pitches"])})
            if last["clips"] and not d["guest"]:
                tiles.append({"label": "Clips", "value": str(last["clips"])})
            if last["fb_max"] is not None:
                tiles.append({"label": "Top fastball", "value": _fmt(last["fb_max"], "mph")})
            if last["miss"] is not None:
                tiles.append({"label": "Average miss", "value": _fmt(last["miss"], "in")})
            if last["hit"] is not None:
                tiles.append({"label": "Execution score", "value": _fmt(last["exec_score"], "%", 0)})
                tiles.append({"label": "Hit spot", "value": _fmt(last["hit"], "%", 0)})
            cards.append(ui.p(ui.strong(f"Last bullpen: {last['type']}"), class_="mb-2"))
            cards.append(ui_helpers.render_kpi_cards(tiles))
            if last["focus"]:
                cards.append(ui_helpers.card(ui.p(last["focus"], class_="mb-0"), title="Focus", small=True, class_="mt-3"))
        if d["notes"]:
            cards.append(ui_helpers.card(*[_note_card(n, d, show_about=True) for n in d["notes"][:5]], title="Latest feedback", class_="mt-3"))
        if rows:
            show = {k: any(r[k] for r in rows) for k in ("pitches", "clips", "fb_velo", "miss", "scored")}
            table = []
            for r in rows:
                row = {"Date": ui.tags.button(_day(r["date"]), type="button", class_="btn btn-link btn-sm p-0 text-nowrap", onclick=(
                    f"Shiny.setInputValue('{session.ns('hub_open')}', {r['bullpen_id']}, {{priority: 'event'}})")), "Type": r["type"]}
                if show["pitches"]:
                    row["Pitches"] = str(r["pitches"]) if r["pitches"] else "Not charted"
                if show["clips"] and not d["guest"]:
                    row["Clips"] = str(r["clips"])
                if show["fb_velo"]:
                    row["Fastball avg"], row["Top"] = _fmt(r["fb_velo"]), _fmt(r["fb_max"])
                    row["Velo from"] = r["velo_source"] or "—"
                if show["miss"]:
                    row["Avg miss (in)"] = _fmt(r["miss"])
                if show["scored"]:
                    row["Execution score"], row["Hit spot %"] = _fmt(r["exec_score"], "%", 0), _fmt(r["hit"], "%", 0)
                table.append(row)
            cards.append(ui_helpers.card(ui_helpers.render_dict_table(table),
                                         ui.p(f"Tap a date to open that bullpen's report. — means it wasn't recorded. Average miss, execution score and hit spot % need at least {hub.MIN_RATE} pitches.", class_="text-muted small mb-0"),
                                         title=f"All bullpens ({len(rows)})", class_="mt-3"))
        return ui.div(*cards)

    # ---------------------------------------------------------------- Video
    @render.ui
    def hub_video_filters():
        d = _data()
        if d is None:
            return None
        if not d["clips"]:
            return ui_helpers.empty_state("Video is hidden for the guest login." if d["guest"] else "No bullpen video yet. Clips added to the pitcher's folder in the team Drive show up here.")
        types = sorted({c["pitch_type"] for c in d["clips"] if c["pitch_type"]})
        kinds = sorted({c["session_type"] for c in d["clips"] if c["session_type"]})
        pens = pen_choices(d["clips"])
        parts = []
        if len(pens) > 1:
            parts.append(ui.input_select("hub_pen", "Bullpen date", choices={"": "All dates"} | pens, selected=_keep("hub_pen", pens, "")))
        if types:
            parts.append(ui.input_select("hub_type", "Pitch type", choices={"": "All pitches"} | {t: t for t in types}, selected=_keep("hub_type", types, "")))
        if len(kinds) > 1:
            parts.append(ui.input_select("hub_kind", "Bullpen type", choices={"": "All bullpens"} | {k: k for k in kinds}, selected=_keep("hub_kind", kinds, "")))
        if any((c["chart"] or {}).get("score") is not None for c in d["clips"]):
            parts.append(ui.input_select("hub_result", "Result", choices={"": "All results"} | RESULTS, selected=_keep("hub_result", RESULTS, "")))
        if any(c["starred"] for c in d["clips"]):
            with reactive.isolate():
                on = bool(_get("hub_starred", False))
            parts.append(ui.input_checkbox("hub_starred", "Starred only", value=on))
        return ui.div(
            ui.layout_columns(*parts) if parts else None,
            None if types else ui.p("Clips aren't labeled by pitch yet. " + ("Once they are, you can watch one pitch at a time here." if app_state.role_name() == "Player" else "Set each clip's pitch type on Bullpen Tracking to watch one pitch at a time here."), class_="text-muted small"),
        )

    @reactive.calc
    def _shown():
        d = _data()
        if d is None:
            return []
        # A filter only counts while its control is on the page for this pitcher.
        types, kinds = {c["pitch_type"] for c in d["clips"]}, {c["session_type"] for c in d["clips"]}
        t, k, pen = _get("hub_type"), _get("hub_kind"), _get("hub_pen")
        starred = bool(_get("hub_starred", False)) and any(c["starred"] for c in d["clips"])
        return filter_clips(d["clips"], t if t in types else "", k if k in kinds else "", starred,
                            pen if pen in {pen_key(c) for c in d["clips"]} else "",
                            _get("hub_result") if any((c["chart"] or {}).get("score") is not None for c in d["clips"]) else "")

    @render.ui
    def hub_clip_picker():
        d = _data()
        if d is None or not d["clips"]:
            return None
        clips = _shown()
        if not clips:
            return ui.p("No clips match those filters.", class_="text-muted")
        keys = [c["key"] for c in clips]
        return ui.div(
            ui.input_select("hub_clip", f"Clip ({len(clips)})", choices=clip_choices(clips), selected=_keep("hub_clip", keys, keys[0]), width="100%"),
            ui.div(ui.input_action_button("hub_prev", "Previous", class_="btn-outline-secondary btn-sm"),
                   ui.input_action_button("hub_next", "Next", class_="btn-outline-secondary btn-sm ms-2"), class_="mb-2"),
        )

    def _find(name):
        key = _get(name, None)   # first, so nothing loads until the tab with this picker is open
        d = _data() if key else None
        return next((c for c in d["clips"] if c["key"] == key), None) if d else None

    @reactive.effect
    @reactive.event(input.hub_prev)
    def _prev():
        _move(-1)

    @reactive.effect
    @reactive.event(input.hub_next)
    def _next():
        _move(1)

    def _move(step):
        keys = [c["key"] for c in _shown()]
        now = _get("hub_clip", None)
        if keys:
            i = keys.index(now) + step if now in keys else 0
            ui.update_select("hub_clip", selected=keys[i % len(keys)])

    # The player only redraws for a new clip, so starring or adding a note doesn't restart the video.
    @reactive.calc
    def _clip_url():
        c = _find("hub_clip")
        return c["url"] if c else None

    _playing = reactive.Value(None)

    @reactive.effect
    def _sync_playing():
        _set_if_changed(_playing, _clip_url())

    @render.ui
    def hub_player():
        url = _playing()
        return render_video_clip(url, big=True) if url else None

    def _may_mark():
        """Pitching staff, or the pitcher in a bullpen he charted himself."""
        c, d = _find("hub_clip"), _data()
        pid = ((c or {}).get("chart") or {}).get("pitch_id")
        if pid is None or d is None or not d["can_write"]:
            return None
        db = get_session()
        try:
            p = db.query(CommandPitch).filter(CommandPitch.command_pitch_id == pid).first()
            player = app_state.role_name() == "Player"
            return pid if p is not None and p.bullpen.player_id == d["player_id"] and bullpen_log.can_change(
                db, p, app_state.user_id(), not player, get_player_id() if player else None) else None
        finally:
            db.close()

    @render.ui
    def hub_chart():
        """What's known about this pitch, beside its video: the score, the call
        and where it crossed on the zone, and any measured numbers."""
        c = _find("hub_clip")
        ch = c["chart"] if c else None
        if not ch:
            return None
        db = get_session()
        try:
            throws = db.query(Player.throws).filter(Player.player_id == get_player_id()).scalar()
        finally:
            db.close()
        mark = _may_mark() if ch["intended"] else None
        b, a = bullpen_log.side_labels(throws)
        key = [ui.span(ui.span(style="display:inline-block;width:12px;height:12px;border:2px dashed var(--gbo-gold);vertical-align:-2px;"), f" Called {ch['call']}")] if ch["call"] else []
        if ch["actual"]:
            key.append(ui.span(ui.span(style="display:inline-block;width:11px;height:11px;border-radius:50%;background:var(--gbo-crimson);vertical-align:-1px;"), " Crossed here"))
        facts = list(ch["data"])
        if ch["score"] in (0, 1) and ch["miss"]:
            facts.append(("Missed", ch["miss"]))
        elif ch["score"] is None and ch["inches"] and ch["miss"]:
            facts.append(("Missed", ch["miss"]))
        if ch["inches"] is not None:
            facts.append(("Distance from the call", f"{ch['inches']:.1f} in"))
        hint = None
        if mark:
            hint = ui.div(ui.span("Tap the zone to move the ball." if ch["marked"] else "Tap the zone to mark where it crossed.", class_="text-muted small"),
                          ui.tags.button("Clear", type="button", class_="btn btn-link btn-sm p-0 ms-2",
                                         onclick=f"Shiny.setInputValue('{session.ns('hub_spot_clear')}', {mark}, {{priority: 'event'}})") if ch["marked"] else None)
        elif not ch["actual"]:
            hint = ui.p("Where it crossed wasn't recorded.", class_="text-muted small mb-0")
        return ui_helpers.card(
            ui.div(ui.tags.b(str(ch["score"]), style="font-size:2rem;line-height:1;"), ui.span(" " + RESULTS[str(ch["score"])]), class_="mb-2") if ch["score"] is not None else None,
            ui.HTML(pitch_spot.render_svg(ch["intended"], ch["actual"], tap_input=session.ns("hub_spot") if mark else None, tap_id=mark)) if ch["intended"] or ch["actual"]
            else ui.p("No call on this pitch.", class_="text-muted small"),
            ui.div(ui.span(a), ui.span("from the mound"), ui.span(b), class_="text-muted small d-flex justify-content-between", style="max-width:340px;") if ch["intended"] or ch["actual"] else None,
            ui.div(*key, class_="small d-flex gap-3 mt-1") if key else None, hint,
            *[ui.div(ui.span(k, class_="text-muted"), ui.tags.b(v), class_="d-flex justify-content-between border-bottom py-1", style="max-width:340px;") for k, v in facts],
            title=c["label"], small=True)

    def _mark(pitch_id, spot):
        if pitch_id != _may_mark():   # the clip on screen, and one this user may change
            return
        db = get_session()
        try:
            bullpen_log.mark_spot(db, db.query(CommandPitch).filter(CommandPitch.command_pitch_id == pitch_id).first(), spot)
        except bullpen_log.LogError as e:
            ui.notification_show(str(e), type="warning", duration=6)
            return
        finally:
            db.close()
        _bump()

    @reactive.effect
    @reactive.event(input.hub_spot)
    def _tap_spot():
        t = input.hub_spot()
        _mark(int(t["id"]), (t["x"], t["z"]))

    @reactive.effect
    @reactive.event(input.hub_spot_clear)
    def _clear_spot():
        _mark(int(input.hub_spot_clear()), None)

    @render.ui
    def hub_clip_info():
        d, c = _data(), _find("hub_clip")
        if d is None or c is None:
            return None
        about = " · ".join(x for x in (_day(c["date"]), c["session_type"], c["label"]) if x)
        star = None
        if d["can_write"] and c["video_id"]:
            star = ui.input_action_button("hub_star", "★ Starred" if c["starred"] else "☆ Star this clip",
                                          class_="btn-sm " + ("btn-primary" if c["starred"] else "btn-outline-secondary"))
        mine = [n for n in d["notes"] if (c["video_id"] and n["video_id"] == c["video_id"])
                or (n["video_id"] is None and n["bullpen_id"] and n["bullpen_id"] == c["bullpen_id"])]
        return ui.div(
            ui.p(ui.strong(about), class_="mb-1 mt-2"),
            ui.p(c["detail"], class_="text-muted small mb-2") if c["detail"] and not c["chart"] else (ui.p(c["warn"], class_="text-warning small mb-2") if c["warn"] else None),
            star,
            ui_helpers.card(*([_note_card(n, d, show_about=n["video_id"] is None) for n in mine] or [ui.p("No feedback on this clip yet.", class_="text-muted mb-0")]),
                            title="Feedback", small=True, class_="mt-3"),
        )

    @reactive.calc
    def _note_target():
        """The clip the note box is for. The box redraws, empty, for each clip,
        so a note can only save to the clip it was written on."""
        c = _find("hub_clip")
        d = _data() if c else None
        if c is None or not d["can_write"] or not (c["video_id"] or c["bullpen_id"]):
            return None
        return {"key": c["key"], "player_id": d["player_id"], "video_id": c["video_id"], "bullpen_id": c["bullpen_id"],
                "name": f"{_day(c['date'])} · {c['label']}"}

    _form = reactive.Value(None)

    @reactive.effect
    def _sync_form():
        _set_if_changed(_form, _note_target())

    @render.ui
    def hub_note_form():
        f = _form()
        if f is None:
            return None
        about = {**({"clip": "This clip"} if f["video_id"] else {}), **({"pen": "The whole bullpen"} if f["bullpen_id"] else {})}
        who = "Your coaches can read this." if app_state.role_name() == "Player" else "The pitcher can read this."
        return ui.div(
            ui.input_text_area("hub_note_text", f"Add feedback: {f['name']}", placeholder="What to keep, what to change", rows=3, width="100%"),
            ui.input_radio_buttons("hub_note_about", None, choices=about, inline=True) if len(about) > 1 else None,
            ui.input_action_button("hub_note_save", "Save feedback", class_="btn-primary btn-sm"),
            ui.span(who, class_="text-muted small ms-2"),
            class_="mt-3",
        )

    def _write(fn):
        """Runs one save for the pitcher on screen; True if it went through."""
        d = _data()
        if d is None or not d["can_write"]:
            return False
        db = get_session()
        try:
            return fn(db, d)
        finally:
            db.close()

    @reactive.effect
    @reactive.event(input.hub_note_save)
    def _save_note():
        f = _form()
        if f is None:
            return
        if not (_get("hub_note_text") or "").strip():
            ui.notification_show("Write something first.", type="warning", duration=5)
            return
        on_clip = bool(f["video_id"]) and not (f["bullpen_id"] and _get("hub_note_about", "clip") == "pen")
        ok = _write(lambda db, d: d["player_id"] == f["player_id"] and hub.add_note(
            db, d["player_id"], app_state.user_id(), input.hub_note_text(),
            bullpen_id=None if on_clip else f["bullpen_id"], video_id=f["video_id"] if on_clip else None))
        if ok:
            ui.update_text_area("hub_note_text", value="")
            _bump()
        ui.notification_show("Feedback saved." if ok else "Couldn't save that.", type="message" if ok else "error", duration=5)

    @reactive.effect
    @reactive.event(input.hub_note_remove)
    def _remove_note():
        if _write(lambda db, d: hub.remove_note(db, d["player_id"], int(input.hub_note_remove()), app_state.user_id(),
                                                is_admin=app_state.role_name() == "Administrator")):
            _bump()

    @reactive.effect
    @reactive.event(input.hub_star)
    def _star():
        c = _find("hub_clip")
        if c is not None and c["video_id"] and _write(lambda db, d: hub.set_star(db, d["player_id"], c["video_id"], not c["starred"])):
            _bump()

    # ---------------------------------------------------------------- Compare
    @render.ui
    def hub_compare_type():
        d = _data()
        if d is None:
            return None
        if len(d["clips"]) < 2:
            return ui.p("Two clips are needed to compare.", class_="text-muted")
        types = sorted({c["pitch_type"] for c in d["clips"] if c["pitch_type"]})
        return ui.input_select("hub_cmp_type", "Pitch type", choices={"": "All pitches"} | {t: t for t in types},
                               selected=_keep("hub_cmp_type", types, "")) if types else None

    @render.ui
    def hub_compare_pickers():
        d = _data()
        if d is None or len(d["clips"]) < 2:
            return None
        t = _get("hub_cmp_type")
        clips = filter_clips(d["clips"], t if any(c["pitch_type"] == t for c in d["clips"]) else "")
        keys, choices = [c["key"] for c in clips], clip_choices(clips)
        # Start on the newest labeled clip against the oldest of the same pitch.
        right = next((c for c in clips if c["pitch_type"]), clips[0])
        left = [c for c in clips if c["pitch_type"] == right["pitch_type"]][-1]
        if left is right:
            left = next((c for c in reversed(clips) if c is not right), right)
        return ui.layout_columns(
            ui.input_select("hub_cmp_a", "Left", choices=choices, selected=_keep("hub_cmp_a", keys, left["key"]), width="100%"),
            ui.input_select("hub_cmp_b", "Right", choices=choices, selected=_keep("hub_cmp_b", keys, right["key"]), width="100%"),
        )

    _cmp = {"a": reactive.Value(None), "b": reactive.Value(None)}

    @reactive.effect
    def _sync_cmp():
        for side in ("a", "b"):
            c = _find(f"hub_cmp_{side}")
            _set_if_changed(_cmp[side], (c["url"], f"{_day(c['date'])} · {c['label']}", c["detail"]) if c else None)

    def _cmp_view(side):
        c = _cmp[side]()
        if c is None:
            return None
        return ui.div(render_video_clip(c[0], big=True), ui.p(ui.strong(c[1]), class_="small mb-0 mt-1"),
                      ui.p(c[2], class_="text-muted small") if c[2] else None)

    @render.ui
    def hub_cmp_left():
        return _cmp_view("a")

    @render.ui
    def hub_cmp_right():
        return _cmp_view("b")

    # Redrawn only when the clip list changes, so a star or a note elsewhere
    # doesn't wipe an overlay that's already lined up.
    _overlay_clips = reactive.Value(((), 0))

    @reactive.effect
    def _sync_overlay():
        if "compare" not in (_get("dash_tab"), _get("my_tab")):   # nothing to load until Compare is open
            return
        d = _data()
        found = [] if d is None else [(_day(c["date"]) + (f" · {c['session_type']}" if c["session_type"] else ""), (c["date"].strftime("%b %-d") + " · " if c["date"] else "") + c["label"], drive_file_id(c["url"])) for c in d["clips"]]
        usable = tuple(x for x in found if x[2])
        _set_if_changed(_overlay_clips, (usable, len(found) - len(usable)))

    @render.ui
    def hub_overlay():
        (clips, left_out), links = _overlay_clips(), []
        if clips:
            db = get_session()
            try:
                key = signing_key(db)
            finally:
                db.close()
            links = [(group, label, clip_link(key, file_id)) for group, label, file_id in clips] if key else []
        return overlay_ui(links, left_out)

    # ---------------------------------------------------------------- Progress
    @reactive.calc
    def _prog():
        d = _data()
        full = _get("hub_prog_scope", "full") != "all"
        return ({}, []) if d is None else (hub.progress_options(d["sessions"], full), d["sessions"])

    @render.ui
    def hub_progress_scope():
        d = _data()
        if d is None or not hub.progress_options(d["sessions"], full_only=False):
            return None
        return ui.input_radio_buttons("hub_prog_scope", None, inline=True, selected=_keep("hub_prog_scope", ("full", "all"), "full"),
                                      choices={"full": "Full bullpens", "all": "Include short box, touch and feel, recovery"})

    @render.ui
    def hub_execution_trend():
        d = _data()
        full = _get("hub_prog_scope", "full") != "all"
        lines = [] if d is None else hub.execution_lines(d["sessions"], full)
        if not lines:
            return None
        series = [(t, "var(--gbo-text)" if t == "All pitches" else get_pitch_color(t), pts) for t, pts in lines]
        return ui_helpers.card(
            *[ui.div(ui.HTML(multi_line_chart.render_svg(series, name="Execution score by pitch type", narrow=narrow)), class_=cls)
              for narrow, cls in ((False, "d-none d-md-block"), (True, "d-md-none"))],
            ui.p("Points earned out of the most possible: 2 for hit spot, 1 for close. A pitch type needs 5 scored pitches in a bullpen to get a dot.", class_="text-muted small mb-0"),
            title="Execution score by pitch type (%)", class_="mb-4")

    @render.ui
    def hub_progress_pick():
        d = _data()
        if d is None:
            return None
        opts, _rows = _prog()
        if not opts:
            return ui_helpers.empty_state("Nothing to chart yet. Progress fills in once a bullpen has radar velo, scored or marked pitches, or Rapsodo data.")
        pick = _keep("hub_prog_type", opts, next(iter(opts)))
        return ui.layout_columns(
            ui.input_select("hub_prog_type", "Pitch type", choices={t: t for t in opts}, selected=pick),
            ui.output_ui("hub_progress_metric"),
        )

    @render.ui
    def hub_progress_metric():
        opts, _rows = _prog()
        metrics = opts.get(_get("hub_prog_type"), [])
        if not metrics:
            return None
        return ui.input_select("hub_prog_metric", "What to track", choices={m: hub.METRICS[m][0] for m in metrics},
                               selected=_keep("hub_prog_metric", metrics, metrics[0]))

    @render.ui
    def hub_progress_chart():
        opts, rows = _prog()
        t, m = _get("hub_prog_type"), _get("hub_prog_metric")
        if t not in opts or m not in opts[t]:
            return None
        full = _get("hub_prog_scope", "full") != "all"
        points = hub.progress_points(rows, t, m, full)
        label, unit, dp = hub.METRICS[m]
        velo = m.startswith("velo")
        table = [{"Date": _day(d), label: _fmt(v, unit, dp), "Pitches": str(n), **({"Measured by": src} if velo else {})} for d, v, n, src in reversed(points)]
        mixed = len({p[3] for p in points}) > 1
        change = None
        if mixed:
            change = ui.p("Some of these are Rapsodo and some are a radar gun. The two can read differently, so compare bullpens measured the same way.", class_="mb-2")
        elif len(points) > 1:
            diff = points[-1][1] - points[0][1]
            change = ui.p(f"{'+' if diff > 0 else ''}{_fmt(diff, unit, dp)} from {_day(points[0][0])} to {_day(points[-1][0])}.", class_="mb-2")
        return ui_helpers.card(
            *[ui.div(ui.HTML(progress_chart.render_svg([(d, v) for d, v, _n, _src in points], unit=unit, name=f"{t} {label}", narrow=narrow)), class_=cls)
              for narrow, cls in ((False, "d-none d-md-block"), (True, "d-md-none"))],
            change or ui.p("One bullpen so far. The line starts with the next one.", class_="text-muted"),
            ui_helpers.render_dict_table(table),
            ui.p("Needs at least 5 pitches with both the called spot and where it went. " + ("Smaller is better." if m == "miss" else "Higher is better."), class_="text-muted small mb-0") if m in ("miss", "exec") else None,
            ui.p("Hit spot % is the share of scored pitches given a 2. " if m == "hit" else "Points earned out of the most possible: 2 for hit spot, 1 for close. ", "Needs at least 5 scored pitches. Higher is better.", class_="text-muted small mb-0") if m in ("hit", "exec_score") else None,
            title=f"{t}: {label}", class_="mt-3",
        )

    return {
        "overview": ui.output_ui("hub_home"),
        "video": ui.div(ui.output_ui("hub_video_filters"), ui.output_ui("hub_clip_picker"),
                        ui.layout_columns(ui.output_ui("hub_player"), ui.output_ui("hub_chart"), col_widths={"sm": 12, "md": [8, 4]}),
                        ui.output_ui("hub_clip_info"), ui.output_ui("hub_note_form")),
        "compare": ui.div(
            ui.output_ui("hub_compare_type"), ui.output_ui("hub_compare_pickers"),
            ui.layout_columns(ui.output_ui("hub_cmp_left"), ui.output_ui("hub_cmp_right"), col_widths={"sm": 6}),
            ui_helpers.card(ui.output_ui("hub_overlay"), title="Tunnel overlay", class_="mt-4"),
        ),
        "progress": ui.div(ui.output_ui("hub_progress_scope"), ui.output_ui("hub_execution_trend"), ui.output_ui("hub_progress_pick"), ui.output_ui("hub_progress_chart")),
        "refresh": _bump,
        "open_report": _report_id.set,
        "tick": _tick,
    }
