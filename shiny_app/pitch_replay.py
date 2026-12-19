"""
GBO -- Pitch Replay (Dec 2026, Ryker).

One shared, animated replay of a single pitch: an illustrated pitcher
from behind the mound (placed at his real Rapsodo release height, side
and extension), the ball's flight to the plate, a hitter acting out the
charted result, and a zone panel with the called spot (from the pitch
call) next to where the pitch actually crossed. Prototype approved Dec
12 2026; the AWRE video-overlay idea was dropped the same day, so this
stays fully illustrated.

Where it lives (Ryker's call, Dec 12 2026):
  * Pitcher Game Breakdown -> At-Bats tab -> Pitch detail: the replay
    opens on the picked pitch, with Prev/Next walking his whole outing.
  * Pitcher Deep Dive -> Command tab: a tap-to-replay zone of every
    pitch in the page's filters; tapping a dot opens the same replay in
    a pop-up, Prev/Next walking the pitches currently shown.
Players get both through their own pages (each page already limits a
Player to his own pitches).

Everything heavy runs in the browser: the server only sends one small
JSON list per page (build_payload) and the shared script
(PITCH_REPLAY_JS, added once in app.py's page head) draws it. No new
DB tables, no new queries beyond the rapsodo / batter-hand lookups the
pages already use.

What's real vs illustrated, so nobody over-reads it:
  * Real: pitch type, count, batter side, result, called spot, actual
    plate location, and every Rapsodo number (velo, release height /
    side / extension, IVB, HB, spin). VAA is Rapsodo's when recorded,
    otherwise worked out from the flight.
  * Illustrated: the delivery's tempo and poses (generic), the hitter's
    swing, and where a ball in play / foul goes -- in play uses the
    charted spray spot (batted_ball_x/y) and batted-ball type when they
    were charted, otherwise a generic direction.
  * The catcher's mitt sits on the called spot. GBO doesn't track the
    catcher's actual glove setup yet, so the mitt marks the call, not a
    measured setup -- the zone panel says so.

Spring 2027: SmartPark rows land in the same rapsodo-style fields /
actual_plate_x/z, so the replay needs no changes to run on them.
"""

import json
import math
import uuid

from shiny import ui

import strike_zone
from analytics import profile_queries
from game_stats import get_batter_hands
from models import Player, OpponentPlayer, Game
from visualizations.bullpen_charts import color_for_pitch_label

# How far an open-ended called cell (dirt / high / off-the-plate) is drawn.
_OPEN_X = 1.55
_OPEN_Z_LO, _OPEN_Z_HI = 0.75, 4.25


def _f(v, nd=2):
    if v is None:
        return None
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return None


def _call_box_and_miss(ix, iz, ax, az):
    """Called cell drawn as a finite box, plus the miss: inches from the
    cell (strike_zone.distance_from_cell_in -- the Zone Execution rule,
    zones 1/5 count anywhere off the plate), whether it hit the spot
    (6-inch cushion), and the nearest point of the target to the pitch
    for the miss line. Returns (box, miss_in, hit, near_pt)."""
    if ix is None or iz is None:
        return None, None, None, None
    level, zone = strike_zone.call_cell(float(ix), float(iz))
    if level is None or zone is None:
        return None, None, None, None
    zl, zh = strike_zone._LEVEL_Z_BOUNDS[level]
    xl, xh = strike_zone._ZONE_X_BOUNDS[zone]
    box = [max(xl, -_OPEN_X), min(xh, _OPEN_X), max(zl, _OPEN_Z_LO), min(zh, _OPEN_Z_HI)]
    if ax is None or az is None:
        return [round(v, 3) for v in box], None, None, None
    ax, az = float(ax), float(az)
    miss = strike_zone.distance_from_cell_in(level, zone, ax, az)
    hit = None if miss is None else miss <= strike_zone.HIT_SPOT_CUSHION_IN
    dx = strike_zone._zone_horizontal_offset_ft(zone, ax)
    near = [round(ax - dx, 3), round(min(max(az, zl), zh), 3)]
    return [round(v, 3) for v in box], (None if miss is None else round(miss, 1)), hit, near


def _batter_names(db, pitches):
    """{game_pitch_id: name} -- same batter resolution as the Game
    Breakdown's pitch detail card (our_player_id bats when
    is_our_team_batting, opponent_our_player_id otherwise, else a named
    OpponentPlayer row)."""
    roster_ids, opp_ids = set(), set()
    for p in pitches:
        bid = p.our_player_id if p.is_our_team_batting else p.opponent_our_player_id
        if bid is not None:
            roster_ids.add(bid)
        elif p.opponent_player_id is not None:
            opp_ids.add(p.opponent_player_id)
    roster = {}
    if roster_ids:
        for pl in db.query(Player.player_id, Player.first_name, Player.last_name).filter(Player.player_id.in_(roster_ids)):
            roster[pl.player_id] = f"{pl.first_name} {pl.last_name}"
    opp = {}
    if opp_ids:
        for o in db.query(OpponentPlayer.opponent_player_id, OpponentPlayer.player_name).filter(
                OpponentPlayer.opponent_player_id.in_(opp_ids)):
            opp[o.opponent_player_id] = o.player_name
    out = {}
    for p in pitches:
        bid = p.our_player_id if p.is_our_team_batting else p.opponent_our_player_id
        out[p.game_pitch_id] = roster.get(bid) if bid is not None else opp.get(p.opponent_player_id)
    return out


def _smartpark_by_gp(db, ids):
    """{game_pitch_id: SmartParkPitch} for the linked SmartPark rows (spring
    2027 on). Empty when nothing is linked yet or the table isn't there."""
    if not ids:
        return {}
    try:
        from models import SmartParkPitch
        return {s.game_pitch_id: s for s in db.query(SmartParkPitch).filter(SmartParkPitch.game_pitch_id.in_(ids)).all()}
    except Exception:  # noqa: BLE001 -- the replay must still work without SmartPark
        db.rollback()
        return {}


def _tracking(r, sp):
    """Pitch-tracking numbers for the replay: Rapsodo when it read the pitch,
    else SmartPark (spring 2027; covers opponents at home games). SmartPark's
    TrackMan-style horizontal break is catcher's view (+ = 1B side), so it's
    flipped to the pitcher's view the replay draws in (same default
    analytics/opponent_pitcher_report.detect_signs assumes)."""
    if r is not None:
        ext = _f(getattr(r, "release_extension", None))
        return {"v": _f(r.velocity, 1), "rh": _f(r.release_height), "rs": _f(r.release_side),
                "ext": ext if ext else None,          # Rapsodo writes 0 when it didn't read extension
                "ivb": _f(r.vb_trajectory, 1), "hb": _f(r.hb_trajectory, 1),
                "spin": _f(r.total_spin, 0), "vaa": _f(getattr(r, "vertical_approach_angle", None), 1), "src": "Rapsodo"}
    if sp is not None and sp.rel_speed is not None:
        hb = _f(sp.horz_break, 1)
        return {"v": _f(sp.rel_speed, 1), "rh": _f(sp.rel_height), "rs": _f(sp.rel_side), "ext": _f(sp.extension) or None,
                "ivb": _f(sp.induced_vert_break, 1), "hb": (-hb if hb is not None else None),
                "spin": _f(sp.spin_rate, 0), "vaa": _f(sp.vert_appr_angle, 1), "src": "SmartPark"}
    return {"v": None, "rh": None, "rs": None, "ext": None, "ivb": None, "hb": None, "spin": None, "vaa": None, "src": None}


# Dec 18 2026, Ryker: the replay says what happened in baseball words --
# "Groundout to SS", "Line drive single", "Whiff", "C Strike" -- instead
# of the raw pitch outcome ("In Play"). GBO doesn't store which fielder made
# the play, so the fielder is read off the charted spray location (x = feet
# right of the CF line, y = feet out from home); with no spray location the
# fielder is just left off ("Groundout").
_HIT_WORD = {"1B": "single", "2B": "double", "3B": "triple"}
_BBT_WORD = {"Ground Ball": "Ground ball", "Line Drive": "Line drive", "Fly Ball": "Fly ball", "Pop Up": "Pop up"}


def fielder_from_spray(x, y, bbt=None):
    """Best-guess fielder from where the ball went. None when not charted."""
    import math
    if x is None or y is None:
        return None
    x, y = float(x), float(y)
    d = math.hypot(x, y)
    if d < 1:
        return None
    ang = math.degrees(math.atan2(x, y))        # 0 = straight to CF, - = 3B/LF side, + = 1B/RF side
    in_air = bbt in ("Fly Ball", "Line Drive", "Pop Up")
    if in_air and d >= 150:                     # outfield
        return "LF" if ang < -15 else ("RF" if ang > 15 else "CF")
    if d < 35 and bbt == "Pop Up":
        return "C"
    if abs(ang) < 12 and d < 70:
        return "P"
    if ang < -28:
        return "3B"
    if ang < 0:
        return "SS"
    if ang <= 28:
        return "2B"
    return "1B"


def result_text(p):
    """One short line for what this pitch did."""
    out = p.pitch_outcome
    ab = p.ab_outcome if (getattr(p, "ends_plate_appearance", False) and p.ab_outcome) else None
    if out == "Swing and Miss":
        return "Whiff" + (" · K" if ab and ab.startswith("K") else "")
    if out == "Called Strike":
        return "C Strike" + (" · K" if ab and ab.startswith("K") else "")
    if out == "Ball":
        return "Ball" + (" · BB" if ab in ("BB", "IBB") else "")
    if out == "Foul":
        return "Foul"
    if out == "HBP":
        return "HBP"
    if out != "In Play":
        return out or "—"
    bbt = p.batted_ball_type
    f = fielder_from_spray(p.batted_ball_x, p.batted_ball_y, bbt)
    to = f" to {f}" if f else ""
    kind = _BBT_WORD.get(bbt)
    if ab in _HIT_WORD:
        return f"{kind} {_HIT_WORD[ab]}" if kind else _HIT_WORD[ab].capitalize()
    if ab == "HR":
        return "Home run"
    if ab == "Groundout":
        return "Groundout" + to
    if ab == "Flyout":
        return ("Popout" if bbt == "Pop Up" else "Flyout") + to
    if ab == "Lineout":
        return "Lineout" + to
    if ab == "Double Play":
        return ("Ground ball double play" if bbt == "Ground Ball" else "Double play") + (f" ({f})" if f else "")
    if ab == "E":
        return "Reached on error" + (f" ({f})" if f else "")
    if ab == "FC":
        return "Fielder's choice" + (f" ({f})" if f else "")
    if ab == "Sac Fly":
        return "Sac fly" + to
    if ab == "Sac Bunt":
        return "Sac bunt"
    return f"{kind} in play" if kind else "In play"


def build_payload(db, pitches, pitcher, timing=None):
    """The replay's data for a list of GamePitch rows (already filtered
    to one pitcher and sorted the way Prev/Next should walk them).
    pitcher: the Player row (throws / height / name).
    timing (Dec 18 2026, Running Game tab): optional {game_pitch_id: {"hold",
    "ttr", "ttp", "looks"}} from video timing -- shown under the count."""
    pitches = [p for p in pitches if p is not None]
    ids = [p.game_pitch_id for p in pitches]
    rap = profile_queries.rapsodo_by_game_pitch_id(db, ids)
    smart = _smartpark_by_gp(db, ids)
    hands = get_batter_hands(db, pitches) if pitches else {}
    names = _batter_names(db, pitches) if pitches else {}
    game_ids = {p.game_id for p in pitches}
    dates = {}
    if game_ids:
        for g in db.query(Game.game_id, Game.game_date).filter(Game.game_id.in_(game_ids)):
            dates[g.game_id] = g.game_date.isoformat() if g.game_date else None
    rows = []
    ab_no, ab_k, prev = 0, 0, None
    for n, p in enumerate(pitches, start=1):
        # at-bat numbering for the replay's "AB 3 · Pitch 2 (1-1)" label: a
        # new at-bat at a new game, after a pitch that ended one, or at a
        # pitch charted as the first of its at-bat (same rule as
        # game_stats._group_into_plate_appearances).
        if (prev is None or p.game_id != prev.game_id or prev.ends_plate_appearance
                or p.pa_pitch_number == 1):
            ab_no, ab_k = ab_no + 1, 0
        ab_k += 1
        prev = p
        r = rap.get(p.game_pitch_id)
        label = p.pitch_type.type_name if p.pitch_type is not None else "Unspecified"
        ix, iz = _f(p.intended_plate_x, 3), _f(p.intended_plate_z, 3)
        sp = smart.get(p.game_pitch_id)
        ax, az = _f(p.actual_plate_x, 3), _f(p.actual_plate_z, 3)
        if (ax is None or az is None) and sp is not None and sp.plate_x_ft is not None and sp.plate_z_ft is not None:
            ax, az = _f(sp.plate_x_ft, 3), _f(sp.plate_z_ft, 3)
        box, miss, hit, near = _call_box_and_miss(ix, iz, ax, az)
        trk = _tracking(r, sp)
        rows.append({
            "id": p.game_pitch_id, "n": n, "abn": ab_no, "abk": ab_k, "date": dates.get(p.game_id), "inn": p.inning,
            "pa": p.pa_pitch_number,
            "b": p.balls_before, "s": p.strikes_before,
            "bh": hands.get(p.game_pitch_id) if hands.get(p.game_pitch_id) in ("R", "L") else None,
            "bn": names.get(p.game_pitch_id),
            "pt": label, "col": color_for_pitch_label(label),
            "out": p.pitch_outcome, "ab": p.ab_outcome if (p.ends_plate_appearance and p.ab_outcome) else None,
            "rt": result_text(p),
            "tm": (timing or {}).get(p.game_pitch_id),
            "ix": ix, "iz": iz, "cb": box, "ax": ax, "az": az, "miss": miss, "hit": hit, "mp": near,
            **trk,
            "bbx": _f(p.batted_ball_x, 1), "bby": _f(p.batted_ball_y, 1), "bbt": p.batted_ball_type,
            "cq": p.contact_quality,
            # batted ball from SmartPark (spring 2027): ready now, empty until it's tracked
            "ev": _f(getattr(sp, "exit_speed", None), 1) if sp is not None else None,
            # Dec 19 2026: SmartPark spray angle (deg, + = right field) -- puts fouls on the right side
            "dir": _f(getattr(sp, "direction", None), 1) if sp is not None else None,
            "la": _f(getattr(sp, "launch_angle", None), 0) if sp is not None else None,
            "dist": _f(getattr(sp, "distance", None), 0) if sp is not None else None,
            "bat": _f(getattr(sp, "bat_speed", None), 1) if sp is not None else None,
        })
    return {
        "pitcher": {
            "name": f"{pitcher.first_name} {pitcher.last_name}" if pitcher is not None else "",
            "throws": (pitcher.throws if pitcher is not None and pitcher.throws in ("R", "L") else "R"),
            "h": _f(pitcher.height_in, 1) if pitcher is not None and pitcher.height_in else 73.0,
        },
        "pitches": rows,
    }


def _pitchers_of(db, pitches):
    """{game_pitch_id: (name, throws, height_in)} for whoever threw each
    pitch to our hitter -- same rule as hitter_game_report._pitcher_of
    (roster pitcher when it's one of ours, else the OpponentPlayer row,
    else the hand charted on the pitch)."""
    roster_ids, opp_ids = set(), set()
    for p in pitches:
        if not p.is_our_team_batting:
            roster_ids.add(p.our_player_id)
        elif p.opponent_our_player_id is not None:
            roster_ids.add(p.opponent_our_player_id)
        elif p.opponent_player_id is not None:
            opp_ids.add(p.opponent_player_id)
    roster = {}
    if roster_ids:
        for pl in db.query(Player.player_id, Player.first_name, Player.last_name, Player.throws, Player.height_in).filter(
                Player.player_id.in_(roster_ids)):
            roster[pl.player_id] = (f"{pl.first_name} {pl.last_name}", pl.throws, pl.height_in)
    opp = {}
    if opp_ids:
        for o in db.query(OpponentPlayer.opponent_player_id, OpponentPlayer.player_name, OpponentPlayer.throws).filter(
                OpponentPlayer.opponent_player_id.in_(opp_ids)):
            opp[o.opponent_player_id] = (o.player_name, o.throws, None)
    out = {}
    for p in pitches:
        if not p.is_our_team_batting:
            who = roster.get(p.our_player_id)
        elif p.opponent_our_player_id is not None:
            who = roster.get(p.opponent_our_player_id)
        else:
            who = opp.get(p.opponent_player_id)
        name, throws, h = who if who else (None, None, None)
        if throws not in ("R", "L"):
            throws = p.opponent_hand if p.opponent_hand in ("R", "L") else None
        out[p.game_pitch_id] = (name, throws, h)
    return out


_SWINGS = {"Swing and Miss", "Foul", "In Play"}


def _decision(outcome, in_zone):
    """(label, good?) for a hitter's swing decision. good is None when it
    isn't a clear right/wrong (e.g. HBP or not located)."""
    if outcome is None or in_zone is None:
        return None, None
    swung = outcome in _SWINGS
    if outcome == "HBP":
        return "Hit by pitch", None
    if swung:
        if not in_zone:
            return "Chase", False
        return ("Whiff in zone", None) if outcome == "Swing and Miss" else ("Swung in zone", True)
    return ("Good take", True) if not in_zone else ("In-zone take", False)


_SHORT = {"4-Seam Fastball": "Fastball", "2-Seam Fastball": "Sinker"}


def _short_where(words):
    """'Ball -- down and away' -> 'down and away'."""
    return words.split(" -- ", 1)[-1] if words and " -- " in words else (words or "--")


def _usual_rates(db, batter):
    """{pitch_type: {"chase": (swings, chances), "zswing": (swings, chances)}}
    over every charted game pitch this hitter has seen -- his usual on each
    pitch type, out of the zone (chase) and in it (zone swing). Same zone
    and swing rules as plate_discipline.py."""
    from game_stats import get_batting_pitches
    out = {}
    if batter is None:
        return out
    for p in get_batting_pitches(db, batter.player_id):
        if p.actual_plate_x is None or p.actual_plate_z is None or p.pitch_outcome is None:
            continue
        t = p.pitch_type.type_name if p.pitch_type is not None else "Unspecified"
        key = "zswing" if strike_zone.is_in_zone(float(p.actual_plate_x), float(p.actual_plate_z)) else "chase"
        d = out.setdefault(t, {"chase": [0, 0], "zswing": [0, 0]})
        d[key][1] += 1
        if p.pitch_outcome in _SWINGS:
            d[key][0] += 1
    return out


def _hitter_tiles(row, prev_row, usual):
    """The six hitter tiles (Dec 2026, Ryker): Pitch, Location, Decision,
    His usual, Previous pitch, Contact. Each is [label, main, sub, tone]
    (tone: 'good' / 'bad' / None colours Decision)."""
    from sample_rules import MIN_RATE_CHANCES
    pt = _SHORT.get(row["pt"], row["pt"])
    velo = f'{row["v"]:.1f} mph' if row.get("v") is not None else "velo not tracked"
    where = row.get("where") or "Not located"
    tiles = [
        ["Pitch", pt, velo, None],
        ["Location", _short_where(where).capitalize() if where != "Not located" else "Not located",
         ("In the zone" if row.get("inz") else "Out of the zone") if row.get("inz") is not None else "", None],
        ["Decision", row.get("dec") or "—", row.get("rt") or row.get("out") or "",
         "good" if row.get("decGood") else ("bad" if row.get("decGood") is False else None)],
    ]
    # his usual on this pitch type, for the side of the zone this pitch was on
    u = usual.get(row["pt"])
    if row.get("inz") is None or u is None:
        tiles.append(["His usual", "—", "Needs a located pitch", None])
    else:
        key = "zswing" if row["inz"] else "chase"
        sw, n = u[key]
        verb = "Swings at" if row["inz"] else "Chases"
        where_txt = "in the zone" if row["inz"] else "out of the zone"
        if n < MIN_RATE_CHANCES:
            tiles.append(["His usual", "—", f"{n} {pt.lower()}{'' if n == 1 else 's'} {where_txt} so far", None])
        else:
            tiles.append(["His usual", f"{round(100 * sw / n)}%", f"{verb} {pt.lower()}s {where_txt} ({n})", None])
    # previous pitch in this at-bat
    if prev_row is None:
        tiles.append(["Previous pitch", "First pitch", "of the at-bat", None])
    else:
        ppt = _SHORT.get(prev_row["pt"], prev_row["pt"])
        tiles.append(["Previous pitch", ppt, f'{_short_where(prev_row.get("where"))} — {prev_row.get("rt") or prev_row.get("out") or "—"}', None])
    # contact: exit velo / launch angle when SmartPark tracked it, else what was charted
    if row.get("ev") is not None or row.get("la") is not None:
        main = " · ".join(x for x in [f'{row["ev"]:.1f} mph' if row.get("ev") is not None else None,
                                       f'{row["la"]:.0f}°' if row.get("la") is not None else None] if x)
        sub = " · ".join(x for x in [f'{row["dist"]:.0f} ft' if row.get("dist") is not None else None,
                                      row.get("bbt")] if x) or "exit velo · launch angle"
        tiles.append(["Contact", main, sub, None])
    elif row.get("out") in ("In Play", "Foul"):
        tiles.append(["Contact", row.get("cq") or row.get("bbt") or row["out"],
                      " · ".join(x for x in [row.get("bbt") if row.get("cq") else None,
                                             "exit velo / launch angle once SmartPark tracks it"] if x), None])
    else:
        tiles.append(["Contact", "No contact", "", None])
    return tiles


def build_hitter_payload(db, pitches, batter):
    """Hitter version (Dec 2026, Ryker: Hitter Game Breakdown): pitches one
    of our hitters saw, in order. Same drawing; each pitch carries its own
    pitcher (hand / height / name, since the pitcher can change), and the
    zone panel shows his swing decision instead of the pitcher's call."""
    base = build_payload(db, pitches, None)
    by_id = {p.game_pitch_id: p for p in pitches}
    who = _pitchers_of(db, pitches)
    for row in base["pitches"]:
        name, throws, h = who.get(row["id"], (None, None, None))
        row["pn"], row["pth"], row["ph"] = name, throws, (_f(h, 1) if h else None)
        if row["bh"] is None and batter is not None and batter.bats in ("R", "L"):
            row["bh"] = batter.bats
        inz = strike_zone.is_in_zone(row["ax"], row["az"]) if row["ax"] is not None and row["az"] is not None else None
        row["inz"] = inz
        row["dec"], row["decGood"] = _decision(by_id[row["id"]].pitch_outcome, inz)
        row["where"] = strike_zone.location_words(row["ax"], row["az"], row["bh"])
        for k in ("cb", "miss", "hit", "mp"):     # the pitcher's call isn't part of a hitter's replay
            row[k] = None
    usual = _usual_rates(db, batter)
    prev = None
    for row in base["pitches"]:
        same_ab = prev is not None and prev["abn"] == row["abn"] and prev["date"] == row["date"]
        row["ht"] = _hitter_tiles(row, prev if same_ab else None, usual)
        prev = row
    base["mode"] = "hitter"
    base["batter"] = {"name": f"{batter.first_name} {batter.last_name}" if batter is not None else "",
                      "bats": batter.bats if batter is not None else None}
    return base


def _json_script(dom_id, payload):
    txt = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    return ui.tags.script(ui.HTML(txt), type="application/json", id=dom_id)


def replay_ui(payload, start_id=None, caption=None, sync_input=None):
    """Inline replay (Game Breakdown). Prev/Next walk payload['pitches'].
    sync_input: a (namespaced) Shiny input id -- when given, Prev/Next in
    the replay send the new game_pitch_id there so the page can move its
    own pitch pickers to match (Dec 2026, Ryker: one selected pitch across
    every pitch view)."""
    if not payload or not payload.get("pitches"):
        return ui.p("No pitches to replay.", class_="text-muted small")
    dom = "gbo-rp-" + uuid.uuid4().hex[:10]
    return ui.div(
        _json_script(dom + "-data", payload),
        ui.div(id=dom, class_="gbo-rp", **{"data-start": str(start_id or ""), "data-sync": sync_input or ""}),
        ui.p(caption, class_="text-muted small") if caption else None,
        ui.tags.script(f"window.gboReplay && gboReplay.mount('{dom}');"),
    )


def picker_ui(payload, caption=None):
    """Tap-to-replay zone (Deep Dive Command tab): every located pitch as a
    dot; tap one to open the replay in a pop-up."""
    if not payload or not payload.get("pitches"):
        return ui.p("No pitches to replay for these filters.", class_="text-muted small")
    dom = "gbo-rpk-" + uuid.uuid4().hex[:10]
    return ui.div(
        _json_script(dom + "-data", payload),
        ui.div(id=dom, class_="gbo-rpk"),
        ui.p(caption, class_="text-muted small") if caption else None,
        ui.tags.script(f"window.gboReplay && gboReplay.picker('{dom}');"),
    )


PITCH_REPLAY_CSS = r"""
.gbo-rp{background:#161514;border:1px solid var(--gbo-border,#2e2a28);border-radius:12px;padding:10px;color:#FFFDE5;position:relative}
.gbo-rp *{box-sizing:border-box;min-width:0}
.gbo-rp-grid{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(0,1fr);gap:10px;align-items:start}
@media(max-width:860px){.gbo-rp-grid{grid-template-columns:minmax(0,1fr)}}
.gbo-rp-card{background:#1d1b1a;border:1px solid #2e2a28;border-radius:10px;padding:8px;position:relative}
.gbo-rp canvas{display:block;width:100%;height:auto}
/* Dec 18 2026, Ryker: pitch type + count big in the top-left, the result under them when the ball gets there */
.gbo-rp-hud{position:absolute;left:16px;top:12px;text-shadow:0 1px 6px #000;pointer-events:none;max-width:70%}
.gbo-rp-pt{font-weight:800;font-size:1.6rem;line-height:1.1}
.gbo-rp-count{font-weight:700;font-size:1.15rem;color:#FFFDE5;margin-top:2px;font-variant-numeric:tabular-nums}
.gbo-rp-res{font-weight:800;font-size:1.35rem;color:#FFFDE5;margin-top:6px;min-height:1.6rem}
.gbo-rp-tm{font-weight:700;font-size:1rem;color:#e9c46a;margin-top:3px;font-variant-numeric:tabular-nums}
.gbo-rp-tm:empty{display:none}
.gbo-rp-view{position:absolute;right:14px;top:12px;font-size:.68rem;color:#a8a294;letter-spacing:.06em;text-transform:uppercase}
.gbo-rp-bar{display:flex;align-items:center;gap:6px;margin-top:8px;flex-wrap:wrap}
.gbo-rp button{background:#1d1b1a;color:#FFFDE5;border:1px solid #3a3532;border-radius:8px;padding:6px 10px;font-size:.8rem;cursor:pointer;min-height:36px}
.gbo-rp button.on{background:#BF1E2D;border-color:#BF1E2D}
.gbo-rp-cnt{font-size:.78rem;color:#a8a294;margin-left:4px}
.gbo-rp-sp{margin-left:auto;display:flex;gap:4px}
.gbo-rp-head{display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:4px}
.gbo-rp-lbl{font-size:.68rem;color:#a8a294;letter-spacing:.06em;text-transform:uppercase}
.gbo-rp-leg{display:flex;gap:10px;flex-wrap:wrap;font-size:.72rem;color:#a8a294;margin-top:4px}
.gbo-rp-leg i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:4px;vertical-align:-1px}
.gbo-rp-leg i.sq{border-radius:2px;border:2px solid #e9c46a;background:transparent}
.gbo-rp-miss{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:6px;margin-top:6px}
.gbo-rp-stat{background:#1d1b1a;border:1px solid #2e2a28;border-radius:8px;padding:6px 8px}
.gbo-rp-stat .v{font-size:1.15rem;font-weight:700;font-variant-numeric:tabular-nums;margin-top:2px}
.gbo-rp-stat .v small{font-size:.7rem;color:#a8a294;margin-left:2px;font-weight:500}
.gbo-rp-ctx{font-size:.8rem;color:#a8a294;margin-top:6px;line-height:1.45}.gbo-rp-ctx b{color:#FFFDE5}
.gbo-rp-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px;margin-top:10px}
/* Dec 13 2026, Ryker: pitch data sits under the animation so it's on screen while it plays -- compact tiles */
.gbo-rp-card .gbo-rp-stats{margin-top:8px;gap:5px}.gbo-rp-card .gbo-rp-stat{padding:4px 7px}.gbo-rp-card .gbo-rp-stat .v{font-size:1rem;margin-top:1px}
@media(max-width:520px){.gbo-rp-stats{grid-template-columns:repeat(2,minmax(0,1fr))}.gbo-rp-view{display:none}}
.gbo-rp-note{font-size:.7rem;color:#8d877b;margin-top:6px}
.gbo-rp-sub{font-size:.72rem;color:#a8a294;margin-top:2px;line-height:1.3}
.gbo-rp-stats.h6{grid-template-columns:repeat(3,minmax(0,1fr))}
@media(max-width:520px){.gbo-rp-stats.h6{grid-template-columns:repeat(2,minmax(0,1fr))}}
.gbo-rpk{background:#161514;border:1px solid var(--gbo-border,#2e2a28);border-radius:12px;padding:10px;color:#FFFDE5}
.gbo-rpk-chips{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px}
.gbo-rpk-chips button{background:#1d1b1a;color:#FFFDE5;border:1px solid #3a3532;border-radius:999px;padding:5px 12px;font-size:.78rem;cursor:pointer;min-height:34px}
.gbo-rpk-chips button.on{background:#BF1E2D;border-color:#BF1E2D}
.gbo-rpk svg{display:block;width:100%;max-width:440px;margin:0 auto;height:auto}
.gbo-rpk circle.dot{cursor:pointer}
.gbo-rp-modal{position:fixed;inset:0;background:rgba(0,0,0,.72);z-index:3000;display:flex;align-items:flex-start;justify-content:center;overflow:auto;padding:64px 10px 24px}
.gbo-rp-modal-in{width:min(1100px,100%);position:relative}
.gbo-rp-close{position:absolute;right:0;top:-50px;z-index:2;background:#BF1E2D!important;border-color:#BF1E2D!important}
@media (prefers-reduced-motion:reduce){.gbo-rp *{transition:none!important}}
"""


PITCH_REPLAY_JS = r"""
(function(){
if(window.gboReplay) return;
const lerp=(a,b,t)=>a+(b-a)*t, ease=t=>t<.5?2*t*t:1-Math.pow(-2*t+2,2)/2;
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
function rng(seed){let s=(seed>>>0)||1;return()=>{s^=s<<13;s^=s>>>17;s^=s<<5;return((s>>>0)%100000)/100000;};}
const ZHW=0.708, ZB=1.5, ZT=3.5, YP=60.5-17/12, YC=YP+0.7;
const SWING=new Set(['Swing and Miss','Foul','In Play']);
const RESULT_TXT={'Ball':'Ball, taken','Called Strike':'Called strike','Swing and Miss':'Swing and miss','Foul':'Foul ball','In Play':'Ball in play','HBP':'Hit by pitch'};
const REL_T=1.60, END_T=2.05, CYCLE=3.6;
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(v,d)=>v==null?null:Number(v).toFixed(d);

/* ---------- pitcher keyframes (RHP; x=+pitcher's right, y=toward plate, z=up; 6.1 ft body) ---------- */
const J=['head','neck','lsh','rsh','lel','rel','lha','rha','pel','lhip','rhip','lkn','rkn','lank','rank'];
const KF=[
 {name:'Set',t:0,j:{pel:[0,.3,3.2],lhip:[0,.6,3.2],rhip:[0,0,3.2],lkn:[.1,.9,1.7],rkn:[.1,-.05,1.7],lank:[0,1.0,.1],rank:[0,-.1,.1],neck:[0,.3,5.0],head:[.05,.4,5.6],lsh:[0,.75,4.85],rsh:[0,-.15,4.85],lel:[.5,.75,4.0],rel:[.45,-.05,4.0],lha:[.7,.35,4.4],rha:[.7,.3,4.4]}},
 {name:'Leg lift',t:.75,j:{pel:[0,.1,3.3],lhip:[0,.4,3.3],rhip:[0,-.2,3.3],lkn:[.6,.6,3.9],lank:[.3,.3,2.4],rkn:[.1,-.15,1.7],rank:[0,-.1,.1],neck:[0,.1,5.1],head:[.05,.2,5.7],lsh:[0,.55,4.95],rsh:[0,-.35,4.95],lel:[.45,.5,4.1],rel:[.4,-.25,4.1],lha:[.75,.15,4.5],rha:[.75,.1,4.5]}},
 {name:'Stride',t:1.15,j:{pel:[0,1.2,3.0],lhip:[0,1.6,3.0],rhip:[0,.8,3.0],lkn:[.3,2.6,2.2],lank:[.3,3.4,.7],rkn:[.2,.6,1.5],rank:[0,0,.15],neck:[0,1.1,4.8],head:[0,1.25,5.4],lsh:[0,1.6,4.7],rsh:[0,.6,4.7],lel:[.2,2.3,4.6],lha:[.4,2.7,4.3],rel:[.5,0,4.2],rha:[.7,-.4,4.0]}},
 {name:'Foot strike',t:1.45,j:{lank:[.3,5.2,.1],lkn:[.35,4.6,1.6],pel:[.1,2.6,2.7],lhip:[.15,3.0,2.7],rhip:[0,2.2,2.7],rkn:[.2,1.6,1.3],rank:[0,.4,.3],neck:[0,2.5,4.6],head:[0,2.7,5.2],lsh:[-.1,3.0,4.6],rsh:[.3,2.0,4.6],lel:[-.2,3.5,4.6],lha:[-.1,3.8,4.2],rel:[.9,1.8,4.9],rha:[1.0,1.9,5.6]}},
 {name:'Release',t:1.60,j:{pel:[0,3.3,2.8],lhip:[-.4,3.4,2.8],rhip:[.4,3.1,2.8],lkn:[.3,4.8,1.7],lank:[.3,5.2,.1],rkn:[.4,2.6,1.4],rank:[.3,1.4,.6],neck:[.2,4.0,4.5],head:[.1,4.4,5.0],lsh:[-.6,4.0,4.4],rsh:[.8,3.9,4.7],lel:[-1.0,3.6,4.1],lha:[-.8,3.4,3.7],rel:[0,0,0],rha:[0,0,0]}},
 {name:'Follow-through',t:2.05,j:{pel:[-.2,4.0,2.4],lhip:[-.5,4.1,2.4],rhip:[.1,3.8,2.5],lkn:[.2,4.9,1.5],lank:[.3,5.2,.1],rkn:[.1,3.8,1.6],rank:[.1,2.4,1.6],neck:[-.3,4.6,3.9],head:[-.4,5.0,4.3],lsh:[-.8,4.4,3.8],rsh:[.1,4.8,3.9],rel:[-.6,5.3,3.0],rha:[-1.3,5.0,2.4],lel:[-1.2,3.9,3.5],lha:[-1.0,3.6,3.9]}}];

/* ---------- hitter keyframes (RHH, world x>0 = 3B side from behind the pitcher) ---------- */
const BJ=['head','neck','lsh','rsh','lel','rel','hands','tip','pel','lhip','rhip','lkn','rkn','lank','rank'];
const B_ST={lank:[2.55,-1.25,.08],rank:[2.65,1.15,.08],lkn:[2.35,-1.0,1.55],rkn:[2.4,1.0,1.55],lhip:[2.6,-.4,3.0],rhip:[2.65,.4,3.0],pel:[2.62,0,3.0],neck:[2.35,.05,4.7],head:[2.2,-.1,5.25],lsh:[2.3,-.45,4.55],rsh:[2.4,.5,4.6],lel:[2.0,.2,4.1],rel:[2.3,1.0,4.4],hands:[2.15,.65,4.75],tip:[2.45,1.15,7.4]};
const B_LD={...B_ST,pel:[2.65,.15,3.0],lhip:[2.62,-.2,3.0],rhip:[2.68,.55,3.0],lank:[2.55,-1.05,.45],lkn:[2.35,-.85,1.8],hands:[2.25,.95,4.85],rel:[2.4,1.25,4.4],lel:[2.05,.45,4.15],tip:[2.7,1.3,7.4],neck:[2.4,.15,4.7],head:[2.25,0,5.25],lsh:[2.35,-.3,4.55],rsh:[2.45,.65,4.6]};
const B_SR={...B_ST,lank:[2.55,-1.85,.08],lkn:[2.35,-1.55,1.55],pel:[2.6,-.15,2.9],lhip:[2.6,-.55,2.9],rhip:[2.65,.3,2.9],hands:[2.2,.85,4.7],tip:[2.65,1.2,7.3],lel:[2.0,.35,4.05],rel:[2.35,1.15,4.35],neck:[2.35,-.05,4.6],head:[2.2,-.2,5.15],lsh:[2.3,-.55,4.45],rsh:[2.4,.45,4.5]};
const B_CT={...B_SR,lkn:[2.45,-1.65,1.65],rank:[2.5,1.0,.3],rkn:[2.0,.5,1.45],pel:[2.45,-.25,2.95],lhip:[2.75,-.45,2.95],rhip:[2.15,-.05,2.95],neck:[2.25,-.2,4.55],head:[2.15,-.35,5.1],lsh:[2.6,-.5,4.4],rsh:[1.95,-.05,4.35],hands:[1.55,-.55,3.6],lel:[2.0,-.75,3.9],rel:[1.75,-.2,3.8],tip:[0,0,0]};
const B_FT={...B_CT,pel:[2.4,-.3,2.95],lhip:[2.6,-.6,2.95],rhip:[2.2,0,2.95],rank:[2.4,.9,.35],rkn:[2.0,.3,1.45],neck:[2.3,-.3,4.6],head:[2.2,-.4,5.15],lsh:[2.6,-.35,4.5],rsh:[2.0,-.5,4.4],hands:[2.55,-.7,5.0],lel:[2.9,-.6,4.4],rel:[2.3,-.9,4.6],tip:[3.6,.7,5.4]};
const B_HB={...B_SR,pel:[2.9,0,2.9],neck:[2.9,.3,4.5],head:[2.95,.25,5.0],lsh:[2.8,-.1,4.4],rsh:[3.0,.7,4.5],hands:[2.7,.6,5.2],lel:[2.5,.1,4.7],rel:[2.9,1.0,4.9],tip:[2.7,.6,8.0],lank:[2.7,-1.6,.08],lkn:[2.6,-1.3,1.55],lhip:[2.85,-.35,2.9],rhip:[2.95,.4,2.9]};

function interp(kf,t,names){
  if(t<=kf[0].t) return kf[0].j;
  for(let i=0;i<kf.length-1;i++){const a=kf[i],b=kf[i+1];
    if(t<=b.t){const lin=(b.t-a.t)<0.2;const u=lin?(t-a.t)/(b.t-a.t):ease((t-a.t)/(b.t-a.t));const j={};
      for(const n of names) j[n]=a.j[n].map((v,k)=>lerp(v,b.j[n][k],u)); return j;}}
  return kf[kf.length-1].j;
}

/* ---------- per-pitch prep ---------- */
const PT=(P,p)=>({throws:p.pth||P.pitcher.throws||'R',h:p.ph||P.pitcher.h||73});   // hitter mode: pitcher changes pitch to pitch
const HIT=P=>P.mode==='hitter';
function batSide(P,p){return p.bh||(P.batter&&P.batter.bats)||(PT(P,p).throws==='R'?'R':'L');}
function prep(P,p){
  if(p._fl) return;
  const arm=PT(P,p).throws==='L'?-1:1, hasLoc=p.ax!=null&&p.az!=null;
  // ball flight: constant acceleration fit to release + plate location + movement
  const x0=arm*Math.abs(p.rs!=null?p.rs:1.9), y0=p.ext||6.0, z0=p.rh!=null?p.rh:5.8;
  const tx=hasLoc?-p.ax:(p.ix!=null?-p.ix:0), tz=hasLoc?p.az:(p.iz!=null?p.iz:2.5);
  const vy=(p.v||(/Curve|Slider|Sweep/.test(p.pt)?77:/Change|Split/.test(p.pt)?81:87))*1.467*0.92;
  const T=(YP-y0)/vy;
  const ax=2*((p.hb||0)/12)/T/T, az=-32.17+2*((p.ivb!=null?p.ivb:(/Curve/.test(p.pt)?-8:12))/12)/T/T;
  const vx=(tx-x0-.5*ax*T*T)/T, vz=(tz-z0-.5*az*T*T)/T;
  const vaa=Math.atan2(vz+az*T,vy)*180/Math.PI;
  p._fl={x0,y0,z0,T,vaa,tx,tz,at:t=>({x:x0+vx*t+.5*ax*t*t,y:y0+vy*t,z:z0+vz*t+.5*az*t*t})};
  // pitcher poses
  const s=(PT(P,p).h||73)/12/6.1, rel=[Math.abs(x0),y0,z0];
  p._kf=KF.map(k=>{const j={};for(const n of J){const v=k.j[n];j[n]=[v[0]*s*arm,v[1]*s,v[2]*s];}
    if(k.name==='Release'){j.rha=[rel[0]*arm,rel[1],rel[2]];const sh=j.rsh;j.rel=[(sh[0]+j.rha[0])/2+.25*arm,(sh[1]+j.rha[1])/2-.3,(sh[2]+j.rha[2])/2+.05];}
    return {name:k.name,t:k.t,j};});
  // hitter
  const Ta=REL_T+T, o=p.out, m=batSide(P,p)==='L'?-1:1;
  const ttz=tz+(o==='Swing and Miss'?(tz>2.6?-.35:.35):o==='Foul'?.06:0);
  const ct=JSON.parse(JSON.stringify(B_CT));
  ct.hands=[Math.max(1.2,1.55+tx*m*.25),-.55,clamp(ttz+.75,2.7,4.2)];
  const hx=ct.hands[0]*m, hy=ct.hands[1]+YC, hz=ct.hands[2], dx=tx-hx, dy=YP-hy, dz=ttz-hz, L=Math.hypot(dx,dy,dz)||1;
  const tipW=[hx+2.75*dx/L,hy+2.75*dy/L,hz+2.75*dz/L];
  const kf=[{t:0,j:B_ST},{t:1.25,j:B_ST},{t:1.45,j:B_LD},{t:1.62,j:B_SR}];
  if(SWING.has(o)) kf.push({t:Ta-.13,j:B_SR},{t:Ta,j:ct,tip:1},{t:Ta+.3,j:B_FT});
  else if(o==='HBP') kf.push({t:Ta-.02,j:B_SR},{t:Ta+.12,j:B_HB});
  else kf.push({t:Ta+.25,j:B_SR});
  p._bk=kf.map(k=>{const j={};for(const n of BJ){const v=k.j[n];j[n]=[v[0]*m,v[1]+YC,v[2]];}if(k.tip)j.tip=tipW;return{t:k.t,j};});
  // mitt: on the called spot (glove setup isn't tracked yet)
  const gx=p.cb?-((p.cb[0]+p.cb[1])/2):(p.ix!=null?-p.ix:0), gz=p.cb?(p.cb[2]+p.cb[3])/2:(p.iz!=null?p.iz:2.5);
  p._mitt={set:HIT(P)?[0,YP+2.0,2.5]:[clamp(gx,-1.4,1.4),YP+2.0,clamp(gz,.8,4.1)],rec:[tx,YP+2.0,tz]};   // hitter mode: no call, catcher sets up middle
  p._ta=Ta;
}
function mittAt(p,t){
  const o=p.out; if((SWING.has(o)&&o!=='Swing and Miss')||o==='HBP') return p._mitt.set;
  const u=clamp((t-(p._ta-.08))/.12,0,1); return p._mitt.set.map((v,k)=>lerp(v,p._mitt.rec[k],ease(u)));
}
function ballAt(P,p,t){
  const fl=p._fl, ta=t-REL_T; if(ta<0) return null;
  if(ta<=fl.T) return fl.at(ta);
  const e=fl.at(fl.T), d=ta-fl.T, o=p.out, side=batSide(P,p)==='L'?-1:1, r=rng(p.id*31+7);
  const g=(vx,vy,vz)=>({x:e.x+vx*d,y:e.y+vy*d,z:Math.max(.1,e.z+vz*d-16*d*d),off:true,d});
  if(o==='In Play'){
    let ux,uy;
    if(p.bbx!=null&&p.bby!=null&&(p.bbx||p.bby)){const L=Math.hypot(p.bbx,p.bby);ux=-p.bbx/L;uy=-p.bby/L;}   // field x>0 = RF side; scene x>0 = 3B/LF side
    else{const a=(r()*80-20)*side*Math.PI/180;ux=Math.sin(a);uy=-Math.cos(a);}
    const bt=p.bbt||'', vz=/Ground/.test(bt)?-4:/Pop/.test(bt)?60:/Fly/.test(bt)?38:/Line/.test(bt)?14:6+r()*20, sp=/Ground/.test(bt)?95:/Pop/.test(bt)?30:105;
    return g(ux*sp,uy*sp,vz);
  }
  if(o==='Foul'){
    // Dec 19 2026: SmartPark's spray angle (+ = right field) and launch angle when tracked; scene x>0 = 3B side,
    // scene -y = toward the field. Without them (hand-charted fouls) the side is a guess.
    if(p.dir!=null){const ang=p.dir*Math.PI/180,sp=(p.ev||70)*1.467*.6,la=(p.la!=null?p.la:25)*Math.PI/180;
      return g(-Math.sin(ang)*sp*Math.cos(la),-Math.cos(ang)*sp*Math.cos(la),Math.max(8,sp*Math.sin(la)));}
    const a=r(),b=r();return g((a<.5?-1:1)*(15+b*35),55,40+a*18);}
  if(o==='HBP') return g(side*6,-8,5);
  const mw=mittAt(p,t), u=Math.min(1,d/.05); return {x:lerp(e.x,mw[0],u),y:lerp(e.y,mw[1],u),z:lerp(e.z,mw[2],u),caught:u>=1};
}

/* ---------- drawing ---------- */
function drawMitt(c,x,y,r,thumbLeft,alpha){
  c.save();c.translate(x,y);if(!thumbLeft)c.scale(-1,1);c.globalAlpha=alpha==null?1:alpha;
  const lw=Math.max(1,r*.06);c.lineWidth=lw;c.strokeStyle='#3a200b';
  c.fillStyle='#9c602c';c.beginPath();c.ellipse(r*.08,-r*.05,r*.85,r*.95,0,0,Math.PI*2);c.fill();c.stroke();
  c.fillStyle='#86501f';c.beginPath();c.ellipse(-r*.8,r*.28,r*.3,r*.55,-.35,0,Math.PI*2);c.fill();c.stroke();
  c.fillStyle='#6b3f1b';c.beginPath();c.moveTo(-r*.95,-r*.2);c.quadraticCurveTo(-r*.75,-r*.62,-r*.4,-r*.66);c.lineTo(-r*.5,0);c.lineTo(-r*.85,r*.05);c.closePath();c.fill();c.stroke();
  c.strokeStyle='#d8b57c';c.lineWidth=lw*.8;for(let k=0;k<3;k++){const yy=-r*.5+k*r*.18;c.beginPath();c.moveTo(-r*.88,yy+r*.12);c.lineTo(-r*.48,yy);c.stroke();}
  const gr=c.createRadialGradient(-r*.02,r*.05,r*.04,-r*.02,r*.05,r*.58);gr.addColorStop(0,'#3e220c');gr.addColorStop(1,'#7f4b20');
  c.fillStyle=gr;c.beginPath();c.ellipse(-r*.02,r*.05,r*.48,r*.54,0,0,Math.PI*2);c.fill();
  c.strokeStyle='#e3c48e';c.lineWidth=lw*.9;c.setLineDash([r*.1,r*.08]);c.beginPath();c.ellipse(r*.08,-r*.05,r*.74,r*.84,0,Math.PI*1.15,Math.PI*2.3);c.stroke();c.setLineDash([]);
  c.fillStyle='#5a3316';c.beginPath();c.ellipse(r*.12,r*.82,r*.46,r*.16,0,0,Math.PI*2);c.fill();
  c.restore();
}
function Scene(cv){
  const c=cv.getContext('2d'), CAM={y:-110,z:20,f:6000,a:Math.atan2(17,145)};
  const proj=(x,y,z)=>{const ry=y-CAM.y,rz=z-CAM.z,ca=Math.cos(CAM.a),sa=Math.sin(CAM.a),d=ry*ca-rz*sa,u=ry*sa+rz*ca;return{x:cv.width/2+CAM.f*x/d,y:cv.height*.40-CAM.f*u/d,s:CAM.f/d};};
  const seg=(a,b,w,col,S)=>{c.strokeStyle=col;c.lineWidth=w*S;c.lineCap='round';c.beginPath();c.moveTo(a.x,a.y);c.lineTo(b.x,b.y);c.stroke();};
  function torso(Q,col){c.fillStyle=col;c.strokeStyle=col;c.lineWidth=.55*Q.pel.s;c.lineJoin='round';c.beginPath();[Q.lsh,Q.rsh,Q.rhip,Q.lhip].forEach((q,i)=>i?c.lineTo(q.x,q.y):c.moveTo(q.x,q.y));c.closePath();c.stroke();c.fill();}
  return function draw(P,p,t){
    const W=cv.width,H=cv.height;c.clearRect(0,0,W,H);
    const g=c.createLinearGradient(0,0,0,H);g.addColorStop(0,'#1a1918');g.addColorStop(1,'#141312');c.fillStyle=g;c.fillRect(0,0,W,H);
    c.strokeStyle='#26221f';c.lineWidth=1;
    for(let x=-12;x<=12;x+=3){const a=proj(x,-6,0),b=proj(x,62,0);c.beginPath();c.moveTo(a.x,a.y);c.lineTo(b.x,b.y);c.stroke();}
    for(let y=0;y<=60;y+=10){const a=proj(-12,y,0),b=proj(12,y,0);c.beginPath();c.moveTo(a.x,a.y);c.lineTo(b.x,b.y);c.stroke();}
    c.fillStyle='#2a2320';const m=proj(0,.5,0);c.beginPath();c.ellipse(m.x,m.y,9*m.s,2.2*m.s,0,0,Math.PI*2);c.fill();
    const r1=proj(-1,0,.05),r2=proj(1,0,.05);c.strokeStyle='#e8e2cc';c.lineWidth=4;c.beginPath();c.moveTo(r1.x,r1.y);c.lineTo(r2.x,r2.y);c.stroke();
    const pl=[[-ZHW,YP],[ZHW,YP],[ZHW,YP+.7],[0,YP+1.4],[-ZHW,YP+.7]].map(([x,y])=>proj(x,y,0));
    c.fillStyle='#d8d2bd';c.beginPath();pl.forEach((q,i)=>i?c.lineTo(q.x,q.y):c.moveTo(q.x,q.y));c.closePath();c.fill();
    // catcher (mitt on the called spot)
    const mw=mittAt(p,t), cx=clamp(p._mitt.set[0]*.5,-.8,.8), cy=YP+2.9, Pc=(x,z,dy)=>proj(cx+x,cy+(dy||0),z), S=Pc(0,1.2).s;
    const hl=Pc(-.45,1.2),hr=Pc(.45,1.2),kl=Pc(-1,1,-.4),kr=Pc(1,1,-.4),fl=Pc(-.8,.06,.3),fr=Pc(.8,.06,.3);
    seg(hl,kl,.45,'#6f6b66',S);seg(hr,kr,.45,'#6f6b66',S);seg(kl,fl,.42,'#2b2b2e',S);seg(kr,fr,.42,'#2b2b2e',S);
    const sl=Pc(-.62,2.3,-.1),sr=Pc(.62,2.3,-.1);c.fillStyle='#7d1520';c.beginPath();[sl,sr,hr,hl].forEach((q,i)=>i?c.lineTo(q.x,q.y):c.moveTo(q.x,q.y));c.closePath();c.fill();
    seg(sl,Pc(-.75,1.4,-.2),.22,'#2b2b2e',S);const mp=proj(...mw);seg(sr,mp,.22,'#2b2b2e',S);
    const hd=Pc(0,2.85,-.1);c.fillStyle='#2b2b2e';c.beginPath();c.arc(hd.x,hd.y,.42*S,0,Math.PI*2);c.fill();
    drawMitt(c,mp.x,mp.y,.42*mp.s,true);
    // zone + called box (pitcher view: x flipped)
    const zc=(x,z)=>proj(x,YP,z), zA=zc(-ZHW,ZT), zB=zc(ZHW,ZB);
    c.strokeStyle='#8a8478';c.lineWidth=1.5;c.strokeRect(zA.x,zA.y,zB.x-zA.x,zB.y-zA.y);
    if(p.cb){const a=zc(-p.cb[1],p.cb[3]),b=zc(-p.cb[0],p.cb[2]);c.strokeStyle='#e9c46a';c.lineWidth=2.5;c.strokeRect(a.x,a.y,b.x-a.x,b.y-a.y);}
    // hitter
    {const j=interp(p._bk,t,BJ),Q={};for(const n of BJ)Q[n]=proj(...j[n]);const S=Q.pel.s,u='#e8e2cc',ud='#c9c2ab',sk='#b98a68';
     seg(Q.rhip,Q.rkn,.42,ud,S);seg(Q.rkn,Q.rank,.36,ud,S);seg(Q.lhip,Q.lkn,.42,u,S);seg(Q.lkn,Q.lank,.36,u,S);
     for(const a of['lank','rank']){c.fillStyle='#111';c.beginPath();c.ellipse(Q[a].x,Q[a].y,.22*S,.12*S,0,0,Math.PI*2);c.fill();}
     torso(Q,u);seg(Q.neck,Q.pel,.5,u,S);seg(Q.lhip,Q.rhip,.12,'#BF1E2D',S);
     seg(Q.rsh,Q.rel,.22,ud,S);seg(Q.rel,Q.hands,.18,sk,S);seg(Q.lsh,Q.lel,.22,u,S);seg(Q.lel,Q.hands,.18,sk,S);
     const bx=lerp(Q.hands.x,Q.tip.x,.45),by=lerp(Q.hands.y,Q.tip.y,.45);
     c.strokeStyle='#d9b98a';c.lineCap='round';c.lineWidth=.08*S;c.beginPath();c.moveTo(Q.hands.x,Q.hands.y);c.lineTo(bx,by);c.stroke();
     c.lineWidth=.17*S;c.beginPath();c.moveTo(bx,by);c.lineTo(Q.tip.x,Q.tip.y);c.stroke();
     c.fillStyle=sk;c.beginPath();c.arc(Q.head.x,Q.head.y,.34*S,0,Math.PI*2);c.fill();
     c.fillStyle='#8e1622';c.beginPath();c.arc(Q.head.x,Q.head.y-.04*S,.4*S,Math.PI*.95,Math.PI*2.05);c.fill();}
    // pitcher
    {const j=interp(p._kf,Math.min(t,END_T),J),Q={};for(const n of J)Q[n]=proj(...j[n]);const S=Q.pel.s,u='#9a9690',ud='#6f6b66',sk='#c99b7a';
     seg(Q.lhip,Q.lkn,.42,ud,S);seg(Q.lkn,Q.lank,.36,ud,S);seg(Q.rhip,Q.rkn,.42,u,S);seg(Q.rkn,Q.rank,.36,u,S);
     for(const a of['lank','rank']){c.fillStyle='#111';c.beginPath();c.ellipse(Q[a].x,Q[a].y,.22*S,.12*S,0,0,Math.PI*2);c.fill();}
     torso(Q,u);seg(Q.neck,Q.pel,.5,u,S);seg(Q.lhip,Q.rhip,.12,'#BF1E2D',S);
     seg(Q.lsh,Q.lel,.24,u,S);seg(Q.lel,Q.lha,.2,sk,S);c.fillStyle='#5a3b22';c.beginPath();c.arc(Q.lha.x,Q.lha.y,.26*S,0,Math.PI*2);c.fill();
     seg(Q.rsh,Q.rel,.24,u,S);seg(Q.rel,Q.rha,.2,sk,S);c.fillStyle=sk;c.beginPath();c.arc(Q.rha.x,Q.rha.y,.12*S,0,Math.PI*2);c.fill();
     c.fillStyle=sk;c.beginPath();c.arc(Q.head.x,Q.head.y,.36*S,0,Math.PI*2);c.fill();
     c.fillStyle='#BF1E2D';c.beginPath();c.arc(Q.head.x,Q.head.y-.06*S,.37*S,Math.PI*1.02,Math.PI*1.98);c.fill();
     c.strokeStyle='#BF1E2D';c.lineWidth=.06*S;c.beginPath();c.moveTo(Q.lsh.x,Q.lsh.y);c.lineTo(Q.rsh.x,Q.rsh.y);c.stroke();}
    // release marker
    const fl0=p._fl, rp=proj(fl0.x0,fl0.y0,fl0.z0), arm=PT(P,p).throws==='L'?-1:1;
    c.strokeStyle='rgba(224,82,94,.9)';c.lineWidth=2;c.beginPath();c.arc(rp.x,rp.y,14,0,Math.PI*2);c.stroke();
    if(p.rh!=null){c.fillStyle='#e0525e';c.font='600 20px system-ui,sans-serif';c.textAlign=arm>0?'left':'right';
      c.fillText(`${num(p.rh,1)} ft high · ${num(Math.abs(p.rs||0),1)} ft side`,rp.x+(arm>0?22:-22),rp.y-16);}
    // ball
    const tb=t-REL_T; if(tb>=0){const tt=Math.min(tb,fl0.T);
      c.strokeStyle='rgba(255,253,229,.5)';c.lineWidth=2;c.beginPath();
      for(let k=0;k<=40;k++){const q=fl0.at(tt*k/40),pp=proj(q.x,q.y,q.z);k?c.lineTo(pp.x,pp.y):c.moveTo(pp.x,pp.y);}c.stroke();
      if(tb>=fl0.T&&p.ax!=null){const cp=proj(-p.ax,YP,p.az),r=Math.max(5,.16*cp.s);
        c.fillStyle='#FFFDE5';c.beginPath();c.arc(cp.x,cp.y,r,0,Math.PI*2);c.fill();c.strokeStyle='#BF1E2D';c.lineWidth=2.5;c.stroke();}
      const b=ballAt(P,p,t); if(b&&!b.caught){
        if(b.off){c.strokeStyle='rgba(233,196,106,.7)';c.lineWidth=2;c.beginPath();
          for(let k=0;k<=20;k++){const q=ballAt(P,p,REL_T+fl0.T+b.d*k/20),pp=proj(q.x,q.y,q.z);k?c.lineTo(pp.x,pp.y):c.moveTo(pp.x,pp.y);}c.stroke();}
        if(!(b.off&&b.d>1.1)){const pp=proj(b.x,b.y,b.z);c.fillStyle='#FFFDE5';c.shadowColor='#FFFDE5';c.shadowBlur=12;c.beginPath();c.arc(pp.x,pp.y,Math.max(3,.12*pp.s),0,Math.PI*2);c.fill();c.shadowBlur=0;}
      }}
  };
}
function Zone(cv){
  const c=cv.getContext('2d');
  return function draw(P,p,t,view){
    const W=cv.width,H=cv.height;c.clearRect(0,0,W,H);
    const sc=120,ox=W/2,oz=H-62,f=view==='pitcher'?-1:1,X=x=>ox+f*x*sc,Z=z=>oz-z*sc,CW=2*ZHW/3,CH=(ZT-ZB)/3;
    c.strokeStyle='#5c5650';c.lineWidth=1;
    for(let i=1;i<3;i++){c.beginPath();c.moveTo(X(-ZHW+i*CW),Z(ZT));c.lineTo(X(-ZHW+i*CW),Z(ZB));c.stroke();c.beginPath();c.moveTo(X(-ZHW),Z(ZB+i*CH));c.lineTo(X(ZHW),Z(ZB+i*CH));c.stroke();}
    c.strokeStyle='#a8a294';c.lineWidth=2;c.strokeRect(Math.min(X(-ZHW),X(ZHW)),Z(ZT),2*ZHW*sc,(ZT-ZB)*sc);
    // home plate: point faces the catcher. Catcher view = point toward you (down); pitcher view = point away (up).
    c.fillStyle='#3a3633';c.beginPath();
    if(view==='pitcher'){c.moveTo(X(-ZHW),oz+34);c.lineTo(X(ZHW),oz+34);c.lineTo(X(ZHW),oz+26);c.lineTo(X(0),oz+18);c.lineTo(X(-ZHW),oz+26);}
    else{c.moveTo(X(-ZHW),oz+18);c.lineTo(X(ZHW),oz+18);c.lineTo(X(ZHW),oz+26);c.lineTo(X(0),oz+34);c.lineTo(X(-ZHW),oz+26);}
    c.closePath();c.fill();
    const bs=batSide(P,p)==='L'?1:-1;
    c.fillStyle='#6b645d';c.font='600 20px system-ui,sans-serif';c.textAlign='center';c.fillText(batSide(P,p)+'HH',X(bs*1.45),Z(2.5));
    c.font='500 14px system-ui,sans-serif';c.fillStyle='#5c5650';
    c.fillText(view==='pitcher'?'1B side':'3B side',60,oz+30);c.fillText(view==='pitcher'?'3B side':'1B side',W-60,oz+30);
    if(HIT(P)&&p.dec){c.fillStyle=p.decGood?'#8fd18b':(p.decGood===false?'#e0525e':'#e9c46a');c.font='700 22px system-ui,sans-serif';c.textAlign='center';c.fillText(p.dec,ox,40);}
    if(!HIT(P)&&p.cb){const x0=Math.min(X(p.cb[0]),X(p.cb[1])),w=Math.abs(X(p.cb[1])-X(p.cb[0])),y0=Z(p.cb[3]),h=(p.cb[3]-p.cb[2])*sc;
      c.fillStyle='rgba(233,196,106,.12)';c.strokeStyle='#e9c46a';c.lineWidth=3;c.fillRect(x0,y0,w,h);c.strokeRect(x0,y0,w,h);
      c.fillStyle='#e9c46a';c.font='600 14px system-ui,sans-serif';c.textAlign='left';c.fillText('CALL',x0,y0-7);
      drawMitt(c,X((p.cb[0]+p.cb[1])/2),Z((p.cb[2]+p.cb[3])/2),34,view==='pitcher',.9);}
    const arrived=t>=REL_T+p._fl.T*.98, R=(2.9/12)/2*sc;
    if(p.ax==null){c.fillStyle='#a8a294';c.font='500 16px system-ui,sans-serif';c.textAlign='center';c.fillText('Not located',ox,Z(4.3));return;}
    if(!HIT(P)&&p.mp&&!p.hit){c.setLineDash([6,5]);c.lineWidth=2;c.strokeStyle='#e9c46a';c.beginPath();c.moveTo(X(p.mp[0]),Z(p.mp[1]));c.lineTo(X(p.ax),Z(p.az));c.stroke();c.setLineDash([]);}
    // where it actually crossed -- always shown
    c.fillStyle='#FFFDE5';c.beginPath();c.arc(X(p.ax),Z(p.az),R,0,Math.PI*2);c.fill();c.strokeStyle='#BF1E2D';c.lineWidth=3;c.stroke();
    if(arrived){c.shadowColor='#FFFDE5';c.shadowBlur=16;c.fillStyle='#FFFDE5';c.beginPath();c.arc(X(p.ax),Z(p.az),R*.6,0,Math.PI*2);c.fill();c.shadowBlur=0;}
    else if(t>=REL_T){const u=(t-REL_T)/p._fl.T,q=p._fl.at(t-REL_T);c.globalAlpha=.25+.5*u;c.fillStyle='#FFFDE5';c.beginPath();c.arc(X(-q.x),Z(q.z),R*(.3+.7*u),0,Math.PI*2);c.fill();c.globalAlpha=1;}
  };
}

function build(el,P,list,startIdx,onClose,onPick){
  el.innerHTML=`${onClose?'<button class="gbo-rp-close" type="button">Close</button>':''}
  <div class="gbo-rp-grid">
   <div class="gbo-rp-card"><div class="gbo-rp-view">From behind the mound</div><div class="gbo-rp-hud"><div class="gbo-rp-pt"></div><div class="gbo-rp-count"></div><div class="gbo-rp-tm"></div><div class="gbo-rp-res"></div></div>
     <canvas width="1200" height="760"></canvas>
     <div class="gbo-rp-bar"><button type="button" class="on" data-a="play">Pause</button><button type="button" data-a="prev">Prev pitch</button><button type="button" data-a="next">Next pitch</button>
       <span class="gbo-rp-cnt"></span><div class="gbo-rp-sp">${[.25,.5,1].map(s=>`<button type="button" data-s="${s}" class="${s===.5?'on':''}">${s}x</button>`).join('')}</div></div>
     <div class="gbo-rp-stats${HIT(P)?' h6':''}"></div>
   </div>
   <div class="gbo-rp-card"><div class="gbo-rp-head"><span class="gbo-rp-lbl">Zone</span><span><button type="button" data-v="pitcher" class="${HIT(P)?'':'on'}">Pitcher view</button> <button type="button" data-v="catcher" class="${HIT(P)?'on':''}">Catcher view</button></span></div>
     <canvas width="600" height="560"></canvas>
     ${HIT(P)?`<div class="gbo-rp-leg"><span><i style="background:#FFFDE5;box-shadow:0 0 0 2px #BF1E2D inset"></i>Where it crossed</span></div>
     <div class="gbo-rp-miss"><div class="gbo-rp-stat"><div class="gbo-rp-lbl">In the zone?</div><div class="v" data-k="inz">-</div></div><div class="gbo-rp-stat"><div class="gbo-rp-lbl">Decision</div><div class="v" data-k="dec">-</div></div></div>`
     :`<div class="gbo-rp-leg"><span><i class="sq"></i>Called spot (pitch call)</span><span><i style="background:#9c602c"></i>Mitt on the call</span><span><i style="background:#FFFDE5;box-shadow:0 0 0 2px #BF1E2D inset"></i>Where it crossed</span></div>
     <div class="gbo-rp-miss"><div class="gbo-rp-stat"><div class="gbo-rp-lbl">Miss vs called spot</div><div class="v" data-k="miss">-</div></div><div class="gbo-rp-stat"><div class="gbo-rp-lbl">Hit the spot?</div><div class="v" data-k="hit">-</div></div></div>`}
     <div class="gbo-rp-ctx"></div>
     <div class="gbo-rp-note">${HIT(P)?'In the zone = GBO strike zone (17 in wide, 1.5 to 3.5 ft). Chase = swung at a pitch outside it; in-zone take = took a pitch inside it.':"Hit the spot = in the called box or within 6 in (Zone Execution rule). The mitt marks the call; the catcher's actual setup isn't tracked."}</div>
   </div>
  </div>
  <div class="gbo-rp-note">${HIT(P)?"His usual = his rate on that pitch type, on that side of the zone, over every charted game (dash under 5). Velo and release from Rapsodo or SmartPark; exit velo and launch angle show once SmartPark tracks them. The hitter's swing and the delivery are illustrated.":"Release, velo, movement and spin from Rapsodo (SmartPark when Rapsodo didn't read it); ball path fit to those and the plate location. Delivery tempo, poses and the hitter's swing are illustrated."}</div>`;
  const cvs=el.querySelectorAll('canvas'), drawS=Scene(cvs[0]), drawZ=Zone(cvs[1]);
  const $=s=>el.querySelector(s), resEl=$('.gbo-rp-res');
  const reduce=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches;
  let idx=clamp(startIdx,0,list.length-1), playing=!reduce, speed=.5, t0=performance.now(), tPause=reduce?CYCLE-.2:0, view=HIT(P)?'catcher':'pitcher';   // Dec 19 2026, Ryker: hitters see the zone from behind the plate
  const curT=()=>playing?((performance.now()-t0)/1000*speed)%CYCLE:tPause;
  function show(i,user){
    idx=(i+list.length)%list.length; if(user&&onPick) onPick(list[idx].id); const p=list[idx]; prep(P,p); t0=performance.now(); if(!playing) tPause=reduce?CYCLE-.2:0;
    const sameGame=list.every(q=>q.date===list[0].date);
    $('.gbo-rp-cnt').textContent=(p.abn&&sameGame?`AB ${p.abn} · Pitch ${p.abk}`:`Pitch ${p.pa||p.abk||idx+1}`)+(p.b!=null?` (${p.b}-${p.s})`:'')+` · ${idx+1} of ${list.length}`;
    const tiles=[['Velo',num(p.v,1),'mph'],['Release ht',num(p.rh,2),'ft'],['Release side',p.rs==null?null:num(Math.abs(p.rs),2),'ft'],['Extension',num(p.ext,2),'ft'],
      ['IVB',num(p.ivb,1),'in'],['HB',num(p.hb,1),'in'],['Spin',p.spin==null?null:Math.round(p.spin).toLocaleString(),'rpm'],[p.vaa!=null?'VAA':'VAA (calc)',p.vaa!=null?num(p.vaa,1):(p.v!=null?num(p._fl.vaa,1):null),'°']];
    if(HIT(P)&&p.ht){$('.gbo-rp-stats').innerHTML=p.ht.map(([l,v,sub,tone])=>`<div class="gbo-rp-stat"><div class="gbo-rp-lbl">${esc(l)}</div><div class="v" style="${tone==='good'?'color:#8fd18b':tone==='bad'?'color:#e0525e':''}">${esc(v)}</div><div class="gbo-rp-sub">${esc(sub||'')}</div></div>`).join('');}
    else $('.gbo-rp-stats').innerHTML=tiles.map(([l,v,u])=>`<div class="gbo-rp-stat"><div class="gbo-rp-lbl">${l}</div><div class="v">${v==null?'—':esc(v)+`<small>${u}</small>`}</div></div>`).join('');
    const ptEl=$('.gbo-rp-pt'); ptEl.textContent=p.pt||''; ptEl.style.color=p.col||'#FFFDE5';
    $('.gbo-rp-count').textContent=p.b!=null&&p.s!=null?`${p.b}-${p.s} count`:'';
    const tm=p.tm||{}; $('.gbo-rp-tm').textContent=[tm.hold!=null?`Hold ${tm.hold.toFixed(1)} s`:null,
      tm.ttp!=null?`To plate ${tm.ttp.toFixed(2)} s`:(tm.ttr!=null?`To release ${tm.ttr.toFixed(2)} s`:null),
      tm.looks!=null?`${tm.looks} look${tm.looks===1?'':'s'}`:null, tm.leg||null].filter(Boolean).join(' · ');
    if(HIT(P)){$('[data-k=inz]').textContent=p.inz==null?'—':(p.inz?'Yes':'No');$('[data-k=dec]').textContent=p.dec||'—';}
    else{$('[data-k=miss]').innerHTML=p.miss==null?'—':(p.miss<.05?'In the box':`${p.miss}<small>in</small>`);
      $('[data-k=hit]').textContent=p.hit==null?'—':(p.hit?'Yes':'No');}
    const side=p.bh?`${p.bh}HH`:'hitter', who=HIT(P)?(p.pn?`${esc(p.pn)} (${PT(P,p).throws}HP)`:`${PT(P,p).throws}HP`):(p.bn?`${esc(p.bn)} (${side})`:side);
    $('.gbo-rp-ctx').innerHTML=`<b>${esc(p.pt)}</b> · ${p.b!=null?p.b+'-'+p.s+' count':''}${p.inn!=null?' · Inn '+p.inn:''}${p.date?' · '+esc(new Date(p.date+'T12:00').toLocaleDateString('en-US',{month:'short',day:'numeric'})):''}<br>${HIT(P)?'Pitcher: ':'vs '}${who} · <b>${esc(p.rt||p.out||'—')}</b>${p.v==null?'<br>No pitch tracking on this pitch: generic flight for that pitch type.':(p.src==='SmartPark'?'<br>Tracking: SmartPark.':'')}`;
  }
  el.addEventListener('click',e=>{const b=e.target.closest('button');if(!b||!el.contains(b))return;
    if(b.classList.contains('gbo-rp-close')){onClose&&onClose();return;}
    if(b.dataset.a==='play'){if(playing){tPause=curT();playing=false;b.textContent='Play';b.classList.remove('on');}else{t0=performance.now()-tPause*1000/speed;playing=true;b.textContent='Pause';b.classList.add('on');}}
    else if(b.dataset.a==='prev') show(idx-1,true); else if(b.dataset.a==='next') show(idx+1,true);
    else if(b.dataset.s){const tn=curT();speed=+b.dataset.s;t0=performance.now()-tn*1000/speed;tPause=tn;el.querySelectorAll('[data-s]').forEach(x=>x.classList.toggle('on',x===b));}
    else if(b.dataset.v){view=b.dataset.v;el.querySelectorAll('[data-v]').forEach(x=>x.classList.toggle('on',x===b));}
  });
  show(idx);
  (function frame(){
    if(!el.isConnected) return;
    const p=list[idx], t=curT(); drawS(P,p,t); drawZ(P,p,t,view);
    const atPlate=t>=REL_T+p._fl.T, rt=atPlate?(p.rt||RESULT_TXT[p.out]||p.out||''):'';
    if(resEl.textContent!==rt) resEl.textContent=rt;
    requestAnimationFrame(frame);
  })();
}
function readData(id){const s=document.getElementById(id+'-data');if(!s)return null;try{return JSON.parse(s.textContent);}catch(e){return null;}}
function mount(id){
  const el=document.getElementById(id); if(!el||el.dataset.mounted) return; const P=readData(id); if(!P||!P.pitches.length) return;
  el.dataset.mounted='1'; const sid=el.dataset.start, sync=el.dataset.sync; let i=P.pitches.findIndex(p=>String(p.id)===sid);
  build(el,P,P.pitches,i<0?0:i,null,sync?(id=>{if(window.Shiny&&Shiny.setInputValue)Shiny.setInputValue(sync,String(id),{priority:'event'});}):null);
}
function openModal(P,list,i){
  const ov=document.createElement('div');ov.className='gbo-rp-modal';ov.innerHTML='<div class="gbo-rp-modal-in"><div class="gbo-rp"></div></div>';
  document.body.appendChild(ov);const close=()=>{ov.remove();document.removeEventListener('keydown',kd);};
  const kd=e=>{if(e.key==='Escape')close();};document.addEventListener('keydown',kd);
  ov.addEventListener('click',e=>{if(e.target===ov)close();});
  build(ov.querySelector('.gbo-rp'),P,list,i,close);
}
function picker(id){
  const el=document.getElementById(id); if(!el||el.dataset.mounted) return; const P=readData(id); if(!P) return; el.dataset.mounted='1';
  const located=P.pitches.filter(p=>p.ax!=null&&p.az!=null), types=[...new Set(located.map(p=>p.pt))];
  let ft='__all__', missOnly=false, view='pitcher';
  el.innerHTML=`<div class="gbo-rpk-chips"></div><svg viewBox="0 0 440 470" role="img" aria-label="Pitch locations, tap one to replay"></svg>`;
  const chips=el.querySelector('.gbo-rpk-chips'), svg=el.querySelector('svg');
  function shown(){return located.filter(p=>(ft==='__all__'||p.pt===ft)&&(!missOnly||p.hit===false));}
  function render(){
    chips.innerHTML=[['__all__','All pitches'],...types.map(x=>[x,x])].map(([k,l])=>`<button type="button" data-t="${esc(k)}" class="${k===ft?'on':''}">${esc(l)}</button>`).join('')+
      `<button type="button" data-m="1" class="${missOnly?'on':''}">Missed spot only</button><button type="button" data-v="1">View: ${view==='pitcher'?'pitcher':'catcher'}</button>`;
    const sc=78,ox=220,oz=430,f=view==='pitcher'?-1:1,X=x=>ox+f*x*sc,Z=z=>oz-z*sc,list=shown();
    let h=`<rect x="${Math.min(X(-ZHW),X(ZHW))}" y="${Z(ZT)}" width="${2*ZHW*sc}" height="${(ZT-ZB)*sc}" fill="none" stroke="#a8a294" stroke-width="2"/>`;
    for(let i=1;i<3;i++){const gx=X(-ZHW+i*2*ZHW/3),gz=Z(ZB+i*(ZT-ZB)/3);h+=`<line x1="${gx}" y1="${Z(ZT)}" x2="${gx}" y2="${Z(ZB)}" stroke="#4a4540"/><line x1="${X(-ZHW)}" y1="${gz}" x2="${X(ZHW)}" y2="${gz}" stroke="#4a4540"/>`;}
    h+=view==='pitcher'   // plate point faces the catcher: up the screen from the pitcher's side, down from the catcher's
      ?`<path d="M${X(-ZHW)} ${oz+22} L${X(ZHW)} ${oz+22} L${X(ZHW)} ${oz+16} L${X(0)} ${oz+10} L${X(-ZHW)} ${oz+16}Z" fill="#3a3633"/>`
      :`<path d="M${X(-ZHW)} ${oz+10} L${X(ZHW)} ${oz+10} L${X(ZHW)} ${oz+16} L${X(0)} ${oz+22} L${X(-ZHW)} ${oz+16}Z" fill="#3a3633"/>`;
    h+=`<text x="12" y="${oz+30}" fill="#6b645d" font-size="11">${view==='pitcher'?'1B side':'3B side'}</text><text x="428" y="${oz+30}" fill="#6b645d" font-size="11" text-anchor="end">${view==='pitcher'?'3B side':'1B side'}</text>`;
    list.forEach((p,i)=>{const x=clamp(X(p.ax),6,434),z=clamp(Z(p.az),6,454);
      h+=`<circle class="dot" data-i="${i}" cx="${x.toFixed(1)}" cy="${z.toFixed(1)}" r="8" fill="${esc(p.col||'#ccc')}" fill-opacity=".85" stroke="${p.hit===false?'#FFFDE5':'#141312'}" stroke-width="${p.hit===false?1.6:1}"><title>${esc(p.pt)} · ${p.b!=null?p.b+'-'+p.s:''} · ${esc(p.out||'')}</title></circle>`;});
    h+=`<text x="220" y="18" fill="#a8a294" font-size="12" text-anchor="middle">${list.length} pitch${list.length===1?'':'es'} · tap one to replay</text>`;
    svg.innerHTML=h; svg._list=list;
  }
  el.addEventListener('click',e=>{const b=e.target.closest('button');
    if(b){if(b.dataset.t!=null)ft=b.dataset.t;else if(b.dataset.m)missOnly=!missOnly;else if(b.dataset.v)view=view==='pitcher'?'catcher':'pitcher';render();return;}
    const d=e.target.closest('circle.dot');if(d){openModal(P,svg._list,+d.dataset.i);}});
  render();
}
window.gboReplay={mount,picker};
})();
"""
