"""
GBO -- Savant-style game filters for the Game Breakdown pages (Dec 2026, Ryker).

"Make the filter similar to Baseball Savant": one filter bar at the top of
the Pitcher and Hitter Game Breakdowns -- Season, Opponent, Player and Game
-- each narrowing the next, with a one-line summary of what's selected
("Fall 2026 · Intrasquad · Jake Smith · 4 games") and a Clear filters
button. Picking a player limits the Game list to games he played in and
pre-picks him below.

Pure helpers + UI pieces; each page module wires its own inputs (prefixed,
so the two pages never share ids). Only games where one of OUR players
actually hit (or pitched) are offered, for both squads of an intrasquad.
"""

from datetime import date as _date

from shiny import ui

from models import Game, GamePitch, Player, Season

FILTER_CSS = """
.gbo-gf{background:var(--gbo-bg-raised,#1d1b1a);border:1px solid var(--gbo-border,#2e2a28);border-radius:12px;padding:12px 14px 6px;margin:6px 0 12px}
.gbo-gf-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:4px 14px;align-items:end}
.gbo-gf .form-group,.gbo-gf .shiny-input-container{margin-bottom:6px;width:100%!important}
.gbo-gf label{font-size:.68rem!important;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:var(--gbo-text-muted,#a8a294)}
.gbo-gf-foot{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;border-top:1px solid var(--gbo-border,#2e2a28);margin-top:4px;padding-top:6px}
.gbo-gf-sum{font-size:.82rem;color:var(--gbo-text-muted,#a8a294)}
.gbo-gf-sum b{color:var(--gbo-text,#FFFDE5);font-weight:600}
.gbo-gf .btn-link{font-size:.8rem;padding:2px 4px;color:#e0525e;text-decoration:none}
"""

SCOPE_CHOICES = {"all": "All games", "intrasquad": "Intrasquad only", "external": "Other teams only"}


def player_games(db, side):
    """{player_id: set(game_ids)} for our roster players who hit (side
    "hit") or pitched (side "pitch"), both intrasquad squads included --
    same our_player_id / opponent_our_player_id rule as game_stats'
    get_batting_pitches / get_pitching_pitches."""
    ours_batting = side == "hit"
    out = {}
    rows = (db.query(GamePitch.our_player_id, GamePitch.game_id)
            .filter(GamePitch.is_our_team_batting.is_(ours_batting), GamePitch.our_player_id.isnot(None)).distinct().all())
    rows += (db.query(GamePitch.opponent_our_player_id, GamePitch.game_id)
             .filter(GamePitch.is_our_team_batting.is_(not ours_batting), GamePitch.opponent_our_player_id.isnot(None))
             .distinct().all())
    for pid, gid in rows:
        out.setdefault(pid, set()).add(gid)
    return out


def season_choices(db, game_ids, want_game_id=None):
    """(choices, default) -- seasons that have any of these games, newest
    first (start date, else first game), plus "No season set" when needed and
    "All seasons". Defaults to the newest, or to want_game_id's season (deep
    link from Player Profile)."""
    games = db.query(Game.game_id, Game.season_id, Game.game_date).filter(Game.game_id.in_(game_ids)).all() if game_ids else []
    played = {g.season_id for g in games}
    first = {}
    for g in games:
        if g.game_date is not None and (g.season_id not in first or g.game_date < first[g.season_id]):
            first[g.season_id] = g.game_date
    seasons = [s for s in db.query(Season).all() if s.season_id in played]
    seasons.sort(key=lambda s: s.start_date or first.get(s.season_id) or _date.min, reverse=True)
    choices = {str(s.season_id): s.season_name for s in seasons}
    if None in played:
        choices["__none__"] = "No season set"
    choices["__all__"] = "All seasons"
    default = next(iter(choices))
    if want_game_id is not None:
        sid = next((g.season_id for g in games if str(g.game_id) == str(want_game_id)), "x")
        if sid != "x":
            default = "__none__" if sid is None else str(sid)
    return choices, default


def filtered_games(db, game_ids, season, scope):
    """Game rows from game_ids matching the Season / Opponent filters, newest first."""
    from sqlalchemy.orm import joinedload
    if not game_ids:
        return []
    q = db.query(Game).options(joinedload(Game.opponent_team)).filter(Game.game_id.in_(game_ids))
    if season == "__none__":
        q = q.filter(Game.season_id.is_(None))
    elif season not in (None, "", "__all__"):
        q = q.filter(Game.season_id == int(season))
    if scope == "intrasquad":
        q = q.filter(Game.is_intrasquad.is_(True))
    elif scope == "external":
        q = q.filter(Game.is_intrasquad.is_(False))
    return q.order_by(Game.game_date.desc()).all()


def player_choices(db, by_player, game_ids, all_label):
    """{"__all__": all_label, pid: "Last, First (n)"} for players with any of these games."""
    keep = {pid: len(gids & game_ids) for pid, gids in by_player.items() if gids & game_ids}
    out = {"__all__": all_label}
    if keep:
        for pl in db.query(Player).filter(Player.player_id.in_(keep)).order_by(Player.last_name, Player.first_name):
            out[str(pl.player_id)] = f"{pl.last_name}, {pl.first_name} ({keep[pl.player_id]})"
    return out


def bar(prefix, season_ch, season_default, show_player, player_label):
    """The filter bar: Season, Opponent, (Player), Game, then the summary line
    and Clear filters. Player and Game are output slots the page fills."""
    fields = [
        ui.input_select(f"{prefix}_season", "Season", choices=season_ch, selected=season_default),
        ui.input_select(f"{prefix}_scope", "Opponent", choices=SCOPE_CHOICES),
    ]
    if show_player:
        fields.append(ui.output_ui(f"{prefix}_player_ui"))
    fields.append(ui.output_ui(f"{prefix}_game_ui"))
    return ui.div(
        ui.tags.style(FILTER_CSS),
        ui.div(*fields, class_="gbo-gf-grid"),
        ui.div(ui.output_ui(f"{prefix}_summary"),
               ui.input_action_link(f"{prefix}_clear", "Clear filters", class_="btn-link"),
               class_="gbo-gf-foot"),
        class_="gbo-gf",
    )


def summary(season_ch, season, scope, player_ch, player, n_games):
    bits = [season_ch.get(season, "All seasons")]
    if scope != "all":
        bits.append(SCOPE_CHOICES.get(scope, scope).replace(" only", ""))
    if player_ch and player not in (None, "", "__all__"):
        name = player_ch.get(player, "")
        bits.append(name.rsplit(" (", 1)[0])
    bits.append(f"{n_games} game{'' if n_games == 1 else 's'}")
    return ui.div(*[x for b in bits for x in (ui.tags.b(b), " · ")][:-1], class_="gbo-gf-sum")
