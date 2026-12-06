"""
GBO -- Command Tracker charts: command_chart (Section 18) plus
pitch_locations_chart (Sept 2026 addition).

One function, command_chart(pitches) -- plots every LOCATED pitch
(actual location recorded) as a point at its own (horizontal_miss,
vertical_miss) offset in inches, i.e. intended location is always the
origin regardless of where on the actual strike zone that pitch was
aimed. Concentric rings at command_config.TARGET_RADII_IN show the
Precise/Good/Competitive bands those miss-distance values are already
classified against everywhere else (command_config.classify_miss,
CommandPitch.within_*_target) -- unlike visualizations/bullpen_charts.py's
movement_chart (which deliberately walked AWAY from a ring design
because HB/IVB total distance isn't the metric coaches read off that
chart), here the ring boundaries ARE the metric: Section 10's whole
target-radius classification is a distance-from-target read, so rings
are the correct, non-misleading representation for this one.

Points are colored by pitch type (pitch_type_config.get_pitch_color),
matching the app-wide convention (Section 23) rather than by miss
classification, so a coach can see e.g. "the slider's misses cluster
glove-side" at a glance -- which band a point falls in is still fully
readable from which ring it's inside.

Pure figure builder, same shape as strike_zone.py/visualizations/
bullpen_charts.py: takes an already-loaded, already-filtered list of
CommandPitch ORM objects (joinedload(.pitch_type) is the caller's job)
and returns a plain Plotly Figure -- no Shiny/database calls here.

pitch_locations_chart (below command_chart in this file) is the
complementary view Ryker asked for: instead of every pitch normalized
to its own miss-from-target offset, it plots every pitch's INTENDED
and ACTUAL point on the real strike zone, each numbered, connected by
a line -- see its own docstring for the full reasoning.

Sept 2026 addition: pitch_locations_chart also places a generic
batter silhouette image on each side of the zone plus a drawn home
plate at the bottom (visualizations/hitter_graphic.py) -- pure
decorative context (Ryker's own reference image, cropped/recolored),
placed as Plotly layout images / shapes on layer="below" so they never
compete with the actual data markers.
"""

import plotly.graph_objects as go

import command_config
from analytics.command_metrics import pitch_type_label, pitch_execution_score
from pitch_type_config import get_pitch_color
from strike_zone import ZONE_HALF_WIDTH, ZONE_BOTTOM, ZONE_TOP
from visualizations.chart_theme import apply_gbo_theme, GRID_GRAY, GOLD, MUTED_GRAY, TEXT_CREAM
from visualizations.hitter_graphic import hitter_images, home_plate_shape

# Fixed axis extent (inches), same rationale as movement_chart's fixed
# MOVEMENT_EXTENT -- every command chart shows the same boundaries
# regardless of how tight or wide a given session's actual misses are,
# so charts are comparable session to session rather than each one
# auto-zooming to its own data. 1.2x the outermost (5th) tier radius
# leaves room to see Major Miss pitches without them sitting on the
# frame edge in a typical bullpen.
CHART_EXTENT_IN = 1.2 * command_config.OUTERMOST_TARGET_RADIUS_IN

# pitch_locations_chart's own axis/placement tuning (feet) -- separate
# from CHART_EXTENT_IN above (that one's command_chart's inches-based
# miss-from-target extent).
#
# HITTER_HEIGHT_FT is sized so the fixed strike_zone.ZONE_BOTTOM/TOP
# box (1.5-3.5ft) sits where it would on a real average-height player,
# using MLB's ABS (Automated Ball-Strike) system's own height-based
# zone convention as the reference: ABS sets the zone top at 53.5% of
# a batter's height and the bottom at 27%. GBO doesn't track individual
# batter heights, so ZONE_BOTTOM/TOP stay one fixed generic box for the
# whole app (real ball/strike & attack-zone classification depends on
# them -- this chart doesn't change that, only how tall the purely
# decorative silhouette is drawn next to it). Solving each ABS
# percentage against the fixed box separately gives two different
# implied heights (1.5ft / 27% = 5.56ft; 3.5ft / 53.5% = 6.54ft) since
# the fixed 2ft-tall box isn't exactly proportioned like an ABS zone at
# any one height -- their average, ~6.1ft (~6'1"), is also right in
# line with MLB players' actual average height, so that's the number
# used here. At that height the fixed zone lands at roughly the
# 25th-57th percent mark on the silhouette (ABS: 27th-53.5th) --
# knees-to-letters, close enough to read as correct.
#
# Since the bat swings OUTWARD (see hitter_graphic.py), the body can
# sit close to the zone edge -- only the bat needs the extra chart
# width, not the whole silhouette. HITTER_CENTER_X/CHART_X_EXTENT_FT
# scale with HITTER_HEIGHT_FT (silhouette width is a fixed aspect
# ratio of its height) to keep the same clearances as before.
HITTER_HEIGHT_FT = 6.1
HITTER_CENTER_X = 2.0
CHART_X_EXTENT_FT = 3.1


def _group_by_type(pitches):
    groups = {}
    order = []
    for p in pitches:
        label = pitch_type_label(p)
        if label not in groups:
            groups[label] = []
            order.append(label)
        groups[label].append(p)
    return order, groups


def command_chart(pitches):
    """pitches: any list of CommandPitch ORM objects (joinedload'd
    .pitch_type) -- pitches with no actual location yet are silently
    excluded (nothing to plot; same convention as
    command_metrics._located). Returns a plain Plotly Figure."""
    located = [p for p in pitches if p.horizontal_miss is not None and p.vertical_miss is not None]

    fig = go.Figure()

    # Concentric target rings, outer ring first so later (inner) rings
    # draw on top -- innermost (Precision) always visible even where
    # bands overlap in the legend/annotation.
    for radius_in, label in reversed(command_config.TARGET_RADII_IN):
        fig.add_shape(
            type="circle", xref="x", yref="y",
            x0=-radius_in, x1=radius_in, y0=-radius_in, y1=radius_in,
            line=dict(color=GRID_GRAY, width=1.5), fillcolor="rgba(0,0,0,0)", layer="below",
        )
        fig.add_annotation(
            x=0, y=radius_in, text=f'{label} ({radius_in:.0f}")', showarrow=False,
            yshift=10, font=dict(color=MUTED_GRAY, size=10),
        )

    # Bold crosshair at the origin -- the intended target every point
    # is measured against, same visual weight as movement_chart's own
    # origin reference lines.
    fig.add_shape(type="line", x0=0, x1=0, y0=-CHART_EXTENT_IN, y1=CHART_EXTENT_IN, line=dict(color=GOLD, width=2))
    fig.add_shape(type="line", x0=-CHART_EXTENT_IN, x1=CHART_EXTENT_IN, y0=0, y1=0, line=dict(color=GOLD, width=2))

    order, groups = _group_by_type(located)
    for label in order:
        group = groups[label]
        color = get_pitch_color(label) if label != "Unspecified" else MUTED_GRAY
        xs = [float(p.horizontal_miss) for p in group]
        ys = [float(p.vertical_miss) for p in group]
        customdata = [
            [p.pitch_number, float(p.miss_distance), p.miss_direction or "—",
             command_config.execution_score_label(pitch_execution_score(p))]
            for p in group
        ]
        fig.add_trace(go.Scatter(
            x=xs, y=ys, mode="markers", name=label,
            marker=dict(color=color, size=11, opacity=0.9, line=dict(color="#1E1E1E", width=1)),
            customdata=customdata,
            hovertemplate=(
                f"{label}<br>Pitch #%{{customdata[0]}}<br>"
                "Miss: %{customdata[1]:.1f} in (%{customdata[2]})<br>"
                "Execution: %{customdata[3]}<extra></extra>"
            ),
        ))

    apply_gbo_theme(
        fig, title="Command Chart -- Miss From Target", x_title="Horizontal miss (in)", y_title="Vertical miss (in)",
        xaxis=dict(range=[-CHART_EXTENT_IN, CHART_EXTENT_IN], gridcolor=GRID_GRAY, zeroline=False, dtick=3, constrain="domain"),
        yaxis=dict(range=[-CHART_EXTENT_IN, CHART_EXTENT_IN], gridcolor=GRID_GRAY, zeroline=False, dtick=3,
                    scaleanchor="x", scaleratio=1, constrain="domain"),
        legend=dict(orientation="h", y=-0.15),
    )
    return fig


def pitch_locations_chart(pitches):
    """Sept 2026 addition (Ryker): one chart showing every pitch's
    INTENDED location and ACTUAL location together, plotted on the real
    strike zone -- NOT command_chart's miss-from-target coordinate
    system above, since the point here is showing where on the actual
    zone each pitch was aimed and landed, not just how far off. Each
    pitch is numbered on BOTH its intended and actual point (pitch 1's
    intended dot and pitch 1's actual dot both show "1"), connected by
    a thin dotted line so the miss direction is visible at a glance
    instead of requiring the viewer to match numbers by eye across a
    busy chart.

    Color is by pitch type (Ryker: "if different pitch types are
    thrown change color of dot to be able to tell the difference"),
    same pitch_type_config.get_pitch_color convention as command_chart
    above -- intended and actual use the SAME color for a given pitch
    type (a same-colored pair threads together visually via color,
    number, AND the connecting line), distinguished from each other by
    marker shape instead: a hollow ring for intended, a filled dot for
    actual.

    Same real plate-coordinate system as visualizations/bullpen_charts.
    location_chart (feet, zone rectangle from strike_zone.py) -- one
    shared zone definition across the app, not a second independently
    drawn approximation.

    pitches: CommandPitch ORM objects (joinedload'd .pitch_type). A
    pitch with no actual location yet still gets its numbered intended
    point -- there's nothing to draw a line to or an actual dot for, an
    intent-only pitch has no "actual" side yet.

    A generic batter silhouette image is placed on each side of the
    zone (mirrored, purely for visual context -- not tied to the
    actual pitcher's/hitter's handedness) plus a drawn home plate at
    the bottom, via visualizations/hitter_graphic.py."""
    fig = go.Figure()

    order, groups = _group_by_type(pitches)

    # Connecting lines first (layer="below") so the numbered markers
    # always draw on top and stay legible even where a line crosses
    # through them.
    for p in pitches:
        if p.actual_x is None or p.actual_z is None:
            continue
        fig.add_shape(
            type="line", xref="x", yref="y",
            x0=float(p.intended_x), y0=float(p.intended_z),
            x1=float(p.actual_x), y1=float(p.actual_z),
            line=dict(color=MUTED_GRAY, width=1, dash="dot"), layer="below",
        )

    label_font = dict(color="#FFFFFF", size=10, family="Arial Black, Arial, sans-serif")

    for label in order:
        group = groups[label]
        color = get_pitch_color(label) if label != "Unspecified" else MUTED_GRAY

        fig.add_trace(go.Scatter(
            x=[float(p.intended_x) for p in group],
            y=[float(p.intended_z) for p in group],
            mode="markers+text",
            text=[str(p.pitch_number) for p in group],
            textposition="middle center",
            textfont=label_font,
            marker=dict(symbol="circle-open", color=color, size=24, line=dict(color=color, width=3)),
            name=label, legendgroup=label, showlegend=True,
            hovertemplate=f"{label} — Intended<br>Pitch #%{{text}}<br>(%{{x:.2f}}, %{{y:.2f}}) ft<extra></extra>",
        ))

        located = [p for p in group if p.actual_x is not None and p.actual_z is not None]
        if located:
            customdata = [
                [p.pitch_number, float(p.miss_distance) if p.miss_distance is not None else None, p.miss_direction or "—",
                 command_config.execution_score_label(pitch_execution_score(p)) or "—"]
                for p in located
            ]
            fig.add_trace(go.Scatter(
                x=[float(p.actual_x) for p in located],
                y=[float(p.actual_z) for p in located],
                mode="markers+text",
                text=[str(p.pitch_number) for p in located],
                textposition="middle center",
                textfont=label_font,
                marker=dict(symbol="circle", color=color, size=24, opacity=0.9, line=dict(color="#1E1E1E", width=1)),
                name=label, legendgroup=label, showlegend=False,
                customdata=customdata,
                hovertemplate=(
                    f"{label} — Actual<br>Pitch #%{{customdata[0]}}<br>(%{{x:.2f}}, %{{y:.2f}}) ft<br>"
                    "Miss: %{customdata[1]:.1f} in (%{customdata[2]})<br>"
                    "Execution: %{customdata[3]}<extra></extra>"
                ),
            ))

    # Strike zone rectangle -- shared convention with strike_zone.py /
    # bullpen_charts.location_chart (one zone definition across the app).
    fig.add_shape(
        type="rect", x0=-ZONE_HALF_WIDTH, x1=ZONE_HALF_WIDTH, y0=ZONE_BOTTOM, y1=ZONE_TOP,
        line=dict(color=TEXT_CREAM, width=2), fillcolor="rgba(0,0,0,0)",
    )

    # 3x3 zone grid (Sept 2026, Ryker) -- the standard nine-cell strike
    # zone breakdown coaches/broadcasts use (up-in/middle-in/down-in,
    # etc.), two evenly-spaced vertical and two horizontal divider
    # lines inside the same zone rectangle above. Thinner and dimmer
    # than the zone border so the outer boundary still reads as the
    # primary shape.
    zone_width = 2 * ZONE_HALF_WIDTH
    zone_height = ZONE_TOP - ZONE_BOTTOM
    for i in (1, 2):
        grid_x = -ZONE_HALF_WIDTH + zone_width * i / 3
        fig.add_shape(
            type="line", xref="x", yref="y",
            x0=grid_x, x1=grid_x, y0=ZONE_BOTTOM, y1=ZONE_TOP,
            line=dict(color=TEXT_CREAM, width=1, dash="dot"),
        )
        grid_y = ZONE_BOTTOM + zone_height * i / 3
        fig.add_shape(
            type="line", xref="x", yref="y",
            x0=-ZONE_HALF_WIDTH, x1=ZONE_HALF_WIDTH, y0=grid_y, y1=grid_y,
            line=dict(color=TEXT_CREAM, width=1, dash="dot"),
        )

    # Batter silhouettes flanking the zone + home plate on the ground --
    # pure visual context, never the data itself, so both draw
    # layer="below" the markers above and are faded (see
    # hitter_graphic.IMAGE_OPACITY). Back to Ryker's own reference
    # image (assets/hitter_silhouette*.png) as a placed layout image --
    # a hand-drawn back-view attempt didn't render well and there's no
    # back-view source photo available, so this is the front/side pose
    # again (see hitter_graphic.py's docstring for the full history).
    # HITTER_HEIGHT_FT / HITTER_CENTER_X are tuned to sit just outside
    # the zone without the bat overlapping the data area.
    for img in hitter_images(center_x=HITTER_CENTER_X, facing="right", height_ft=HITTER_HEIGHT_FT):
        fig.add_layout_image(**img)
    for img in hitter_images(center_x=-HITTER_CENTER_X, facing="left", height_ft=HITTER_HEIGHT_FT):
        fig.add_layout_image(**img)
    fig.add_shape(**home_plate_shape(half_width_ft=ZONE_HALF_WIDTH, view="catcher"))   # Oct 2026: catcher's view everywhere

    apply_gbo_theme(
        fig, title="Pitch Locations — Intended vs. Actual", x_title="Plate Side (ft)", y_title="Plate Height (ft)", height=500,
        xaxis=dict(range=[-CHART_X_EXTENT_FT, CHART_X_EXTENT_FT], gridcolor=GRID_GRAY, zeroline=False, scaleanchor="y", scaleratio=1),
        yaxis=dict(range=[-0.6, HITTER_HEIGHT_FT + 0.4], gridcolor=GRID_GRAY, zeroline=False),
        legend=dict(orientation="h", y=-0.12),
    )
    return fig


def pitch_targeting_chart(plan_rows):
    """plan_rows: analytics.command_metrics.pitch_targeting_plan()'s
    return -- one row per pitch type with a stable enough sample to
    recommend a corrected aim point. Plots, in the SAME inches-from-
    target coordinate system as command_chart above, one gold "x"
    marker at the origin (the true called target / desired result,
    shared by every pitch type) and one colored star marker per pitch
    type at its recommended_aim_horizontal_in/vertical_in offset -- i.e.
    where to aim instead so the pitcher's average actual result centers
    back on the true target, given his own measured miss bias for that
    pitch type -- connected to the origin by a dashed line. Same
    concentric target rings as command_chart, for scale. Returns None
    if plan_rows is empty (nothing met pitch_targeting_plan's own
    minimum-sample floor).

    Sept 2026, Ryker: this chart's raw horizontal/vertical axes had no
    visual cue for which way you're facing (unlike pitch_locations_chart,
    which has a real strike zone + home plate to read that off of).
    Added a dashed, muted strike-zone-sized reference box plus a home
    plate below it, drawn view="catcher" -- same "behind the plate,
    looking out at the pitcher" viewpoint as the click-to-place
    intended-location widgets (strike_zone.py) and this page's own
    _pitch_location_figure/_all_pitch_locations_figure, since that's
    what the underlying horizontal_miss/vertical_miss values actually
    are (raw, unflipped plate_x/z -- see compute_miss's docstring).
    Centered on the origin/target purely for scale and orientation --
    NOT a claim that this pitch type's real called target sits at the
    center of the zone (see command_chart's own docstring for why this
    whole family of chart normalizes every target to the origin
    regardless of where it really was)."""
    if not plan_rows:
        return None

    fig = go.Figure()

    for radius_in, label in reversed(command_config.TARGET_RADII_IN):
        fig.add_shape(
            type="circle", xref="x", yref="y",
            x0=-radius_in, x1=radius_in, y0=-radius_in, y1=radius_in,
            line=dict(color=GRID_GRAY, width=1.5), fillcolor="rgba(0,0,0,0)", layer="below",
        )

    # Strike-zone-sized reference box + home plate, purely for
    # orientation (see docstring above) -- generic average zone
    # dimensions (strike_zone.py), converted from feet to inches to
    # match this chart's own axes.
    zone_half_width_in = ZONE_HALF_WIDTH * 12.0
    zone_half_height_in = (ZONE_TOP - ZONE_BOTTOM) / 2.0 * 12.0
    plate_depth_in = 3.0
    plate_bottom_in = -zone_half_height_in - plate_depth_in * 1.7

    shifts = [abs(r["recommended_aim_horizontal_in"]) for r in plan_rows] + \
              [abs(r["recommended_aim_vertical_in"]) for r in plan_rows] + \
              [command_config.OUTERMOST_TARGET_RADIUS_IN, zone_half_width_in, abs(plate_bottom_in)]
    extent = max(shifts) * 1.15

    fig.add_shape(
        type="rect", xref="x", yref="y",
        x0=-zone_half_width_in, x1=zone_half_width_in,
        y0=-zone_half_height_in, y1=zone_half_height_in,
        line=dict(color=MUTED_GRAY, width=1.5, dash="dash"), fillcolor="rgba(0,0,0,0)", layer="below",
    )
    fig.add_annotation(
        x=0, y=zone_half_height_in, yshift=12, showarrow=False,
        text="Strike zone -- scale/orientation reference only, not this pitch type's real called spot",
        font=dict(color=MUTED_GRAY, size=9),
    )
    fig.add_shape(**home_plate_shape(
        half_width_ft=zone_half_width_in, depth_ft=plate_depth_in,
        ground_y=-zone_half_height_in, center_x=0.0, view="catcher",
    ))

    fig.add_trace(go.Scatter(
        x=[0], y=[0], mode="markers+text", text=["Target"], textposition="top center",
        textfont=dict(color=TEXT_CREAM, size=11),
        marker=dict(color=GOLD, size=16, symbol="x", line=dict(color="#1E1E1E", width=1)),
        name="Desired result (called target)",
        hovertemplate="Desired result — true target<extra></extra>",
    ))

    for row in plan_rows:
        label = row["Pitch Type"]
        color = get_pitch_color(label) if label != "Unspecified" else MUTED_GRAY
        hx, vy = row["recommended_aim_horizontal_in"], row["recommended_aim_vertical_in"]
        fig.add_shape(
            type="line", xref="x", yref="y", x0=0, y0=0, x1=hx, y1=vy,
            line=dict(color=color, width=1.5, dash="dash"), layer="below",
        )
        fig.add_trace(go.Scatter(
            x=[hx], y=[vy], mode="markers+text", text=[label], textposition="top center",
            textfont=dict(color=TEXT_CREAM, size=11),
            marker=dict(color=color, size=14, symbol="star", line=dict(color="#1E1E1E", width=1)),
            name=label,
            hovertemplate=(
                f"{label} — Recommended aim<br>Shift: (%{{x:.1f}}, %{{y:.1f}}) in<br>"
                f"Bias: {row['Bias']}<extra></extra>"
            ),
        ))

    apply_gbo_theme(
        fig, title="Pitch Targeting Plan — Recommended Aim vs. Desired Result",
        x_title="Horizontal shift (in)", y_title="Vertical shift (in)",
        xaxis=dict(range=[-extent, extent], gridcolor=GRID_GRAY, zeroline=False, constrain="domain"),
        yaxis=dict(range=[-extent, extent], gridcolor=GRID_GRAY, zeroline=False, scaleanchor="x", scaleratio=1, constrain="domain"),
        legend=dict(orientation="h", y=-0.15),
    )
    return fig


# ---------------------------------------------------------------------------
# Miss Map (Oct 2026, Ryker: "build miss map"). Same miss-from-target
# offsets command_chart plots, but split into one small panel per pitch
# type and turned to the PITCHER'S side: x is flipped so + is always arm
# side and - glove side (normalize_horizontal_to_arm_side), so a RHP's and
# a LHP's maps read the same way. Each panel adds his average miss (gold
# line + star from the target) and a one-line read in its title: how many
# hit the called spot, average miss, and which way he misses. The point is
# a pitch-by-pitch miss PATTERN ("slider misses low glove side"), which a
# called-vs-actual pair of heat maps can't show.
#
# Misses are measured from the edge of the CALLED CELL (compute_miss), so
# a pitch that landed inside the called spot sits exactly on the target.
# ---------------------------------------------------------------------------

MISS_MAP_EXTENT_IN = 22.0
MISS_MAP_RINGS_IN = (4.0, 8.0, 12.0, 20.0)
MISS_MAP_MAX_COLS = 3


def _miss_map_panels(pitches, throws):
    from analytics.command_metrics import normalize_horizontal_to_arm_side
    located = [p for p in pitches if p.horizontal_miss is not None and p.vertical_miss is not None]
    order, groups = _group_by_type(located)
    order.sort(key=lambda label: len(groups[label]), reverse=True)
    panels = []
    if len(order) > 1:
        panels.append(("All pitches", located))
    panels += [(label, groups[label]) for label in order]
    out = []
    for label, group in panels:
        xs = [normalize_horizontal_to_arm_side(p.horizontal_miss, throws) for p in group]
        ys = [float(p.vertical_miss) for p in group]
        n = len(group)
        hit = sum(1 for p in group if float(p.miss_distance or 0) == 0)
        avg_miss = sum(float(p.miss_distance) for p in group) / n
        mx, my = sum(xs) / n, sum(ys) / n
        out.append(dict(label=label, group=group, xs=xs, ys=ys, n=n, hit=hit,
                        avg_miss=avg_miss, mean=(mx, my)))
    return out


def _bias_text(mx, my):
    parts = []
    if abs(mx) >= 1:
        parts.append(f'{abs(mx):.0f}" {"arm" if mx > 0 else "glove"}')
    if abs(my) >= 1:
        parts.append(f'{abs(my):.0f}" {"high" if my > 0 else "low"}')
    return "misses " + " / ".join(parts) if parts else "no lean"


def miss_map(pitches, throws):
    """pitches: command-view objects (game_pitches_command_view) or
    CommandPitch rows. throws: 'R'/'L'. Returns a Plotly Figure, or None
    if nothing has both a called and an actual location."""
    from plotly.subplots import make_subplots
    panels = _miss_map_panels(pitches, throws)
    if not panels:
        return None
    cols = min(MISS_MAP_MAX_COLS, len(panels))
    rows = (len(panels) + cols - 1) // cols
    titles = [
        f"<b>{pn['label']}</b> (n={pn['n']})<br>"
        f"<span style='font-size:11px'>in the box {100 * pn['hit'] / pn['n']:.0f}% · avg miss {pn['avg_miss']:.1f}\" · "
        f"{_bias_text(*pn['mean'])}</span>"
        for pn in panels
    ]
    fig = make_subplots(rows=rows, cols=cols, subplot_titles=titles,
                        horizontal_spacing=0.05, vertical_spacing=0.16)
    E = MISS_MAP_EXTENT_IN
    for i, pn in enumerate(panels):
        r, c = i // cols + 1, i % cols + 1
        for radius in MISS_MAP_RINGS_IN:
            fig.add_shape(type="circle", x0=-radius, x1=radius, y0=-radius, y1=radius,
                          line=dict(color=GRID_GRAY, width=1), fillcolor="rgba(0,0,0,0)", layer="below",
                          row=r, col=c)
        fig.add_shape(type="line", x0=0, x1=0, y0=-E, y1=E, line=dict(color=GRID_GRAY, width=1), layer="below", row=r, col=c)
        fig.add_shape(type="line", x0=-E, x1=E, y0=0, y1=0, line=dict(color=GRID_GRAY, width=1), layer="below", row=r, col=c)

        if pn["label"] == "All pitches":
            sub_order, sub_groups = _group_by_type(pn["group"])
            idx = {id(p): k for k, p in enumerate(pn["group"])}
            series = [(lab, [idx[id(p)] for p in sub_groups[lab]]) for lab in sub_order]
        else:
            series = [(pn["label"], list(range(pn["n"])))]
        for lab, ks in series:
            color = get_pitch_color(lab) if lab != "Unspecified" else MUTED_GRAY
            grp = pn["group"]
            fig.add_trace(go.Scatter(
                x=[pn["xs"][k] for k in ks], y=[pn["ys"][k] for k in ks], mode="markers",
                marker=dict(color=color, size=8, opacity=0.8, line=dict(color="#1E1E1E", width=1)),
                name=lab, showlegend=False,
                customdata=[[grp[k].pitch_number, float(grp[k].miss_distance), grp[k].miss_direction or "—"] for k in ks],
                hovertemplate=f"{lab}<br>Pitch #%{{customdata[0]}}<br>Miss %{{customdata[1]:.1f}} in (%{{customdata[2]}})<extra></extra>",
            ), row=r, col=c)

        mx, my = pn["mean"]
        fig.add_trace(go.Scatter(
            x=[0, mx], y=[0, my], mode="lines+markers",
            line=dict(color=GOLD, width=3),
            marker=dict(symbol=["circle", "star"], size=[4, 15], color=GOLD, line=dict(color="#1E1E1E", width=1)),
            showlegend=False,
            hovertemplate=f"Average miss: {abs(mx):.1f}\" {'arm' if mx >= 0 else 'glove'} side, "
                          f"{abs(my):.1f}\" {'high' if my >= 0 else 'low'}<extra></extra>",
        ), row=r, col=c)
        fig.add_trace(go.Scatter(
            x=[0], y=[0], mode="markers", showlegend=False, hoverinfo="skip",
            marker=dict(symbol="x-thin", size=14, line=dict(color=TEXT_CREAM, width=2)),
        ), row=r, col=c)

    fig.update_xaxes(range=[-E, E], showgrid=False, zeroline=False, tickvals=[-12, 0, 12],
                     ticktext=["12\" glove", "target", "12\" arm"], tickfont=dict(size=10, color=MUTED_GRAY))
    fig.update_yaxes(range=[-E, E], showgrid=False, zeroline=False, tickvals=[-12, 0, 12],
                     ticktext=["12\" low", "", "12\" high"], tickfont=dict(size=10, color=MUTED_GRAY),
                     scaleanchor="x", scaleratio=1)
    # each subplot's y must anchor to its OWN x
    for k in range(1, rows * cols + 1):
        suffix = "" if k == 1 else str(k)
        fig.layout[f"yaxis{suffix}"].scaleanchor = f"x{suffix}"
    for a in fig.layout.annotations:
        a.font = dict(color=TEXT_CREAM, size=12)
    fig = apply_gbo_theme(fig, title="Miss Map (arm side to the right, called spot = center)",
                          height=330 * rows + 90)
    fig.update_layout(margin=dict(t=110))
    return fig
