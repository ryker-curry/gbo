"""
GBO -- Estimated bat speed from SmartPark (Dec 10 2026, Ryker).

AWRE game video is 30 fps, far too slow to see the barrel, so bat speed is
worked out from the collision instead (Alan Nathan's batted-ball physics):

    exit velo = q * pitch speed + (1 + q) * bat speed
    bat speed = (exit velo - q * pitch speed) / (1 + q)

q ("collision efficiency") is about 0.2 on a squared-up ball. Mishits lower
it, which makes bat speed look too slow, so a hitter's number uses only his
hardest-hit 10% of balls in play (by exit velo), and nothing shows until he
has MIN_BALLS balls in play with both exit velo and pitch speed.

Pitch speed is the speed at the plate: SmartPark's zone speed when it's in
the file, otherwise release speed x PLATE_FACTOR (pitches lose about 8% of
their speed on the way in).

Q starts at 0.2 and is meant to be tuned later against bat-sensor swings
(Blast etc.) -- change Q here and every page follows. If a SmartPark file
carries a measured BatSpeed column, that's shown next to the estimate.

Staff only for now (Ryker's choice) until it's been checked against real data.
"""
from math import ceil

Q = 0.2
PLATE_FACTOR = 0.92
TOP_PCT = 0.10
MIN_BALLS = 5


def plate_speed(sp):
    """Pitch speed at the plate (mph) from a SmartParkPitch row, or None."""
    if sp is None:
        return None
    zs = getattr(sp, "zone_speed", None)
    if zs is not None and float(zs) > 0:
        return float(zs)
    rs = getattr(sp, "rel_speed", None)
    if rs is not None and float(rs) > 0:
        return float(rs) * PLATE_FACTOR
    return None


def estimate(ev, pitch_mph, q=Q):
    """Bat speed (mph) for one squared-up ball."""
    return (float(ev) - q * float(pitch_mph)) / (1 + q)


def ball(sp, outcome):
    """(exit velo, plate speed, measured bat speed) for a ball in play with both speeds, else None."""
    if sp is None or outcome != "In Play":
        return None
    ev = getattr(sp, "exit_speed", None)
    v = plate_speed(sp)
    if ev is None or v is None or float(ev) <= 0:
        return None
    m = getattr(sp, "bat_speed", None)
    return (float(ev), v, float(m) if m is not None and float(m) > 0 else None)


def summarize(balls, q=Q):
    """balls = [(ev, plate_speed, measured_or_None)]. Returns
    {'est', 'top_ev', 'n_used', 'n_bip', 'measured', 'ready'}; est is None until MIN_BALLS."""
    balls = [b for b in balls if b]
    n = len(balls)
    out = {"est": None, "top_ev": None, "n_used": 0, "n_bip": n, "measured": None, "ready": n >= MIN_BALLS,
           "min_balls": MIN_BALLS, "q": q}
    if n < MIN_BALLS:
        return out
    k = max(1, ceil(n * TOP_PCT))
    top = sorted(balls, key=lambda b: b[0], reverse=True)[:k]
    out["est"] = round(sum(estimate(ev, v, q) for ev, v, _ in top) / k, 1)
    out["top_ev"] = round(sum(ev for ev, _, _ in top) / k, 1)
    out["n_used"] = k
    meas = [m for _, _, m in balls if m is not None]
    if meas:
        out["measured"] = round(sum(meas) / len(meas), 1)
    return out


def trend(dated_balls, q=Q):
    """dated_balls = [(date, ball)]. Season-to-date estimate after each game date:
    [(date, est)] starting once he has MIN_BALLS balls."""
    by = sorted((d, b) for d, b in dated_balls if d is not None and b)
    pts, so_far = [], []
    for i, (d, b) in enumerate(by):
        so_far.append(b)
        if i + 1 < len(by) and by[i + 1][0] == d:
            continue
        s = summarize(so_far, q)
        if s["est"] is not None:
            pts.append((d, s["est"]))
    return pts
