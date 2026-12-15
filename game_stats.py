"""
GBO — shared game-stats computation, used by both Analytics (coach-
facing) and My Stats (player-facing), so the logic lives in one place
rather than being duplicated and risking drift between the two.

Correctly attributes both sides of an intrasquad game to real player
profiles: a player's batting line includes pitches where they were
our_player_id while batting AND pitches where they were
opponent_our_player_id while the other side batted (intrasquad only)
-- easy to miss if only querying our_player_id, which is exactly the
gap flagged when intrasquad support was built.

compute_pitch_type_breakdown() below is the Whiff%/SwStr%/CSW%/Chase%/
Putaway%/GB-FB-LD%/contact-quality-allowed rate-stat rollup per pitch
type -- the same shape
as the per-pitch-type breakdown table in Ryker's own game-tracking
spreadsheet. Built entirely from GamePitch fields pages/game_tracking.py
already captures; no new data entry required. A handful of columns from
that spreadsheet are deliberately NOT reproduced here because their
definition isn't unambiguous from the raw data alone -- see that
function's docstring.
"""

from sqlalchemy.orm import joinedload, contains_eager
from models import GamePitch, Game, GameForcedHalfInningEnd, GameRunnerEvent, Player, OpponentPlayer, GamePitchingOfficial
from plate_discipline import SWING_OUTCOMES, WHIFF_OUTCOMES, swstr_pct
from strike_zone import is_in_zone, classify_attack_zone, pitch_hit_spot, zone_whiff_counts
from field_location import classify_spray_direction
from gbo_cache import cached
from run_scorers import rbi_on_play, running_line_for, sb_cs_allowed_for
from batted_ball import is_hard_hit, is_barrel  # Dec 14 2026: SmartPark-aware contact grading


def get_batting_pitches(session, player_id, season_id=None, game_id=None):
    """Every pitch where this player was the one batting -- our side,
    or (intrasquad only) the opponent side. game_id narrows to a single
    game (for the single-game report); season_id narrows to a season
    (for the season-aggregate Analytics/My Stats views). The two are
    independent filters -- pass whichever one is relevant, or neither
    for all-time."""
    query = (
        session.query(GamePitch)
        .join(Game, GamePitch.game_id == Game.game_id)
        # contains_eager(game): Zone Whiff % needs the game date to pick
        # the season's location source (strike_zone.zone_whiff_location)
        # -- reuses the join above, no extra query; date only (egress).
        .options(joinedload(GamePitch.pitch_type),
                 contains_eager(GamePitch.game).load_only(Game.game_id, Game.game_date))
        .filter(
            ((GamePitch.is_our_team_batting.is_(True)) & (GamePitch.our_player_id == player_id))
            | ((GamePitch.is_our_team_batting.is_(False)) & (GamePitch.opponent_our_player_id == player_id))
        )
    )
    if season_id is not None:
        query = query.filter(Game.season_id == season_id)
    if game_id is not None:
        query = query.filter(GamePitch.game_id == game_id)
    return query.all()


def get_pitching_pitches(session, player_id, season_id=None, game_id=None):
    """Every pitch where this player was the one pitching -- our side,
    or (intrasquad only) the opponent side. game_id/season_id: see
    get_batting_pitches' docstring, same convention."""
    query = (
        session.query(GamePitch)
        .join(Game, GamePitch.game_id == Game.game_id)
        # contains_eager(game): Zone Whiff % needs the game date to pick
        # the season's location source (strike_zone.zone_whiff_location)
        # -- reuses the join above, no extra query; date only (egress).
        .options(joinedload(GamePitch.pitch_type),
                 contains_eager(GamePitch.game).load_only(Game.game_id, Game.game_date))
        .filter(
            ((GamePitch.is_our_team_batting.is_(False)) & (GamePitch.our_player_id == player_id))
            | ((GamePitch.is_our_team_batting.is_(True)) & (GamePitch.opponent_our_player_id == player_id))
        )
    )
    if season_id is not None:
        query = query.filter(Game.season_id == season_id)
    if game_id is not None:
        query = query.filter(GamePitch.game_id == game_id)
    return query.all()


@cached("hand_roster", {"players", "opponent_players"})
def _hand_roster(session):
    """({player_id: Player}, {opponent_player_id: OpponentPlayer}) for the
    whole roster + every opponent, cached (gbo_cache) -- only .throws /
    .bats are read off them. Oct 2026: saves two lookups per chart."""
    return ({p.player_id: p for p in session.query(Player).all()},
            {o.opponent_player_id: o for o in session.query(OpponentPlayer).all()})


def get_pitcher_hands(session, pitches):
    """{game_pitch_id: 'R'/'L'/None} for every pitch in `pitches' --
    the real PITCHER's hand, looked up fresh from the pitcher's own
    roster Player.throws (or OpponentPlayer.throws for a real,
    identified external-opponent pitcher) -- same "derive fresh from
    the roster, don't trust the stored column blindly" approach
    get_batter_hands below already uses for the batter side, and for
    the same reason: GamePitch.opponent_hand's meaning flips with
    is_our_team_batting (it's the batter's hand when we're pitching,
    the pitcher's hand when we're batting -- see that column's own
    comment on models.GamePitch), so a raw, un-derived read is only
    ever right for half the rows.

    pitcher_id resolution: our_player_id is the pitcher whenever
    is_our_team_batting is False (our own guy pitching); when it's
    True, the pitcher is the "other side", which for an intrasquad
    game is really one of our own roster players too, held in
    opponent_our_player_id (same convention get_batter_hands uses for
    the batter side, just the opposite is_our_team_batting branch).
    Falls back to opponent_player_id -> OpponentPlayer.throws for a
    real external-opponent pitcher with a roster entry, and finally to
    the pitch's own recorded opponent_hand -- valid as a pitcher-hand
    fallback ONLY when is_our_team_batting is True, per that column's
    context-dependent meaning above; a hand-only opponent pitcher (no
    roster row at all) has nothing else to go on.

    Added Sept 2026 alongside get_batter_hands' switch-hitter fix
    (Ryker: "make sure switch hitters are hitting left handed against
    right handed pitchers and right handed against left handed
    pitchers") -- this is what resolves the OPPOSING pitcher's hand a
    switch-hitting batter needs to pick a side against."""
    our_ids = {p.our_player_id for p in pitches if p.our_player_id is not None}
    our_ids |= {p.opponent_our_player_id for p in pitches if p.opponent_our_player_id is not None}
    opp_ids = {p.opponent_player_id for p in pitches if p.opponent_player_id is not None}
    roster, opp_roster = _hand_roster(session)
    our_players = {i: roster[i] for i in our_ids if i in roster}
    opp_players = {i: opp_roster[i] for i in opp_ids if i in opp_roster}

    hands = {}
    for p in pitches:
        pitcher_id = p.opponent_our_player_id if p.is_our_team_batting else p.our_player_id
        hand = None
        if pitcher_id is not None:
            player = our_players.get(pitcher_id)
            if player is not None and player.throws in ("R", "L"):
                hand = player.throws
        if hand is None and p.opponent_player_id is not None:
            opp = opp_players.get(p.opponent_player_id)
            if opp is not None and opp.throws in ("R", "L"):
                hand = opp.throws
        if hand is None and p.is_our_team_batting and p.opponent_hand in ("R", "L"):
            hand = p.opponent_hand
        hands[p.game_pitch_id] = hand
    return hands


def get_batter_hands(session, pitches):
    """{game_pitch_id: 'R'/'L'/None} for every pitch in `pitches` --
    the real BATTER's hand for hand-based splits (vs LHH/vs RHH),
    looked up fresh from the batter's own roster Player.bats (or
    OpponentPlayer.bats for a real, identified external-opponent
    batter), never from the stored GamePitch.opponent_hand.

    Why not just read opponent_hand: for a three-squad intrasquad
    pitch specifically, opponent_hand is NOT the batter's hand at all
    -- it's the PITCHER's own throwing hand, because
    who_is_up_three_squad_batter_and_pitcher's live-tracking panel
    (game_tracking.py) never showed a separate batter-hand control,
    only "Pitcher's throwing hand" (removed entirely as of this fix --
    that's now looked up the same way, from Player.throws, rather than
    picked live at all). So a pitcher's whole outing -- which naturally
    has one constant throwing hand -- silently made every hitter he
    faced look like they shared that same hand (Ryker, Sept 2026:
    "Gavin Derr...only faced left handed hitters" / "Webb Fern only
    faced right handed hitters" -- both were seeing each pitcher's OWN
    hand, never their hitters'). Deriving batter hand fresh from the
    roster here, instead of trusting anything stored on the pitch
    itself, also means every already-recorded three-squad pitch
    self-corrects automatically the moment this renders -- no backfill
    script needed, unlike the stale-default problem
    backfill_opponent_hand.py fixes for real external-opponent games.

    batter_id resolution mirrors _three_squad_batter_id in
    game_tracking.py (our_player_id holds the batter when
    is_our_team_batting is True, opponent_our_player_id when it's
    False) -- the same convention regardless of two-squad or
    three-squad intrasquad, and it degrades correctly for a real
    external opponent too (opponent_our_player_id is simply always
    None there, so batter_id resolution lands on opponent_player_id
    below instead).

    Switch hitters (bats == 'S', Sept 2026, Ryker: "make sure switch
    hitters are hitting left handed against right handed pitchers and
    right handed against left handed pitchers") resolve to the
    opposite of the OPPOSING PITCHER's hand for this specific pitch
    (get_pitcher_hands above) -- not a fixed side, since which way a
    switch hitter actually bats depends entirely on who's on the
    mound, pitch by pitch, and can differ start to start or even
    outing to outing against different arms. This self-corrects every
    already-recorded pitch the same way the three-squad fix above
    does -- no backfill needed, since nothing about a switch hitter's
    hand was ever stored as ground truth to begin with (Player.bats
    has always just said 'S'; only the opposing pitcher's hand, looked
    up fresh here, decides the side). A switch hitter facing a pitcher
    whose hand can't be resolved either, or any batter with no
    roster/opponent row on file at all, falls back to the pitch's own
    recorded opponent_hand -- same "can't know which side without more
    game context" reasoning backfill_opponent_hand.py already uses."""
    our_ids = {p.our_player_id for p in pitches if p.is_our_team_batting and p.our_player_id is not None}
    our_ids |= {p.opponent_our_player_id for p in pitches if not p.is_our_team_batting and p.opponent_our_player_id is not None}
    opp_ids = {p.opponent_player_id for p in pitches if p.opponent_player_id is not None}
    roster, opp_roster = _hand_roster(session)
    our_players = {i: roster[i] for i in our_ids if i in roster}
    opp_players = {i: opp_roster[i] for i in opp_ids if i in opp_roster}

    switch_pitches = []
    raw_bats_by_id = {}
    hands = {}
    for p in pitches:
        batter_id = p.our_player_id if p.is_our_team_batting else p.opponent_our_player_id
        raw_bats = None
        if batter_id is not None:
            player = our_players.get(batter_id)
            if player is not None:
                raw_bats = player.bats
        # Oct 2026: when WE bat, opponent_player_id now holds THEIR PITCHER
        # (Advance Scouting's "Their pitcher" picker) -- never read his
        # bats as the batter's.
        if raw_bats is None and p.opponent_player_id is not None and not p.is_our_team_batting:
            opp = opp_players.get(p.opponent_player_id)
            if opp is not None:
                raw_bats = opp.bats
        raw_bats_by_id[p.game_pitch_id] = raw_bats
        if raw_bats in ("R", "L"):
            hands[p.game_pitch_id] = raw_bats
        elif raw_bats == "S":
            switch_pitches.append(p)
        else:
            hands[p.game_pitch_id] = None

    if switch_pitches:
        pitcher_hands = get_pitcher_hands(session, switch_pitches)
        for p in switch_pitches:
            pitcher_hand = pitcher_hands.get(p.game_pitch_id)
            if pitcher_hand == "R":
                hands[p.game_pitch_id] = "L"
            elif pitcher_hand == "L":
                hands[p.game_pitch_id] = "R"
            else:
                hands[p.game_pitch_id] = None

    # Last-resort fallback to the stored opponent_hand -- ONLY on rows
    # where that column actually means the batter's hand
    # (is_our_team_batting False). On is_our_team_batting True rows it
    # holds the PITCHER's hand (see get_pitcher_hands' docstring), so
    # falling back to it there would label the batter with the pitcher's
    # throwing hand (Oct 2026 fix -- e.g. a hitter with no Player.bats on
    # file facing a RHP was being counted as a RHH).
    for p in pitches:
        if hands[p.game_pitch_id] is None and not p.is_our_team_batting and p.opponent_hand in ("R", "L"):
            hands[p.game_pitch_id] = p.opponent_hand
    return hands


def get_forced_half_inning_end_runs(session, player_id, season_id=None, game_id=None):
    """Total runs charged to this player via the "End half-inning
    early" control (GameForcedHalfInningEnd -- see models.py's
    docstring and game_tracking.py's compute_current_state()/
    replay_game()) -- runners left on base when an intrasquad
    half-inning is force-ended for a pitch count, swept home and
    charged as earned runs (Ryker, Sept 2026: "if there are runners on
    base when the half innings ends those runs score and count towards
    era"). These runs never land on any GamePitch row (the half-inning
    ended before another pitch/PA-ending play could record them there),
    so compute_pitching_line() can't see them just from a pitches list
    -- callers that want an accurate ERA/Runs Allowed pass this total
    in as compute_pitching_line(pitches, extra_earned_runs=...).
    game_id/season_id: see get_batting_pitches' docstring, same
    convention -- intrasquad-only feature, so credited_player_id is
    always one of our own roster Players, never an OpponentPlayer."""
    query = session.query(GameForcedHalfInningEnd).filter(
        GameForcedHalfInningEnd.credited_player_id == player_id
    )
    if season_id is not None or game_id is not None:
        query = query.join(Game, GameForcedHalfInningEnd.game_id == Game.game_id)
        if season_id is not None:
            query = query.filter(Game.season_id == season_id)
        if game_id is not None:
            query = query.filter(GameForcedHalfInningEnd.game_id == game_id)
    return sum(row.runs_scored or 0 for row in query.all())


def get_runner_event_outs(session, player_id, season_id=None, game_id=None):
    """Total outs recorded via GameRunnerEvent (Picked Off / Caught
    Stealing -- see RUNNER_EVENT_OUT_TYPES in game_tracking.py) while
    this player was pitching. These outs never land on any GamePitch
    row's outs_after/outs_before delta -- they happen BETWEEN pitches,
    folded into the next pitch's inherited outs_before instead (see
    compute_current_state's apply_runner_events), so _innings_pitched
    below (which only sums deltas on PA-ending pitches) silently misses
    them entirely (Ryker, Sept 2026: a pickoff during Webb Fern's
    outing didn't count toward his IP). Callers that want an accurate
    IP/ERA/WHIP pass this total in as compute_pitching_line(pitches,
    extra_outs=...), same convention as
    get_forced_half_inning_end_runs()/extra_earned_runs above.

    Which pitcher gets credit: whoever was pitching on the anchor pitch
    (pitch_sequence_after) -- the same "our_player_id if not
    is_our_team_batting else opponent_our_player_id" convention
    get_pitching_pitches' own filter above uses to resolve the current
    pitcher from a GamePitch row. A runner event anchored at
    pitch_sequence_after=0 (before this game's first pitch) has no
    anchor pitch and credits nobody -- there's no pitcher on record yet
    for that PA. game_id/season_id: see get_batting_pitches' docstring,
    same convention."""
    query = (
        session.query(GameRunnerEvent, GamePitch)
        .join(Game, GameRunnerEvent.game_id == Game.game_id)
        .outerjoin(
            GamePitch,
            (GamePitch.game_id == GameRunnerEvent.game_id)
            & (GamePitch.pitch_sequence == GameRunnerEvent.pitch_sequence_after),
        )
        .filter(GameRunnerEvent.is_out.is_(True))
    )
    if season_id is not None:
        query = query.filter(Game.season_id == season_id)
    if game_id is not None:
        query = query.filter(GameRunnerEvent.game_id == game_id)
    total = 0
    for ev, anchor_pitch in query.all():
        if anchor_pitch is None:
            continue
        pitcher_id = (
            anchor_pitch.our_player_id if not anchor_pitch.is_our_team_batting
            else anchor_pitch.opponent_our_player_id
        )
        if pitcher_id == player_id:
            total += 1
    return total


# ---------------------------------------------------------------------------
# Run charging -- Oct 2026 stat audit (Ryker approved). One replay of each
# game decides which pitcher every run belongs to, the way an official
# scorer would:
#   - runs on a PA-ending play (runs_scored_on_play; unearned_runs_on_play
#     marks how many of them were unearned)
#   - runs that score on a runner event (to_base 4): wild pitch, steal of
#     home, balk, defensive indifference = EARNED; passed ball, throwing
#     error = UNEARNED. These used to be charged to nobody.
#   - runners swept home by "End half-inning early" (GameForcedHalfInningEnd)
#     -> its credited pitcher, earned (Ryker, Sept 2026)
#   - INHERITED RUNNERS: a runner is charged to the pitcher who put him on
#     base, not whoever is pitching when he scores. Runners are tracked by
#     base from bases_before/bases_after; lead runners score first; on a
#     fielder's choice the batter takes the place (and the charge) of the
#     runner who was put out, as the scoring rules say.
#   - pickoff / caught-stealing outs -> the pitcher on the mound (IP).
#   - OFFICIAL LINES (Dec 2026): if game_pitching_official has a row for a
#     pitcher/game, its R and ER replace the replay's (box score is final).
# ---------------------------------------------------------------------------
EARNED_RUNNER_EVENTS = {"Wild Pitch", "Stolen Base", "Balk", "Defensive Indifference", "Advanced on Throw"}
REACH_OUTCOMES = {"1B", "2B", "3B", "BB", "IBB", "HBP", "E", "FC"}


def _pitcher_of(p):
    return p.opponent_our_player_id if p.is_our_team_batting else p.our_player_id


def _bases_set(bases):
    b = bases or "000"
    return {i + 1 for i, ch in enumerate(b[:3]) if ch == "1"}


def game_run_charges(session, game_ids):
    """{(game_id, pitcher_id): {"runs", "er", "outs", "own_runs", "own_er"}} --
    runs/er charged to each pitcher by the replay above, the extra outs he
    got from runner events, and the runs/er sitting on his own pitches
    (so callers can turn the charge into an adjustment)."""
    from collections import defaultdict
    game_ids = list(game_ids)
    out = defaultdict(lambda: {"runs": 0, "er": 0, "outs": 0, "own_runs": 0, "own_er": 0})
    if not game_ids:
        return out
    pitches = (session.query(GamePitch).filter(GamePitch.game_id.in_(game_ids))
               .order_by(GamePitch.game_id, GamePitch.pitch_sequence).all())
    events = session.query(GameRunnerEvent).filter(GameRunnerEvent.game_id.in_(game_ids)).all()
    forced = session.query(GameForcedHalfInningEnd).filter(GameForcedHalfInningEnd.game_id.in_(game_ids)).all()
    ev_after = defaultdict(list)
    for e in events:
        ev_after[(e.game_id, e.pitch_sequence_after)].append(e)
    for k in ev_after:
        ev_after[k].sort(key=lambda e: (e.created_at or 0, e.runner_event_id or 0))
    for f in forced:
        out[(f.game_id, f.credited_player_id)]["runs"] += f.runs_scored or 0
        out[(f.game_id, f.credited_player_id)]["er"] += f.runs_scored or 0

    def charge(gid, pid, earned):
        if pid is None:
            return
        out[(gid, pid)]["runs"] += 1
        if earned:
            out[(gid, pid)]["er"] += 1

    by_game = defaultdict(list)
    for p in pitches:
        by_game[p.game_id].append(p)
    for gid, ps in by_game.items():
        runners = {}          # base -> responsible pitcher id
        half = None
        for p in ps:
            key = (p.inning, bool(p.is_our_team_batting), p.batting_squad)
            if key != half:
                runners, half = {}, key
            pid = _pitcher_of(p)
            # what the scorer recorded on this pitch, for the adjustment math
            rs = p.runs_scored_on_play or 0
            ue = min(p.unearned_runs_on_play or 0, rs)
            if pid is not None:
                out[(gid, pid)]["own_runs"] += rs
                out[(gid, pid)]["own_er"] += rs - ue
            # make sure the runners we track match who's actually on base now
            on_before = _bases_set(p.bases_before)
            for b in list(runners):
                if b not in on_before:
                    runners.pop(b)
            for b in on_before:
                runners.setdefault(b, pid)
            if p.ends_plate_appearance and p.ab_outcome not in (None, "No Result"):
                lead_first = [runners[b] for b in sorted(runners, reverse=True)]
                scored = lead_first[:rs]
                remaining = lead_first[rs:]
                extra_scorers = rs - len(scored)          # the batter (HR) and anyone we lost track of
                charges = scored + [pid] * extra_scorers
                for i, who in enumerate(charges):
                    charge(gid, who, earned=i < len(charges) - ue)
                new_on = sorted(_bases_set(p.bases_after), reverse=True)
                if p.outs_after is not None and p.outs_after >= 3:
                    new_on = []
                carry = remaining + ([pid] if p.ab_outcome in REACH_OUTCOMES else [])
                # more runners than bases now -> someone was put out; on a fielder's
                # choice the batter keeps the earlier pitcher's charge (drop the newest)
                carry = carry[:len(new_on)] if len(carry) >= len(new_on) else carry + [pid] * (len(new_on) - len(carry))
                runners = dict(zip(new_on, carry))
            for e in ev_after.get((gid, p.pitch_sequence), []):
                who = runners.pop(e.from_base, None) if e.from_base else None
                if who is None and runners:
                    who = runners.pop(max(runners))
                if e.is_out:
                    if pid is not None:
                        out[(gid, pid)]["outs"] += 1
                elif e.to_base == 4:
                    charge(gid, who if who is not None else pid, earned=e.event_type in EARNED_RUNNER_EVENTS)
                elif e.to_base in (1, 2, 3):
                    runners[e.to_base] = who if who is not None else pid
    # Dec 2026: an official box-score line wins over the replay for that
    # pitcher/game (R and ER exactly as the school scored them).
    for o in session.query(GamePitchingOfficial).filter(GamePitchingOfficial.game_id.in_(game_ids)).all():
        c = out[(o.game_id, o.player_id)]
        c["runs"], c["er"] = o.runs, o.earned_runs
    return out


OFFICIAL_COUNT_FIELDS = ("h", "bb", "so", "hbp", "ibb", "ab", "bf", "np", "wp", "bk", "hr")


def official_only_line(session, pairs):
    """Dec 2026 (Ryker: season totals must match the school's stats, "pull all
    stats from game just won't have pitch data"): totals from official
    box-score lines (game_pitching_official) for games a pitcher worked that
    have NO charted pitches in GBO (e.g. spring 2026's Washburn series and
    MIAA tournament). Only for multi-game views: for each pitcher in `pairs`
    ({(game_id, pitcher_id)}), official-only games in the same season(s) and
    inside the date span of the games shown. Returns {"runs", "er", "outs",
    "games", h/bb/so/... from OFFICIAL_COUNT_FIELDS} (blank fields count 0)."""
    tot = {"runs": 0, "er": 0, "outs": 0, "games": 0, **{f: 0 for f in OFFICIAL_COUNT_FIELDS}}
    game_ids = {g for g, _p in pairs}
    if len(game_ids) < 2:
        return tot
    games = session.query(Game.game_id, Game.season_id, Game.game_date).filter(Game.game_id.in_(game_ids)).all()
    seasons = {sid for _g, sid, _d in games if sid is not None}
    if not seasons:
        return tot
    d0, d1 = min(d for _g, _s, d in games), max(d for _g, _s, d in games)
    pids = {pid for _g, pid in pairs if pid is not None}
    rows = (session.query(GamePitchingOfficial)
            .join(Game, Game.game_id == GamePitchingOfficial.game_id)
            .filter(GamePitchingOfficial.player_id.in_(pids), Game.season_id.in_(seasons),
                    Game.game_date >= d0, Game.game_date <= d1)
            .all()) if pids else []
    for o in rows:
        if (o.game_id, o.player_id) in pairs:
            continue
        if session.query(GamePitch.game_pitch_id).filter(GamePitch.game_id == o.game_id).first() is not None:
            continue        # a charted game he isn't part of in this view (e.g. a filter) -- leave it out
        tot["runs"] += o.runs; tot["er"] += o.earned_runs; tot["outs"] += o.ip_outs or 0; tot["games"] += 1
        for f in OFFICIAL_COUNT_FIELDS:
            tot[f] += getattr(o, f) or 0
    return tot


def official_only_extras(session, pairs):
    """(runs, earned_runs, outs) part of official_only_line()."""
    t = official_only_line(session, pairs)
    return t["runs"], t["er"], t["outs"]


def _add_official_counts(line, t):
    """Fold official-only games' counting stats into a pitching line and
    recompute the rates built from them. IP / R / ER are already in `line`
    (they came in through the extras). HR is only added where the box
    score gave it."""
    if not t.get("games"):
        return line
    ip = line.get("IP (decimal)") or 0
    line["Batters Faced"] = (line.get("Batters Faced") or 0) + t["bf"]
    line["Pitches"] = (line.get("Pitches") or 0) + t["np"]
    line["K"] = (line.get("K") or 0) + t["so"]
    line["BB"] = (line.get("BB") or 0) + t["bb"]
    line["HBP"] = (line.get("HBP") or 0) + t["hbp"]
    line["H Allowed"] = line["Hits"] = (line.get("H Allowed") or 0) + t["h"]
    line["HR Allowed"] = (line.get("HR Allowed") or 0) + t["hr"]
    line["AB"] = (line.get("AB") or 0) + t["ab"]
    bf, k, bb, hbp, h, hr = line["Batters Faced"], line["K"], line["BB"], line["HBP"], line["H Allowed"], line["HR Allowed"]
    ibb = line.get("IBB") or 0
    line["K %"] = _rate(k, bf)
    line["K/9"] = round(k * 9 / ip, 2) if ip else None
    line["BB/9"] = round(bb * 9 / ip, 2) if ip else None
    line["HR/9"] = round(hr * 9 / ip, 2) if ip else None
    line["K/BB"] = round(k / bb, 2) if bb else None
    line["WHIP"] = round((bb + ibb + h) / ip, 2) if ip else None
    line["OBA (opponent AVG)"] = round(h / line["AB"], 3) if line["AB"] else None
    line["FIP"] = round((13 * hr + 3 * (bb + hbp) - 2 * k) / ip + FIP_CONSTANT, 2) if ip else None
    line["Pitches/BF"] = round(line["Pitches"] / bf, 2) if bf else None
    line["Official-only games"] = t["games"]
    return line


def get_pitching_extras_for_pitches(session, player_id, pitches):
    """(extra_earned_runs, extra_outs, extra_unearned_runs) for
    compute_pitching_line(), for exactly the games present in `pitches`:
    the difference between what game_run_charges() charges this pitcher
    and what's on his own pitches (runner-event runs, forced-end runs,
    inherited runners moved to/from him), plus pickoff/caught-stealing
    outs. Values can be negative (a reliever whose inherited runners
    scored gets those runs taken back off him).

    Oct 2026: every page now uses this one path, so a pitcher's IP / runs /
    ERA match everywhere."""
    game_ids = {p.game_id for p in pitches if getattr(p, "game_id", None) is not None}
    if not game_ids:
        return 0, 0, 0
    charges = game_run_charges(session, game_ids)
    runs = er = own_runs = own_er = outs = 0
    for gid in game_ids:
        c = charges.get((gid, player_id))
        if not c:
            continue
        runs += c["runs"]; er += c["er"]; own_runs += c["own_runs"]; own_er += c["own_er"]
        outs += c["outs"]
    extra_er = er - own_er
    extra_unearned = (runs - er) - (own_runs - own_er)
    o_r, o_er, o_outs = official_only_extras(session, {(g, player_id) for g in game_ids})
    return extra_er + o_er, outs + o_outs, extra_unearned + (o_r - o_er)


def extras_for_pitch_set(session, pitches):
    """Same adjustment as get_pitching_extras_for_pitches, for ANY set of
    pitches -- one pitcher, a staff, a team pool -- summed over every
    (game, pitcher) pair present. Returns (extra_earned, extra_outs,
    extra_unearned)."""
    pairs = {(p.game_id, _pitcher_of(p)) for p in pitches if getattr(p, "game_id", None) is not None}
    if not pairs:
        return 0, 0, 0
    charges = game_run_charges(session, {g for g, _pid in pairs})
    runs = er = own_runs = own_er = outs = 0
    for pair in pairs:
        c = charges.get(pair)
        if c:
            runs += c["runs"]; er += c["er"]; own_runs += c["own_runs"]; own_er += c["own_er"]; outs += c["outs"]
    o_r, o_er, o_outs = official_only_extras(session, pairs)
    return er - own_er + o_er, outs + o_outs, (runs - er) - (own_runs - own_er) + (o_r - o_er)


def pitching_line_for(session, player_id, pitches):
    """compute_pitching_line() with every run/out adjustment applied -- the one
    call every page should use for a pitcher's real line. Nov 2026: also
    "SB Allowed" / "CS Allowed" (runner events right after his pitches)."""
    xer, xouts, xue = get_pitching_extras_for_pitches(session, player_id, pitches)
    line = compute_pitching_line(pitches, extra_earned_runs=xer, extra_outs=xouts, extra_unearned_runs=xue)
    line["SB Allowed"], line["CS Allowed"] = sb_cs_allowed_for(session, pitches)
    game_ids = {p.game_id for p in pitches if getattr(p, "game_id", None) is not None}
    _add_official_counts(line, official_only_line(session, {(g, player_id) for g in game_ids}))
    return line


def batting_line_for(session, player_id, pitches):
    """compute_batting_line() plus R / SB / CS (Nov 2026), which need the
    runner events and the who-scored walk (run_scorers.py), not just this
    hitter's pitches. RBI is already in compute_batting_line."""
    line = compute_batting_line(pitches)
    extra = running_line_for(session, player_id, pitches)
    line["R"], line["SB"], line["CS"] = extra["R"], extra["SB"], extra["CS"]
    return line


def get_pitches_thrown_to_opponent_batter(session, opponent_player_id, season_id=None, game_id=None):
    """Every pitch WE threw to this specific opposing batter -- an
    OpponentPlayer (a real external team's roster entry), not one of
    our own Players, so this is a separate lookup from
    get_batting_pitches/get_pitching_pitches above (both of which are
    keyed on our own player_id). This is the data source for Game
    Tracking's opponent-scouting / pitch-calling card ("what should we
    throw this hitter?") -- from OUR pitching perspective, so the
    result plugs straight into compute_pitching_line()/
    compute_pitch_type_breakdown() unchanged (both are generic over any
    list of GamePitch rows we threw, regardless of whose stat line
    they're being aggregated for).

    Only pitches where the coach explicitly identified the batter from
    the opponent's roster (game_tracking.py's opp_roster_player_select,
    rather than leaving it "-- Not on roster / unknown --") carry a
    GamePitch.opponent_player_id and so are attributable this way --
    an opponent with no roster on file, or at-bats logged without
    picking a specific name, simply won't show up here."""
    query = (
        session.query(GamePitch)
        .join(Game, GamePitch.game_id == Game.game_id)
        # contains_eager(game): Zone Whiff % needs the game date to pick
        # the season's location source (strike_zone.zone_whiff_location)
        # -- reuses the join above, no extra query; date only (egress).
        .options(joinedload(GamePitch.pitch_type),
                 contains_eager(GamePitch.game).load_only(Game.game_id, Game.game_date))
        .filter(GamePitch.is_our_team_batting.is_(False), GamePitch.opponent_player_id == opponent_player_id)
    )
    if season_id is not None:
        query = query.filter(Game.season_id == season_id)
    if game_id is not None:
        query = query.filter(GamePitch.game_id == game_id)
    return query.all()


HIT_OUTCOMES = {"1B", "2B", "3B", "HR"}
NON_AB_OUTCOMES = {"BB", "IBB", "HBP", "Sac Bunt", "Sac Fly"}  # IBB: Oct 2026, own stat
# Both count as a strikeout for every stat below -- "K (Looking)" is a
# separate AB_OUTCOMES value (game_tracking.py) purely so a strikeout
# looking shows as its own result on the sheet; it's still a K for
# every aggregate (K count, AB count, leadoff-out, putaway pitch, etc.).
# "K - Reached on Dropped 3rd" (Oct 2026): still a K and an AB, but no out.
DROPPED_K_OUTCOME = "K - Reached on Dropped 3rd"
K_OUTCOMES = ("K", "K (Looking)", DROPPED_K_OUTCOME)

# Quality At-Bat (QAB) -- Ryker, Sept 2026: pointed at Brian Cain's
# published QAB definition (briancain.com/blog/quality-at-bats-
# defined.html) as the standard to use. Of Cain's nine criteria, seven
# are derivable from GBO's own tracked fields (see _is_quality_at_bat's
# docstring for exactly which, and which two GBO has no data for and
# why). HARD_HIT_CONTACT_QUALITIES reuses compute_batted_ball_profile's
# own "Hard Contact %" definition (Barreled/Squared Up + Solid) rather
# than a second, independently-tuned set.
HARD_HIT_CONTACT_QUALITIES = {"Barreled/Squared Up", "Solid"}
QAB_MIN_PITCHES = 8  # Cain criterion 8: "working an at-bat of 8+ pitches"
QAB_PITCHES_FROM_0_2 = 4  # Cain criterion 9: "seeing 4+ pitches after falling behind 0-2"


def _has_risp(first_pitch_of_pa):
    """Runner in scoring position (2nd or 3rd) at the START of this PA
    -- same convention as _is_leadoff_pa: the situation is read off the
    PA's first pitch, not re-checked pitch-by-pitch, since a mid-PA
    stolen base changing the situation is rare and "RISP AVG" is
    conventionally credited based on the state when the PA began."""
    bases = first_pitch_of_pa.bases_before or "000"
    return len(bases) == 3 and (bases[1] == "1" or bases[2] == "1")


def _reached_two_strikes(pa):
    return any(p.strikes_before == 2 for p in pa)


def _count_state(balls, strikes):
    """Hitter-Ahead / Even / Pitcher-Ahead, from a single (balls,
    strikes) snapshot -- used on the count AT THE END OF THE PA (the
    last pitch's balls_before/strikes_before, i.e. the count the PA's
    outcome actually happened at), same "read off one snapshot, not
    re-checked pitch by pitch" convention _has_risp/_reached_two_strikes
    above already use. None if either half of the count isn't on
    file."""
    if balls is None or strikes is None:
        return None
    if balls > strikes:
        return "Ahead"
    if balls < strikes:
        return "Behind"
    return "Even"


def _is_quality_at_bat(pa):
    """Automatic Quality At-Bat (QAB) detection, per Brian Cain's
    published nine-criteria definition (Ryker, Sept 2026, linking
    briancain.com/blog/quality-at-bats-defined.html as the standard):
    an AB counts as "quality" the moment ANY ONE of these is true.

    Seven of Cain's nine are derivable from GBO's own tracked fields
    and checked below:
      3. Walk, HBP (catcher's interference isn't a trackable ab_outcome
         in GBO -- see the gap note below)
      4. Moved a runner from 2nd to 3rd with 0 outs (bases_before/after
         on the AB-ending pitch)
      5/6. Any RBI, including driving in a run from 3rd with <2 outs
         (5 is a subset of 6) -- runs_scored_on_play on the AB-ending
         pitch, excluding a reach-on-error or a double play (neither is
         a real RBI by the official scoring rule)
      1 (partial). Sac Bunt -- GBO tracks a successfully executed
         sacrifice bunt as its own ab_outcome already; it does NOT
         distinguish a sac DRAG or a suicide-SQUEEZE specifically as
         their own play types, so those specific variants aren't
         separately detectable (they still count via whichever other
         criterion they also satisfy, e.g. a squeeze that scores the
         run from 3rd is still caught by 5/6 above)
      2. Bunt for a hit -- ab_outcome "1B" with contact_quality "Bunt"
      7. Hard-hit ball -- pitch_outcome "In Play" with contact_quality
         Barreled/Squared Up or Solid (GBO's own Hard Contact %
         definition), regardless of whether it went for a hit or an
         out -- "not all base hits qualify; bloops excluded" per Cain,
         which this satisfies since a bloop is graded Weak/Jammed/etc.,
         not Barreled/Solid
      8. 8+ pitch at-bat (QAB_MIN_PITCHES)
      9. Saw 4+ pitches from (inclusive) the point the count reached
         0-2 (QAB_PITCHES_FROM_0_2)

    NOT detectable from GBO's current data model, and so never
    credited here (rather than guessed at): criterion 1's "hit and
    run" specifically (GBO has no flag distinguishing a hit-and-run
    swing from an ordinary one) and criterion 3's "catcher's
    interference" (not one of GamePitch's ab_outcome values -- see
    game_tracking.py's AB_OUTCOMES list). Both are rare plays that
    often also satisfy another criterion above anyway (e.g. a
    hit-and-run single is still a hit -- caught by ordinary offensive
    production via the RBI/hard-hit checks, or simply IS a hit, which
    Cain's own criteria don't separately require -- a plain single
    with weak contact and no RBI is the one specific case this
    function can't credit that a human charter tracking "hit and run"
    by eye still would).

    pa: one plate appearance's pitches (from _group_into_plate_
    appearances), in order. Only meaningful for a COMPLETED PA (the
    caller filters to pa[-1].ends_plate_appearance first, same as
    every other situational split in this module)."""
    last = pa[-1]
    if last.ab_outcome in ("BB", "IBB", "HBP"):
        return True
    if (last.runs_scored_on_play or 0) >= 1 and last.ab_outcome not in ("E", "Double Play"):
        return True
    outs_before = last.outs_before if last.outs_before is not None else 0
    bases_before, bases_after = last.bases_before or "000", last.bases_after or "000"
    if outs_before == 0 and len(bases_before) == 3 and len(bases_after) == 3 and bases_before[1] == "1" and bases_after[2] == "1":
        return True
    if last.ab_outcome == "Sac Bunt":
        return True
    if last.ab_outcome == "1B" and last.contact_quality == "Bunt":
        return True
    if last.pitch_outcome == "In Play" and is_hard_hit(last):
        return True
    if max((p.pa_pitch_number or 0) for p in pa) >= QAB_MIN_PITCHES:
        return True
    for i, p in enumerate(pa):
        if p.balls_before == 0 and p.strikes_before == 2:
            return (len(pa) - i) >= QAB_PITCHES_FROM_0_2
    return False


def _batting_slice(completed_pas):
    """PA/AB/H/BB/HBP/K/1B-2B-3B-HR counts + AVG/OBP/SLG for a list of
    already-filtered completed PAs -- shared by the overall line and
    every situational split (RISP/2-Strike/Leadoff) below so the same
    counting logic isn't repeated per split."""
    pa = len(completed_pas)
    endings = [p[-1] for p in completed_pas]
    bb = sum(1 for p in endings if p.ab_outcome == "BB")
    ibb = sum(1 for p in endings if p.ab_outcome == "IBB")   # Oct 2026: kept apart from BB
    hbp = sum(1 for p in endings if p.ab_outcome == "HBP")
    sf = sum(1 for p in endings if p.ab_outcome == "Sac Fly")
    sac = sum(1 for p in endings if p.ab_outcome in ("Sac Bunt", "Sac Fly"))
    ab = pa - bb - ibb - hbp - sac
    singles = sum(1 for p in endings if p.ab_outcome == "1B")
    doubles = sum(1 for p in endings if p.ab_outcome == "2B")
    triples = sum(1 for p in endings if p.ab_outcome == "3B")
    hr = sum(1 for p in endings if p.ab_outcome == "HR")
    hits = singles + doubles + triples + hr
    k = sum(1 for p in endings if p.ab_outcome in K_OUTCOMES)
    total_bases = singles + 2 * doubles + 3 * triples + 4 * hr
    avg = round(hits / ab, 3) if ab else None
    on = hits + bb + ibb + hbp            # an IBB is still a time on base
    obp = round(on / (ab + bb + ibb + hbp + sf), 3) if (ab + bb + ibb + hbp + sf) else None
    slg = round(total_bases / ab, 3) if ab else None
    return {
        "PA": pa, "AB": ab, "H": hits, "1B": singles, "2B": doubles, "3B": triples, "HR": hr,
        "BB": bb, "IBB": ibb, "HBP": hbp, "K": k, "SF": sf,
        "AVG": avg, "OBP": obp, "SLG": slg,
        "OPS": round(obp + slg, 3) if obp is not None and slg is not None else None,
        "ISO": round(slg - avg, 3) if slg is not None and avg is not None else None,
    }


def ops_plus(obp, slg, baseline_obp=None, baseline_slg=None):
    """OPS+ (Sept 2026 addition, Ryker: "add ops+ ... for hitters",
    baseline confirmed as "Team average, same season"). Standard
    Baseball-Reference-style formula: 100 * (OBP/league_OBP +
    SLG/league_SLG - 1) -- "league" here is GBO's own team-average
    baseline (analytics.profile_queries.team_batting_line_for_seasons),
    since GBO has no real league-wide data to compare against, same
    team-relative-only caveat every other GBO "+" stat already carries
    (Stuff+/Location+/Pitching+/Command+ in pitcher_profile.py). 100 =
    exactly team average; unlike those other GBO "+" stats (which are
    scored 100 +/- 10 per standard deviation on a normal-ish
    distribution), OPS+ is NOT standard-deviation-scaled -- it's the
    literal Baseball-Reference ratio formula, unscaled, so e.g. a
    hitter at 10% better than the team average sits at 110 by
    construction, not by some fitted spread.

    Returns None if any input is missing/zero (no OBP or SLG yet, or
    an empty baseline) rather than raising or returning a nonsense
    number -- same "don't guess" convention as every rate stat in this
    module (see _rate())."""
    # Oct 2026 (Ryker): OPS+ is now vs the 2026 D2 average, not our own
    # team -- baseline_obp/baseline_slg default to D2 (analytics/
    # league_baselines.py). Callers that still pass a baseline override it.
    if baseline_obp is None or baseline_slg is None:
        from analytics import league_baselines as _lb
        baseline_obp, baseline_slg = _lb.hitting("OBP"), _lb.hitting("SLG")
    if obp is None or slg is None or not baseline_obp or not baseline_slg:
        return None
    return round(100 * (obp / baseline_obp + slg / baseline_slg - 1))


def _woba_from_slice(s):
    """wOBA computed from one _batting_slice() dict -- same
    WOBA_WEIGHTS/denominator convention as compute_batting_line's own
    main-line wOBA, factored out so the Ahead/Even/Behind splits below
    (and any future split) don't repeat the formula a third time."""
    num = (
        WOBA_WEIGHTS["uBB"] * s["BB"] + WOBA_WEIGHTS["HBP"] * s["HBP"] + WOBA_WEIGHTS["1B"] * s["1B"]
        + WOBA_WEIGHTS["2B"] * s["2B"] + WOBA_WEIGHTS["3B"] * s["3B"] + WOBA_WEIGHTS["HR"] * s["HR"]
    )
    den = s["AB"] + s["BB"] + s["SF"] + s["HBP"]
    return round(num / den, 3) if den else None


def compute_batting_line(pitches):
    """The slash-line/box-score-style header line for a hitter -- same
    function for a single game (get_batting_pitches(..., game_id=)) or
    aggregated across a season/all-time, exactly like
    compute_pitching_line()'s equivalent split.

    wOBA uses the same generic, documented linear weights as the
    pitching-against side (WOBA_WEIGHTS above) -- not season/park-
    adjusted, a relative read within GBO's own games only.

    RISP/2-Strike/Leadoff are situational splits, each using
    _batting_slice() on a filtered subset of completed PAs:
      - RISP: a runner on 2nd or 3rd AT THE START of the PA (see
        _has_risp) -- the standard "AVG with runners in scoring
        position" convention.
      - 2-Strike: the PA reached a 2-strike count at ANY point (see
        _reached_two_strikes) -- how he performs once the pitcher's
        put him in a defensive count, mirroring the Putaway-side logic
        already used for pitchers.
      - Leadoff: the PA was the first batter of an inning (reuses
        _is_leadoff_pa, the same helper compute_pitching_line() uses
        from the pitcher's side of the exact same PAs).

    QAB / QAB % (Sept 2026 addition, Ryker): automatic Quality At-Bat
    detection per _is_quality_at_bat's own docstring (Brian Cain's
    published definition) -- QAB % is QAB / PA, the standard "quality
    at-bats per plate appearance" convention Cain's own goal figures
    (54% per game, .500 by season's end) are expressed in.

    Ahead / Even / Behind (Sept 2026 addition, Ryker: "count leverage/
    sequencing for hitters") -- AVG/OBP/SLG/wOBA split by _count_state
    on the count AT THE END of the PA (see that helper's docstring):
    Ahead = more balls than strikes when the PA ended (hitter had the
    advantage), Behind = more strikes than balls (pitcher had the
    advantage), Even = equal. A walk always ends at strikes<=balls by
    definition (ball 4), so it's never counted in "Behind"; a
    strikeout is never counted in "Ahead" for the same reason in
    reverse."""
    all_pas = _group_into_plate_appearances(pitches)
    completed_pas = [pa for pa in all_pas if pa[-1].ends_plate_appearance and pa[-1].ab_outcome != "No Result"]
    qab_count = sum(1 for pa in completed_pas if _is_quality_at_bat(pa))
    ahead_pas = [pa for pa in completed_pas if _count_state(pa[-1].balls_before, pa[-1].strikes_before) == "Ahead"]
    even_pas = [pa for pa in completed_pas if _count_state(pa[-1].balls_before, pa[-1].strikes_before) == "Even"]
    behind_pas = [pa for pa in completed_pas if _count_state(pa[-1].balls_before, pa[-1].strikes_before) == "Behind"]
    ahead_slice, even_slice, behind_slice = _batting_slice(ahead_pas), _batting_slice(even_pas), _batting_slice(behind_pas)

    base = _batting_slice(completed_pas)
    pa, ab, bb, hbp, sf = base["PA"], base["AB"], base["BB"], base["HBP"], base["SF"]
    singles, doubles, triples, hr = base["1B"], base["2B"], base["3B"], base["HR"]
    k = base["K"]

    woba_num = (
        WOBA_WEIGHTS["uBB"] * bb + WOBA_WEIGHTS["HBP"] * hbp + WOBA_WEIGHTS["1B"] * singles
        + WOBA_WEIGHTS["2B"] * doubles + WOBA_WEIGHTS["3B"] * triples + WOBA_WEIGHTS["HR"] * hr
    )
    woba_den = ab + bb + sf + hbp

    risp_pas = [p for p in completed_pas if _has_risp(p[0])]
    two_strike_pas = [p for p in completed_pas if _reached_two_strikes(p)]
    two_strike_k = sum(1 for p in two_strike_pas if p[-1].ab_outcome in K_OUTCOMES)
    leadoff_pas = leadoff_pas_fn(completed_pas)

    rv_values = [float(p.run_value) for p in pitches if p.run_value is not None]

    return {
        "PA": pa, "AB": ab, "H": base["H"], "1B": singles, "2B": doubles, "3B": triples, "HR": hr,
        "BB": bb, "IBB": base["IBB"], "HBP": hbp, "K": k, "SF": sf,
        # Nov 2026: official-rule RBI (no RBI on an error / double play) --
        # see run_scorers.rbi_on_play.
        "RBI": sum(rbi_on_play(p) for p in pitches),
        "AVG": base["AVG"],
        "Total RV": round(sum(rv_values), 3) if rv_values else None,
        # Oct 2026 audit: was divided by PITCHES despite the label.
        "Avg RV/PA": round(sum(rv_values) / pa, 3) if rv_values and pa else None,
        "pitch_count": sum(1 for p in pitches if getattr(p, "is_pitch", True) is not False),
        # Slash line & rate stats
        "OBP": base["OBP"], "SLG": base["SLG"], "OPS": base["OPS"], "ISO": base["ISO"],
        "wOBA": round(woba_num / woba_den, 3) if woba_den else None,
        "BB %": _rate(bb, pa), "K %": _rate(k, pa),
        "BB/K": round(bb / k, 2) if k else None,
        # Situational splits
        "RISP AVG": _batting_slice(risp_pas)["AVG"], "RISP OBP": _batting_slice(risp_pas)["OBP"],
        "RISP PA": len(risp_pas), "RISP AB": _batting_slice(risp_pas)["AB"],
        "2-Strike AVG": _batting_slice(two_strike_pas)["AVG"], "2-Strike PA": len(two_strike_pas),
        "2-Strike K %": _rate(two_strike_k, len(two_strike_pas)),
        "Leadoff AVG": _batting_slice(leadoff_pas)["AVG"], "Leadoff PA": len(leadoff_pas),
        # Quality At-Bats
        "QAB": qab_count, "QAB %": _rate(qab_count, pa),
        # Count leverage/sequencing: Ahead/Even/Behind splits
        "Ahead AVG": ahead_slice["AVG"], "Ahead OBP": ahead_slice["OBP"], "Ahead SLG": ahead_slice["SLG"],
        "Ahead wOBA": _woba_from_slice(ahead_slice), "Ahead PA": ahead_slice["PA"],
        "Even AVG": even_slice["AVG"], "Even OBP": even_slice["OBP"], "Even SLG": even_slice["SLG"],
        "Even wOBA": _woba_from_slice(even_slice), "Even PA": even_slice["PA"],
        "Behind AVG": behind_slice["AVG"], "Behind OBP": behind_slice["OBP"], "Behind SLG": behind_slice["SLG"],
        "Behind wOBA": _woba_from_slice(behind_slice), "Behind PA": behind_slice["PA"],
    }


def compute_batted_ball_profile(pitches, bats=None):
    """Batted-ball breakdown for a hitter's own balls in play (pitch_
    outcome == "In Play"): GB%/FB%/LD%/Pop-Up% (from batted_ball_type,
    already captured live -- see BATTED_BALL_TYPES above), Pull%/
    Center%/Oppo% (a genuinely new derived stat -- field_location.py's
    own docstring explains why this classification deliberately isn't
    computed/stored at entry time, and belongs here instead), and
    Barrel%/Hard-Contact% (batted_ball.py, Dec 14 2026): Statcast barrel /
    95+ mph on SmartPark-measured balls, the coach's live Barreled / Solid
    call on earlier charted seasons.

    bats is the hitter's Player.bats ('R'/'L'/'S') -- pass None or 'S'
    (switch) to get side-neutral Left/Center/Right-Field % instead of
    batter-relative Pull/Center/Oppo, since GBO doesn't track which
    side a switch-hitter actually batted from on a given PA.
    """
    balls_in_play = [p for p in pitches if p.pitch_outcome == "In Play"]
    n = len(balls_in_play)

    type_counts = {
        bb_type: sum(1 for p in balls_in_play if p.batted_ball_type == bb_type)
        for bb_type in BATTED_BALL_TYPES
    }

    located = [p for p in balls_in_play if p.batted_ball_x is not None and p.batted_ball_y is not None]
    spray_counts = {"Pull": 0, "Center": 0, "Oppo": 0, "Left Field": 0, "Right Field": 0}
    for p in located:
        label = classify_spray_direction(float(p.batted_ball_x), float(p.batted_ball_y), bats)
        if label is not None:
            spray_counts[label] = spray_counts.get(label, 0) + 1
    use_side_neutral = bats not in ("R", "L")

    # Dec 14 2026: measured balls (SmartPark) = Statcast barrel / 95+ mph;
    # charted balls = the clicked Barreled / Solid call (batted_ball.py).
    barrels = sum(1 for p in balls_in_play if is_barrel(p))
    hard_contact = sum(1 for p in balls_in_play if is_hard_hit(p))

    result = {
        "Balls in Play": n, "Located": len(located),
        "Ground Ball %": _rate(type_counts["Ground Ball"], n), "Fly Ball %": _rate(type_counts["Fly Ball"], n),
        "Line Drive %": _rate(type_counts["Line Drive"], n), "Pop Up %": _rate(type_counts["Pop Up"], n),
        "Barrel": barrels, "Barrel %": _rate(barrels, n),
        "Hard Contact": hard_contact, "Hard Contact %": _rate(hard_contact, n),
        "Spray Mode": "Left/Center/Right Field" if use_side_neutral else "Pull/Center/Oppo",
    }
    if use_side_neutral:
        result.update({
            "Left Field %": _rate(spray_counts["Left Field"], len(located)),
            "Center %": _rate(spray_counts["Center"], len(located)),
            "Right Field %": _rate(spray_counts["Right Field"], len(located)),
        })
    else:
        result.update({
            "Pull %": _rate(spray_counts["Pull"], len(located)),
            "Center %": _rate(spray_counts["Center"], len(located)),
            "Oppo %": _rate(spray_counts["Oppo"], len(located)),
        })
    return result


# D2 linear weights for wOBA (Dec 15 2026, Ryker: "should we try and get
# run expectancy and woba for a d2 rather than miaa? i think they need to
# be the same"). Built by scripts/build_d2_run_env.py from 2026 box-score
# play-by-play -- 3,677 D2-vs-D2 games across the 11 conferences, the same
# games behind the run_expectancy table -- the standard way: each event's
# average run value (RE after - RE before + runs) minus an out's, scaled
# so league wOBA = league OBP (.399). Replaces the generic MLB set
# (0.69/0.72/0.89/1.27/1.62/2.10). D2 outs cost more runs, so reaching
# base is worth relatively more and a homer relatively less than in MLB.
# IBB is always 0 in this formula -- GamePitch.ab_outcome has no
# separate intentional-walk value (see compute_pitch_type_breakdown's
# docstring), so every BB is treated as unintentional here too.
WOBA_WEIGHTS = {"uBB": 0.83, "HBP": 0.86, "1B": 0.96, "2B": 1.28, "3B": 1.53, "HR": 1.70}
WOBA_SCALE = 0.894  # wRAA = (wOBA - league wOBA) / WOBA_SCALE x PA (same D2 build)
# MIAA-specific constant (Ryker's call, Aug 31 2026, replacing the old
# generic MLB placeholder) -- derived the real way: FIP_constant =
# league_era - ((13*HR + 3*(BB+HBP) - 2*K) / IP), computed from every
# MIAA baseball team's full-season 2026 pitching line (13 teams that
# sponsor baseball: themiaa.com/stats.aspx?path=baseball&year=2026,
# fetched Aug 31 2026) -- IP converted from the X.Y display convention
# to true outs/3 decimal innings before summing (same distinction
# _innings_pitched() below makes). League totals: 5522.667 IP, 766 HR,
# 3266 BB, 1033 HBP, 4501 K, 4985 R, 4280 ER across all 13 teams'
# full schedules (not MIAA-only games -- a team's season line includes
# its non-conference opponents too, which is fine here: the goal is
# "what does a MIAA pitching staff's season actually look like", not
# "what happens only in MIAA-vs-MIAA games").
#
# Calibrated against the MIAA's real, earned-runs-only ERA (4280 ER *
# 9 / 5522.667 IP = 6.97), Ryker's explicit call (Aug 31 2026) over
# calibrating to the league's runs-allowed average (8.12, all runs
# incl. unearned -- would give 5.62 instead). GBO now tracks earned vs.
# unearned runs itself too (game_pitches.unearned_runs_on_play, added
# the same day) -- compute_pitching_line's new "ERA" key is the real
# earned-run figure this constant was actually calibrated against, so
# the two are on a consistent basis for any game where the coach tagged
# unearned runs. The older "ERA (runs-allowed avg -- ER not tracked)"
# key is still exactly what its name says and will keep averaging a
# touch higher than FIP for a league-average pitcher whenever a team
# has any unearned runs -- that's expected, not a bug, since the two
# keys are deliberately measuring different things now.
# Oct 2026 (Ryker: "can we base ops+, era+ etc off these 2026 d2 season
# stats?"): re-centered on D2 instead of the MIAA. Same formula, from
# spring 2026 totals for 136 D2 teams across 11 conferences (see
# analytics/league_baselines.py): D2 ERA 6.73 over 55,676 IP, 30,925 BB,
# 46,808 K, with HR and HBP from the same teams' batting totals (HR 2.37%,
# HBP ~1.9% of PA) -- so a D2-average pitcher's FIP = D2 ERA (6.73), which
# is what FIP+ is measured against. The MIAA-only value was 4.47.
FIP_CONSTANT = 4.72

# SIERA (Skill-Interactive ERA, Matt Swartz / FanGraphs; Oct 2026, Ryker).
# Like FIP it ignores what happens to balls in play, but it also credits
# ground balls over fly balls / pop-ups and lets strikeouts, walks and
# ground balls interact. Inputs are per batter faced: SO, BB (no HBP; GBO
# doesn't split out intentional walks) and net ground balls = GB - FB - PU
# from the charted batted-ball type (line drives count in none). MLB
# coefficients; SIERA_D2_SHIFT moves it to the D2 run environment the same
# way FIP_CONSTANT does: a D2-average pitcher (K 17.1%, BB 11.6%, net GB 0)
# scores 4.79 on the MLB scale, and D2 ERA is 6.73, so +1.94.
SIERA_D2_SHIFT = 1.94


def siera(so, bb, gb, fb, pu, pa):
    """D2-scaled SIERA, or None with no batters faced."""
    if not pa:
        return None
    k, w, g = so / pa, bb / pa, (gb - fb - pu) / pa
    raw = (6.145 - 16.986 * k + 11.434 * w - 1.858 * g + 7.653 * k * k
           - 6.664 * g * abs(g)          # the "+/-" term: grows the edge of extreme ground-ball pitchers, and the penalty of extreme fly-ball ones
           + 10.130 * k * g - 5.195 * w * g)
    return round(raw + SIERA_D2_SHIFT, 2)


# Dec 2026, Ryker: some imported games (Fall 2025 intrasquads) have the play
# result but no outs_before / outs_after, so innings came out 0.0. For those
# rows the outs come from the result itself.
_ONE_OUT_RESULTS = {"K", "K (Looking)", "Groundout", "Flyout", "Lineout", "Popout", "FC", "Sac Bunt", "Sac Fly"}
_MULTI_OUT_RESULTS = {"Double Play": 2, "Triple Play": 3}


def outs_on_play(p):
    """Outs recorded on one PA-ending pitch: the recorded outs_after -
    outs_before when both are on file (exact -- catches double plays and
    the rest), else read off the result (strikeout / in-play out / FC /
    sacrifice = 1, double play = 2). A dropped third strike, hit, walk, HBP,
    error or "No Result" is 0."""
    if p.outs_after is not None and p.outs_before is not None:
        return p.outs_after - p.outs_before
    r = p.ab_outcome
    if r in _MULTI_OUT_RESULTS:
        return _MULTI_OUT_RESULTS[r]
    return 1 if r in _ONE_OUT_RESULTS else 0


def _innings_pitched(pa_pitches, extra_outs=0):
    """Outs recorded on this pitcher's own PA-ending pitches, converted
    to the X.Y innings-pitched display convention (Y = outs past the
    last full inning, 0-2, NOT a true decimal third). Each ending
    pitch's outs_after/outs_before is the real recorded delta for that
    specific play (0-3), stored before any inning-transition display
    normalization -- game_tracking.py's compute_current_state() does
    that normalization only for the live display, never on the stored
    row, so summing the raw deltas here is exact, not an approximation.

    extra_outs: outs this pitcher recorded that never land on any
    GamePitch row's delta -- today, only GameRunnerEvent outs (Picked
    Off / Caught Stealing; see get_runner_event_outs()). Defaults to 0
    (every existing caller is unaffected).

    Returns (display_string, decimal_value) -- decimal_value is the
    real fractional innings (outs/3), used for rate stats (ERA, WHIP,
    K/9) where X.Y would silently be wrong (X.2 innings is NOT X + 0.2
    innings)."""
    total_outs = sum(outs_on_play(p) for p in pa_pitches) + extra_outs   # Dec 2026: falls back to the result when outs aren't on file
    whole, partial = divmod(total_outs, 3)
    return f"{whole}.{partial}", whole + partial / 3.0


def _is_leadoff_pa(pa_pitches_for_this_pa_first_pitch):
    p = pa_pitches_for_this_pa_first_pitch
    return p.pa_pitch_number == 1 and p.outs_before == 0 and (p.bases_before or "000") == "000"


def leadoff_pas(completed_pas):
    """The PAs in completed_pas that were the real leadoff PA of their
    half-inning (Oct 2026, shared by compute_pitching_line,
    compute_batting_line and analytics/pitcher_game_report so every
    page agrees).

    Why not just _is_leadoff_pa (0 outs, bases empty, 1st pitch of the
    PA): the batter right after a scoreless leadoff home run matches
    that pattern too. The Sept 28 fix for that (commit 3e3e3e7) only
    landed in pitcher_game_report.py, so the Game Report's header said
    one leadoff PA while compute_pitching_line's "Leadoff Out %" --
    shown on the same page's Line card, Pitcher Profile, Analytics and
    the leaderboard -- still double counted, and hitters' "Leadoff AVG"
    did too.

    Rule: a PA is the leadoff PA iff its first pitch is the first pitch
    of its half-inning in the game (lowest pitch_sequence for that
    game + inning value, read off the full game via GamePitch.game).
    When the full game isn't reachable (plain objects without a .game,
    e.g. guest-demo data), fall back to "first matching PA seen per
    (game, inning)" in this list -- the Sept 28 report logic."""
    first_seq = {}  # (game_id, inning) -> first pitch_sequence of that half
    unavailable = set()
    for pa in completed_pas:
        p0 = pa[0]
        gid = getattr(p0, "game_id", None)
        if gid in unavailable or any(k[0] == gid for k in first_seq):
            continue
        game = getattr(p0, "game", None)
        game_pitches = getattr(game, "pitches", None) if game is not None else None
        if not game_pitches:
            unavailable.add(gid)
            continue
        for gp in game_pitches:
            key = (gid, getattr(gp, "inning", None))
            if gp.pitch_sequence is not None and (key not in first_seq or gp.pitch_sequence < first_seq[key]):
                first_seq[key] = gp.pitch_sequence
    result, seen = [], set()
    for pa in sorted(completed_pas, key=lambda pa: (getattr(pa[0], "game_id", None) or 0, getattr(pa[0], "pitch_sequence", None) or 0)):
        p0 = pa[0]
        inning = getattr(p0, "inning", None)
        if inning is None:
            # No half-inning info at all (lightweight demo objects) --
            # nothing better than the per-PA pattern check.
            if _is_leadoff_pa(p0):
                result.append(pa)
            continue
        key = (getattr(p0, "game_id", None), inning)
        if key[0] in unavailable or key not in first_seq:
            if key not in seen:
                seen.add(key)
                if _is_leadoff_pa(p0):
                    result.append(pa)
        elif p0.pitch_sequence == first_seq[key]:
            result.append(pa)
    return result


leadoff_pas_fn = leadoff_pas  # callers below have a local variable named leadoff_pas


def compute_pitching_line(pitches, extra_earned_runs=0, extra_outs=0, extra_unearned_runs=0):
    """The box-score-style header line for a pitcher -- either for a
    single game (pass pitches from get_pitching_pitches(..., game_id=))
    or aggregated across a season/all-time, same function either way.

    extra_earned_runs: runs charged to this pitcher that don't live on
    any GamePitch row -- today, only runners swept home by the "End
    half-inning early" control (see get_forced_half_inning_end_runs()
    above and models.GameForcedHalfInningEnd). Defaults to 0 (every
    existing caller is unaffected); a caller showing ERA/Runs Allowed
    for an intrasquad pitcher should pass
    get_forced_half_inning_end_runs(db, player_id, ...) here so those
    runs actually show up in both "Runs Allowed" and "ERA" -- they're
    always fully earned (Ryker: "those runs score and count towards
    era"), so this adds equally to runs_allowed and earned_runs_allowed
    below, never to unearned.

    extra_outs: outs this pitcher recorded that don't live on any
    GamePitch row either -- today, only GameRunnerEvent outs (Picked
    Off / Caught Stealing; see get_runner_event_outs() above). Defaults
    to 0; a caller showing IP/ERA/WHIP should pass
    get_runner_event_outs(db, player_id, ...) here so a pickoff or
    caught-stealing actually counts toward innings pitched -- it never
    otherwise will, since it happens between pitches, not on one.

    Early/Ahead here use Ryker's exact per-plate-appearance definitions
    (confirmed directly with him, see compute_pitch_type_breakdown's
    docstring for the full explanation) -- NOT the looser "Ahead
    Pitches" per-pitch-thrown count in the pitch-type breakdown table,
    which predates this and is a coarser proxy. E+A% here is the real
    stat Ryker described: (Early PAs + Ahead PAs) / Batters Faced.

    ER IS now distinguished from total runs allowed (Aug 31 2026) --
    game_pitches.unearned_runs_on_play is manually tagged per play by
    whoever's scoring live (defaults to 0/all-earned; see
    models.GamePitch for why this is manual, not a formal
    error-attribution rules engine). "ER Allowed"/"ERA" below are the
    real earned-run figures; the older "ERA (runs-allowed avg -- ER not
    tracked)" key is kept alongside for existing callers and is exactly
    what its name says -- runs allowed per 9, earned or not. Both keys
    read identically for any data recorded before this field existed,
    or for any play the scorer didn't mark unearned. FIP and wOBA use
    generic, documented linear-weight constants except FIP_CONSTANT,
    which IS now MIAA-specific and calibrated against the real
    earned-run figure -- see this module's WOBA_WEIGHTS/FIP_CONSTANT for
    exactly what's used and why."""
    pa_pitches = [p for p in pitches if p.ends_plate_appearance and p.ab_outcome != "No Result"]
    batters_faced = len(pa_pitches)
    k = sum(1 for p in pa_pitches if p.ab_outcome in K_OUTCOMES)
    bb = sum(1 for p in pa_pitches if p.ab_outcome == "BB")
    ibb = sum(1 for p in pa_pitches if p.ab_outcome == "IBB")   # Oct 2026: own stat, not in BB/BB9/FIP/SIERA
    hbp = sum(1 for p in pa_pitches if p.ab_outcome == "HBP")
    # Oct 2026: clock violations / intentional walks are rows with
    # is_pitch=False -- they count for the at-bat, never as pitches.
    thrown = [p for p in pitches if getattr(p, "is_pitch", True) is not False]
    hits_allowed = sum(1 for p in pa_pitches if p.ab_outcome in HIT_OUTCOMES)
    hr_allowed = sum(1 for p in pa_pitches if p.ab_outcome == "HR")
    errors_behind = sum(1 for p in pa_pitches if p.ab_outcome == "E")
    xbh_allowed = sum(1 for p in pa_pitches if p.ab_outcome in ("2B", "3B", "HR"))
    gb_n = sum(1 for p in pa_pitches if p.batted_ball_type == "Ground Ball")
    fb_n = sum(1 for p in pa_pitches if p.batted_ball_type == "Fly Ball")
    pu_n = sum(1 for p in pa_pitches if p.batted_ball_type == "Pop Up")
    runs_allowed = sum(p.runs_scored_on_play or 0 for p in pitches) + extra_earned_runs + extra_unearned_runs
    # Real earned runs, now that game_pitches.unearned_runs_on_play
    # exists (Aug 31 2026, manual per-play tagging -- see
    # models.GamePitch for why this is manual, not derived). Every row
    # recorded before this field existed, and every row where the coach
    # didn't mark anything unearned, has unearned_runs_on_play=0, so
    # earned_runs_allowed == runs_allowed for all of that data -- this
    # is a strict refinement, not a break, of the old runs-allowed-only
    # picture. extra_earned_runs (forced-half-inning-end runs, always
    # fully earned) is folded into both this and runs_allowed above.
    earned_runs_allowed = sum(p.earned_runs_on_play for p in pitches) + extra_earned_runs
    sac = sum(1 for p in pa_pitches if p.ab_outcome in ("Sac Bunt", "Sac Fly"))
    sf = sum(1 for p in pa_pitches if p.ab_outcome == "Sac Fly")
    ab = batters_faced - bb - ibb - hbp - sac

    # Oct 2026: Zone Execution % = landed in the called cell or within
    # strike_zone.HIT_SPOT_CUSHION_IN of it (was the old clamped 1-9 grid).
    exec_flags = [pitch_hit_spot(p) for p in pitches]
    exec_attempts = [f for f in exec_flags if f is not None]
    exec_hits = sum(1 for f in exec_attempts if f)
    rv_values = [float(p.run_value) for p in pitches if p.run_value is not None]

    strikes = sum(1 for p in thrown if p.pitch_outcome in STRIKE_OUTCOMES)
    balls_thrown = sum(1 for p in thrown if p.pitch_outcome == "Ball")
    ip_display, ip_decimal = _innings_pitched(pa_pitches, extra_outs=extra_outs)

    # PA groups, needed for Early/Ahead/Leadoff/situational-count stats
    # below -- reconstructed the same way compute_pitch_type_breakdown
    # does (see _group_into_plate_appearances), since this function
    # doesn't currently receive pre-grouped PAs.
    all_pas = _group_into_plate_appearances(pitches)
    completed_pas = [pa for pa in all_pas if pa[-1].ends_plate_appearance and pa[-1].ab_outcome != "No Result"]

    # First-Pitch Strike % -- classic pitcher-command KPI: of all
    # completed plate appearances, how many started with pitch #1 being
    # a strike (any STRIKE_OUTCOMES pitch -- called, swinging, foul, or
    # put in play; a HBP or Ball on pitch 1 doesn't count). pa[0] is the
    # first pitch of that PA per _group_into_plate_appearances' own
    # ordering.
    first_thrown = [next((p for p in pa if getattr(p, "is_pitch", True) is not False), None) for pa in completed_pas]
    first_thrown = [p for p in first_thrown if p is not None]   # an IBB with no pitch isn't a "first pitch"
    first_pitch_strikes = sum(1 for p in first_thrown if p.pitch_outcome in STRIKE_OUTCOMES)

    early_pas = 0
    ahead_pas = 0
    for pa in completed_pas:
        last = pa[-1]
        is_early = last.pitch_outcome == "In Play" and (last.balls_before, last.strikes_before) in {(0, 0), (1, 0), (0, 1), (1, 1)}
        is_ahead = any((p.balls_before, p.strikes_before) in {(0, 2), (1, 2)} for p in pa)
        if is_early:
            early_pas += 1
        elif is_ahead:
            ahead_pas += 1

    leadoff_pas = leadoff_pas_fn(completed_pas)
    leadoff_outs = sum(1 for pa in leadoff_pas if pa[-1].ab_outcome != DROPPED_K_OUTCOME and pa[-1].ab_outcome in K_OUTCOMES + ("Groundout", "Flyout", "Lineout", "Double Play", "Sac Bunt", "Sac Fly"))
    leadoff_bb = sum(1 for pa in leadoff_pas if pa[-1].ab_outcome == "BB")
    two_out_bb = sum(1 for pa in completed_pas if pa[-1].ab_outcome == "BB" and pa[-1].outs_before == 2)
    zero_two_hits = sum(1 for pa in completed_pas if pa[-1].ab_outcome in HIT_OUTCOMES and pa[-1].balls_before == 0 and pa[-1].strikes_before == 2)
    zero_two_barrel = sum(1 for pa in completed_pas if is_barrel(pa[-1]) and pa[-1].balls_before == 0 and pa[-1].strikes_before == 2)
    one_two_barrel = sum(1 for pa in completed_pas if is_barrel(pa[-1]) and pa[-1].balls_before == 1 and pa[-1].strikes_before == 2)

    singles = sum(1 for pa in completed_pas if pa[-1].ab_outcome == "1B")
    doubles = sum(1 for pa in completed_pas if pa[-1].ab_outcome == "2B")
    triples = sum(1 for pa in completed_pas if pa[-1].ab_outcome == "3B")
    woba_num = (
        WOBA_WEIGHTS["uBB"] * bb + WOBA_WEIGHTS["HBP"] * hbp + WOBA_WEIGHTS["1B"] * singles
        + WOBA_WEIGHTS["2B"] * doubles + WOBA_WEIGHTS["3B"] * triples + WOBA_WEIGHTS["HR"] * hr_allowed
    )
    woba_den = ab + bb + sf + hbp

    return {
        "Batters Faced": batters_faced, "Pitches": len(thrown), "K": k, "BB": bb, "IBB": ibb,
        "H Allowed": hits_allowed, "HR Allowed": hr_allowed, "Runs Allowed": runs_allowed,
        "Zone Execution %": round(100 * exec_hits / len(exec_attempts), 1) if exec_attempts else None,
        "Total RV Allowed": round(sum(rv_values), 3) if rv_values else None,
        "Avg RV Allowed/Pitch": round(sum(rv_values) / len(rv_values), 3) if rv_values else None,
        # New box-score-style stats, added to match Ryker's Game Stat Sheet:
        "IP": ip_display, "IP (decimal)": round(ip_decimal, 3),
        "Strikes": strikes, "Strike %": _rate(strikes, len(thrown)),
        "First Pitch Strikes": first_pitch_strikes, "First Pitch Strike %": _rate(first_pitch_strikes, len(first_thrown)),
        "Balls": balls_thrown, "Ball %": _rate(balls_thrown, len(thrown)),
        "Pitches/Inning": round(len(thrown) / ip_decimal, 1) if ip_decimal else None,
        # Oct 2026, Ryker: pitches per out / per batter faced -- per out
        # works for the partial, capped innings of fall intrasquads. Outs
        # include pickoffs / caught stealings (extra_outs); "E as outs"
        # counts each reach-on-error as the out it should have been.
        "Outs": round(ip_decimal * 3), "Errors Behind": errors_behind,
        "Pitches/Out": round(len(thrown) / round(ip_decimal * 3), 2) if round(ip_decimal * 3) else None,
        "Pitches/Out (E as outs)": (round(len(thrown) / (round(ip_decimal * 3) + errors_behind), 2)
                                    if (round(ip_decimal * 3) + errors_behind) else None),
        "Pitches/BF": round(len(thrown) / batters_faced, 2) if batters_faced else None,
        "AB": ab, "Hits": hits_allowed, "HBP": hbp, "XBH": xbh_allowed,
        "WHIP": round((bb + ibb + hits_allowed) / ip_decimal, 2) if ip_decimal else None,   # official WHIP counts IBB
        # Oct 2026, Ryker: TBIP (SABR Tooth Tigers, "One simple pitching
        # statistic can predict runs allowed in college baseball") -- every
        # base handed out at the plate per inning: BB + HBP + 1B + 2x2B +
        # 3x3B + 4xHR. In D1 each base ~ 0.51 runs; explained 94% of team
        # runs/inning vs 77% for FIP. Lower is better.
        "Bases Allowed": bb + hbp + singles + 2 * doubles + 3 * triples + 4 * hr_allowed,
        "TBIP": round((bb + hbp + singles + 2 * doubles + 3 * triples + 4 * hr_allowed) / ip_decimal, 2) if ip_decimal else None,
        "K/BB": round(k / bb, 2) if bb else None,
        "K %": _rate(k, batters_faced), "K/9": round(k * 9 / ip_decimal, 2) if ip_decimal else None,
        # BB/9, HR/9 -- added Sept 2026 for the Pitching Leaderboard
        # (Ryker: "create a pitching staff leaderboard ... allow the coach
        # to pick what stats they want to see"). Divides by the SAME raw,
        # unrounded ip_decimal every other rate stat here uses (WHIP, K/9,
        # ERA, FIP) -- not the rounded "IP (decimal)" display field below --
        # so these match the others' precision instead of double-rounding.
        "BB/9": round(bb * 9 / ip_decimal, 2) if ip_decimal else None,
        "HR/9": round(hr_allowed * 9 / ip_decimal, 2) if ip_decimal else None,
        "ERA (runs-allowed avg -- ER not tracked)": round(runs_allowed * 9 / ip_decimal, 2) if ip_decimal else None,
        # Real earned-run ERA, now that earned/unearned is tracked per
        # play (see earned_runs_allowed above). Kept alongside, not
        # instead of, the runs-allowed-average field above -- several
        # display modules already key off that field name, and this is
        # additive. New code (and FIP_CONSTANT's own docstring caveat)
        # should prefer this one.
        "ER Allowed": earned_runs_allowed,
        "ERA": round(earned_runs_allowed * 9 / ip_decimal, 2) if ip_decimal else None,
        "FIP": round((13 * hr_allowed + 3 * (bb + hbp) - 2 * k) / ip_decimal + FIP_CONSTANT, 2) if ip_decimal else None,
        "SIERA": siera(k, bb, gb_n, fb_n, pu_n, batters_faced),
        "OBA (opponent AVG)": round(hits_allowed / ab, 3) if ab else None,
        "wOBA": round(woba_num / woba_den, 3) if woba_den else None,
        "Leadoff PAs": len(leadoff_pas), "Leadoff Outs": leadoff_outs,
        "Leadoff Out %": _rate(leadoff_outs, len(leadoff_pas)),
        "Leadoff BB": leadoff_bb, "2 Out BB": two_out_bb,
        "0-2 Hits": zero_two_hits, "0-2 Barrel": zero_two_barrel, "1-2 Barrel": one_two_barrel,
        "Early": early_pas, "Ahead (PA)": ahead_pas,
        "E+A %": _rate(early_pas + ahead_pas, batters_faced),
    }


# "Strike" here follows the standard box-score/Baseball-Savant
# convention: every pitch that isn't a Ball or HBP counts as a strike
# thrown, including a foul with 2 strikes already (which doesn't
# advance the count but is still a "strike" in a pitch-count sense).
STRIKE_OUTCOMES = {"Called Strike", "Swing and Miss", "Foul", "In Play"}
# Fixed to include Pop Up -- previously missing here (GamePitch.batted_ball_type
# has always allowed "Pop Up", see game_tracking.py, but this tuple only had
# the other three, so pop-ups were silently excluded from every GB/FB/LD %
# computed from it, on both the pitching and hitting sides).
BATTED_BALL_TYPES = ("Ground Ball", "Fly Ball", "Line Drive", "Pop Up")

# Ryker's definition: a pitch the pitcher fully won -- a swing and
# miss, a called strike, or a foul ball (the hitter had to defend it).
DOMINANT_OUTCOMES = {"Swing and Miss", "Called Strike", "Foul"}


def _rate(numerator, denominator):
    return round(100 * numerator / denominator, 1) if denominator else None


def compute_pitch_type_breakdown(pitches):
    """Per-pitch-type rate-stat rollup for a pitcher, matching the shape
    of the breakdown table in Ryker's own game-tracking spreadsheet
    (Pitch Usage%, Strike%, Whiff%, SwStr%, CSW%, Chase%, Putaway%, GB/FB/LD%,
    Dominance%, Ahead%, A3P%, Sword%, contact quality allowed
    [Weak/Jammed/Off the End/Clipped/Solid/Barreled %, Hard Hit %],
    attack-zone location mix [Zone%, Heart/Shadow/Chase/Waste Zone %,
    Sept 2026 addition for the Zone view's per-pitch-type location
    density heatmaps -- see _pitch_type_row's own comment for how
    these differ from the existing swing-rate "Chase %"], RV/100
    etc.) -- built from the same
    GamePitch fields pages/game_tracking.py already captures (Sword
    from its own new checkbox), no other new data entry required.
    Reuses plate_discipline.py's SWING_OUTCOMES/WHIFF_OUTCOMES and
    strike_zone.is_in_zone rather than redefining swing/whiff/zone
    logic a second time.

    Returns a list of row dicts, one per pitch type actually thrown
    (pitches with no pitch_type set are excluded from the per-type rows
    but still count toward "Total"), plus a final "Total" row across
    every pitch. Sorted by pitch count, most-thrown first.

    A3P ("ahead after 3 pitches") and Early/Ahead are all inherently
    plate-appearance-level facts, not per-pitch ones, so each is
    attributed to whichever pitch type was thrown as the relevant pitch
    of that PA (A3P -> the PA's 3rd pitch, Early/Ahead -> the PA's
    final/ending pitch) -- same convention already used for hits/BB/K
    attributing to the pitch that ended the PA. See
    _compute_a3p_attribution() and _compute_early_ahead_attribution()
    for exactly which PAs count and why.

    Early/Ahead here use Ryker's exact definitions, confirmed directly
    with him (previously this table used a looser "strikes_before >
    balls_before, per pitch thrown" proxy for "Ahead" -- that's been
    replaced, since it counted a different, coarser thing than what
    Ryker actually meant):
      - Early: the PA ended in a ball in play (pitch_outcome ==
        "In Play" on the PA's final pitch) with the count AT THAT PITCH
        being 0-0, 1-0, 0-1, or 1-1 -- contact within the first 3
        pitches at a count that hasn't gone 2-0. The eventual result
        (hit, out, error) doesn't change the credit.
      - Ahead: the PA reaches an 0-2 or 1-2 count AT ANY POINT (checked
        across every pitch in the PA, not just the last one). At most
        one Ahead credit per PA. By construction this can never also be
        Early (Early's four counts don't include 0-2/1-2) -- every
        completed PA is Early, Ahead, or neither, never both, matching
        Ryker's "only one outcome counted per batter" rule.
      - E+A % = (Early + Ahead) / Batters Faced -- see
        compute_pitching_line() for the game-level version of this same
        stat; this table's version is the same PAs, broken out by which
        pitch type ended each one.

    Still deliberately NOT included, because the raw data doesn't make
    their definition unambiguous:
      - "Execution Score" -- Ryker's sheet implies a per-pitch score;
        confirmed with him this IS an intended-vs-actual zone match,
        matching GBO's existing "Zone Execution %" in compute_pitching_line()
        exactly -- see this table's own "Zone Execution %" column, which now
        reuses that same logic per pitch type.
      - "IBB" as distinct from "BB" -- GamePitch.ab_outcome's
        documented vocabulary doesn't include a separate intentional-
        walk value, so it's counted under "BB".
      - "2 Out BB Score" / "Leadoff BB Score" (did that SPECIFIC walked
        runner later score) -- GBO's bases_before/bases_after model
        tracks base occupancy, not runner identity, so there's no way
        to trace one particular runner through the rest of the inning
        without a real schema change. Only the raw counts are available
        (compute_pitching_line()'s "Leadoff BB" / "2 Out BB").
    """
    total_all = len(pitches)

    by_type = {}
    for p in pitches:
        if p.pitch_type is not None:
            by_type.setdefault(p.pitch_type.type_name, []).append(p)

    a3p_attempts, a3p_ahead = _compute_a3p_attribution(pitches)
    early_by_type, ahead_by_type, bf_by_type = _compute_early_ahead_attribution(pitches)

    rows = [
        _pitch_type_row(
            label, type_pitches, total_all, a3p_attempts.get(label, 0), a3p_ahead.get(label, 0),
            early_by_type.get(label, 0), ahead_by_type.get(label, 0), bf_by_type.get(label, 0),
        )
        for label, type_pitches in sorted(by_type.items(), key=lambda kv: -len(kv[1]))
    ]
    rows.append(_pitch_type_row(
        "Total", pitches, total_all, sum(a3p_attempts.values()), sum(a3p_ahead.values()),
        sum(early_by_type.values()), sum(ahead_by_type.values()), sum(bf_by_type.values()),
    ))
    return rows


def _compute_early_ahead_attribution(pitches):
    """Early/Ahead PA counts (see compute_pitch_type_breakdown's
    docstring for the exact definitions), attributed to whichever pitch
    type ended each plate appearance. Also returns batters-faced per
    pitch type (the denominator for E+A %), since it's the same PA
    grouping work -- no need to recompute it separately."""
    early, ahead, bf = {}, {}, {}
    for pa in _group_into_plate_appearances(pitches):
        last = pa[-1]
        if not last.ends_plate_appearance or last.ab_outcome == "No Result" or last.pitch_type is None:
            continue
        label = last.pitch_type.type_name
        bf[label] = bf.get(label, 0) + 1
        is_early = last.pitch_outcome == "In Play" and (last.balls_before, last.strikes_before) in {(0, 0), (1, 0), (0, 1), (1, 1)}
        is_ahead = any((p.balls_before, p.strikes_before) in {(0, 2), (1, 2)} for p in pa)
        if is_early:
            early[label] = early.get(label, 0) + 1
        elif is_ahead:
            ahead[label] = ahead.get(label, 0) + 1
    return early, ahead, bf


def _group_into_plate_appearances(pitches):
    """Reconstruct plate appearances from a flat pitch list, using
    pitch_sequence order and the ends_plate_appearance boundary --
    GamePitch has no separate PA identifier. Pitches missing
    pitch_sequence (shouldn't happen for real data) are skipped rather
    than guessed into a PA. A trailing group with no
    ends_plate_appearance pitch (the PA currently in progress) is
    included too, since A3P only looks at pitches #3/#4 which may
    already both be in hand even if the PA hasn't concluded yet."""
    sortable = [p for p in pitches if getattr(p, "pitch_sequence", None) is not None]
    # Oct 2026 bug fix: pitch_sequence restarts at 1 in every game, so
    # sorting a multi-game list (season / all-time / profile views) by
    # pitch_sequence alone interleaved pitches from different games --
    # game A's pitch 5 next to game B's pitch 5 -- and stitched PAs
    # together across games. Every PA-level stat built on this (First
    # Pitch Strike %, Leadoff, Early/Ahead, QAB, RISP/2-strike/count
    # splits, A3P) was wrong for any span longer than one game. Sort
    # within each game instead.
    sortable.sort(key=lambda p: (getattr(p, "game_id", None) or 0, p.pitch_sequence))
    # Oct 2026 audit: also start a new PA at a new game or whenever a pitch
    # is the first of its PA (pa_pitch_number 1) -- an inning that ends mid
    # at-bat (caught stealing / pickoff) leaves that batter's partial PA with
    # no ending pitch, and it used to get glued onto his next PA.
    pas, current = [], []
    last_game = None
    for p in sortable:
        game = getattr(p, "game_id", None)
        if current and (game != last_game or getattr(p, "pa_pitch_number", None) == 1):
            pas.append(current)
            current = []
        current.append(p)
        last_game = game
        if p.ends_plate_appearance:
            pas.append(current)
            current = []
    if current:
        pas.append(current)
    return pas


def _compute_a3p_attribution(pitches):
    """For each plate appearance, was the pitcher ahead in the count
    (strikes > balls) after exactly 3 pitches -- attributed to
    whichever pitch type was thrown as that PA's 3rd pitch.

    Only counts a PA when the answer is actually determinable from
    stored data:
      - The PA had a 4th pitch: that pitch's balls_before/strikes_before
        IS the count as it stood after exactly 3 pitches were thrown.
      - The PA ended in a strikeout on exactly the 3rd pitch: that's
        unambiguously "ahead" (2-3 strikes locked in the pitcher's favor).
    A PA that ended by its 3rd pitch via a walk, HBP, or ball in play
    has no clean "count after 3 pitches" (GamePitch stores counts
    *before* each pitch, not after) and is excluded rather than guessed.

    Returns (attempts_by_pitch_type_name, ahead_by_pitch_type_name).
    """
    attempts, ahead = {}, {}
    for pa in _group_into_plate_appearances(pitches):
        third = next((p for p in pa if p.pa_pitch_number == 3), None)
        if third is None or third.pitch_type is None:
            continue
        label = third.pitch_type.type_name
        fourth = next((p for p in pa if p.pa_pitch_number == 4), None)
        if fourth is not None and fourth.strikes_before is not None and fourth.balls_before is not None:
            is_ahead = fourth.strikes_before > fourth.balls_before
        elif third.ends_plate_appearance and third.ab_outcome in K_OUTCOMES:
            is_ahead = True
        else:
            continue
        attempts[label] = attempts.get(label, 0) + 1
        if is_ahead:
            ahead[label] = ahead.get(label, 0) + 1
    return attempts, ahead


def _pitch_type_row(label, pitches, total_all_types, a3p_attempts=0, a3p_ahead=0, early_pas=0, ahead_pas=0, bf_for_early=0):
    pitches = [p for p in pitches if getattr(p, "is_pitch", True) is not False]  # Oct 2026: thrown pitches only
    n = len(pitches)
    strikes = [p for p in pitches if p.pitch_outcome in STRIKE_OUTCOMES]
    balls = [p for p in pitches if p.pitch_outcome == "Ball"]
    called_strikes = [p for p in pitches if p.pitch_outcome == "Called Strike"]
    swings = [p for p in pitches if p.pitch_outcome in SWING_OUTCOMES]
    whiffs = [p for p in pitches if p.pitch_outcome in WHIFF_OUTCOMES]
    dominant = [p for p in pitches if p.pitch_outcome in DOMINANT_OUTCOMES]
    swords = [p for p in pitches if getattr(p, "is_sword", False)]

    # Zone Execution %: intended-vs-actual zone match, same logic as
    # compute_pitching_line()'s game-level version, just scoped to this
    # pitch type -- confirmed with Ryker this IS what "Execution Score"
    # means in his sheet (see compute_pitch_type_breakdown's docstring).
    # Oct 2026: Zone Execution % = landed in the called cell or within
    # strike_zone.HIT_SPOT_CUSHION_IN of it (was the old clamped 1-9 grid).
    exec_flags = [pitch_hit_spot(p) for p in pitches]
    exec_attempts = [f for f in exec_flags if f is not None]
    exec_hits = sum(1 for f in exec_attempts if f)

    located = [p for p in pitches if p.actual_plate_x is not None and p.actual_plate_z is not None]
    in_zone = [p for p in located if is_in_zone(float(p.actual_plate_x), float(p.actual_plate_z))]
    out_zone = [p for p in located if not is_in_zone(float(p.actual_plate_x), float(p.actual_plate_z))]
    zone_swings = [p for p in in_zone if p.pitch_outcome in SWING_OUTCOMES]
    # Zone Whiff % (Nov 2026): season-sourced locations only (Rapsodo in
    # the fall, SmartPark from spring 2027) -- strike_zone.zone_whiff_counts.
    zw_swings, zw_whiffs = zone_whiff_counts(pitches, SWING_OUTCOMES, WHIFF_OUTCOMES)
    chase_swings = [p for p in out_zone if p.pitch_outcome in SWING_OUTCOMES]

    # Attack-zone tier mix (Heart/Shadow/Chase/Waste) for THIS pitch
    # type -- Sept 2026, the per-pitch-type companion to the location
    # density heatmaps on the Zone view (pitcher_profile.py), matching
    # mlbpitchprofiler.com's own PITCH/%THROWN/HEART%/SHADOW%/CHASE%/
    # WASTE%/ZONE% reference table. Distinct from "Zone %"'s cousin
    # "Chase %" above (that one's a swing-rate on out-of-zone pitches,
    # an approach stat) -- these are pure LOCATION mix, what fraction
    # of this pitch type's located pitches landed in each tier,
    # regardless of whether the batter swung. Percentages are of
    # located pitches, not of Total Pitches, same denominator as
    # "Zone %" itself (an unlocated pitch has no tier to count toward).
    tier_counts = {"Heart": 0, "Shadow": 0, "Chase": 0, "Waste": 0}
    for p in located:
        tier = classify_attack_zone(float(p.actual_plate_x), float(p.actual_plate_z))
        if tier:
            tier_counts[tier] += 1

    first_pitches = [p for p in pitches if p.pa_pitch_number == 1]
    first_pitch_strikes = [p for p in first_pitches if p.pitch_outcome in STRIKE_OUTCOMES]

    two_strike_pitches = [p for p in pitches if p.strikes_before == 2]
    putaway_pitches = [p for p in two_strike_pitches if p.ends_plate_appearance and p.ab_outcome in K_OUTCOMES]

    balls_in_play = [p for p in pitches if p.pitch_outcome == "In Play"]
    batted_ball_counts = {
        bb_type: sum(1 for p in balls_in_play if p.batted_ball_type == bb_type)
        for bb_type in BATTED_BALL_TYPES
    }

    # Contact quality allowed on balls hit off this pitch type -- same
    # 6 non-"Miss" contact_quality values game_stats.compute_batted_ball_profile
    # already uses on the hitter side (hitter_tracking.py's
    # CONTACT_QUALITY_OPTIONS), just counted against the PITCHER here
    # ("what quality of contact did he allow" instead of "what quality
    # of contact did he make"). "Miss" is excluded from the denominator
    # on purpose -- it's not a real contact_quality outcome for a ball
    # actually put in play, and shouldn't dilute these rates. Hard Hit %
    # mirrors compute_batted_ball_profile's own definition (Barreled/
    # Squared Up + Solid) on charted balls; 95+ mph on SmartPark balls
    # (batted_ball.is_hard_hit, Dec 14 2026).
    contact_quality_counts = {
        cq: sum(1 for p in balls_in_play if p.contact_quality == cq)
        for cq in ("Weak", "Jammed", "Off the End", "Clipped", "Solid", "Barreled/Squared Up")
    }
    # "Bunt" (Sept 2026, Game Tracking only -- see CONTACT_QUALITY_OPTIONS in
    # shiny_app/modules/game_tracking.py) isn't its own bucket here; scored as
    # weak contact per Ryker's call, same as "Weak" itself.
    contact_quality_counts["Weak"] += sum(1 for p in balls_in_play if p.contact_quality == "Bunt")
    # Dec 14 2026: SmartPark balls carry Statcast's categories instead.
    # Statcast's Weak / Solid Contact / Barrel share the Weak % / Solid Contact %
    # / Barreled % columns; Topped / Under / Flare-Burner get their own.
    for cq in ("Topped", "Under", "Flare/Burner"):
        contact_quality_counts[cq] = sum(1 for p in balls_in_play if p.contact_quality == cq)
    contact_quality_counts["Solid"] += sum(1 for p in balls_in_play if p.contact_quality == "Solid Contact")
    contact_quality_counts["Barreled/Squared Up"] += sum(1 for p in balls_in_play if p.contact_quality == "Barrel")
    hard_hit_allowed = sum(1 for p in balls_in_play if is_hard_hit(p))

    # Hits/BB/K/etc. attribute to whichever pitch type actually ended
    # the plate appearance -- the same convention a real box score uses
    # ("2 of his 5 Ks came on the slider").
    pa_ending = [p for p in pitches if p.ends_plate_appearance and p.ab_outcome != "No Result"]
    bb = sum(1 for p in pa_ending if p.ab_outcome == "BB")
    hbp = sum(1 for p in pa_ending if p.ab_outcome == "HBP")
    sf = sum(1 for p in pa_ending if p.ab_outcome == "Sac Fly")
    sac = sum(1 for p in pa_ending if p.ab_outcome in ("Sac Bunt", "Sac Fly"))
    k = sum(1 for p in pa_ending if p.ab_outcome in K_OUTCOMES)
    singles = sum(1 for p in pa_ending if p.ab_outcome == "1B")
    doubles = sum(1 for p in pa_ending if p.ab_outcome == "2B")
    triples = sum(1 for p in pa_ending if p.ab_outcome == "3B")
    hr = sum(1 for p in pa_ending if p.ab_outcome == "HR")
    hits = singles + doubles + triples + hr
    bf = len(pa_ending)
    ab = bf - bb - hbp - sac

    rv_values = [float(p.run_value) for p in pitches if p.run_value is not None]
    total_rv = sum(rv_values) if rv_values else None

    return {
        "Pitch Type": label,
        "Total Pitches": n,
        "Pitch Usage %": _rate(n, total_all_types),
        "Strikes": len(strikes), "Balls": len(balls), "Strike %": _rate(len(strikes), n),
        "C. Strike": len(called_strikes), "Called Strike %": _rate(len(called_strikes), n),
        "FPS": len(first_pitch_strikes), "First Pitch Thrown": len(first_pitches),
        "FPS %": _rate(len(first_pitch_strikes), len(first_pitches)),
        "Swing %": _rate(len(swings), n), "Total Swings": len(swings), "Zone Swings": len(zone_swings),
        "Whiffs": len(whiffs), "Whiff %": _rate(len(whiffs), len(swings)),
        "SwStr %": swstr_pct(pitches),
        "CSW %": _rate(len(called_strikes) + len(whiffs), n),
        "Zone Whiffs": zw_whiffs, "Zone Whiff %": _rate(zw_whiffs, zw_swings),
        "Pitches Out of Zone": len(out_zone), "Chase": len(chase_swings), "Chase %": _rate(len(chase_swings), len(out_zone)),
        "Zone %": _rate(len(in_zone), len(located)),
        "Heart Zone %": _rate(tier_counts["Heart"], len(located)),
        "Shadow Zone %": _rate(tier_counts["Shadow"], len(located)),
        "Chase Zone %": _rate(tier_counts["Chase"], len(located)),
        "Waste Zone %": _rate(tier_counts["Waste"], len(located)),
        "Putaway Opportunities": len(two_strike_pitches), "Putaway Pitch": len(putaway_pitches),
        "Putaway %": _rate(len(putaway_pitches), len(two_strike_pitches)),
        "Dominant Pitches": len(dominant), "Dominance %": _rate(len(dominant), n),
        "Early": early_pas, "Ahead": ahead_pas, "E+A %": _rate(early_pas + ahead_pas, bf_for_early),
        "A3P Opportunities": a3p_attempts, "A3P": a3p_ahead, "A3P %": _rate(a3p_ahead, a3p_attempts),
        "Swords": len(swords), "Sword %": _rate(len(swords), len(swings)),
        "Zone Execution": exec_hits, "Zone Execution Reviewed": len(exec_attempts), "Zone Execution %": _rate(exec_hits, len(exec_attempts)),
        "Balls in Play": len(balls_in_play),
        "GroundBalls": batted_ball_counts["Ground Ball"], "Ground Ball %": _rate(batted_ball_counts["Ground Ball"], len(balls_in_play)),
        "FlyBalls": batted_ball_counts["Fly Ball"], "Fly Ball %": _rate(batted_ball_counts["Fly Ball"], len(balls_in_play)),
        "LineDrives": batted_ball_counts["Line Drive"], "Line Drive %": _rate(batted_ball_counts["Line Drive"], len(balls_in_play)),
        "PopUps": batted_ball_counts["Pop Up"], "Pop Up %": _rate(batted_ball_counts["Pop Up"], len(balls_in_play)),
        "BB": bb, "HBP": hbp, "SF": sf, "K's": k,
        "Hits": hits, "1B": singles, "2B": doubles, "3B": triples, "HR": hr,
        "At Bats": ab, "BF": bf,
        "RV": round(total_rv, 3) if total_rv is not None else None,
        "RV/100": round(100 * total_rv / n, 3) if total_rv is not None and n else None,
        "Weak %": _rate(contact_quality_counts["Weak"], len(balls_in_play)),
        "Jammed %": _rate(contact_quality_counts["Jammed"], len(balls_in_play)),
        "Off the End %": _rate(contact_quality_counts["Off the End"], len(balls_in_play)),
        "Clipped %": _rate(contact_quality_counts["Clipped"], len(balls_in_play)),
        "Solid Contact %": _rate(contact_quality_counts["Solid"], len(balls_in_play)),
        "Barreled %": _rate(contact_quality_counts["Barreled/Squared Up"], len(balls_in_play)),
        "Topped %": _rate(contact_quality_counts["Topped"], len(balls_in_play)),
        "Under %": _rate(contact_quality_counts["Under"], len(balls_in_play)),
        "Flare/Burner %": _rate(contact_quality_counts["Flare/Burner"], len(balls_in_play)),
        "Hard Hit %": _rate(hard_hit_allowed, len(balls_in_play)),
    }

# ---------------------------------------------------------------------------
# Count Leverage -- pitch mix by ball-strike count (Sept 2026, Ryker,
# citing Lance Brozdowski's "count leverage" framing -- pitch selection
# should shift with the count, not stay static across an at-bat -- and
# the Marlins' own dugout pitch-calling system, which leans on a similar
# split: best stuff middle-middle in non-two-strike counts, maximum
# breaking-ball usage once he's got two strikes, chasing the whiff).
# ---------------------------------------------------------------------------

# The 12 counts a pitch can actually be thrown INTO (a count reaching
# 4 balls or 3 strikes ends the PA before another pitch is thrown, so
# those never appear as a balls_before/strikes_before pair). Fixed
# order -- balls ascending within each strikes total -- so every caller
# lays out the same 12-cell grid regardless of which counts a given
# pitcher actually saw pitches in during the filtered window.
COUNT_STATES = [
    (0, 0), (1, 0), (2, 0), (3, 0),
    (0, 1), (1, 1), (2, 1), (3, 1),
    (0, 2), (1, 2), (2, 2), (3, 2),
]


def compute_pitch_mix_by_count(pitches):
    """Pitch-type mix for each of the 12 ball-strike counts (COUNT_STATES
    above), from GamePitch.balls_before/strikes_before -- the count
    BEFORE this particular pitch, i.e. what was actually in play when
    the pitch was picked (not the count it left behind) -- plus each
    (count, pitch type) combo's own RV/100, so "what he throws most in
    this count" can be read alongside "is it actually working" (Ryker,
    Sept 2026: "is there a way we can see if what he throws the
    majority of the time in those counts is successful?"). RV/100 is
    run value -- the same ground-truth currency Location+/Pitching+/
    Command+ and the Results tab's own RV/100 column already use here,
    and literally the metric the FanGraphs Stuff+/Location+/Pitching+
    primer this page's grading system is built on treats as the
    standard measure of pitch success, INCLUDING by count specifically
    ("A breaking ball should go to different parts of the strike zone
    in 2-0 and 1-2 counts, and Location+ captures that phenomenon" --
    same idea, just RV/100 grouped by count instead of by zone tier).
    Same convention _pitch_type_row's own RV/100 uses: negative is
    good for the pitcher (the pitch hurt the batter's expected run
    value), and pitches with no run_value yet count toward the
    denominator but contribute nothing to the sum, rather than being
    excluded outright -- a type entirely missing run_value gets RV/100
    None instead of a misleadingly confident 0.0.

    Returns {(balls, strikes): {"Total": n, "Types": [{"Pitch Type":
    label, "N": n, "Pct": pct, "RV/100": rv_per_100_or_None}, ...]}}
    for all 12 counts, always present (Total 0 / Types [] for a count
    nothing was thrown in this window) so a caller building a fixed
    12-cell grid never has to special-case a missing key. Types are
    sorted by usage descending, with Pct against that COUNT's own
    total -- not the pitcher's overall pitch count -- since the whole
    point is "what does he throw once he's here," not a slice of his
    season-long mix."""
    buckets = {c: {} for c in COUNT_STATES}
    for p in pitches:
        c = (p.balls_before, p.strikes_before)
        if c not in buckets:
            continue
        label = p.pitch_type.type_name if p.pitch_type is not None else "Unspecified"
        entry = buckets[c].setdefault(label, {"n": 0, "rv_sum": 0.0, "rv_n": 0})
        entry["n"] += 1
        if p.run_value is not None:
            entry["rv_sum"] += float(p.run_value)
            entry["rv_n"] += 1

    result = {}
    for c in COUNT_STATES:
        type_data = buckets[c]
        total = sum(e["n"] for e in type_data.values())
        types = [
            {
                "Pitch Type": label,
                "N": e["n"],
                "Pct": round(100 * e["n"] / total, 1),
                "RV/100": round(100 * e["rv_sum"] / e["n"], 3) if e["rv_n"] else None,
            }
            for label, e in sorted(type_data.items(), key=lambda kv: -kv[1]["n"])
        ] if total else []
        result[c] = {"Total": total, "Types": types}
    return result
