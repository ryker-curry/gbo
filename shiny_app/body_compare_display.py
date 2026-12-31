"""
GBO -- "Fastball vs. his other pitches" card (Dec 2026, Ryker: a visual that
shows release and joint differences by pitch type while he's pitching).

Pitcher Deep Dive > Arsenal, under Release. Staff only: it can show how a
pitcher tips, and Ryker keeps that away from players. Hidden for the guest
login.

Two stick figures from the AWRE side camera (his typical body position on each
pitch, lined up at release) plus the differences that held up. The work is
done in the gbo-tracker project (tools/pitch_overlay); GBO only stores and
draws the result, so there's no video here and nothing to recompute.

What to trust:
  * Differences are measured inside the same game and base state.
  * "Steady" = clearly not chance, in 3+ games. "Early look" = clearly not
    chance, but from fewer pitches or games.
  * The camera runs at 30 frames a second, so release height itself comes from
    Rapsodo, never from the video.
"""

import json

from htmltools import Tag
from shiny import ui
from sqlalchemy import func
from sqlalchemy.orm import joinedload

import ui_helpers
from models import PitchBodyCompare, PitchType, RapsodoPitch
from pitch_type_config import get_pitch_color

MIN_RAPSODO = 8   # release readings needed on each pitch
JOINTS = (0, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16)

# measure: (moment, what it is, unit, word if plus, word if minus)
MEASURES = {
    "lift_hands": ("Leg lift", "Hands (from his hips)", "in", "higher", "lower"),
    "lift_trunk": ("Leg lift", "Trunk", "°", "more toward the plate", "farther back"),
    "fs_glove": ("Foot strike", "Glove", "in", "higher", "lower"),
    "fs_hand": ("Foot strike", "Throwing hand", "in", "higher", "lower"),
    "fs_trunk": ("Foot strike", "Trunk", "°", "more toward the plate", "farther back"),
    "stride": ("Foot strike", "Stride", "in", "longer", "shorter"),
    "rel_elbow": ("Release", "Elbow at its highest", "in", "higher", "lower"),
    "rel_shoulder": ("Release", "Shoulder", "in", "higher", "lower"),
    "tilt_max": ("Finish", "Trunk lean after release", "°", "farther forward", "more upright"),
}

# How big a difference has to be to count (same as tools/pitch_overlay/build_cards.py).
MIN_SIZE = {"lift_hands": 1, "lift_trunk": 2, "fs_glove": 1, "fs_hand": 2, "fs_trunk": 2, "stride": 2, "rel_elbow": .75, "rel_shoulder": .75, "tilt_max": 3}
AT = {"Leg lift": 0, "Foot strike": 1, "Release": 2, "Finish": 3}
# Pitches grouped for "is this normal on our staff": a curveball is compared with the staff's sliders and curveballs.
FAMILY = {"Slider": "breaking balls", "Curveball": "breaking balls", "Changeup": "offspeed", "Splitter": "offspeed", "Cutter": "cutters"}
MIN_OTHERS = 6    # other pitchers needed before saying what's common


def staff_sizes(db):
    """{(pitch family, measure): {player_id: his average difference}}"""
    out = {}
    q = db.query(PitchBodyCompare.player_id, PitchType.type_name, PitchBodyCompare.payload["stats"]).join(PitchType, PitchType.pitch_type_id == PitchBodyCompare.pitch_type_id)
    for pid, name, stats in q.all():
        for k, v in (stats or {}).items():
            out.setdefault((FAMILY.get(name), k), {}).setdefault(pid, []).append(v["diff"])
    return {k: {p: sum(x) / len(x) for p, x in d.items()} for k, d in out.items()}


def staff_note(sizes, player_id, pitch_name, key, diff):
    """("common" | "unusual" | "", text) against the other tracked pitchers, or None if too few."""
    fam = FAMILY.get(pitch_name)
    others = [v for p, v in sizes.get((fam, key), {}).items() if p != player_id] if fam else []
    if len(others) < MIN_OTHERS:
        return None
    n = sum(v * diff > 0 and abs(v) >= MIN_SIZE[key] for v in others)
    kind = "common" if n * 2 >= len(others) else "unusual" if n * 4 <= len(others) else ""
    lead = {"common": "Common on our staff", "unusual": "Unusual for our staff", "": "Some of our staff"}[kind]
    return kind, f"{lead}: {n} of {len(others)} others"


def finding(key, s):
    """One difference as a dict, or None if it isn't clear."""
    if s is None or s["status"] == "none":
        return None
    moment, part, unit, plus, minus = MEASURES[key]
    size = f"{abs(s['diff']):.1f}{' in' if unit == 'in' else '°'}"
    return {"key": key, "moment": moment, "text": f"{part} {size} {plus if s['diff'] > 0 else minus}",
            "steady": s["status"] == "real", "games": s["games"], "agree": s["agree"], "seen": s.get("seen", True)}


def rapsodo_gap(days):
    """Release height of the pitch minus the fastball, in inches. Only days he
    threw both, so a change over the season can't pass for a pitch difference.
    days = [(pitch avg ft, pitch n, fastball avg ft, fastball n)]. None if short."""
    if min(sum(d[1] for d in days), sum(d[3] for d in days)) < MIN_RAPSODO:
        return None
    w = [d[1] * d[3] / (d[1] + d[3]) for d in days]
    return 12 * sum(k * (d[0] - d[2]) for k, d in zip(w, days)) / sum(w)


def takeaway(name, finds, gap):
    """The lines a coach should read first."""
    before = [f for f in finds if f["moment"] in ("Leg lift", "Foot strike")]
    steady = [f for f in before if f["steady"]]
    if steady:
        out = [f"There's a steady difference before release, at {' and '.join(dict.fromkeys(f['moment'].lower() for f in steady))}. Check it on video from the hitter's view before calling it a tip."]
    elif before:
        out = ["Early look only: something may be different before release. It needs more pitches or games."]
    else:
        out = ["Nothing clear before release from the side. That doesn't rule out a tip, since this camera can't see his grip or the hitter's view."]
    if gap is not None and abs(gap) >= 1:
        out.append(f"Rapsodo has the {name.lower()} coming out {abs(gap):.1f} in {'lower' if gap < 0 else 'higher'} than the fastball.")
        elbow = next((f for f in finds if f["key"] == "rel_elbow" and f["steady"]), None)
        if elbow and ("lower" in elbow["text"]) != (gap < 0):
            out.append("The video has his elbow going the other way, so the two don't agree here.")
    return out


def _figure(frames, lefty=False):
    """Stored figures all throw to the right (lefties were flipped to compare).
    Turn a lefty back around so he looks like a lefty."""
    k = -1 if lefty else 1
    return [[c for j in JOINTS for c in (k * f[j][0], f[j][1])] for f in frames]


def _findings_ui(finds):
    if not finds:
        return ui.p("Nothing clear yet. His body looks the same on both from the side, or there aren't enough pitches to tell.", class_="text-muted mb-0")
    rows, last = [], None
    for f in finds:
        chip = ui.span("Steady" if f["steady"] else "Early look", class_=f"gbo-chip {'gbo-chip-good' if f['steady'] else 'gbo-chip-neutral'}")
        note = f.get("staff")
        rows.append(ui.tags.button(
            ui.span(f["moment"] if f["moment"] != last else "", class_="gbo-bc-when"),
            ui.span(
                f["text"],
                ui.span(f"{f['agree']} of {f['games']} game{'s' if f['games'] != 1 else ''}" + ("" if f["seen"] else ". Hard to see in the picture"), class_="gbo-bc-when"),
                ui.span(note[1], class_=f"gbo-bc-when gbo-bc-{note[0] or 'some'}") if note else None,
                class_="gbo-bc-what"),
            chip, {"type": "button", "data-bc-find": f["key"]}, class_="gbo-bc-row"))
        last = f["moment"]
    return ui.div(ui.div("Tap one to see it in the picture.", class_="gbo-bc-when mb-1"), *rows)


def _rapsodo(db, player_id):
    """{day: {pitch_type_id: (avg release height ft, n)}}, games and bullpens."""
    day = func.date(RapsodoPitch.pitch_date)
    out = {}
    for d, t, h, n in (db.query(day, RapsodoPitch.pitch_type_id, func.avg(RapsodoPitch.release_height), func.count(RapsodoPitch.release_height))
                       .filter(RapsodoPitch.player_id == player_id, RapsodoPitch.release_height.isnot(None), RapsodoPitch.pitch_date.isnot(None))
                       .group_by(day, RapsodoPitch.pitch_type_id).all()):
        out.setdefault(d, {})[t] = (float(h), int(n))
    return out


def card(db, player_id):
    rows = (db.query(PitchBodyCompare).options(joinedload(PitchBodyCompare.pitch_type), joinedload(PitchBodyCompare.fastball_type))
            .filter(PitchBodyCompare.player_id == player_id).order_by(PitchBodyCompare.n_pitch.desc(), PitchBodyCompare.pitch_body_compare_id).all())
    if not rows:
        return None
    readings = _rapsodo(db, player_id)
    panels, data = [], []
    sizes = staff_sizes(db)
    fb_name = rows[0].fastball_type.type_name
    for i, r in enumerate(rows):
        name, stats = r.pitch_type.type_name, r.payload["stats"]
        finds = [f for f in (finding(k, stats.get(k)) for k in MEASURES) if f]
        for f in finds:
            f["staff"] = staff_note(sizes, player_id, name, f["key"], stats[f["key"]]["diff"])
        gap = rapsodo_gap([d[r.pitch_type_id] + d[r.fastball_type_id] for d in readings.values() if r.pitch_type_id in d and r.fastball_type_id in d])
        data.append({"name": name, "color": get_pitch_color(name), "lefty": bool(r.payload.get("lefty")), "fb": _figure(r.payload["fb"], r.payload.get("lefty")), "alt": _figure(r.payload["alt"], r.payload.get("lefty")), "at": r.payload["at"],
                     "finds": {f["key"]: {"at": AT[f["moment"]], "text": f["text"], "seen": f["seen"]} for f in finds}})
        panels.append(ui.div(
            {"data-bc-panel": str(i), "style": "" if i == 0 else "display:none;"},
            ui.p(ui.strong(" ".join(takeaway(name, finds, gap))), class_="mb-2"),
            _findings_ui(finds),
            ui.p(f"{r.n_fastball} fastballs and {r.n_pitch} {name.lower()}s from {r.games} game{'s' if r.games != 1 else ''}, "
                 f"{r.first_date:%b %-d, %Y} to {r.last_date:%b %-d, %Y}. All of it is compared to his {fb_name}.", class_="text-muted small mt-3 mb-0"),
        ))
    payload = json.dumps({"fb": {"name": fb_name, "color": "#F4F1E4"}, "pitches": data}, separators=(",", ":")).replace("</", "<\\/")
    btn = lambda label, **a: ui.tags.button(label, {"type": "button", **{k.replace("_", "-"): v for k, v in a.items()}}, class_="btn btn-sm btn-outline-secondary")
    return ui_helpers.card(
        Tag("gbo-body-compare",
        ui.tags.script(ui.HTML(payload), type="application/json"),
        ui.div(*[btn(d["name"], data_bc_pitch=str(i)) for i, d in enumerate(data)], class_="gbo-bc-btns") if len(data) > 1 else None,
        ui.div(
            ui.div(
                ui.div({"data-bc": "legend"}, class_="gbo-bc-legend"),
                ui.div({"data-bc": "stage"}, class_="gbo-bc-stage"),
                ui.div(*[btn(m, data_bc_at=str(i)) for i, m in enumerate(("Leg lift", "Foot strike", "Release", "Finish"))], class_="gbo-bc-btns mt-2"),
                ui.div(btn("Play", data_bc="play"), ui.tags.input({"type": "range", "min": "0", "max": "36", "step": "1", "value": "0", "data-bc": "time", "aria-label": "Move through the delivery"}), class_="gbo-bc-bar"),
            ),
            ui.div(*panels),
            class_="gbo-bc-grid",
        ),
        ui.tags.details(
            ui.tags.summary("How to read this"),
            ui.tags.ul(
                ui.tags.li("The figures are his typical body position on each pitch, from the AWRE side camera (30 frames a second). Righties throw to the right, lefties to the left."),
                ui.tags.li("The list is the measurement. The picture is an average, so sizes won't match exactly."),
                ui.tags.li(ui.strong("Steady: "), "at least 10 of the pitch, 3 or more games, and no more than one game going the other way."),
                ui.tags.li(ui.strong("Early look: "), "probably real, but from fewer pitches or games."),
                ui.tags.li(ui.strong("Common on our staff: "), "at least half of the other pitchers we've tracked go the same way by a meaningful amount on that kind of pitch (sliders and curveballs together, changeups and splitters together). Not every one of those is clear on its own. ",
                           ui.strong("Unusual: "), "a quarter of them or fewer do. Neither one is good or bad by itself."),
                ui.tags.li("Rapsodo release height uses games and bullpens, only days he threw both pitches."),
            ), class_="gbo-bc-how"),
        ),
        title="Fastball vs. his other pitches", right="Staff only", class_="mt-3",
    )


BODY_COMPARE_CSS = """
gbo-body-compare { display: block; }
.gbo-bc-grid { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr); gap: 22px; align-items: start; }
@media (max-width: 860px) { .gbo-bc-grid { grid-template-columns: minmax(0, 1fr); gap: 14px; } }
.gbo-bc-stage svg { display: block; width: 100%; background: #14151A; border-radius: 12px; }
.gbo-bc-btns { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.gbo-bc-btns .btn { min-height: 38px; }
.gbo-bc-btns .btn.on { background: var(--gbo-crimson); border-color: var(--gbo-crimson); color: #fff; }
@media (max-width: 480px) { .gbo-bc-row { grid-template-columns: 62px minmax(0, 1fr) auto !important; gap: 6px !important; padding-left: 6px !important; padding-right: 4px !important; } .gbo-bc-btns .btn { padding-left: 9px; padding-right: 9px; } }
.gbo-bc-bar { display: flex; gap: 10px; align-items: center; }
.gbo-bc-bar input { flex: 1; accent-color: var(--gbo-crimson); }
.gbo-bc-bar .btn { min-width: 74px; min-height: 38px; }
.gbo-bc-legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: .85rem; margin-bottom: 8px; }
.gbo-bc-legend i { display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 6px; vertical-align: -1px; border: 1px solid rgba(128,128,128,.6); }
.gbo-bc-row { display: grid; grid-template-columns: 84px minmax(0, 1fr) auto; gap: 10px; align-items: center; padding: 9px 8px; border: 0; border-top: 1px solid var(--gbo-border); background: none; color: inherit; font: inherit; text-align: left; width: 100%; cursor: pointer; }
.gbo-bc-row:hover { background: rgba(128,128,128,.10); }
.gbo-bc-row.on { background: rgba(128,128,128,.16); box-shadow: inset 3px 0 0 var(--gbo-crimson); }
.gbo-bc-what > span { display: block; }
.gbo-bc-unusual { color: var(--gbo-text); }
.gbo-bc-how { margin-top: 14px; font-size: .85rem; color: var(--gbo-text-muted); }
.gbo-bc-how summary { cursor: pointer; padding: 6px 0; text-decoration: underline; text-underline-offset: 3px; }
.gbo-bc-how ul { margin: 6px 0 0; padding-left: 18px; }
.gbo-bc-how li { margin-bottom: 4px; }
.gbo-bc-when { font-size: .78rem; color: var(--gbo-text-muted); }
"""

# Joints arrive in JOINTS order: 0 nose, 1/2 shoulders, 3/4 elbows, 5/6 wrists, 7/8 hips, 9/10 knees, 11/12 ankles
# (first of each pair = glove side / front leg).
BODY_COMPARE_JS = r"""
(function () {
  if (customElements.get('gbo-body-compare')) return;
  var BONES = [[1,2],[1,7],[2,8],[7,8],[7,9],[9,11],[8,10],[10,12],[2,4],[4,6],[1,3],[3,5]];
  // what lights up for each difference: bones (index in BONES), joints, and whether it's a height (dashed lines) or a lean
  var HI = { lift_hands: { b: [9, 11], j: [5, 6] }, fs_glove: { b: [10, 11], j: [5], y: 1 }, fs_hand: { b: [8, 9], j: [6], y: 1 }, rel_elbow: { b: [8, 9], j: [4], y: 1, peak: 1 },
    rel_shoulder: { b: [0, 8], j: [2], y: 1 }, lift_trunk: { b: [0, 1, 2, 3], lean: 1 }, fs_trunk: { b: [0, 1, 2, 3], lean: 1 }, tilt_max: { b: [0, 1, 2, 3], lean: 1 }, stride: { b: [4, 5, 6, 7], j: [11, 12] } };
  function esc(t) { var d = document.createElement('i'); d.textContent = t; return d.innerHTML.replace(/"/g, '&quot;'); }
  customElements.define('gbo-body-compare', class extends HTMLElement {
    connectedCallback() { var me = this; requestAnimationFrame(function () { if (me.isConnected && !me.ready) me.start(); }); }
    disconnectedCallback() { clearInterval(this.timer); this.timer = null; }
    $(s) { return this.querySelector(s); }
    start() {
      var src = this.$('script[type="application/json"]'); if (!src) return;
      this.ready = true; this.d = JSON.parse(src.textContent); this.p = 0; var me = this; this.first();
      this.addEventListener('click', function (e) {
        var b = e.target.closest('button'); if (!b) return;
        if (b.dataset.bcPitch !== undefined) { me.stop(); me.p = +b.dataset.bcPitch; me.first(); me.draw(); }
        else if (b.dataset.bcFind) { me.stop(); me.pick(b.dataset.bcFind); me.draw(); }
        else if (b.dataset.bcAt !== undefined) { me.stop(); me.h = null; me.f = me.d.pitches[me.p].at[+b.dataset.bcAt]; me.draw(); }
        else if (b.dataset.bc === 'play') { me.timer ? me.stop() : me.play(); }
      });
      this.$('[data-bc="time"]').addEventListener('input', function (e) { me.stop(); me.h = null; me.f = +e.target.value; me.draw(); });
      this.draw();
    }
    pick(k) { var o = this.d.pitches[this.p]; this.h = k; this.f = o.at[o.finds[k].at]; }
    first() {   // open on his elbow gap if there is one, else the first difference you can see
      var o = this.d.pitches[this.p], F = o.finds, ks = Object.keys(F).filter(function (k) { return F[k].seen; });
      if (ks.length) this.pick(ks.indexOf('rel_elbow') >= 0 ? 'rel_elbow' : ks[0]); else { this.h = null; this.f = o.at[2]; }
    }
    stop() { clearInterval(this.timer); this.timer = null; this.$('[data-bc="play"]').textContent = 'Play'; }
    play() {   // about 1/5 speed, with a beat at release
      var me = this, wait = 0; this.h = null; if (this.f >= 36) this.f = 0; this.$('[data-bc="play"]').textContent = 'Pause';
      this.timer = setInterval(function () {
        if (!me.isConnected) return me.stop();
        if (wait > 0) { wait--; return; }
        me.f = me.f >= 36 ? 0 : me.f + 1; me.draw();
        if (me.f === me.d.pitches[me.p].at[2] || me.f === 36) wait = 7;
      }, 160);
    }
    figure(k, color, at, w) {
      var P = function (j) { return (k[2 * j] / 10).toFixed(1) + ',' + (k[2 * j + 1] / 10).toFixed(1); }, i = this.f, h = this.h && HI[this.h], out = '', skip = {};
      if (i > at[1]) skip[7] = 1;                    // the dragging back foot
      if (i > at[1] + 2) { skip[10] = 1; skip[11] = 1; }   // the glove arm behind his body: the camera can't see them
      [['#0B0C0F', w + 1.2], [color, w]].forEach(function (s) {
        BONES.forEach(function (b, n) { if (!skip[n]) out += '<path d="M' + P(b[0]) + 'L' + P(b[1]) + '" stroke="' + s[0] + '" stroke-width="' + s[1] + '" stroke-linecap="round" fill="none"' + (h && h.b.indexOf(n) < 0 ? ' opacity=".28"' : '') + '/>'; });
        var c = P(0).split(','); out += '<circle cx="' + c[0] + '" cy="' + c[1] + '" r="4.6" fill="none" stroke="' + s[0] + '" stroke-width="' + s[1] + '"' + (h ? ' opacity=".28"' : '') + '/>';
      });
      if (h && h.j) h.j.forEach(function (j) { var c = P(j).split(','); out += '<circle data-hi="1" cx="' + c[0] + '" cy="' + c[1] + '" r="' + (w > 2 ? 2.6 : 1.7) + '" fill="' + color + '" stroke="#0B0C0F" stroke-width=".6"/>'; });
      return out;
    }
    marks(a, b, o) {   // dashed lines or trunk lines for the picked difference, and the points the close-up must hold
      var h = HI[this.h], F = o.finds[this.h], pts = [], out = '', s = o.lefty ? -1 : 1, two = [[a, this.d.fb.color, o.fb], [b, o.color, o.alt]];
      var mid = function (k, p, q) { return [(k[2 * p] + k[2 * q]) / 20, (k[2 * p + 1] + k[2 * q + 1]) / 20]; };
      two.forEach(function (z) { h.b.forEach(function (n) { BONES[n].forEach(function (j) { pts.push([z[0][2 * j] / 10, z[0][2 * j + 1] / 10]); }); }); });
      if (h.lean) two.forEach(function (z) {
        var q = mid(z[0], 7, 8), t = mid(z[0], 1, 2), e = [q[0] + (t[0] - q[0]) * 1.45, q[1] + (t[1] - q[1]) * 1.45]; pts.push(e);
        out += '<path data-hi="1" d="M' + q + 'L' + e + '" stroke="' + z[1] + '" stroke-width="1" stroke-dasharray="2 1.4"/>'; });
      if (h.y && F.seen) {
        var x = s * Math.min(s * a[2 * h.j[0]], s * b[2 * h.j[0]]) / 10; if (this.h === 'fs_glove') x = s * Math.max(s * a[2 * h.j[0]], s * b[2 * h.j[0]]) / 10 + s * 18;
        two.forEach(function (z) { var y = (h.peak ? Math.min.apply(null, z[2].slice(22, 36).map(function (k) { return k[9]; })) : z[0][2 * h.j[0] + 1]) / 10;
          pts.push([x - s * 16, y], [x - s * 2, y]); out += '<path data-hi="1" d="M' + (x - s * 16) + ',' + y + 'H' + (x - s * 2) + '" stroke="' + z[1] + '" stroke-width=".8" stroke-dasharray="1.8 1.2"/>'; });
      }
      var X = pts.map(function (p) { return p[0]; }), Y = pts.map(function (p) { return p[1]; }), x0 = Math.min.apply(null, X) - 6, x1 = Math.max.apply(null, X) + 6, y0 = Math.min.apply(null, Y) - 6, y1 = Math.max.apply(null, Y) + 6;
      var w = Math.max(44, x1 - x0, (y1 - y0) / .75); return { svg: out, box: [(x0 + x1 - w) / 2, (y0 + y1 - w * .75) / 2, w, w * .75] };
    }
    fit(o) {   // room for his whole delivery, same 4:3 shape as the close-up
      var x0 = 1e9, x1 = -1e9, y0 = 1e9; o.fb.concat(o.alt).forEach(function (k) { for (var j = 0; j < k.length; j += 2) { x0 = Math.min(x0, k[j]); x1 = Math.max(x1, k[j]); y0 = Math.min(y0, k[j + 1]); } });
      x0 = x0 / 10 - 7; x1 = x1 / 10 + 7; y0 = y0 / 10 - 7; var h = Math.max(8 - y0, (x1 - x0) * .75), w = h / .75;
      return [(x0 + x1) / 2 - w / 2, 8 - h, w, h];
    }
    draw() {
      var o = this.d.pitches[this.p], me = this, f = this.f, a = o.fb[f], b = o.alt[f], m = this.h ? this.marks(a, b, o) : null, near = m || f === o.at[2] || f === o.at[3], box;
      if (m) box = m.box;
      else if (near) { var cx = (a[4] + b[4]) / 20, cy = (a[5] + b[5]) / 20; box = [cx - 32, cy - 24, 64, 48]; }   // upper body
      else box = o.box || (o.box = this.fit(o));
      var w = near ? 0 : 1, zoom = m ? o.finds[this.h].text + (!o.finds[this.h].seen ? ' (hard to see here)' : this.h === 'rel_elbow' ? '. Dashed lines: highest point of each elbow' : '') : near ? 'Zoomed in' : '';
      this.$('[data-bc="stage"]').innerHTML = '<svg viewBox="' + box.join(' ') + '" role="img" aria-label="Side view of his body on the fastball and the ' + esc(o.name) + '">' +
        (w ? '<path d="M' + box[0] + ',3h' + box[2] + '" stroke="#3A3D46" stroke-width=".8"/>' : '') + this.figure(a, this.d.fb.color, o.at, 3.4) + this.figure(b, o.color, o.at, 1.5) + (m ? m.svg : '') + '</svg>';
      this.$('[data-bc="legend"]').innerHTML = [this.d.fb, o].map(function (x) { return '<span><i style="background:' + x.color + '"></i>' + esc(x.name) + '</span>'; }).join('') + (zoom ? '<span class="' + (m ? '' : 'text-muted') + '">' + esc(zoom) + '</span>' : '');
      this.$('[data-bc="time"]').value = f;
      this.querySelectorAll('[data-bc-pitch]').forEach(function (x) { x.classList.toggle('on', +x.dataset.bcPitch === me.p); });
      this.querySelectorAll('[data-bc-at]').forEach(function (x) { x.classList.toggle('on', o.at[+x.dataset.bcAt] === f); });
      this.querySelector('[data-bc-at="0"]').textContent = o.at[0] <= 1 ? 'After leg lift' : 'Leg lift';   // the clip can start after his knee peaks
      this.querySelectorAll('[data-bc-find]').forEach(function (x) { var on = x.dataset.bcFind === me.h && +x.closest('[data-bc-panel]').dataset.bcPanel === me.p; x.classList.toggle('on', on); x.setAttribute('aria-pressed', on); });
      this.querySelectorAll('[data-bc-panel]').forEach(function (x) { x.style.display = +x.dataset.bcPanel === me.p ? '' : 'none'; });
    }
  });
})();
"""
