"""
GBO -- Pitch-call import (Dec 14 2026, Ryker).

With SmartPark building the pitch-by-pitch and AWRE the video, the one thing
neither can see is the pitch CALL -- where the dugout asked for the pitch.
Instead of clicking it live, whoever has the calls types one pitcher's
sequence after the game and GBO lines them up with his pitches in order.

Format: one call per pitch, separated by spaces, commas or new lines.
  214   3-digit Level-Pitch-Zone (level 1-4, pitch 1-5, zone 1-5)
  24    2-digit Level-Zone (no pitch digit)
  -     no call for this pitch (shake-off, pitchout, call not written down)
Pitch digit (PSU signs): 1 fastball, 2 curveball, 3 slider/sweeper,
4 changeup/splitter, 5 cutter. It is ONLY used as an alignment check against
the pitch type already on the pitch -- never to change the pitch type.

Rules (safe by default):
  - The number of calls must equal his number of thrown pitches in that game
    (pitch clock violations / intentional walks don't count). Otherwise
    nothing is written and the page says how far off it is.
  - Pitch-digit mismatches are listed as warnings; if a run of them starts at
    one spot, that's almost always a missed or extra call there.
  - Writing sets intended_plate_x/z (strike_zone.decode_pitch_code -- the same
    decode live charting uses) and intended_zone, so Zone Execution %,
    Command+, Miss Map etc. all work unchanged. A "-" leaves that pitch's
    intended location empty (cleared if it had one).

Pure data logic; no Shiny.
"""

import re

import strike_zone
from game_stats import _pitcher_of
from models import GamePitch

SIGN_FAMILIES = {
    1: {"Fastball", "4-Seam Fastball", "2-Seam Fastball", "Sinker"},
    2: {"Curveball"},
    3: {"Slider", "Sweeper"},
    4: {"Changeup", "Splitter"},
    5: {"Cutter"},
}
SKIP_TOKENS = {"-", "x", "X", "?", "0", "00", "000"}


class PitchCallError(ValueError):
    pass


def parse_calls(text):
    """'214 13 - 325' -> [(2, 1, 4), (1, None, 3), None, (3, 2, 5)]."""
    tokens = [t for t in re.split(r"[\s,;]+", (text or "").strip()) if t]
    out = []
    for i, t in enumerate(tokens, start=1):
        if t in SKIP_TOKENS:
            out.append(None)
            continue
        if not re.fullmatch(r"\d{2,3}", t):
            raise PitchCallError(f'Call #{i} "{t}" isn\'t a 2- or 3-digit code (or "-" for no call).')
        level, zone = int(t[0]), int(t[-1])
        pitch = int(t[1]) if len(t) == 3 else None
        if level not in strike_zone.LEVEL_TO_PLATE_Z:
            raise PitchCallError(f'Call #{i} "{t}": level must be 1-4.')
        if zone not in strike_zone.ZONE_TO_PLATE_X:
            raise PitchCallError(f'Call #{i} "{t}": zone must be 1-5.')
        if pitch is not None and pitch not in SIGN_FAMILIES:
            raise PitchCallError(f'Call #{i} "{t}": pitch digit must be 1-5.')
        out.append((level, pitch, zone))
    if not out:
        raise PitchCallError("No calls entered.")
    return out


def pitcher_pitches(db, game_id, pitcher_id):
    """His thrown pitches in this game, in order."""
    rows = (db.query(GamePitch).filter(GamePitch.game_id == game_id)
            .order_by(GamePitch.pitch_sequence).all())
    return [p for p in rows if _pitcher_of(p) == pitcher_id and getattr(p, "is_pitch", True) is not False]


def plan(pitches, calls):
    """Line calls up with pitches. Returns {"ok", "n_calls", "n_pitches",
    "rows": [(pitch, call)], "warnings": [str]}. ok is False on a count mismatch."""
    res = {"n_calls": len(calls), "n_pitches": len(pitches), "rows": [], "warnings": []}
    if len(calls) != len(pitches):
        diff = len(calls) - len(pitches)
        res["ok"] = False
        res["warnings"].append(
            f"{len(calls)} calls for {len(pitches)} pitches ({abs(diff)} {'too many' if diff > 0 else 'missing'}). "
            "Nothing was saved -- add \"-\" for pitches with no call, or check for a skipped one.")
        return res
    res["ok"] = True
    first_bad = None
    for i, (p, c) in enumerate(zip(pitches, calls), start=1):
        res["rows"].append((p, c))
        if c is None or c[1] is None or p.pitch_type is None:
            continue
        if p.pitch_type.type_name not in SIGN_FAMILIES[c[1]]:
            first_bad = first_bad or i
            res["warnings"].append(f"Pitch {i}: called a {c[1]} sign but the pitch is logged as {p.pitch_type.type_name}.")
    if first_bad is not None and len(res["warnings"]) >= 3:
        res["warnings"].insert(0, f"Several pitch-sign mismatches starting at pitch {first_bad} -- "
                                  "usually a missed or extra call right there.")
    return res


def apply(plan_result):
    """Write the intended locations. Returns how many pitches got a call."""
    if not plan_result.get("ok"):
        raise PitchCallError("Calls don't line up with his pitches; nothing saved.")
    n = 0
    for p, c in plan_result["rows"]:
        if c is None:
            p.intended_plate_x = p.intended_plate_z = None
            p.intended_zone = None
            continue
        x, z = strike_zone.decode_pitch_code(c[0], c[2])
        p.intended_plate_x, p.intended_plate_z = round(x, 3), round(z, 3)
        p.intended_zone = strike_zone.derive_old_zone(x, z)
        n += 1
    return n
