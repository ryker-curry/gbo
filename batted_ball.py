"""
GBO -- batted-ball quality, one source of truth (Dec 14 2026, Ryker).

Ryker: "anything that tracks batted ball will come from SmartPark once
available" -- no more clicking contact quality or where the ball went once
SmartPark is in. Chose (Dec 14 2026):
  - Contact quality = Statcast's six launch speed/angle categories
    (Weak, Topped, Under, Flare/Burner, Solid Contact, Barrel), from exit
    velo + launch angle.
  - Hard hit = exit velo 95+ mph (Statcast's definition).
  - Batted-ball type from launch angle (Statcast cutoffs): ground ball under
    10 deg, line drive 10-25, fly ball 25-50, pop up over 50.
  - Seasons before SmartPark keep the charter's clicked calls (GBO's own six:
    Weak / Jammed / Off the End / Clipped / Solid / Barreled/Squared Up), and
    every stat below switches per BALL: a ball with a measured exit velo uses
    Statcast, a ball without one uses the clicked call.

CATEGORY RULES -- Tom Tango's published Statcast classification
(tangotiger.com, "Statcast Lab: Barrels"), checked in order, first match wins
("between" is inclusive). s = exit velo (mph), a = launch angle (deg):
  Barrel        1.5s - a >= 117, s + a >= 124, s >= 98, 4 <= a <= 50
  Solid Contact 1.5s - a >= 111, s + a >= 119, s >= 95, 0 <= a <= 52
  Weak          s <= 59
  Flare/Burner  2s - a >= 87, a <= 41, 2s + a <= 175, s + 1.3a >= 89, 59 <= s <= 72
                s + 1.3a <= 112, s + 1.55a >= 92, 72 <= s <= 86
                a <= 20, s + 2.4a >= 98, 86 <= s <= 95
                s - a >= 76, s + 2.4a >= 98, s >= 95, a <= 30
  Under         s + 2a >= 116
  Topped        everything else (s + 2a < 116)
Tango notes this is the 2016 model; Savant has nudged edges since, so a ball
right on a boundary can differ by one category from Savant. MLB's own barrel
anchor (98 mph at 26-30 deg, wider as EV rises) is matched exactly.
"""

HARD_HIT_EV = 95.0

STATCAST_CATEGORIES = ("Weak", "Topped", "Under", "Flare/Burner", "Solid Contact", "Barrel")  # worst -> best
CHARTED_CATEGORIES = ("Weak", "Jammed", "Off the End", "Clipped", "Solid", "Barreled/Squared Up")
CHARTED_HARD = frozenset({"Barreled/Squared Up", "Solid"})
CHARTED_BARREL = "Barreled/Squared Up"

# 0-3 contact score (heat maps): 3 = barrel, 2 = solid / flare-burner (both
# hit .600+ wOBA in Statcast), 1 = mis-hit, 0 = miss.
CONTACT_SCORE = {
    "Barreled/Squared Up": 3, "Solid": 2, "Weak": 1, "Jammed": 1, "Off the End": 1, "Clipped": 1, "Miss": 0, "Bunt": 1,
    "Barrel": 3, "Solid Contact": 2, "Flare/Burner": 2, "Topped": 1, "Under": 1,
}


def statcast_category(ev, la):
    """Statcast launch speed/angle category, or None without both numbers."""
    if ev is None or la is None:
        return None
    s, a = float(ev), float(la)
    if s * 1.5 - a >= 117 and s + a >= 124 and s >= 98 and 4 <= a <= 50:
        return "Barrel"
    if s * 1.5 - a >= 111 and s + a >= 119 and s >= 95 and 0 <= a <= 52:
        return "Solid Contact"
    if s <= 59:
        return "Weak"
    if s * 2 - a >= 87 and a <= 41 and s * 2 + a <= 175 and s + a * 1.3 >= 89 and 59 <= s <= 72:
        return "Flare/Burner"
    if s + a * 1.3 <= 112 and s + a * 1.55 >= 92 and 72 <= s <= 86:
        return "Flare/Burner"
    if a <= 20 and s + a * 2.4 >= 98 and 86 <= s <= 95:
        return "Flare/Burner"
    if s - a >= 76 and s + a * 2.4 >= 98 and s >= 95 and a <= 30:
        return "Flare/Burner"
    if s + a * 2 >= 116:
        return "Under"
    return "Topped"


def batted_ball_type_from_la(la):
    """Statcast cutoffs: GB < 10, LD 10-25, FB 25-50, PU > 50 (deg)."""
    if la is None:
        return None
    a = float(la)
    if a < 10:
        return "Ground Ball"
    if a < 25:
        return "Line Drive"
    if a <= 50:
        return "Fly Ball"
    return "Pop Up"


def exit_velo(p):
    v = getattr(p, "exit_velo", None)
    return float(v) if v is not None else None


def is_measured(p):
    """True when this ball has a tracked exit velo (SmartPark)."""
    return exit_velo(p) is not None


def is_hard_hit(p):
    """95+ mph when measured, else the charter's Barreled / Solid call."""
    ev = exit_velo(p)
    if ev is not None:
        return ev >= HARD_HIT_EV
    return (getattr(p, "contact_quality", None) or "") in CHARTED_HARD


def is_barrel(p):
    """Statcast barrel when measured, else the charter's Barreled call."""
    if is_measured(p):
        la = getattr(p, "launch_angle", None)
        return statcast_category(exit_velo(p), la) == "Barrel" if la is not None else False
    return getattr(p, "contact_quality", None) == CHARTED_BARREL


def has_contact_grade(p):
    """A ball we can grade at all (measured, or a clicked call)."""
    return is_measured(p) or bool(getattr(p, "contact_quality", None))


def contact_score(p):
    """0-3 contact score for one pitch, or None if ungraded."""
    return CONTACT_SCORE.get(getattr(p, "contact_quality", None) or "")
