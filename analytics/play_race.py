"""
GBO -- Play Race (Dec 2026, Ryker). Inspired by Brandon Szink's UAB Baseball
"2D tracking" clip: a top-down, to-scale field with every fielder's path, the
defense clock (contact -> glove -> exchange -> release -> throw -> catch) raced
against the runner clock (first step -> bag), and the margin.

Decisions (AskUserQuestion, Dec 11 2026):
  - Lives on the staff Running Game page and as a Full views option on both
    Game Breakdown pages.
  - Plays: infield grounders to 1B, double plays, stolen bases, bunts /
    slow rollers.
  - Built on SAMPLE plays now. Real plays come from the AWRE video timing
    models, loaded into GBO once, after the models are locked (his standing
    rule) -- until then every play here is is_sample=True and the page says so.
  - Static diagram + a scrubber (no autoplay).

Pure math, no DB, no Shiny. Display: shiny_app/play_race_display.py.

Coordinates are feet, home plate at (0, 0), +y toward center field, +x toward
the 1B side. Times are seconds from contact (or from the pitcher's first move
on a steal). Timing definitions match the timing study: exchange = ball in the
glove to ball out of the hand; pop time = transfer + throw.
"""

from dataclasses import dataclass, field
import math

# ---- Field geometry (ft) ----------------------------------------------------
BASE_DIST = 90.0
_H = BASE_DIST / math.sqrt(2)
HOME = (0.0, 0.0)
FIRST = (_H, _H)
SECOND = (0.0, 2 * _H)
THIRD = (-_H, _H)
MOUND = (0.0, 60.5)
INFIELD_ARC_R = 95.0   # infield dirt arc, measured from the front of the mound

PLAY_TYPES = {
    "grounder": "Grounders to 1B",
    "double_play": "Double plays",
    "steal": "Stolen bases",
    "bunt": "Bunts / slow rollers",
}

# Runner acceleration time constant (s) for the sample runner model.
RUN_TAU = 0.75


@dataclass
class Track:
    """One moving thing on the diagram: a fielder, a runner, or the ball."""
    key: str                 # "SS", "1B", "R1", "BR", "ball"...
    label: str               # what the marker says
    kind: str                # "fielder" | "runner" | "ball"
    points: list             # [(t, x, y), ...], sorted by t

    def at(self, t):
        """Position at time t (holds the first/last point outside the range)."""
        pts = self.points
        if t <= pts[0][0]:
            return pts[0][1], pts[0][2]
        for (t0, x0, y0), (t1, x1, y1) in zip(pts, pts[1:]):
            if t <= t1:
                f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
                return x0 + f * (x1 - x0), y0 + f * (y1 - y0)
        return pts[-1][1], pts[-1][2]

    def path_until(self, t):
        """Every point up to t, plus the interpolated point at t."""
        out = [(x, y) for (tt, x, y) in self.points if tt <= t]
        out.append(self.at(t))
        return out


@dataclass
class Mark:
    """A label that appears on the diagram once the clock passes t."""
    t: float
    x: float
    y: float
    text: str


@dataclass
class Race:
    """One defense-vs-runner race. margin > 0 means the ball got there first (out)."""
    name: str                       # "To 1B", "Lead runner to 2B", "Steal of 2B"
    defense_label: str              # "Contact to 1B catch"
    runner_label: str               # "Contact to 1B"
    defense_time: float
    runner_time: float
    defense_parts: list             # [(label, seconds), ...] -- sums to defense_time
    runner_parts: list              # [(label, seconds), ...]
    throw_time: float = None        # last throw's flight, for the release-by line
    release_time: float = None      # when that throw left the hand

    @property
    def margin(self):
        return round(self.runner_time - self.defense_time, 2)

    @property
    def is_out(self):
        return self.margin > 0

    @property
    def release_by(self):
        """Latest the thrower could have let it go and still beaten the runner."""
        if self.throw_time is None:
            return None
        return round(self.runner_time - self.throw_time, 2)


@dataclass
class Play:
    play_id: str
    play_type: str                  # key of PLAY_TYPES
    title: str                      # "6-3 grounder, SS ranges up the middle"
    game_label: str
    inning_label: str
    tracks: list
    marks: list
    races: list
    end_t: float
    is_sample: bool = True
    clock_start: str = "contact"    # "contact" | "first move"
    notes: list = field(default_factory=list)
    range_ft: dict = field(default_factory=dict)   # fielder key -> feet covered to the ball

    @property
    def type_label(self):
        return PLAY_TYPES.get(self.play_type, self.play_type)


# ---- Motion helpers -----------------------------------------------------------

def _dist(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _lerp(a, b, f):
    return a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])


def _smooth(f):
    return f * f * (3 - 2 * f)


def move(start, end, t_start, t_end, hold_until=None, step=0.1):
    """Eased move from start to end between t_start and t_end, sampled every
    `step` s so the trail curves smoothly. Holds `end` until hold_until."""
    pts = [(0.0, *start)] if t_start > 0 else []
    n = max(2, int(math.ceil((t_end - t_start) / step)))
    for i in range(n + 1):
        f = i / n
        x, y = _lerp(start, end, _smooth(f))
        pts.append((round(t_start + f * (t_end - t_start), 3), x, y))
    if hold_until is not None and hold_until > t_end:
        pts.append((hold_until, *end))
    return pts


def chain(*segments):
    """Join point lists from move()/stay(), dropping duplicate joints."""
    out = []
    for seg in segments:
        for p in seg:
            if out and abs(p[0] - out[-1][0]) < 1e-9:
                out[-1] = p
            elif not out or p[0] > out[-1][0]:
                out.append(p)
    return out


def stay(pos, t0, t1):
    return [(t0, *pos), (t1, *pos)]


def run(start, end, t_first_step, t_arrive, t_end=None, step=0.05, tau=RUN_TAU):
    """Runner from start to end: still until the first step, then accelerates
    (s = v*(u - tau*(1 - e^(-u/tau)))) and arrives exactly at t_arrive.
    Returns points plus the implied top speed in ft/s."""
    d = _dist(start, end)
    dur = t_arrive - t_first_step
    v = d / (dur - tau * (1 - math.exp(-dur / tau)))
    pts = [(0.0, *start)] if t_first_step > 0 else []
    n = max(2, int(math.ceil(dur / step)))
    for i in range(n + 1):
        u = dur * i / n
        s = v * (u - tau * (1 - math.exp(-u / tau)))
        pts.append((round(t_first_step + u, 3), *_lerp(start, end, min(s / d, 1.0))))
    if t_end is not None and t_end > t_arrive:
        # Runs through the bag a few feet, then stops.
        ux, uy = (end[0] - start[0]) / d, (end[1] - start[1]) / d
        over = min(v * (t_end - t_arrive) * 0.5, 12.0)
        pts.append((t_end, end[0] + ux * over, end[1] + uy * over))
    return pts, v


def ball_line(points):
    """Ball keyframes [(t, (x, y)), ...] -> track points."""
    return [(t, p[0], p[1]) for t, p in points]


def _mid(a, b, off=(0.0, 0.0)):
    return (a[0] + b[0]) / 2 + off[0], (a[1] + b[1]) / 2 + off[1]


# ---- Sample plays -------------------------------------------------------------
# Hand-built to look like real D2 plays. Every number on them is made up.

BATTER_R = (-2.5, 0.5)   # right-handed batter's box, leaving for 1B
BATTER_L = (3.0, 0.5)
FIRST_BAG_REACH = (FIRST[0] - 1.0, FIRST[1] - 1.0)   # 1B's foot on the bag

STD = {  # standard starting spots
    "P": MOUND, "C": (0.0, -3.5), "1B": (72.0, 92.0), "2B": (34.0, 140.0),
    "SS": (-36.0, 140.0), "3B": (-68.0, 96.0),
}


def _base_fielders(skip=()):
    return {k: v for k, v in STD.items() if k not in skip}


def _grounder_play(play_id, title, game, inning, fielder, field_pt, t_glove, exch, throw,
                   runner_first_step, runner_arrive, batter_box=BATTER_R, notes=None, start=None, ball_word="Grounder"):
    t_release = round(t_glove + exch, 2)
    t_catch = round(t_release + throw, 2)
    end_t = round(max(t_catch, runner_arrive) + 0.35, 2)
    tracks = []
    start = start or STD[fielder]
    react = 0.25
    tracks.append(Track(fielder, fielder, "fielder",
                        chain(stay(start, 0, react), move(start, field_pt, react, t_glove),
                              move(field_pt, _lerp(field_pt, FIRST, 0.04), t_glove, t_release), stay(_lerp(field_pt, FIRST, 0.04), t_release, end_t))))
    tracks.append(Track("1B", "1B", "fielder", chain(stay(STD["1B"], 0, 0.35), move(STD["1B"], FIRST_BAG_REACH, 0.35, 1.6), stay(FIRST_BAG_REACH, 1.6, end_t))))
    for k, pos in _base_fielders(skip=(fielder, "1B")).items():
        drift = {"P": (6.0, 6.0), "C": (8.0, 6.0), "2B": (-8.0, -6.0), "SS": (6.0, -6.0), "3B": (4.0, 2.0)}.get(k, (0, 0))
        tracks.append(Track(k, k, "fielder", chain(stay(pos, 0, 0.3), move(pos, (pos[0] + drift[0], pos[1] + drift[1]), 0.3, 1.8), stay((pos[0] + drift[0], pos[1] + drift[1]), 1.8, end_t))))
    br_pts, v = run(batter_box, FIRST, runner_first_step, runner_arrive, t_end=end_t)
    tracks.append(Track("BR", "Runner", "runner", br_pts))
    ball_hand = _lerp(field_pt, FIRST, 0.04)
    tracks.append(Track("ball", "", "ball", ball_line([(0.0, (0.0, 1.5)), (t_glove, field_pt), (t_release, ball_hand), (t_catch, FIRST_BAG_REACH), (end_t, FIRST_BAG_REACH)])))
    rng = round(_dist(start, field_pt), 1)
    marks = [
        Mark(t_glove * 0.5, *_mid((0, 0), field_pt, (-20, 4)), f"{ball_word} {t_glove:.2f} s"),
        Mark(t_glove, field_pt[0] - 26, field_pt[1] - 10, f"Glove {t_glove:.2f} s"),
        Mark(t_release, field_pt[0] + 14, field_pt[1] - 24, f"Release {t_release:.2f} s (exchange {exch:.2f})"),
        Mark(t_release + throw * 0.5, *_mid(ball_hand, FIRST, (12, 4)), f"Throw {throw:.2f} s"),
        Mark(t_catch, FIRST[0] - 22, FIRST[1] + 10, f"1B catch {t_catch:.2f} s"),
        Mark(runner_arrive, FIRST[0] + 20, FIRST[1] - 14, f"Runner at bag {runner_arrive:.2f} s"),
    ]
    race = Race("To 1B", "Contact to 1B catch", "Contact to 1B", t_catch, runner_arrive,
                [("Glove", t_glove), ("Exchange", exch), ("Throw", throw)],
                [("First step", runner_first_step), ("Run", round(runner_arrive - runner_first_step, 2))],
                throw_time=throw, release_time=t_release)
    p = Play(play_id, "grounder", title, game, inning, tracks, marks, [race], end_t,
             notes=list(notes or []), range_ft={fielder: rng})
    p.notes.append(f"Runner top speed about {v * 0.6818:.1f} mph ({v:.1f} ft/s).")
    return p


def sample_plays():
    """Sample plays for every play type. Real plays replace these once the
    video timing models are locked."""
    plays = []

    plays.append(_grounder_play(
        "s1", "6-3 grounder, SS ranges up the middle", "Sample game vs Central Missouri", "Top 3",
        "SS", (-8.0, 150.0), t_glove=2.65, exch=0.35, throw=0.92,
        runner_first_step=0.45, runner_arrive=4.08))

    plays.append(_grounder_play(
        "s2", "5-3 slow chopper, runner beats it", "Sample game vs Central Missouri", "Bot 5",
        "3B", (-52.0, 82.0), t_glove=1.95, exch=0.55, throw=1.45,
        runner_first_step=0.38, runner_arrive=3.88, batter_box=BATTER_L,
        notes=["Left-handed batter: starts closer to 1B and gets out of the box faster."]))

    # ---- 6-4-3 double play ----
    t_glove, exch1, feed = 1.70, 0.40, 0.55
    t_feed_rel = round(t_glove + exch1, 2)
    t_pivot_catch = round(t_feed_rel + feed, 2)
    exch2, relay = 0.65, 0.80
    t_relay_rel = round(t_pivot_catch + exch2, 2)
    t_1b_catch = round(t_relay_rel + relay, 2)
    lead_arrive, br_arrive = 2.95, 4.25
    end_t = round(br_arrive + 0.35, 2)
    ss_pt = (-30.0, 133.0)
    pivot_spot = (SECOND[0] + 1.5, SECOND[1] - 1.0)
    pivot_after = (SECOND[0] + 5.0, SECOND[1] + 3.0)
    lead_start = _lerp(FIRST, SECOND, 10.0 / BASE_DIST)
    tracks = [
        Track("SS", "SS", "fielder", chain(stay(STD["SS"], 0, 0.22), move(STD["SS"], ss_pt, 0.22, t_glove), stay(ss_pt, t_glove, end_t))),
        Track("2B", "2B", "fielder", chain(stay(STD["2B"], 0, 0.2), move(STD["2B"], pivot_spot, 0.2, t_pivot_catch - 0.1),
                                           stay(pivot_spot, t_pivot_catch - 0.1, t_relay_rel - 0.15),
                                           move(pivot_spot, pivot_after, t_relay_rel - 0.15, t_relay_rel + 0.4), stay(pivot_after, t_relay_rel + 0.4, end_t))),
        Track("1B", "1B", "fielder", chain(stay((70.0, 76.0), 0, 0.3), move((70.0, 76.0), FIRST_BAG_REACH, 0.3, 1.3), stay(FIRST_BAG_REACH, 1.3, end_t))),
        Track("P", "P", "fielder", chain(stay(MOUND, 0, 0.3), move(MOUND, (4.0, 66.0), 0.3, 1.5), stay((4.0, 66.0), 1.5, end_t))),
        Track("C", "C", "fielder", chain(stay(STD["C"], 0, 0.3), move(STD["C"], (10.0, 6.0), 0.3, 2.0), stay((10.0, 6.0), 2.0, end_t))),
        Track("3B", "3B", "fielder", chain(stay(STD["3B"], 0, 0.3), move(STD["3B"], (-62.0, 88.0), 0.3, 1.5), stay((-62.0, 88.0), 1.5, end_t))),
    ]
    r1_pts, v1 = run(lead_start, SECOND, 0.12, lead_arrive, t_end=end_t)
    br_pts, v2 = run(BATTER_R, FIRST, 0.48, br_arrive, t_end=end_t)
    tracks += [Track("R1", "Lead runner", "runner", r1_pts), Track("BR", "Batter", "runner", br_pts)]
    tracks.append(Track("ball", "", "ball", ball_line([(0.0, (0.0, 1.5)), (t_glove, ss_pt), (t_feed_rel, ss_pt), (t_pivot_catch, pivot_spot),
                                                       (t_relay_rel, pivot_spot), (t_1b_catch, FIRST_BAG_REACH), (end_t, FIRST_BAG_REACH)])))
    marks = [
        Mark(t_glove, ss_pt[0] - 14, ss_pt[1] - 8, f"Glove {t_glove:.2f} s"),
        Mark(t_feed_rel, ss_pt[0] - 6, ss_pt[1] + 12, f"Feed release {t_feed_rel:.2f} s (exchange {exch1:.2f})"),
        Mark(t_pivot_catch, SECOND[0] + 26, SECOND[1] + 14, f"Pivot catch {t_pivot_catch:.2f} s"),
        Mark(lead_arrive, SECOND[0] - 26, SECOND[1] + 2, f"Lead runner {lead_arrive:.2f} s"),
        Mark(t_relay_rel, SECOND[0] + 30, SECOND[1] - 8, f"Relay release {t_relay_rel:.2f} s (exchange {exch2:.2f})"),
        Mark(t_relay_rel + relay * 0.5, *_mid(pivot_spot, FIRST, (14, 6)), f"Throw {relay:.2f} s"),
        Mark(t_1b_catch, FIRST[0] - 22, FIRST[1] + 10, f"1B catch {t_1b_catch:.2f} s"),
        Mark(br_arrive, FIRST[0] + 20, FIRST[1] - 14, f"Batter at bag {br_arrive:.2f} s"),
    ]
    races = [
        Race("Lead runner to 2B", "Contact to pivot catch", "Contact to 2B", t_pivot_catch, lead_arrive,
             [("Glove", t_glove), ("Feeder exchange", exch1), ("Feed", feed)],
             [("First step", 0.12), ("Run", round(lead_arrive - 0.12, 2))], throw_time=feed, release_time=t_feed_rel),
        Race("Batter to 1B", "Contact to 1B catch", "Contact to 1B", t_1b_catch, br_arrive,
             [("Pivot catch", t_pivot_catch), ("Pivot exchange", exch2), ("Throw", relay)],
             [("First step", 0.48), ("Run", round(br_arrive - 0.48, 2))], throw_time=relay, release_time=t_relay_rel),
    ]
    plays.append(Play("s3", "double_play", "6-4-3 double play", "Sample game vs Missouri Southern", "Top 6",
                      tracks, marks, races, end_t, range_ft={"SS": round(_dist(STD["SS"], ss_pt), 1)},
                      notes=["Two races: the feed vs the lead runner, then the pivot's throw vs the batter."]))

    # ---- Steal of 2B (clock starts at the pitcher's first move) ----
    t_rel, flight, transfer, throw = 1.00, 0.38, 0.72, 1.18
    t_plate = round(t_rel + flight, 2)
    t_c_rel = round(t_plate + transfer, 2)
    t_bag = round(t_c_rel + throw, 2)
    jump = 0.20
    r_arrive = 3.34
    end_t = round(max(t_bag, r_arrive) + 0.35, 2)
    lead_ft = 11.5
    lead_start = _lerp(FIRST, SECOND, lead_ft / BASE_DIST)
    ss_cover = (SECOND[0] - 1.0, SECOND[1] + 1.0)
    tag_pt = (SECOND[0] - 0.5, SECOND[1] - 0.5)
    release_pt = (1.0, 56.0)
    tracks = [
        Track("P", "P", "fielder", chain(stay(MOUND, 0, 0.4), move(MOUND, (1.0, 58.0), 0.4, t_rel), stay((1.0, 58.0), t_rel, end_t))),
        Track("C", "C", "fielder", chain(stay(STD["C"], 0, t_plate), move(STD["C"], (0.0, 0.5), t_plate, t_c_rel), stay((0.0, 0.5), t_c_rel, end_t))),
        Track("SS", "SS", "fielder", chain(stay((-34.0, 136.0), 0, 1.3), move((-34.0, 136.0), ss_cover, 1.3, t_bag - 0.15), stay(ss_cover, t_bag - 0.15, end_t))),
        Track("2B", "2B", "fielder", chain(stay((30.0, 136.0), 0, 1.3), move((30.0, 136.0), (22.0, 142.0), 1.3, 2.4), stay((22.0, 142.0), 2.4, end_t))),
        Track("1B", "1B", "fielder", chain(stay((FIRST[0] - 2.0, FIRST[1] + 3.0), 0, 0.9), move((FIRST[0] - 2.0, FIRST[1] + 3.0), (FIRST[0] - 10.0, FIRST[1] + 12.0), 0.9, 1.8), stay((FIRST[0] - 10.0, FIRST[1] + 12.0), 1.8, end_t))),
        Track("3B", "3B", "fielder", stay((-66.0, 90.0), 0, end_t)),
    ]
    r_pts, v = run(lead_start, SECOND, jump, r_arrive, t_end=end_t)
    tracks.append(Track("R1", "Runner", "runner", r_pts))
    tracks.append(Track("ball", "", "ball", ball_line([(0.0, (1.5, 59.5)), (t_rel, release_pt), (t_plate, (0.0, -2.5)), (t_c_rel, (0.0, 0.5)),
                                                       (t_bag, tag_pt), (end_t, tag_pt)])))
    marks = [
        Mark(t_rel, release_pt[0] + 26, release_pt[1] + 4, f"Release {t_rel:.2f} s"),
        Mark(t_plate, 22.0, -2.0, f"Time to plate {t_plate:.2f} s"),
        Mark(t_c_rel, -30.0, 8.0, f"Catcher release {t_c_rel:.2f} s (transfer {transfer:.2f})"),
        Mark(t_c_rel + throw * 0.5, -12.0, 70.0, f"Throw {throw:.2f} s"),
        Mark(t_bag, SECOND[0] - 30, SECOND[1] + 10, f"Ball at 2B {t_bag:.2f} s"),
        Mark(r_arrive, SECOND[0] + 30, SECOND[1] - 12, f"Runner at bag {r_arrive:.2f} s"),
        Mark(jump, lead_start[0] + 18, lead_start[1] - 6, f"Lead {lead_ft:.1f} ft, jump {jump:.2f} s"),
    ]
    race = Race("Steal of 2B", "First move to ball at 2B", "First move to 2B", t_bag, r_arrive,
                [("Time to plate", t_plate), ("Catcher transfer", transfer), ("Throw", throw)],
                [("Jump", jump), ("Run", round(r_arrive - jump, 2))], throw_time=throw, release_time=t_c_rel)
    plays.append(Play("s4", "steal", "Steal of 2B, thrown out", "Sample game vs Missouri Southern", "Bot 2",
                      tracks, marks, [race], end_t, clock_start="first move",
                      notes=[f"Pop time {transfer + throw:.2f} s (transfer {transfer:.2f} + throw {throw:.2f}).",
                             f"Runner top speed about {v * 0.6818:.1f} mph."]))

    # ---- Bunt down the 3B line ----
    t_glove, exch, throw = 2.30, 0.45, 0.95
    plays.append(_grounder_play(
        "s5", "Sacrifice bunt, 3B charges", "Sample game vs Washburn", "Top 8",
        "3B", (-20.0, 40.0), t_glove=t_glove, exch=exch, throw=throw,
        runner_first_step=0.30, runner_arrive=3.85, batter_box=BATTER_L,
        start=(-58.0, 72.0), ball_word="Bunt",
        notes=["Bunt: the clock starts at contact, same as a grounder. 3B starts in."]))
    plays[-1].play_type = "bunt"
    return plays


def plays_by_type(plays, play_type=None):
    if not play_type or play_type == "all":
        return list(plays)
    return [p for p in plays if p.play_type == play_type]


def find_play(plays, play_id):
    for p in plays:
        if p.play_id == play_id:
            return p
    return None
