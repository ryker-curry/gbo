"""
GBO -- one pitch on the strike zone, from the mound (Jan 2027): the called box
and where the ball crossed. Inline SVG that follows the dark/light toggle.
With tap_input set, tapping the picture sends {id, x, z} (feet, GBO's
plate_x / plate_z) to that Shiny input.
"""

import json

import strike_zone as sz

X, Z_LO, Z_HI = 1.75, -0.3, 4.3     # feet shown each side of the plate, and up
SCALE = 78                           # drawing units per foot
W, H = 2 * X * SCALE, (Z_HI - Z_LO) * SCALE
BALL_FT = 0.121                      # a baseball's radius


def _px(x):
    return (X - x) * SCALE           # 1B side on the left, as the pitcher sees it


def _pz(z):
    return (Z_HI - z) * SCALE


def render_svg(intended=None, actual=None, tap_input=None, tap_id=None):
    """intended, actual: (plate_x, plate_z) in feet, or None."""
    hw, lo, hi = sz.ZONE_HALF_WIDTH, sz.ZONE_BOTTOM, sz.ZONE_TOP
    cw, rh = 2 * hw / 3, (hi - lo) / 3
    attrs = ""
    if tap_input:
        js = ("var m=this.getScreenCTM();if(m){var p=new DOMPoint(event.clientX,event.clientY).matrixTransform(m.inverse());"
              f"Shiny.setInputValue({json.dumps(tap_input)},{{id:{int(tap_id)},x:+({X}-p.x/{SCALE}).toFixed(3),z:+({Z_HI}-p.y/{SCALE}).toFixed(3)}},{{priority:'event'}})}}")
        attrs = f' onclick="{js.replace(chr(34), "&quot;")}" style="cursor:crosshair;touch-action:manipulation;width:100%;max-width:340px;display:block"'
    else:
        attrs = ' style="width:100%;max-width:340px;display:block"'
    said = ("Called spot" if intended else "No call") + (", and where the ball crossed" if actual else "")
    out = [f'<svg viewBox="0 0 {W:.0f} {H:.0f}" role="img" aria-label="Strike zone from the mound. {said}."{attrs}>',
           f'<rect x="0" y="0" width="{W:.0f}" height="{H:.0f}" rx="8" fill="var(--gbo-bg-page)" stroke="var(--gbo-border)"/>']
    if intended:
        level, zone = sz.call_cell(*intended)
        cx, cz = sz.decode_pitch_code(level, zone)
        out.append(f'<rect class="called" x="{_px(cx + cw / 2):.1f}" y="{_pz(cz + rh / 2):.1f}" width="{cw * SCALE:.1f}" height="{rh * SCALE:.1f}" '
                   'fill="var(--gbo-gold)" fill-opacity=".28" stroke="var(--gbo-gold)" stroke-width="2.5" stroke-dasharray="6 4"/>')
    for i in (1, 2):
        out.append(f'<line x1="{_px(-hw + cw * i):.1f}" x2="{_px(-hw + cw * i):.1f}" y1="{_pz(hi):.1f}" y2="{_pz(lo):.1f}" stroke="var(--gbo-border-strong)"/>'
                   f'<line x1="{_px(hw):.1f}" x2="{_px(-hw):.1f}" y1="{_pz(lo + rh * i):.1f}" y2="{_pz(lo + rh * i):.1f}" stroke="var(--gbo-border-strong)"/>')
    out.append(f'<rect x="{_px(hw):.1f}" y="{_pz(hi):.1f}" width="{2 * hw * SCALE:.1f}" height="{(hi - lo) * SCALE:.1f}" fill="none" stroke="var(--gbo-text)" stroke-width="2.5"/>')
    # Plate from the mound: the flat front edge is nearest, the point is away.
    l, r, g = _px(hw), _px(-hw), _pz(0)
    out.append(f'<path d="M{l:.1f} {g + 8:.1f} H{r:.1f} V{g:.1f} L{(l + r) / 2:.1f} {g - 9:.1f} L{l:.1f} {g:.1f} Z" fill="var(--gbo-text)" fill-opacity=".85"/>')
    if actual:
        ax = max(-X + .12, min(X - .12, actual[0]))      # a wild one still shows at the edge
        az = max(Z_LO + .12, min(Z_HI - .12, actual[1]))
        out.append(f'<circle class="crossed" cx="{_px(ax):.1f}" cy="{_pz(az):.1f}" r="{max(BALL_FT * SCALE, 9):.1f}" fill="var(--gbo-crimson)" stroke="#fff" stroke-width="2.5"/>')
    return "".join(out) + "</svg>"
