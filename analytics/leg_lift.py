"""
GBO -- Normal leg lift vs slide step, per pitch (Dec 18 2026, Ryker).

Ryker's rule (Nov 30 / Dec 3 2026): label each stretch pitch against that
pitcher's OWN normal, using leg lift height plus time to release. Only two
labels -- normal or slide step. A slide step may still lift the leg, but it's
quicker and not as high as his normal.

Chosen Dec 18 2026:
  - Slide step = time to release at least SLIDE_QUICKER_S quicker than his
    normal AND leg lift lower than his normal. With no leg lift reading on
    the pitch, SLIDE_QUICKER_ALONE_S quicker alone counts.
  - His normal needs MIN_PITCHES stretch pitches with a time to release;
    before that, pitches aren't labeled ("not enough to label").
  - A hand label (video_pitch_timing.leg_lift_label, set in Video Timing
    Review) always wins over the automatic one.

"Normal" = NORMAL_QUANTILE of his stretch times to release (and of his leg
lift readings), not the plain median: if he slide-steps a lot, the median
would land between his two moves and hide slide steps. Two-thirds of the way
up his times sits in his normal move unless he slide-steps most pitches.
"""

from collections import defaultdict

SLIDE_QUICKER_S = 0.15
SLIDE_QUICKER_ALONE_S = 0.25
MIN_PITCHES = 15
NORMAL_QUANTILE = 2 / 3
LABELS = {"normal": "Normal", "slide": "Slide step"}


def _g(r, k):
    return r.get(k) if isinstance(r, dict) else getattr(r, k, None)


def _f(x):
    return None if x is None else float(x)


def _q(vals, p):
    v = sorted(vals)
    if not v:
        return None
    i = p * (len(v) - 1)
    lo = int(i)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (i - lo)


def is_stretch(r):
    return bool(_g(r, "runners_on")) and (_g(r, "delivery") in (None, "Stretch"))


def pitcher_key(r):
    pid = _g(r, "player_id")
    return ("p", pid) if pid else ("a", _g(r, "awre_pitcher_id") or _g(r, "pitcher_name"))


def normal_for(rows):
    """His normal from his stretch pitches: {'ttr', 'lift', 'n'} or None (too few)."""
    st = [r for r in rows if is_stretch(r) and _g(r, "time_to_release") is not None]
    if len(st) < MIN_PITCHES:
        return None
    lifts = [_f(_g(r, "leg_lift")) for r in st if _g(r, "leg_lift") is not None]
    return {"ttr": _q([_f(_g(r, "time_to_release")) for r in st], NORMAL_QUANTILE),
            "lift": _q(lifts, NORMAL_QUANTILE) if len(lifts) >= MIN_PITCHES else None,
            "n": len(st)}


def auto_label(r, norm):
    """'slide' / 'normal' from the rule, or None (not a stretch pitch, no time, or no normal yet)."""
    if not is_stretch(r) or norm is None or _g(r, "time_to_release") is None:
        return None
    quicker = norm["ttr"] - _f(_g(r, "time_to_release"))
    lift = _g(r, "leg_lift")
    if lift is not None and norm["lift"] is not None:
        return "slide" if (quicker >= SLIDE_QUICKER_S and _f(lift) < norm["lift"]) else "normal"
    return "slide" if quicker >= SLIDE_QUICKER_ALONE_S else "normal"


def label(r, norm):
    """Hand label first, else the rule."""
    hand = (_g(r, "leg_lift_label") or "").strip().lower()
    if hand in LABELS:
        return hand
    return auto_label(r, norm)


def label_rows(rows, history=None):
    """{id(row): 'slide'/'normal'/None} for `rows`. Each pitcher's normal comes
    from `history` (his rows over a longer span, e.g. the season) when given,
    else from `rows` themselves."""
    by = defaultdict(list)
    for r in (history if history is not None else rows):
        by[pitcher_key(r)].append(r)
    norms = {k: normal_for(v) for k, v in by.items()}
    return {id(r): label(r, norms.get(pitcher_key(r))) for r in rows}


def split(rows, labels):
    """Slide step share and time to plate / release by label, for stretch pitches."""
    st = [r for r in rows if is_stretch(r)]
    lab = [labels.get(id(r)) for r in st]
    known = [x for x in lab if x]
    med = lambda vals: (round(sorted(vals)[len(vals) // 2] if len(vals) % 2 else
                              (sorted(vals)[len(vals) // 2 - 1] + sorted(vals)[len(vals) // 2]) / 2, 2) if vals else None)

    def times(which, k):
        return [_f(_g(r, k)) for r, x in zip(st, lab) if x == which and _g(r, k) is not None]
    return {
        "labeled": len(known), "unlabeled": len(st) - len(known),
        "slide": known.count("slide"),
        "slide_pct": round(100 * known.count("slide") / len(known)) if known else None,
        "ttp_slide": med(times("slide", "time_to_plate")), "ttp_normal": med(times("normal", "time_to_plate")),
        "ttr_slide": med(times("slide", "time_to_release")), "ttr_normal": med(times("normal", "time_to_release")),
    }
