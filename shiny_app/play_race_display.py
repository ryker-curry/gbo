"""
GBO -- Play Race display (Dec 2026, Ryker). Shared by the Running Game page
and the Play Races view (Full views menu) on both Game Breakdown pages.
Math + sample plays: analytics/play_race.py.

The diagram is one plotly figure with a frame every 0.05 s and a scrubber
(no play button -- his choice: static + scrubber). It opens on the last frame,
so the full race reads like a still image; drag the slider to walk through it.
It ships as a self-contained iframe (srcdoc) because plotly frames/sliders
don't survive shinywidgets' FigureWidget, and chart_helpers.fig_to_img's PNG
can't scrub.
"""

import html
import math

import plotly.graph_objects as go
from shiny import ui

from analytics import play_race as pr
import ui_helpers

FRAME_STEP = 0.05

# Field colors (fixed; the diagram is its own dark surface in both themes).
GRASS = "#1F5A33"
GRASS_DARK = "#18472A"
DIRT = "#B98353"
LINE = "#F2EFE6"
LABEL_BG = "rgba(15,18,22,0.88)"

# One color per position, same on every play.
POS_COLORS = {
    "P": "#4CC27A", "C": "#E0713F", "1B": "#3A8FE0", "2B": "#D063B8",
    "SS": "#F2C94C", "3B": "#E04B4B",
}
RUNNER_COLOR = "#DCE3EC"
BALL_COLOR = "#FFFFFF"

SAMPLE_NOTE = ("Sample plays. These are made-up plays that show how the view works. Real plays come from the AWRE "
               "video timing models and get loaded once the models are locked.")


def _color(track):
    if track.kind == "runner":
        return RUNNER_COLOR
    if track.kind == "ball":
        return BALL_COLOR
    return POS_COLORS.get(track.key, "#AEB6C2")


# ---- Field ---------------------------------------------------------------

def _arc(cx, cy, r, a0, a1, n=48):
    pts = []
    for i in range(n + 1):
        a = math.radians(a0 + (a1 - a0) * i / n)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _poly_path(pts):
    return "M " + " L ".join(f"{x:.2f},{y:.2f}" for x, y in pts) + " Z"


def _circle(cx, cy, r, color):
    return dict(type="circle", xref="x", yref="y", x0=cx - r, y0=cy - r, x1=cx + r, y1=cy + r,
                fillcolor=color, line=dict(width=0), layer="below")


def field_shapes():
    """Infield drawn to scale (ft). Dirt arc is 95 ft from the front of the mound."""
    shapes = []
    # Infield dirt: home -> 1B line -> arc -> 3B line.
    mx, my = pr.MOUND
    r = pr.INFIELD_ARC_R
    # Where the arc meets each foul line (y = |x|).
    b = -2 * my
    c = my * my - r * r
    x_hit = (-b + math.sqrt(b * b - 8 * c)) / 4
    a_right = math.degrees(math.atan2(x_hit - my, x_hit))
    dirt = [(0, 0), (x_hit, x_hit)] + _arc(mx, my, r, a_right, 180 - a_right) + [(-x_hit, x_hit)]
    shapes.append(dict(type="path", path=_poly_path(dirt), fillcolor=DIRT, line=dict(width=0), layer="below"))
    # Infield grass: the diamond pulled in from the baselines.
    inset = 4.5
    h = pr.FIRST[0]
    grass = [(0, inset * 1.6), (h - inset * 1.4, h), (0, 2 * h - inset * 1.6), (-(h - inset * 1.4), h)]
    shapes.append(dict(type="path", path=_poly_path(grass), fillcolor=GRASS, line=dict(width=0), layer="below"))
    # Base cutouts, home circle, mound.
    for bx, by in (pr.FIRST, pr.SECOND, pr.THIRD):
        shapes.append(_circle(bx, by, 13, DIRT))
    shapes.append(_circle(0, 0, 13, DIRT))
    shapes.append(_circle(mx, my - 1.5, 9, DIRT))
    # Foul lines and baselines.
    for sx in (1, -1):
        shapes.append(dict(type="line", x0=0, y0=0, x1=sx * 200, y1=200, line=dict(color=LINE, width=1.4), layer="below"))
    for a, b2 in ((pr.FIRST, pr.SECOND), (pr.SECOND, pr.THIRD)):
        shapes.append(dict(type="line", x0=a[0], y0=a[1], x1=b2[0], y1=b2[1], line=dict(color="rgba(242,239,230,0.35)", width=1), layer="below"))
    # Bases.
    for bx, by in (pr.FIRST, pr.SECOND, pr.THIRD):
        s = 1.25
        shapes.append(dict(type="path", path=_poly_path([(bx, by - s), (bx + s, by), (bx, by + s), (bx - s, by)]),
                           fillcolor=LINE, line=dict(width=0), layer="below"))
    shapes.append(dict(type="path", path=_poly_path([(-0.7, 0.7), (0.7, 0.7), (0.7, 0), (0, -0.7), (-0.7, 0)]),
                       fillcolor=LINE, line=dict(width=0), layer="below"))
    return shapes


# ---- Frames --------------------------------------------------------------

def _frame_times(play):
    n = int(math.ceil(play.end_t / FRAME_STEP))
    return [round(min(i * FRAME_STEP, play.end_t), 3) for i in range(n + 1)]


def _traces_at(play, t):
    """Every trace's data at time t, in a fixed order (trails, markers, marks, clock)."""
    data = []
    for tr in play.tracks:
        xs, ys = zip(*tr.path_until(t))
        dash = "dot" if tr.kind == "ball" else ("dash" if tr.kind == "runner" else "solid")
        data.append(go.Scatter(x=list(xs), y=list(ys), mode="lines", hoverinfo="skip", showlegend=False,
                               line=dict(color=_color(tr), width=1.6 if tr.kind == "ball" else 2.4, dash=dash)))
    for tr in play.tracks:
        x, y = tr.at(t)
        if tr.kind == "ball":
            data.append(go.Scatter(x=[x], y=[y], mode="markers", hoverinfo="skip", showlegend=False,
                                   marker=dict(size=7, color=BALL_COLOR, line=dict(color="#111", width=1))))
            continue
        label = tr.label
        if tr.kind == "fielder" and tr.key in play.range_ft and t >= play.end_t - 1e-6:
            label = f"{tr.label}  {play.range_ft[tr.key]:.1f} ft"
        data.append(go.Scatter(x=[x], y=[y], mode="markers+text", text=[label], textposition="top center",
                               hoverinfo="skip", showlegend=False,
                               textfont=dict(color="#0F1216" if tr.kind == "runner" else _color(tr), size=11,
                                             family="IBM Plex Sans, system-ui, sans-serif"),
                               marker=dict(size=11, color=_color(tr), line=dict(color="#0F1216", width=1.5))))
    shown = [m for m in play.marks if m.t <= t + 1e-6]
    data.append(go.Scatter(x=[m.x for m in shown] or [None], y=[m.y for m in shown] or [None],
                           text=[m.text for m in shown] or [""], mode="text", hoverinfo="skip", showlegend=False,
                           textfont=dict(color="#F2EFE6", size=11, family="IBM Plex Sans, system-ui, sans-serif")))
    return data


def _clock_annotation(play, t):
    return dict(xref="paper", yref="paper", x=0.99, y=0.99, xanchor="right", yanchor="top", showarrow=False,
                text=f"<b>{t:.2f} s</b> from {play.clock_start}", bgcolor=LABEL_BG, borderpad=6,
                font=dict(color="#F2EFE6", size=13, family="IBM Plex Mono, monospace"))


def _race_annotation(play, t):
    """Top-left box: each race's defense vs runner clock, filled in as they finish."""
    lines = []
    for r in play.races:
        d = f"{r.defense_time:.2f}" if t >= r.defense_time - 1e-6 else "..."
        rn = f"{r.runner_time:.2f}" if t >= r.runner_time - 1e-6 else "..."
        lines.append(f"<b>{html.escape(r.name)}</b>")
        lines.append(f"Defense  {d}   Runner  {rn}")
    return dict(xref="paper", yref="paper", x=0.01, y=0.99, xanchor="left", yanchor="top", showarrow=False, align="left",
                text="<br>".join(lines), bgcolor=LABEL_BG, borderpad=6,
                font=dict(color="#F2EFE6", size=12, family="IBM Plex Mono, monospace"))


def build_figure(play, height=620):
    times = _frame_times(play)
    last = times[-1]
    fig = go.Figure(data=_traces_at(play, last))
    fig.frames = [go.Frame(name=f"{t:.2f}", data=_traces_at(play, t),
                           layout=dict(annotations=[_race_annotation(play, t), _clock_annotation(play, t)]))
                  for t in times]
    steps = [dict(method="animate", label=f"{t:.2f}" if i % 10 == 0 else "",
                  args=[[f"{t:.2f}"], dict(mode="immediate", frame=dict(duration=0, redraw=True), transition=dict(duration=0))])
             for i, t in enumerate(times)]
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=8, b=8),
        paper_bgcolor=GRASS_DARK, plot_bgcolor=GRASS_DARK,
        xaxis=dict(range=[-105, 105], visible=False, fixedrange=True),
        yaxis=dict(range=[-14, 172], visible=False, fixedrange=True, scaleanchor="x", scaleratio=1),
        shapes=field_shapes(),
        annotations=[_race_annotation(play, last), _clock_annotation(play, last)],
        sliders=[dict(active=len(times) - 1, steps=steps, x=0.04, len=0.92, y=0.0, yanchor="top", pad=dict(t=6, b=4),
                      currentvalue=dict(visible=False), bgcolor="#2A3039", activebgcolor="#C8102E",
                      bordercolor="#3A424D", tickcolor="#7A8594", font=dict(color="#AEB6C2", size=10))],
        font=dict(family="IBM Plex Sans, system-ui, sans-serif"),
        dragmode=False,
    )
    return fig


def figure_iframe(fig, height=680):
    """Self-contained page in an iframe so frames + the slider work."""
    inner = fig.to_html(full_html=True, include_plotlyjs="cdn", auto_play=False, config=dict(displayModeBar=False, responsive=True),
                        default_height=f"{height - 20}px")
    inner = inner.replace("<head>", "<head><style>html,body{margin:0;background:transparent;}</style>", 1)
    return ui.tags.iframe(srcdoc=inner, style=f"width:100%; height:{height}px; border:0; border-radius:10px; display:block;",
                          title="Play race diagram", loading="lazy")


# ---- Summary -------------------------------------------------------------

def _parts(parts):
    return "  ·  ".join(f"{lab} {sec:.2f}" for lab, sec in parts)


def race_summary(race):
    verdict = f"Out by {race.margin:.2f}" if race.is_out else (f"Safe by {-race.margin:.2f}" if race.margin < 0 else "Tie")
    tiles = [
        ui_helpers.kpi_tile(f"Defense: {race.defense_label}", f"{race.defense_time:.2f}", "s", delta=_parts(race.defense_parts)),
        ui_helpers.kpi_tile(f"Runner: {race.runner_label}", f"{race.runner_time:.2f}", "s", delta=_parts(race.runner_parts)),
        ui_helpers.kpi_tile("Result", verdict, "s"),
    ]
    line = None
    if race.release_by is not None and race.release_time is not None:
        spare = round(race.release_by - race.release_time, 2)
        how = f"{spare:.2f} s to spare" if spare >= 0 else f"{-spare:.2f} s too late"
        line = ui.p(f"Release-by time: {race.release_by:.2f} s (runner at {race.runner_time:.2f} minus a {race.throw_time:.2f} s throw). "
                    f"The throw left at {race.release_time:.2f} s, {how}.", class_="text-muted small", style="margin:4px 0 0;")
    return ui.div(ui.h6(race.name, style="margin:12px 0 6px;"), ui.div(*tiles, class_="gbo-kpi-row"), line)


def play_view(play):
    """Header, diagram, and one summary block per race."""
    if play is None:
        return ui_helpers.empty_state("Pick a play.")
    head = ui.div(
        ui.div(ui.strong(play.title), ui.span(f"  {play.game_label}  ·  {play.inning_label}", class_="text-muted small")),
        ui.p("Drag the slider under the field to walk through the play. Field and players are drawn to scale.",
             class_="text-muted small", style="margin:2px 0 8px;"),
    )
    return ui.div(
        head,
        figure_iframe(build_figure(play)),
        *[race_summary(r) for r in play.races],
        *[ui.p(n, class_="text-muted small", style="margin:6px 0 0;") for n in play.notes],
        ui.p(SAMPLE_NOTE, class_="text-muted small", style="margin-top:10px;") if play.is_sample else None,
    )


def play_choices(plays):
    return {p.play_id: f"{p.inning_label}: {p.title}" for p in plays}
