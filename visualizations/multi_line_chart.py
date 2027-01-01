"""
GBO -- several lines on one 0-100% chart (Jan 2027): execution score by pitch
type, bullpen to bullpen. Inline SVG like progress_chart.py, so it follows the
dark/light toggle. Each line ends in its own label; labels are spread apart so
they never overlap.
"""

from html import escape


def render_svg(series, name="", narrow=False):
    """series: [(label, color, [(date, value 0-100), ...])], oldest first."""
    series = [s for s in series if s[2]]
    if not series:
        return ""
    W, H, L, R, T, B = (340, 270, 32, 92, 14, 28) if narrow else (680, 280, 40, 150, 14, 30)
    days = sorted({d for _n, _c, pts in series for d, _v in pts})
    span = max((days[-1] - days[0]).days, 1)

    def x(d):
        return L + (W - L - R) * (0.5 if len(days) == 1 else (d - days[0]).days / span)

    def y(v):
        return T + (H - T - B) * (1 - v / 100)
    out = [f'<svg viewBox="0 0 {W} {H}" class="gbo-progress-svg" role="img" aria-label="{escape(name)}">']
    for t in (0, 25, 50, 75, 100):
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(t):.1f}" y2="{y(t):.1f}" class="grid"/>'
                   f'<text x="{L - 6}" y="{y(t) + 4:.1f}" text-anchor="end" class="axis">{t}</text>')
    shown = [days[0]]
    for d in days[1:]:
        if x(d) - x(shown[-1]) >= 58 and (d == days[-1] or x(days[-1]) - x(d) >= 58):
            shown.append(d)
    for d in shown:
        out.append(f'<text x="{x(d):.1f}" y="{H - 8}" text-anchor="middle" class="axis">{d.strftime("%b %-d")}</text>')
    for label, color, pts in series:
        if len(pts) > 1:
            out.append(f'<polyline points="{" ".join(f"{x(d):.1f},{y(v):.1f}" for d, v in pts)}" fill="none" stroke="{color}" stroke-width="2.5" stroke-linejoin="round"/>')
        for d, v in pts:
            out.append(f'<circle cx="{x(d):.1f}" cy="{y(v):.1f}" r="4.5" fill="{color}"><title>{escape(label)}, {d.strftime("%b %-d, %Y")}: {v:.0f}%</title></circle>')
    gap, spots = 15, sorted(((y(pts[-1][1]), label, color, pts[-1][1]) for label, color, pts in series))
    at = []
    for want, *_ in spots:
        at.append(max(want, at[-1] + gap) if at else max(want, T))
    over = at[-1] - (H - B)
    if over > 0:   # push back up from the bottom
        at[-1] -= over
        for i in range(len(at) - 2, -1, -1):
            at[i] = min(at[i], at[i + 1] - gap)
    for yy, (_w, label, color, v) in zip(at, spots):
        short = label.replace(" Fastball", " FB")
        out.append(f'<circle cx="{W - R + 12}" cy="{yy:.1f}" r="4" fill="{color}"/>'
                   f'<text x="{W - R + 20}" y="{yy + 4:.1f}" class="last" style="font-size:{10.5 if narrow else 12}px">{escape(short)} {v:.0f}%</text>')
    return "".join(out) + "</svg>"
