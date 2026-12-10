"""GBO -- illustrated pitcher for the release window (Dec 10 2026, Ryker). Original drawing, catcher's view.

Body is a fixed front-on drawing standing on the rubber (drive foot on the rubber, stride foot stepping
toward the plate); the throwing arm is a separate piece aimed from the shoulder to his release point.
Drawn for a right-hander (throwing arm on the 3B / left side); lefties are mirrored.
Coordinates are feet; X(), Y() map feet to pixels.
"""
import math

INK = "#1d1a17"
UNI = "#eceef1"      # uniform
SHADE = "#c9ced5"    # uniform shadow
SKIN = "#c9ced5"     # Pearl-style monochrome skin -> keep it gray, not a face
CRIMSON = "#a3182a"
CLEAT = "#26231f"
GLOVE = "#2f2a25"

SHOULDER = (-0.50, 4.78)   # throwing shoulder (RHP)
ARM_LEN = 2.05             # shoulder to ball, ft


def _p(pts, X, Y):
    return " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in pts)


def _path(cmds, X, Y):
    out = []
    for c in cmds:
        op, *xy = c
        if op == "Z":
            out.append("Z")
            continue
        pts = [f"{X(xy[i]):.1f},{Y(xy[i + 1]):.1f}" for i in range(0, len(xy), 2)]
        out.append(op + " ".join(pts))
    return " ".join(out)


def team_colors(accent, uniform=None):
    """(uniform, shade, accent) for a team: accent = cap/socks/piping."""
    uni = uniform or "#eceef1"
    h = uni.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    shade = "#%02x%02x%02x" % tuple(int(c * 0.85) for c in (r, g, b))
    return uni, shade, accent


BASE_HEIGHT_IN = 73        # the drawing is a 6'1" pitcher; other heights scale the body around his feet


def size_factor(height_in):
    """Body scale for a pitcher's listed height (inches); None -> the standard 6'1" drawing."""
    try:
        h = float(height_in)
    except (TypeError, ValueError):
        return 1.0
    if not 60 <= h <= 90:
        return 1.0
    return max(0.88, min(1.12, h / BASE_HEIGHT_IN))


def parse_height(text):
    """'6-2', 6'2", '6 2', '74' -> inches (float) or None."""
    import re
    t = str(text or "").strip()
    if not t:
        return None
    m = re.match(r"^(\d)\s*(?:'|-|ft|\s)\s*(\d{1,2}(?:\.\d)?)\s*(?:\"|in)?$", t)
    if m:
        h = int(m.group(1)) * 12 + float(m.group(2))
    else:
        try:
            h = float(t)
        except ValueError:
            return None
    return h if 60 <= h <= 90 else None


def fmt_height(height_in):
    try:
        h = int(round(float(height_in)))
    except (TypeError, ValueError):
        return ""
    return f"{h // 12}-{h % 12}"


def figure(X, Y, ppf, side, ht, hand="R", colors=None, height_in=None):
    """SVG <g> for the pitcher. side = release side (ft, catcher's view, RHP negative), ht = release height.
    colors = (uniform, shade, accent) from team_colors(); height_in scales the body (the arm always ends
    at the real release point, so a tall pitcher with a low slot shows a lower, wider arm)."""
    UNI, SHADE, CRIMSON = colors or (globals()["UNI"], globals()["SHADE"], globals()["CRIMSON"])
    k = size_factor(height_in)
    shoulder = (SHOULDER[0] * k, SHOULDER[1] * k)
    arm_len = ARM_LEN * k
    s = 1 if hand != "L" else -1            # mirror lefties around x = 0
    rx = side * s                           # release side in the right-hander frame (negative)
    # slide the body toward the arm side a little for wide/low slots so the arm keeps a natural length
    dist = math.hypot(rx - shoulder[0], ht - shoulder[1])
    dx = 0.0
    if dist > arm_len * 1.12:
        need = arm_len * 1.12
        dyy = ht - shoulder[1]
        gx = math.sqrt(max(0.0, need * need - dyy * dyy))
        dx = max(-0.7, (rx + gx) - shoulder[0])
    fx = lambda x: X(s * (k * x + dx))
    fy = lambda y: Y(k * y)
    ppf_body = ppf * k
    sw = max(1.0, ppf * 0.035)
    o = [f'<g stroke="{INK}" stroke-width="{sw:.2f}" stroke-linejoin="round" stroke-linecap="round">']
    P = lambda cmds: _path(cmds, fx, fy)

    # ground shadow
    o.append(f'<ellipse cx="{fx(0.05):.1f}" cy="{fy(0.62):.1f}" rx="{0.95*ppf_body:.1f}" ry="{0.09*ppf_body:.1f}" fill="#000" fill-opacity=".12" stroke="none"/>')

    # ---- drive leg (behind, foot on the rubber)
    o.append(f'<path d="{P([("M", -0.48, 3.18), ("C", -0.52, 2.5, -0.42, 1.9, -0.36, 1.55), ("C", -0.33, 1.2, -0.30, 0.98, -0.28, 0.84), ("L", 0.02, 0.84), ("C", 0.02, 1.1, 0.0, 1.45, -0.02, 1.7), ("C", -0.02, 2.2, 0.02, 2.7, 0.0, 3.18), ("Z",)])}" fill="{SHADE}"/>')
    o.append(f'<path d="{P([("M", -0.34, 1.3), ("L", -0.30, 0.86), ("L", 0.0, 0.86), ("L", 0.0, 1.3), ("Z",)])}" fill="{CRIMSON}"/>')
    o.append(f'<path d="{P([("M", -0.36, 0.86), ("C", -0.38, 0.72, -0.2, 0.66, 0.08, 0.68), ("C", 0.14, 0.7, 0.12, 0.84, 0.04, 0.86), ("Z",)])}" fill="{CLEAT}"/>')

    # ---- stride leg (front, toward the plate)
    o.append(f'<path d="{P([("M", 0.02, 3.18), ("C", 0.14, 2.6, 0.42, 2.1, 0.52, 1.8), ("C", 0.56, 1.45, 0.50, 1.05, 0.46, 0.70), ("L", 0.80, 0.70), ("C", 0.84, 1.05, 0.92, 1.45, 0.90, 1.85), ("C", 0.84, 2.35, 0.66, 2.85, 0.52, 3.18), ("Z",)])}" fill="{UNI}"/>')
    o.append(f'<path d="{P([("M", 0.52, 3.12), ("C", 0.68, 2.7, 0.86, 2.2, 0.88, 1.8)])}" fill="none" stroke="{CRIMSON}" stroke-width="{sw*1.6:.2f}"/>')
    o.append(f'<path d="{P([("M", 0.50, 1.22), ("L", 0.46, 0.72), ("L", 0.80, 0.72), ("L", 0.84, 1.22), ("Z",)])}" fill="{CRIMSON}"/>')
    o.append(f'<path d="{P([("M", 0.43, 0.72), ("C", 0.38, 0.56, 0.52, 0.46, 0.72, 0.46), ("C", 0.90, 0.46, 0.96, 0.58, 0.86, 0.72), ("Z",)])}" fill="{CLEAT}"/>')

    # ---- torso (jersey) + belt
    o.append(f'<path d="{P([("M", -0.62, 4.84), ("C", -0.70, 4.4, -0.58, 3.8, -0.52, 3.24), ("L", 0.56, 3.24), ("C", 0.64, 3.8, 0.74, 4.35, 0.68, 4.84), ("C", 0.45, 5.0, 0.25, 5.02, 0.13, 5.02), ("L", -0.07, 5.02), ("C", -0.22, 5.02, -0.45, 4.98, -0.62, 4.84), ("Z",)])}" fill="{UNI}"/>')
    o.append(f'<path d="{P([("M", 0.24, 4.95), ("C", 0.46, 4.4, 0.52, 3.8, 0.50, 3.3), ("L", 0.56, 3.24), ("C", 0.64, 3.8, 0.74, 4.35, 0.68, 4.84), ("Z",)])}" fill="{SHADE}" stroke="none"/>')
    o.append(f'<path d="{P([("M", -0.07, 5.0), ("L", 0.02, 4.82), ("L", 0.13, 5.0)])}" fill="none" stroke="{CRIMSON}" stroke-width="{sw*1.5:.2f}"/>')
    o.append(f'<path d="{P([("M", 0.03, 4.82), ("L", 0.06, 3.26)])}" fill="none"/>')
    for yb in (4.5, 4.15, 3.8, 3.48):
        o.append(f'<circle cx="{fx(0.1):.1f}" cy="{fy(yb):.1f}" r="{0.022*ppf_body:.1f}" fill="{INK}" stroke="none"/>')
    o.append(f'<path d="{P([("M", -0.53, 3.30), ("L", 0.57, 3.30), ("L", 0.57, 3.16), ("L", -0.53, 3.16), ("Z",)])}" fill="{CLEAT}"/>')
    o.append(f'<rect x="{fx(-0.02):.1f}" y="{fy(3.29):.1f}" width="{0.12*ppf_body:.1f}" height="{0.12*ppf_body:.1f}" fill="#9a9a9a" stroke="none"/>')

    # ---- glove arm: elbow out, glove tucked at the chest
    o.append(f'<path d="{P([("M", 0.62, 4.82), ("C", 0.86, 4.7, 0.98, 4.35, 0.94, 4.08), ("C", 0.90, 3.92, 0.72, 3.9, 0.55, 3.98), ("L", 0.55, 4.22), ("C", 0.66, 4.2, 0.72, 4.22, 0.72, 4.3), ("C", 0.70, 4.48, 0.60, 4.58, 0.52, 4.62), ("Z",)])}" fill="{UNI}"/>')
    o.append(f'<path d="{P([("M", 0.30, 4.42), ("C", 0.18, 4.32, 0.18, 3.98, 0.32, 3.86), ("C", 0.50, 3.74, 0.70, 3.84, 0.70, 4.04), ("C", 0.70, 4.3, 0.52, 4.5, 0.30, 4.42), ("Z",)])}" fill="{GLOVE}"/>')
    o.append(f'<path d="{P([("M", 0.33, 4.3), ("C", 0.4, 4.2, 0.5, 4.12, 0.6, 4.1)])}" fill="none" stroke="#6b5e50" stroke-width="{sw*.8:.2f}"/>')

    # ---- neck, head, cap
    o.append(f'<path d="{P([("M", -0.09, 5.0), ("L", -0.08, 5.2), ("L", 0.16, 5.2), ("L", 0.15, 5.0), ("Z",)])}" fill="{SHADE}"/>')
    o.append(f'<ellipse cx="{fx(0.04):.1f}" cy="{fy(5.48):.1f}" rx="{0.29*ppf_body:.1f}" ry="{0.37*ppf_body:.1f}" fill="{SKIN}"/>')
    o.append(f'<path d="{P([("M", -0.27, 5.64), ("C", -0.27, 6.04, 0.35, 6.04, 0.35, 5.64), ("Z",)])}" fill="{CRIMSON}"/>')
    o.append(f'<path d="{P([("M", -0.33, 5.64), ("C", -0.20, 5.52, 0.28, 5.52, 0.41, 5.64), ("C", 0.28, 5.69, -0.20, 5.69, -0.33, 5.64), ("Z",)])}" fill="#7c1220"/>')

    # ---- throwing arm (separate piece): shoulder -> release point
    sx0, sy0 = shoulder[0] + dx, shoulder[1]
    ex, ey = rx, ht
    ang = math.atan2(ey - sy0, ex - sx0)
    L = math.hypot(ex - sx0, ey - sy0) - 0.12
    nx, ny = -math.sin(ang), math.cos(ang)
    def pt(t, w):
        return (sx0 + math.cos(ang) * L * t + nx * w * k, sy0 + math.sin(ang) * L * t + ny * w * k)
    # arm in the right-hander frame without the body shift (already in sx0)
    fxa = lambda x: X(s * x)
    fy = Y                                  # arm is drawn in real feet
    PA = lambda cmds: _path(cmds, fxa, fy)
    sleeve = [pt(-.04, .23), pt(.42, .18), pt(.42, -.17), pt(-.04, -.23)]
    fore = [pt(.40, .14), pt(.97, .11), pt(.97, -.11), pt(.40, -.14)]
    o.append(f'<polygon points="{_p(fore, fxa, fy)}" fill="{SKIN}"/>')
    o.append(f'<polygon points="{_p(sleeve, fxa, fy)}" fill="{UNI}"/>')
    a, b = pt(.42, .19), pt(.42, -.18)
    o.append(f'<line x1="{fxa(a[0]):.1f}" y1="{fy(a[1]):.1f}" x2="{fxa(b[0]):.1f}" y2="{fy(b[1]):.1f}" stroke="{CRIMSON}" stroke-width="{sw*1.6:.2f}"/>')
    o.append(f'<circle cx="{fxa(sx0):.1f}" cy="{fy(sy0):.1f}" r="{0.22*ppf_body:.1f}" fill="{UNI}" stroke="none"/>')
    o.append(f'<path d="M{fxa(pt(-.04,.23)[0]):.1f},{fy(pt(-.04,.23)[1]):.1f} A{0.23*ppf_body:.1f},{0.23*ppf_body:.1f} 0 0 {1 if s>0 else 0} {fxa(pt(-.04,-.23)[0]):.1f},{fy(pt(-.04,-.23)[1]):.1f}" fill="none"/>')
    hx, hy = pt(1.0, 0)
    o.append(f'<circle cx="{fxa(hx):.1f}" cy="{fy(hy):.1f}" r="{0.13*ppf_body:.1f}" fill="{SKIN}"/>')
    o.append(f'<circle cx="{fxa(ex):.1f}" cy="{fy(ey):.1f}" r="{0.1*ppf:.1f}" fill="#fff"/>')
    o.append("</g>")
    return "".join(o)
