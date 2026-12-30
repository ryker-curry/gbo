"""
GBO -- Tunnel overlay (Dec 2026, Ryker: "overlay video to see pitch
tunneling").

Lays two clips on top of each other, lined up at ball release, in slow
motion. The clips are the pitcher's own, already in GBO. Google Drive's player
can't be stacked or stepped, so the browser downloads each video through the
drive-clip Edge Function (services/drive_clip_links.py) and plays its own copy.
A video on the phone or computer works too. Nothing is uploaded or saved.
Everything runs in the browser (the CSS
and script are added once in app.py's page head, like pitch_replay).

Only honest when the camera didn't move between the two pitches (tripod,
same spot, same zoom). The nudge buttons fix small bumps, not a new angle.
"""

from shiny import ui

OVERLAY_CSS = """
.gbo-ovl-stage { position: relative; background: #000; border-radius: 10px; overflow: hidden; width: 100%; aspect-ratio: 16 / 9; max-height: 58vh; touch-action: manipulation; }
.gbo-ovl-stage video { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
.gbo-ovl-picks { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
@media (max-width: 575px) { .gbo-ovl-picks { grid-template-columns: 1fr; gap: 6px; } }
.gbo-ovl-view { display: flex; gap: 6px; margin: 12px 0 8px; }
.gbo-ovl-view .btn { flex: 1; }
.gbo-ovl-view .btn.on { background: var(--gbo-crimson); border-color: var(--gbo-crimson); color: #fff; opacity: 1; }
.gbo-ovl-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 10px 0; }
.gbo-ovl-row label { font-size: .8rem; color: var(--gbo-text-muted); margin: 0; }
.gbo-ovl-row input[type=range] { flex: 1 1 160px; min-width: 120px; accent-color: var(--gbo-crimson); }
.gbo-ovl-msg { font-size: .85rem; color: var(--gbo-text-muted); min-height: 1.3em; }
.gbo-ovl .btn { min-height: 40px; }
.gbo-ovl select { max-width: 170px; }
"""

OVERLAY_JS = r"""
(function () {
  if (window.__gboOvl) return; window.__gboOvl = true;
  var states = new WeakMap(), roots = new Set();
  var PRE = 0.5, POST = 0.8;
  function q(r, n) { return r.querySelector('[data-ovl="' + n + '"]'); }
  function st(r) {
    var s = states.get(r);
    if (!s) { s = { rel: { a: null, b: null }, url: {}, on: 'a', t: 0, playing: false, dx: 0, dy: 0, k: 1, seek: {}, req: { a: 0, b: 0 }, seen: {}, busy: null }; states.set(r, s); roots.add(r); }
    return s;
  }
  function say(r, m) { q(r, 'msg').textContent = m; }
  function fps(r) { return +q(r, 'fps').value || 30; }
  function both(s) { return s.rel.a !== null && s.rel.b !== null; }
  function seek(r, s, w, t) {   // one seek at a time per clip, always ending on the newest request
    var v = q(r, w); if (!v.duration || !isFinite(t)) return;
    t = Math.min(Math.max(t, 0), Math.max(v.duration - 0.001, 0));
    if (s.seek[w] !== undefined) { s.seek[w] = t; return; }
    if (Math.abs(v.currentTime - t) < 0.0005) return;
    s.seek[w] = t; v.currentTime = t;
  }
  function look(r, s) {
    var b = q(r, 'b'), a = q(r, 'a'), over = both(s) && s.on === 'ab';
    a.style.opacity = s.on === 'b' ? 0 : 1;
    b.style.opacity = s.on === 'a' ? 0 : (over && q(r, 'blend').value !== 'difference' ? q(r, 'fade').value / 100 : 1);
    b.style.mixBlendMode = over ? q(r, 'blend').value : 'normal';
    b.style.transform = over ? 'translate(' + s.dx + 'px,' + s.dy + 'px) scale(' + s.k + ')' : 'none';
    ['a', 'b', 'ab'].forEach(function (w) {
      var t = q(r, 'view-' + w); t.classList.toggle('on', s.on === w); t.setAttribute('aria-pressed', s.on === w);
      t.disabled = w === 'ab' ? !both(s) : !q(r, w).videoWidth;
    });
    ['a', 'b'].forEach(function (w) { q(r, 'tools-' + w).style.display = s.on === w && q(r, w).videoWidth ? '' : 'none'; });
    q(r, 'play-box').style.display = over ? '' : 'none';
    var size = a.videoWidth && s.on !== 'b' ? a : b;   // the box takes the shape of the clip on screen
    if (size.videoWidth) q(r, 'stage').style.aspectRatio = size.videoWidth + ' / ' + size.videoHeight;
  }
  function range(r, s) {
    var a = q(r, 'a'), b = q(r, 'b');
    return [Math.max(-PRE, -s.rel.a, -s.rel.b), Math.min(POST, a.duration - s.rel.a, b.duration - s.rel.b)];
  }
  function at(r, s, t) {
    var g = range(r, s); s.t = Math.min(Math.max(t, g[0]), g[1]);
    seek(r, s, 'a', s.rel.a + s.t); seek(r, s, 'b', s.rel.b + s.t);
    q(r, 'time').value = s.t; q(r, 'clock').textContent = (s.t >= 0 ? '+' : '') + s.t.toFixed(2) + ' s';
  }
  function stop(r, s) { s.playing = false; q(r, 'play').textContent = 'Play'; }
  function play(r, s) {   // stepped by its own clock, so the two clips can't drift apart
    if (s.playing) return stop(r, s);
    s.playing = true; q(r, 'play').textContent = 'Pause'; var last = null;
    (function tick(now) {
      if (!s.playing) return;
      if (!r.isConnected) return stop(r, s);
      if (last !== null && s.seek.a === undefined && s.seek.b === undefined) {
        var g = range(r, s), t = s.t + Math.min((now - last) / 1000, 0.25) * +q(r, 'speed').value;
        at(r, s, t >= g[1] ? g[0] : t); last = now;
      } else if (last === null) { last = now; }
      requestAnimationFrame(tick);
    })(performance.now());
  }
  function show(r, s, w) { stop(r, s); s.on = w; look(r, s); }
  function mark(r, s, w) {
    s.busy = null;
    s.rel[w] = q(r, w).currentTime; q(r, 'mark-' + w).textContent = 'Release set. Set again';
    if (both(s)) { show(r, s, 'ab'); var g = range(r, s); q(r, 'time').min = g[0]; q(r, 'time').max = g[1]; at(r, s, 0); say(r, 'Lined up at release. Press Play.'); }
    else { var o = w === 'a' ? 'b' : 'a', up = q(r, o).videoWidth; if (up) { show(r, s, o); first(r, s, o); } say(r, up ? 'Now slide to ball release in ' + cap(o) + ' and mark it.' : 'Now choose ' + cap(o) + '.'); }
  }
  function cap(w) { return 'clip ' + w.toUpperCase(); }
  function reset(r, s, w) {   // the old clip is gone the moment a new one is picked
    stop(r, s); s.rel[w] = null; delete s.seek[w];
    var v = q(r, w); v.onloadedmetadata = v.onseeked = v.onerror = null; v.removeAttribute('src'); v.load();
    if (s.url[w]) { URL.revokeObjectURL(s.url[w]); s.url[w] = null; }
    q(r, 'mark-' + w).textContent = 'This is ball release';
    var o = w === 'a' ? 'b' : 'a'; s.on = q(r, o).videoWidth ? o : w; s.busy = null; s.seen[w] = false; q(r, 'scrub-' + o).value = q(r, o).currentTime || 0; look(r, s);   // fall back to the clip that's left
  }
  function tidy() {   // free the videos of overlays the page has since redrawn
    roots.forEach(function (r) {
      if (r.isConnected) return;
      var s = states.get(r); s.req.a++; s.req.b++; reset(r, s, 'a'); reset(r, s, 'b'); roots.delete(r);
    });
  }
  async function fetchClip(r, s, w, url) {
    reset(r, s, w); say(r, 'Loading ' + cap(w) + '...'); var mine = ++s.req[w], load = q(r, 'load-' + w), why = "Couldn't load " + cap(w) + '. Check your connection and pick it again, or try a shorter clip.';
    load.textContent = 'Loading...';
    try {
      var res = await fetch(url);
      if (!res.ok) { try { why = (await res.json()).message || why; } catch (x) {} throw new Error(why); }
      var total = +res.headers.get('Content-Length'), got = 0, parts = [], rd = res.body.getReader(), c;
      while (!(c = await rd.read()).done) {
        if (s.req[w] !== mine || !r.isConnected) { rd.cancel(); return; }
        parts.push(c.value); got += c.value.length;
        load.textContent = total ? 'Loading ' + Math.round(100 * got / total) + '%' : 'Loading ' + (got / 1048576).toFixed(0) + ' MB';
      }
      if (total && got !== total) throw new Error(why);
      if (s.req[w] === mine) use(r, s, w, new Blob(parts, { type: res.headers.get('Content-Type') || 'video/mp4' }));
    } catch (x) { if (s.req[w] === mine) { load.textContent = ''; q(r, 'pick-' + w).value = ''; say(r, why); } }
  }
  function first(r, s, w) { if (!s.seen[w]) { s.seen[w] = true; prime(r, s, w); } }   // loaded while hidden: paint it now
  function hint(s, w) {
    return 'Showing ' + cap(w) + (s.rel[w] === null ? '. Slide to ball release, then mark it. Mark both clips to unlock Both.' : '. Release is set. To change it, slide and set it again.');
  }
  function prime(r, s, w) {   // iPhones can show black until a video has played for a moment
    var v = q(r, w), u = s.url[w], btn = q(r, 'mark-' + w), done = false; btn.disabled = true;
    var ready = function () {
      if (done || s.url[w] !== u) return;
      done = true; v.pause(); btn.disabled = false; if (s.seek[w] === undefined) v.currentTime = Math.max(+q(r, 'scrub-' + w).value, 0.001);
    };
    var go = v.play(); if (go) go.then(ready, ready); setTimeout(ready, go ? 1000 : 0);
  }
  function use(r, s, w, blob) {
    tidy(); reset(r, s, w); q(r, 'load-' + w).textContent = '';
    var v = q(r, w);
    var bad = function () { look(r, s); say(r, "This browser can't play " + cap(w) + '. Try Safari, or set the iPhone camera to Most Compatible (Settings, Camera, Formats).'); };
    v.onloadedmetadata = function () {
      if (!v.videoWidth) return bad();   // sound but no picture: this browser can't decode the video
      q(r, 'scrub-' + w).max = v.duration; q(r, 'scrub-' + w).value = 0;
      var o = w === 'a' ? 'b' : 'a';
      if (s.on === o && q(r, o).videoWidth && (s.rel[o] === null || s.busy === o)) {   // still marking the other clip: don't switch under his thumb
        look(r, s); say(r, cap(w).replace('c', 'C') + ' is ready. Mark ' + cap(o) + ' first, or tap Clip ' + w.toUpperCase() + ' to see it.');
      } else { s.seen[w] = true; show(r, s, w); say(r, hint(s, w)); }
      prime(r, s, w);
    };
    v.onseeked = function () { var want = s.seek[w]; delete s.seek[w]; if (want !== undefined && Math.abs(want - v.currentTime) > 0.004 && !s.playing) seek(r, s, w, want); };
    v.onerror = bad;
    v.muted = true; s.url[w] = URL.createObjectURL(blob); v.src = s.url[w]; v.load();
  }
  function root(e) { return e.target.closest && e.target.closest('.gbo-ovl'); }
  document.addEventListener('change', function (e) {
    var r = root(e); if (!r) return; var s = st(r), n = e.target.getAttribute('data-ovl');
    if (n === 'file-a' || n === 'file-b') {
      var w = n.slice(-1), f = e.target.files[0]; if (!f) return;
      q(r, 'pick-' + w) && (q(r, 'pick-' + w).value = '');
      s.req[w]++; use(r, s, w, f);
    } else if (n === 'pick-a' || n === 'pick-b') {
      q(r, 'file-' + n.slice(-1)).value = '';
      if (e.target.value) fetchClip(r, s, n.slice(-1), e.target.value);
      else { s.req[n.slice(-1)]++; q(r, 'load-' + n.slice(-1)).textContent = ''; reset(r, s, n.slice(-1)); say(r, 'Pick ' + cap(n.slice(-1)) + '.'); }
    } else if (n === 'blend') look(r, s);
  });
  document.addEventListener('input', function (e) {
    var r = root(e); if (!r) return; var s = st(r), n = e.target.getAttribute('data-ovl');
    if (n === 'scrub-a' || n === 'scrub-b') { var w = n.slice(-1); s.busy = w; if (s.on !== w) show(r, s, w); seek(r, s, w, +e.target.value); }
    else if (n === 'fade') look(r, s);
    else if (n === 'time' && both(s)) { stop(r, s); if (s.on !== 'ab') show(r, s, 'ab'); at(r, s, +e.target.value); }
  });
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('.gbo-ovl button[data-ovl]'); if (!b) return;
    var r = b.closest('.gbo-ovl'), s = st(r), n = b.getAttribute('data-ovl'), m;
    if ((m = /^mark-([ab])$/.exec(n))) mark(r, s, m[1]);
    else if ((m = /^view-(ab|a|b)$/.exec(n))) {
      show(r, s, m[1]);
      if (m[1] === 'ab') { at(r, s, s.t); say(r, 'Lined up at release. Press Play.'); }
      else { q(r, 'scrub-' + m[1]).value = q(r, m[1]).currentTime; first(r, s, m[1]); say(r, hint(s, m[1])); }
    }
    else if ((m = /^step-([ab])$/.exec(n))) {
      s.busy = m[1]; if (s.on !== m[1]) show(r, s, m[1]);
      var t = q(r, m[1]).currentTime + (+b.value) / fps(r); q(r, 'scrub-' + m[1]).value = t; seek(r, s, m[1], t);
    } else if (!both(s)) return;
    else if (n === 'play') { if (s.on !== 'ab') show(r, s, 'ab'); play(r, s); }
    else if (n === 'step') { show(r, s, 'ab'); at(r, s, s.t + (+b.value) / fps(r)); }
    else if (n === 'nudge') {
      var d = b.value.split(','); s.dx += +d[0]; s.dy += +d[1]; s.k = Math.max(0.5, s.k + (+d[2])); if (b.value === '0,0,0') { s.dx = s.dy = 0; s.k = 1; }
      if (s.on !== 'ab') show(r, s, 'ab'); look(r, s);
    }
  });
})();
"""


def _btn(name, label, value=None, cls="btn-outline-secondary", title=None):
    attrs = {"data-ovl": name, "type": "button"}
    if value is not None:
        attrs["value"] = value
    if title:
        attrs["title"] = title
        attrs["aria-label"] = title
    return ui.tags.button(label, attrs, class_=f"btn btn-sm {cls}")


def _pick(w, name, clips):
    device = ui.tags.input({"data-ovl": f"file-{w}", "type": "file", "accept": "video/*", "aria-label": f"Clip {name} from this device"}, class_="form-control form-control-sm mt-1")
    groups = {}
    for group, label, link in clips:
        groups.setdefault(group, []).append(ui.tags.option(label, value=link))
    return ui.div(
        ui.tags.label(ui.strong(f"Clip {name}"), ui.span({"data-ovl": f"load-{w}"}, class_="ms-2", style="color:var(--gbo-text-muted);"),
                      ui.tags.select({"data-ovl": f"pick-{w}", "autocomplete": "off"}, ui.tags.option("Choose a clip", value=""),
                                     *[ui.tags.optgroup(*opts, label=g) for g, opts in groups.items()], class_="form-select mt-1", style="max-width:none;") if clips else device,
                      style="display:block;"),
        ui.tags.details(ui.tags.summary("Use a video on this device instead", class_="text-muted small mt-1"), device) if clips else None,
    )


def _tools(w, name):
    return ui.div(
        {"data-ovl": f"tools-{w}", "style": "display:none;"},
        ui.div(ui.tags.input({"data-ovl": f"scrub-{w}", "type": "range", "min": "0", "max": "1", "step": "0.001", "value": "0", "aria-label": f"Move through clip {name}"}),
               _btn(f"step-{w}", "− frame", "-1"), _btn(f"step-{w}", "+ frame", "1"),
               _btn(f"mark-{w}", "This is ball release", cls="btn-primary"), class_="gbo-ovl-row"),
    )


def overlay_ui(clips=(), left_out=0):
    """clips: [(bullpen, label, link)] the pitcher's GBO clips to choose from.
    left_out: how many aren't in Drive, so can't be used here."""
    opt = ui.tags.option
    return ui.div(
        ui.p("Pick two pitches filmed from the same spot, mark ball release in each, and watch them on top of each other. "
             "Two clips from the same bullpen usually work best, since the camera has to be in the same spot. "
             "Behind the mound on a tripod shows the tunnel best.", class_="text-muted small"),
        ui.div(_pick("a", "A", clips), _pick("b", "B", clips), class_="gbo-ovl-picks"),
        ui.p(f"{left_out} clip{'s' if left_out != 1 else ''} saved outside Drive can't be used here.", class_="text-muted small mb-0") if left_out else None,
        ui.div(*[ui.tags.button(label, {"data-ovl": f"view-{w}", "type": "button", "disabled": ""}, class_="btn btn-sm btn-outline-secondary")
                 for w, label in (("a", "Clip A"), ("b", "Clip B"), ("ab", "Both"))], class_="gbo-ovl-view"),
        ui.div(
            {"data-ovl": "stage"},
            ui.tags.video({"data-ovl": "a", "playsinline": "", "preload": "auto"}, muted=True),
            ui.tags.video({"data-ovl": "b", "playsinline": "", "preload": "auto"}, muted=True),
            class_="gbo-ovl-stage",
        ),
        ui.div({"data-ovl": "msg", "aria-live": "polite"}, "Start by picking clip A.", class_="gbo-ovl-msg mt-2"),
        _tools("a", "A"), _tools("b", "B"),
        ui.div(
            {"data-ovl": "play-box", "style": "display:none;"},
            ui.div(_btn("play", "Play", cls="btn-primary"), _btn("step", "− frame", "-1"), _btn("step", "+ frame", "1"),
                   ui.tags.input({"data-ovl": "time", "type": "range", "min": "-0.5", "max": "0.8", "step": "0.001", "value": "0", "aria-label": "Time from release"}),
                   ui.span("+0.00 s", {"data-ovl": "clock"}, class_="gbo-li-dt", style="width:64px;"), class_="gbo-ovl-row"),
            ui.div(ui.tags.label("Speed"), ui.tags.select({"data-ovl": "speed"}, opt("1/2", value="0.5"), opt("1/4", value="0.25"), opt("1/8", value="0.125", selected=""), opt("1/16", value="0.0625"), class_="form-select form-select-sm"),
                   ui.tags.label("Look"), ui.tags.select({"data-ovl": "blend"}, opt("See through", value="normal", selected=""), opt("Bright spots (ball trail)", value="lighten"), opt("Only what's different", value="difference"), class_="form-select form-select-sm"),
                   ui.tags.label("Clip B strength"), ui.tags.input({"data-ovl": "fade", "type": "range", "min": "0", "max": "100", "value": "50", "aria-label": "Clip B strength"}), class_="gbo-ovl-row"),
            ui.div(ui.tags.label("Line up clip B"), _btn("nudge", "←", "-2,0,0", title="Move clip B left"), _btn("nudge", "→", "2,0,0", title="Move clip B right"),
                   _btn("nudge", "↑", "0,-2,0", title="Move clip B up"), _btn("nudge", "↓", "0,2,0", title="Move clip B down"),
                   _btn("nudge", "Smaller", "0,0,-0.01"), _btn("nudge", "Bigger", "0,0,0.01"), _btn("nudge", "Reset", "0,0,0"), class_="gbo-ovl-row"),
        ),
        ui.div(ui.tags.label("Camera frames per second"),
               ui.tags.select({"data-ovl": "fps"}, opt("30", value="30"), opt("60", value="60", selected=""), opt("120", value="120"), opt("240 (slo-mo)", value="240"), class_="form-select form-select-sm"), class_="gbo-ovl-row"),
        class_="gbo-ovl",
    )
