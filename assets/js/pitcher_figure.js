/* GBO -- 3D pitcher figure for the release window (Dec 2026, Ryker).
   Finds <image class="gbo-pfig" data-side data-ht data-hand data-x0..y1> inside a release-window SVG
   and fills it with a rendered pitcher at release: stride foot down, drive leg dragging, throwing hand
   on his average release point, catcher's view, feet. Original model built from simple shapes (no
   outside artwork). Rendered once to a PNG data URL so it prints with the page. */
(function () {
  var THREE_SRC = "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js";
  var PX = 70, loading = null, renderer = null, cache = {};

  function loadThree() {
    if (window.THREE) return Promise.resolve();
    if (loading) return loading;
    loading = new Promise(function (ok, bad) {
      var s = document.createElement("script"); s.src = THREE_SRC; s.onload = ok; s.onerror = bad;
      document.head.appendChild(s);
    });
    return loading;
  }

  function build(side, ht, hand, X0, X1, Y0, Y1) {
    var T = window.THREE, W = (X1 - X0) * PX, H = (Y1 - Y0) * PX;
    if (!renderer) {
      renderer = new T.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
      renderer.setPixelRatio(1);
      renderer.outputEncoding = T.sRGBEncoding;
      renderer.toneMapping = T.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.05;
    }
    renderer.setSize(W, H); renderer.setClearColor(0x000000, 0);
    var scene = new T.Scene();
    var cam = new T.OrthographicCamera(X0, X1, Y1, Y0, 0.1, 100);
    cam.position.set(0, 0, 30); cam.lookAt(0, 0, 0);
    scene.add(new T.HemisphereLight(0xf4f1ea, 0x6b6458, 1.15));
    var key = new T.DirectionalLight(0xffffff, 2.2); key.position.set(-6, 9, 12); scene.add(key);
    var rim = new T.DirectionalLight(0xffffff, 1.0); rim.position.set(8, 6, -6); scene.add(rim);
    var fill = new T.DirectionalLight(0xffffff, 0.45); fill.position.set(4, 2, 10); scene.add(fill);
    function M(c, r) { return new T.MeshStandardMaterial({ color: c, roughness: r }); }
    var uni = M(0xd9d6cf, .7), pants = M(0xcdc9c1, .75), crimson = M(0xa3182a, .55), skin = M(0xc79a7a, .6),
        black = M(0x1f1d1b, .45), leather = M(0x6e4524, .6), white = M(0xf7f5f0, .4), dark = M(0x2a2622, .5);
    function v(x, y, z) { return new T.Vector3(x, y, z); }
    function joint(p, r, m) { var s = new T.Mesh(new T.SphereGeometry(r, 24, 18), m); s.position.copy(p); scene.add(s); }
    function limb(a, b, r, m, r2) {
      var d = new T.Vector3().subVectors(b, a), len = d.length();
      var g = new T.Mesh(new T.CylinderGeometry(r2 == null ? r : r2, r, len, 24, 1), m);
      g.position.copy(a).addScaledVector(d, .5);
      g.quaternion.setFromUnitVectors(v(0, 1, 0), d.clone().normalize()); scene.add(g);
      joint(a, r, m); joint(b, r2 == null ? r : r2, m);
    }
    function blob(p, sx, sy, sz, m, q) {
      var s = new T.Mesh(new T.SphereGeometry(1, 36, 24), m); s.scale.set(sx, sy, sz); s.position.copy(p);
      if (q) s.quaternion.copy(q); scene.add(s);
    }
    function ik(a, c, l1, l2, pole) {
      var ac = new T.Vector3().subVectors(c, a), d = Math.min(ac.length(), l1 + l2 - 1e-3), dir = ac.clone().normalize();
      var x = (l1 * l1 - l2 * l2 + d * d) / (2 * d), h = Math.sqrt(Math.max(0, l1 * l1 - x * x));
      var pv = pole.clone().sub(dir.clone().multiplyScalar(pole.dot(dir))).normalize();
      return a.clone().addScaledVector(dir, x).addScaledVector(pv, h);
    }
    // pose: +x = 1B side (catcher's view), +z = toward the catcher
    var s = hand === "L" ? 1 : -1;
    var over = Math.max(0, Math.min(1, (ht - 4.4) / 1.6)), tilt = .08 + .32 * over;
    var shY = 5.05, shZ = .85, handZ = 1.55, arm = 2.15;
    var vY = ht - (shY + tilt), dz = handZ - shZ;
    var gap = Math.sqrt(Math.max(0, arm * arm - vY * vY - dz * dz));
    var lean = Math.max(-.3, Math.min(1.05, gap - Math.abs(side) + .55));
    var shc = v(-s * lean, shY, shZ), pelvis = v(-s * lean * .3, 2.95, .1);
    var shT = v(shc.x + s * .55, shc.y + tilt, shc.z), shG = v(shc.x - s * .55, shc.y - tilt, shc.z + .05);
    var neck = v(shc.x - s * .04, shc.y + .15, shc.z + .05), headC = v(shc.x - s * (.1 + .14 * over), shc.y + .62, shc.z + .3);
    var handP = v(side, ht, handZ), elbow = ik(shT, handP, 1.12, 1.08, v(s * .2, 1, -.6));
    var gElbow = v(shG.x - s * .28, shG.y - .88, shG.z + .35), glove = v(shc.x - s * .32, shc.y - .78, shc.z + .85);
    var hipG = v(pelvis.x - s * .3, pelvis.y - .1, pelvis.z), hipT = v(pelvis.x + s * .3, pelvis.y - .1, pelvis.z);
    var fFoot = v(pelvis.x - s * .9, .78, 2.4), fKnee = ik(hipG, fFoot, 1.55, 1.6, v(-s * .3, .3, 1));
    var dFoot = v(pelvis.x + s * .35, 1.3, -2.0), dKnee = ik(hipT, dFoot, 1.55, 1.6, v(s * .5, -1, .6));
    limb(hipT, dKnee, .25, pants, .22); limb(dKnee, dFoot, .2, crimson, .2);
    blob(v(dFoot.x, dFoot.y - .02, dFoot.z - .1), .2, .16, .5, black, new T.Quaternion().setFromAxisAngle(v(1, 0, 0), .5));
    var tDir = new T.Vector3().subVectors(neck, pelvis), tLen = tDir.length();
    var tq = new T.Quaternion().setFromUnitVectors(v(0, 1, 0), tDir.clone().normalize());
    blob(pelvis.clone().addScaledVector(tDir, .72), .6, tLen * .3, .38, uni, tq);
    blob(pelvis.clone().addScaledVector(tDir, .42), .47, tLen * .3, .33, uni, tq);
    blob(pelvis.clone().addScaledVector(tDir, .12), .5, .36, .36, pants, tq);
    blob(pelvis.clone().addScaledVector(tDir, .2), .48, .06, .35, dark, tq);
    limb(shG, shT, .2, uni);
    limb(hipG, fKnee, .26, pants, .23); limb(fKnee, fFoot, .2, crimson, .21);
    blob(v(fFoot.x, fFoot.y + .02, fFoot.z + .2), .21, .16, .52, black);
    limb(shG, gElbow, .17, uni, .15); limb(gElbow, glove, .14, skin, .13); blob(glove, .22, .27, .16, leather);
    limb(neck, headC.clone().add(v(0, -.25, 0)), .15, skin);
    blob(headC, .3, .37, .32, skin); blob(headC.clone().add(v(0, .12, -.02)), .33, .27, .35, crimson);
    limb(shT, elbow, .18, uni, .16); limb(elbow, handP, .14, skin, .12);
    joint(handP, .15, skin); joint(handP.clone().add(v(0, .08, .1)), .12, white);
    renderer.render(scene, cam);
    var url = renderer.domElement.toDataURL("image/png");
    scene.traverse(function (o) { if (o.geometry) o.geometry.dispose(); });
    return url;
  }

  function fill(img) {
    if (img.getAttribute("data-done")) return;
    img.setAttribute("data-done", "1");
    var d = img.dataset, k = [d.side, d.ht, d.hand, d.x0, d.x1, d.y0, d.y1].join("|");
    loadThree().then(function () {
      try {
        if (!cache[k]) cache[k] = build(+d.side, +d.ht, d.hand, +d.x0, +d.x1, +d.y0, +d.y1);
        img.setAttribute("href", cache[k]);
      } catch (e) { /* no WebGL: the chart still works without the figure */ }
    }).catch(function () {});
  }

  function scan(root) {
    var els = (root || document).querySelectorAll ? (root || document).querySelectorAll("image.gbo-pfig:not([data-done])") : [];
    for (var i = 0; i < els.length; i++) fill(els[i]);
  }
  new MutationObserver(function () { scan(document); }).observe(document.documentElement, { childList: true, subtree: true });
  if (document.readyState !== "loading") scan(document); else document.addEventListener("DOMContentLoaded", function () { scan(document); });
})();
