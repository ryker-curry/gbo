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
from models import PitchBodyCompare, RapsodoPitch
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
        rows.append(ui.div(ui.div(f["moment"] if f["moment"] != last else "", class_="gbo-bc-when"), ui.div(
            f["text"], ui.div(f"{f['agree']} of {f['games']} game{'s' if f['games'] != 1 else ''}" + ("" if f["seen"] else ". Hard to see in the picture"), class_="gbo-bc-when"),
            class_="gbo-bc-what"), chip, class_="gbo-bc-row"))
        last = f["moment"]
    return ui.div(*rows)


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
    fb_name = rows[0].fastball_type.type_name
    for i, r in enumerate(rows):
        name, stats = r.pitch_type.type_name, r.payload["stats"]
        finds = [f for f in (finding(k, stats.get(k)) for k in MEASURES) if f]
        gap = rapsodo_gap([d[r.pitch_type_id] + d[r.fastball_type_id] for d in readings.values() if r.pitch_type_id in d and r.fastball_type_id in d])
        data.append({"name": name, "color": get_pitch_color(name), "lefty": bool(r.payload.get("lefty")), "fb": _figure(r.payload["fb"], r.payload.get("lefty")), "alt": _figure(r.payload["alt"], r.payload.get("lefty")), "at": r.payload["at"]})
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
        ui.p("Typical body position on each pitch, from the AWRE side camera at 30 frames a second. Righties throw to the right, lefties to the left. "
             "The list is the measurement and the picture is an average, so sizes won't match exactly. "
             "Steady: at least 10 of the pitch, 3 or more games, and no more than one game going the other way. Early look: probably real, but from fewer pitches or games. "
             "Rapsodo uses games and bullpens, only days he threw both pitches.", class_="text-muted small mt-3 mb-0"),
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
@media (max-width: 480px) { .gbo-bc-btns .btn { padding-left: 9px; padding-right: 9px; } }
.gbo-bc-bar { display: flex; gap: 10px; align-items: center; }
.gbo-bc-bar input { flex: 1; accent-color: var(--gbo-crimson); }
.gbo-bc-bar .btn { min-width: 74px; min-height: 38px; }
.gbo-bc-legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: .85rem; margin-bottom: 8px; }
.gbo-bc-legend i { display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 6px; vertical-align: -1px; border: 1px solid rgba(128,128,128,.6); }
.gbo-bc-row { display: grid; grid-template-columns: 84px minmax(0, 1fr) auto; gap: 10px; align-items: center; padding: 9px 0; border-top: 1px solid var(--gbo-border); }
.gbo-bc-when { font-size: .78rem; color: var(--gbo-text-muted); }
"""

# Joints arrive in JOINTS order: 0 nose, 1/2 shoulders, 3/4 elbows, 5/6 wrists, 7/8 hips, 9/10 knees, 11/12 ankles
# (first of each pair = glove side / front leg).
BODY_COMPARE_JS = r"""
(function () {
  if (customElements.get('gbo-body-compare')) return;
  var BONES = [[1,2],[1,7],[2,8],[7,8],[7,9],[9,11],[8,10],[10,12],[2,4],[4,6],[1,3],[3,5]];
  function esc(t) { var d = document.createElement('i'); d.textContent = t; return d.innerHTML.replace(/"/g, '&quot;'); }
  customElements.define('gbo-body-compare', class extends HTMLElement {
    connectedCallback() { var me = this; requestAnimationFrame(function () { if (me.isConnected && !me.ready) me.start(); }); }
    disconnectedCallback() { clearInterval(this.timer); this.timer = null; }
    $(s) { return this.querySelector(s); }
    start() {
      var src = this.$('script[type="application/json"]'); if (!src) return;
      this.ready = true; this.d = JSON.parse(src.textContent); this.p = 0; this.f = this.d.pitches[0].at[2]; var me = this;
      this.addEventListener('click', function (e) {
        var b = e.target.closest('button'); if (!b) return;
        if (b.dataset.bcPitch !== undefined) { me.p = +b.dataset.bcPitch; me.draw(); }
        else if (b.dataset.bcAt !== undefined) { me.stop(); me.f = me.d.pitches[me.p].at[+b.dataset.bcAt]; me.draw(); }
        else if (b.dataset.bc === 'play') { me.timer ? me.stop() : me.play(); }
      });
      this.$('[data-bc="time"]').addEventListener('input', function (e) { me.stop(); me.f = +e.target.value; me.draw(); });
      this.draw();
    }
    stop() { clearInterval(this.timer); this.timer = null; this.$('[data-bc="play"]').textContent = 'Play'; }
    play() {   // about 1/5 speed, with a beat at release
      var me = this, wait = 0; if (this.f >= 36) this.f = 0; this.$('[data-bc="play"]').textContent = 'Pause';
      this.timer = setInterval(function () {
        if (!me.isConnected) return me.stop();
        if (wait > 0) { wait--; return; }
        me.f = me.f >= 36 ? 0 : me.f + 1; me.draw();
        if (me.f === me.d.pitches[me.p].at[2] || me.f === 36) wait = 7;
      }, 160);
    }
    figure(k, color, at, w) {
      var P = function (j) { return (k[2 * j] / 10).toFixed(1) + ',' + (k[2 * j + 1] / 10).toFixed(1); }, i = this.f, out = '', skip = {};
      if (i > at[1]) skip[7] = 1;                    // the dragging back foot
      if (i > at[1] + 2) { skip[10] = 1; skip[11] = 1; }   // the glove arm behind his body: the camera can't see them
      [['#0B0C0F', w + 1.2], [color, w]].forEach(function (s) {
        BONES.forEach(function (b, n) { if (!skip[n]) out += '<path d="M' + P(b[0]) + 'L' + P(b[1]) + '" stroke="' + s[0] + '" stroke-width="' + s[1] + '" stroke-linecap="round" fill="none"/>'; });
        var c = P(0).split(','); out += '<circle cx="' + c[0] + '" cy="' + c[1] + '" r="4.6" fill="none" stroke="' + s[0] + '" stroke-width="' + s[1] + '"/>';
      });
      return out;
    }
    fit(o) {   // room for his whole delivery, same 4:3 shape as the close-up
      var x0 = 1e9, x1 = -1e9, y0 = 1e9; o.fb.concat(o.alt).forEach(function (k) { for (var j = 0; j < k.length; j += 2) { x0 = Math.min(x0, k[j]); x1 = Math.max(x1, k[j]); y0 = Math.min(y0, k[j + 1]); } });
      x0 = x0 / 10 - 7; x1 = x1 / 10 + 7; y0 = y0 / 10 - 7; var h = Math.max(8 - y0, (x1 - x0) * .75), w = h / .75;
      return [(x0 + x1) / 2 - w / 2, 8 - h, w, h];
    }
    draw() {
      var o = this.d.pitches[this.p], me = this, f = this.f, near = f === o.at[2] || f === o.at[3], a = o.fb[f], b = o.alt[f], box, extra = '';
      if (near) {   // close-up of the upper body, where the gaps are
        var cx = (a[4] + b[4]) / 20, cy = (a[5] + b[5]) / 20; box = [cx - 32, cy - 24, 64, 48];
        if (f === o.at[2]) [[a, this.d.fb.color, o.fb], [b, o.color, o.alt]].forEach(function (z) {
          var s = o.lefty ? -1 : 1, x = s * Math.min(s * a[8], s * b[8]) / 10, y = Math.min.apply(null, z[2].slice(22, 36).map(function (k) { return k[9]; })) / 10; extra += '<path d="M' + (x - s * 16) + ',' + y + 'H' + (x - s * 2) + '" stroke="' + z[1] + '" stroke-width=".7" stroke-dasharray="1.6 1.2"/>'; });
      } else box = o.box || (o.box = this.fit(o));
      var w = near ? 0 : 1;
      this.$('[data-bc="stage"]').innerHTML = '<svg viewBox="' + box.join(' ') + '" role="img" aria-label="Side view of his body on the fastball and the ' + esc(o.name) + '">' +
        (w ? '<path d="M' + box[0] + ',3h' + box[2] + '" stroke="#3A3D46" stroke-width=".8"/>' : '') + extra + this.figure(a, this.d.fb.color, o.at, 3.4) + this.figure(b, o.color, o.at, 1.5) + '</svg>';
      this.$('[data-bc="legend"]').innerHTML = [this.d.fb, o].map(function (x) { return '<span><i style="background:' + x.color + '"></i>' + esc(x.name) + '</span>'; }).join('') + (near ? '<span class="text-muted">Zoomed in' + (f === o.at[2] ? '. Dashed lines: highest point of each elbow' : '') + '</span>' : '');
      this.$('[data-bc="time"]').value = f;
      this.querySelectorAll('[data-bc-pitch]').forEach(function (x) { x.classList.toggle('on', +x.dataset.bcPitch === me.p); });
      this.querySelectorAll('[data-bc-at]').forEach(function (x) { x.classList.toggle('on', o.at[+x.dataset.bcAt] === f); });
      this.querySelector('[data-bc-at="0"]').textContent = o.at[0] <= 1 ? 'After leg lift' : 'Leg lift';   // the clip can start after his knee peaks
      this.querySelectorAll('[data-bc-panel]').forEach(function (x) { x.style.display = +x.dataset.bcPanel === me.p ? '' : 'none'; });
    }
  });
})();
"""
