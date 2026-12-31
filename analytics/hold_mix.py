"""
GBO -- Holding runners: did a pitcher mix his timing? (Dec 18 2026, Ryker)

Feeds the Pitcher Game Breakdown's Running Game tab. The question is whether
he kept runners (and hitters) from timing him: varied holds, no rhythm a
runner can sit on, a quick enough time to plate, pickoffs and looks.

Data: video_pitch_timing (one row per pitch timed from AWRE video, runners-on
pitches carry hold_time / time_to_release / time_to_plate, `looks` once the
Game Video Timer tags them), catcher_throw_timing (pitcher pickoff throws,
thrower = 'pitcher') and game_runner_events (SB / CS / picked off).

Measures (runners-on pitches; the hold ones need a hold time):
  - Hold range / median / spread (standard deviation) -- spread vs every PSU
    pitcher outing with at least MIN_SPREAD_PITCHES timed holds.
  - Repeats: back-to-back holds within REPEAT_TOL_S of each other, as a share
    of pairs, and his longest run of near-identical holds.
  - Time to release / time to plate (median, fastest).
  - Looks per pitch (when tagged), pickoff throws and outs, SB / CS allowed.

Accuracy note: hold time is good to about 0.2 s per pitch (Nov 27 2026
hand-timing check), so REPEAT_TOL_S (0.3 s) sits just above that -- read
repeats as "he probably fell into a rhythm", not exact.
"""

from statistics import median, pstdev

REPEAT_TOL_S = 0.3          # holds this close count as "the same hold"
MIN_SPREAD_PITCHES = 5      # timed holds needed before an outing's spread is graded
MIN_STAFF_OUTINGS = 5       # outings needed before "vs staff" is shown


def _f(x):
    return None if x is None else float(x)


def _g(r, k):
    return r.get(k) if isinstance(r, dict) else getattr(r, k, None)


def order_key(r):
    """Game order: AWRE release clock when synced, else inning + count."""
    ep = _g(r, "release_epoch")
    return (0, float(ep), 0, 0) if ep is not None else (1, _g(r, "inning_number") or 0,
                                                         _g(r, "awre_log_id") or 0, 0)


def held(rows):
    """Runners-on rows with a hold time, in game order."""
    rs = [r for r in rows if _g(r, "runners_on") and _g(r, "hold_time") is not None]
    return sorted(rs, key=order_key)


def spread(holds):
    return round(pstdev(holds), 2) if len(holds) >= 2 else None


def repeats(holds, tol=REPEAT_TOL_S):
    """(share of back-to-back pairs within tol, longest run of pitches in a row each within tol of the last)."""
    if len(holds) < 2:
        return None, None
    close = [abs(b - a) <= tol for a, b in zip(holds, holds[1:])]
    run = best = 1
    for c in close:
        run = run + 1 if c else 1
        best = max(best, run)
    return round(100 * sum(close) / len(close)), best


def staff_spreads(rows_by_outing):
    """Spread of every outing with enough timed holds: {key: spread}."""
    out = {}
    for key, rows in rows_by_outing.items():
        h = [_f(_g(r, "hold_time")) for r in held(rows)]
        if len(h) >= MIN_SPREAD_PITCHES:
            out[key] = pstdev(h)
    return out


def pct_rank(value, others):
    """Share of `others` that `value` beats (higher spread = more mixed)."""
    if value is None or len(others) < MIN_STAFF_OUTINGS:
        return None
    return round(100 * sum(1 for o in others if o < value) / len(others))


def report(rows, staff_by_outing=None, pickoffs=None, sb=None, cs=None, picked_off=None, outing_key=None,
           history=None):
    """rows: this pitcher's video_pitch_timing rows for ONE game (non-rejected).
    staff_by_outing: {(player_id, game_id): rows} for every PSU outing (season),
    used for the spread comparison; this outing is left out of the comparison.
    pickoffs: his pitcher pickoff throws this game (catcher_throw_timing rows).
    sb / cs / picked_off: runner events with him on the mound.
    history: his timing rows over the season, for his normal leg lift (analytics/leg_lift.py)."""
    from analytics import leg_lift
    rs = held(rows)
    holds = [_f(_g(r, "hold_time")) for r in rs]
    # every runners-on pitch, with or without a hold time, so it matches the coach report (Dec 31 2026)
    on = [r for r in rows if _g(r, "runners_on")]
    ttp = [_f(_g(r, "time_to_plate")) for r in on if _g(r, "time_to_plate") is not None]
    ttr = [_f(_g(r, "time_to_release")) for r in on if _g(r, "time_to_release") is not None]
    looks = [_g(r, "looks") for r in rs if _g(r, "looks") is not None]
    sp = spread(holds)
    rep_pct, longest = repeats(holds)
    others = staff_spreads({k: v for k, v in (staff_by_outing or {}).items() if k != outing_key})
    po = list(pickoffs or [])
    labels = leg_lift.label_rows(rows, history=history if history is not None else rows)
    legs = leg_lift.split(rows, labels)
    return {
        "pitches": len(rs),
        "hold_min": round(min(holds), 2) if holds else None,
        "hold_max": round(max(holds), 2) if holds else None,
        "hold_median": round(median(holds), 2) if holds else None,
        "spread": sp,
        "spread_pct": pct_rank(sp, list(others.values())) if len(holds) >= MIN_SPREAD_PITCHES else None,
        "staff_outings": len(others),
        "staff_spread_median": round(median(others.values()), 2) if others else None,
        "repeat_pct": rep_pct, "longest_same": longest,
        "ttp_n": len(ttp), "ttp_median": round(median(ttp), 2) if ttp else None, "ttp_fastest": round(min(ttp), 2) if ttp else None,
        "ttr_median": round(median(ttr), 2) if ttr else None,
        "looks_per_pitch": round(sum(looks) / len(looks), 1) if looks else None,
        "looks_tagged": len(looks),
        "pickoff_throws": len(po),
        "pickoff_outs": sum(1 for p in po if (_g(p, "result") or "") == "out"),
        "sb": sb, "cs": cs, "picked_off": picked_off,
        "slide_pct": legs["slide_pct"], "slides": legs["slide"], "leg_labeled": legs["labeled"],
        "ttp_slide": legs["ttp_slide"], "ttp_normal": legs["ttp_normal"],
        "by_pitch": [{"n": i + 1, "inning": _g(r, "inning_number"),
                      "count": (f"{_g(r, 'balls_before')}-{_g(r, 'strikes_before')}"
                                if _g(r, "balls_before") is not None and _g(r, "strikes_before") is not None else ""),
                      "bases": _g(r, "bases") or "", "hold": _f(_g(r, "hold_time")),
                      "ttr": _f(_g(r, "time_to_release")), "ttp": _f(_g(r, "time_to_plate")),
                      "looks": _g(r, "looks"), "game_pitch_id": _g(r, "game_pitch_id"),
                      "leg": labels.get(id(r)), "timing_id": _g(r, "timing_id")}
                     for i, r in enumerate(rs)],
    }


def read(rep):
    """One or two plain sentences for coaches."""
    if not rep or rep["pitches"] == 0:
        return "No timed holds with runners on this game."
    bits = []
    if rep["pitches"] < MIN_SPREAD_PITCHES:
        bits.append(f"Only {rep['pitches']} timed hold{'s' if rep['pitches'] != 1 else ''} with runners on -- too few to grade his mix.")
    else:
        if rep["spread_pct"] is not None:
            word = "more" if rep["spread_pct"] >= 50 else "less"
            bits.append(f"Holds ran {rep['hold_min']:.1f}-{rep['hold_max']:.1f} s: {word} mixed than "
                        f"{rep['spread_pct'] if word == 'more' else 100 - rep['spread_pct']}% of staff outings.")
        else:
            bits.append(f"Holds ran {rep['hold_min']:.1f}-{rep['hold_max']:.1f} s.")
        if rep["repeat_pct"] is not None and rep["repeat_pct"] >= 50:
            bits.append(f"{rep['repeat_pct']}% of back-to-back holds were nearly the same (longest run {rep['longest_same']}) -- a rhythm a runner can time.")
        elif rep["longest_same"] and rep["longest_same"] >= 4:
            bits.append(f"He fell into the same hold {rep['longest_same']} pitches in a row once.")
    return " ".join(bits)
