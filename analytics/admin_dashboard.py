"""
GBO -- Administrator dashboard data (Dec 20 2026, Ryker).

The Administrator's dashboard answers "is the platform working and is the
data complete?" -- not the team view coaches get. Three parts, all
read-only:

  freshness(db)      when each data source last came in, flagged only
                     when a real event is missing its data (a Final game
                     with no charting, a WHOOP that stopped syncing...),
                     so it stays quiet in the offseason. Ryker chose
                     event-tied flags over fixed day limits.
  quality_queue(db)  the to-fix list: game charting gaps (reuses
                     analytics/data_health.py), failed/partial imports,
                     roster cleanup, app errors from the last 7 days.
  version_status()   which commit this copy of GBO is running vs the
                     newest commit on GitHub's shiny-migration branch,
                     so a missed Posit Connect redeploy shows up here
                     instead of looking like a bug.

Statuses: "ok" (green), "watch" (yellow), "overdue" (red), "info"
(no rule, just the date). Nothing here writes to the database.
"""

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import func

from models import (
    AppError, BullpenSession, Game, GamePitch, GameVideoClip, Player, PlayerPitchArsenal,
    RapsodoImport, Role, SmartParkImport, User, ValdImport, WhoopConnection,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_INFO_PATH = os.path.join(ROOT, "build_info.json")
GITHUB_REPO = "ryker-curry/gbo"
GITHUB_BRANCH = "shiny-migration"

# Only events this recent can raise a flag -- older gaps belong on Data Health,
# and this keeps the freshness row quiet between seasons.
EVENT_WINDOW_DAYS = 30
GAME_GRACE_DAYS = 1          # a game gets a day to be charted / imported
WHOOP_STALE_DAYS = 2
WHOOP_SANDBOX_SLOTS = 10
IMPORT_LOOKBACK_DAYS = 60
ERROR_LOOKBACK_DAYS = 7

STATUS_ORDER = {"overdue": 0, "watch": 1, "info": 2, "ok": 3}


def _game_label(g):
    if g.is_intrasquad:
        opp = "Intrasquad"
    else:
        opp = (g.opponent_team.team_name if getattr(g, "opponent_team", None) is not None
               and getattr(g.opponent_team, "team_name", None) else g.opponent_name) or "Opponent"
        opp = ("vs " if g.is_home is not False else "at ") + opp
    return f"{g.game_date.strftime('%b %d')} {opp}"


def _ago(when, today):
    if when is None:
        return "never"
    d = when.date() if isinstance(when, datetime) else when
    n = (today - d).days
    return "today" if n <= 0 else "yesterday" if n == 1 else f"{n} days ago"


def _item(key, label, last, status, detail, page=None, today=None):
    return {"key": key, "label": label, "last": last, "last_text": _ago(last, today or date.today()),
            "status": status, "detail": detail, "page": page}


# =============================================================================
# 1. Freshness
# =============================================================================

def freshness(db, today=None):
    today = today or date.today()
    window_start = today - timedelta(days=EVENT_WINDOW_DAYS)
    due_by = today - timedelta(days=GAME_GRACE_DAYS)

    recent_games = (db.query(Game).filter(Game.game_date >= window_start, Game.game_date <= due_by,
                                          Game.status != "Cancelled")
                    .order_by(Game.game_date.desc()).all())
    gids = [g.game_id for g in recent_games]
    pitch_counts = dict(db.query(GamePitch.game_id, func.count(GamePitch.game_pitch_id))
                        .filter(GamePitch.game_id.in_(gids)).group_by(GamePitch.game_id).all()) if gids else {}
    sp_games = {gid for (gid,) in db.query(SmartParkImport.game_id).filter(SmartParkImport.game_id.in_(gids)).all()} if gids else set()
    raps_games = {gid for (gid,) in db.query(RapsodoImport.game_id).filter(RapsodoImport.game_id.in_(gids)).all()} if gids else set()
    clip_games = {gid for (gid,) in db.query(GameVideoClip.game_id).filter(GameVideoClip.game_id.in_(gids)).all()} if gids else set()
    sp_live = db.query(SmartParkImport.import_id).first() is not None

    items = []

    # -- Game charting --------------------------------------------------------
    last_charted = (db.query(func.max(Game.game_date)).join(GamePitch, GamePitch.game_id == Game.game_id).scalar())
    uncharted = [g for g in recent_games if g.status == "Final" and not pitch_counts.get(g.game_id)]
    not_final = [g for g in recent_games if g.status in ("Scheduled", "In Progress", "Paused") and pitch_counts.get(g.game_id)]
    problems = []
    if uncharted:
        problems.append(f"{len(uncharted)} Final game{'s' if len(uncharted) != 1 else ''} with no pitches: "
                        + ", ".join(_game_label(g) for g in uncharted[:3]))
    if not_final:
        problems.append(f"{len(not_final)} charted game{'s' if len(not_final) != 1 else ''} not marked Final: "
                        + ", ".join(_game_label(g) for g in not_final[:3]))
    items.append(_item("charting", "Game charting", last_charted,
                       "overdue" if uncharted else "watch" if not_final else "ok",
                       " · ".join(problems) or "Every recent game is charted and marked Final.", "Game Tracking", today))

    # -- SmartPark --------------------------------------------------------------
    last_sp = db.query(func.max(SmartParkImport.uploaded_at)).scalar()
    if not sp_live:
        items.append(_item("smartpark", "SmartPark", None, "info", "Not set up yet -- flags start after the first import.",
                           "Import SmartPark Game", today))
    else:
        # only games played since SmartPark went live (its first imported game)
        live_from = (db.query(func.min(Game.game_date)).join(SmartParkImport, SmartParkImport.game_id == Game.game_id).scalar())
        missing = [g for g in recent_games if g.status == "Final" and g.is_home is True and not g.is_intrasquad
                   and g.game_id not in sp_games and live_from and g.game_date >= live_from]
        items.append(_item("smartpark", "SmartPark", last_sp, "overdue" if missing else "ok",
                           (f"{len(missing)} home game{'s' if len(missing) != 1 else ''} with no SmartPark file: "
                            + ", ".join(_game_label(g) for g in missing[:3])) if missing
                           else "Every recent home game has its SmartPark file.", "Import SmartPark Game", today))

    # -- Rapsodo ----------------------------------------------------------------
    last_raps = db.query(func.max(RapsodoImport.uploaded_at)).scalar()
    intra_missing = [g for g in recent_games if g.is_intrasquad and g.status == "Final"
                     and g.game_id not in raps_games and g.game_id not in sp_games]
    items.append(_item("rapsodo", "Rapsodo", last_raps, "watch" if intra_missing else "ok",
                       (f"{len(intra_missing)} intrasquad{'s' if len(intra_missing) != 1 else ''} with no Rapsodo or SmartPark data: "
                        + ", ".join(_game_label(g) for g in intra_missing[:3])) if intra_missing
                       else "No recent intrasquad is missing its pitch data.", "Import Rapsodo Data", today))

    # -- VALD (no event to tie to -- date only) ---------------------------------
    last_vald = db.query(ValdImport).order_by(ValdImport.created_at.desc()).first()
    items.append(_item("vald", "VALD", last_vald.created_at if last_vald else None, "info",
                       (f"Last file: {last_vald.system}, tests through "
                        f"{last_vald.last_test_date.strftime('%b %d, %Y') if last_vald.last_test_date else '?'}")
                       if last_vald else "No VALD file imported yet.", "Import VALD", today))

    # -- WHOOP ------------------------------------------------------------------
    conns = (db.query(WhoopConnection).filter(WhoopConnection.active.is_(True)).all())
    cutoff = datetime.utcnow() - timedelta(days=WHOOP_STALE_DAYS)
    stale = [c for c in conns if c.status != "connected" or c.last_error or not c.last_synced_at or c.last_synced_at < cutoff]
    last_sync = max((c.last_synced_at for c in conns if c.last_synced_at), default=None)
    if not conns:
        w_status, w_detail = "info", "No players connected."
    else:
        names = []
        for c in stale[:3]:
            p = c.player
            names.append(f"{p.first_name} {p.last_name}" if p else (c.whoop_name or "player"))
        w_status = "overdue" if stale else "ok"
        w_detail = (f"{len(conns)} of {WHOOP_SANDBOX_SLOTS} sandbox slots used"
                    + (f" · not syncing: {', '.join(names)}" + (f" +{len(stale) - 3}" if len(stale) > 3 else "") if stale else ""))
    items.append(_item("whoop", "WHOOP", last_sync, w_status, w_detail, "Recovery Board", today))

    # -- Game clips -------------------------------------------------------------
    last_clip = db.query(func.max(GameVideoClip.uploaded_at)).scalar()
    no_clips = [g for g in recent_games if g.status == "Final" and not g.is_intrasquad
                and pitch_counts.get(g.game_id) and g.game_id not in clip_games]
    items.append(_item("clips", "Game clips", last_clip, "watch" if no_clips else "ok",
                       (f"{len(no_clips)} charted game{'s' if len(no_clips) != 1 else ''} with no clips: "
                        + ", ".join(_game_label(g) for g in no_clips[:3])) if no_clips
                       else "Every recent charted game has clips.", "Video Import", today))
    return items


# =============================================================================
# 2. Data quality queue
# =============================================================================

def _season_start(db, today):
    from models import Season
    seasons = db.query(Season).all()
    for s in seasons:
        if s.start_date and s.end_date and s.start_date <= today <= s.end_date:
            return s.start_date
    dated = [s.start_date for s in seasons if s.start_date and s.start_date <= today]
    return max(dated) if dated else today - timedelta(days=180)


def game_issues(db, today=None, check_range=None):
    """One queue row per game this season that isn't green on Data Health."""
    today = today or date.today()
    if check_range is None:
        from analytics.data_health import check_range
    rows = []
    for r in check_range(db, _season_start(db, today), today):
        if r["grade"] == "green":
            continue
        g = r["game"]
        top = sorted((c for c in r["checks"] if c["missing"]),
                     key=lambda c: -(c.get("weight") or 1) * c["missing"])[:2]
        rows.append({"area": "Game charting", "severity": "overdue" if r["grade"] == "red" else "watch",
                     "item": f"{_game_label(g)} -- {r['score']:.0f}% complete",
                     "detail": "; ".join(f"{c['label']} ({c['missing']})" if c["key"] != "final" else c["label"] for c in top),
                     "page": "Game Tracking", "game_id": g.game_id, "when": g.game_date})
    return rows


def import_issues(db, today=None):
    today = today or date.today()
    since = datetime.combine(today - timedelta(days=IMPORT_LOOKBACK_DAYS), datetime.min.time())
    rows = []
    for imp in (db.query(RapsodoImport).filter(RapsodoImport.uploaded_at >= since,
                                                RapsodoImport.status.in_(("partial", "failed")))
                .order_by(RapsodoImport.uploaded_at.desc()).all()):
        p = imp.player
        first = (imp.error_summary or "").strip().splitlines()
        rows.append({"area": "Imports", "severity": "overdue" if imp.status == "failed" else "watch",
                     "item": f"Rapsodo {imp.status}: {imp.original_filename}"
                             + (f" ({p.first_name} {p.last_name})" if p else ""),
                     "detail": f"{imp.rejected_row_count} of {imp.row_count} rows rejected"
                               + (f" -- {first[0][:140]}" if first else ""),
                     "page": "Import Rapsodo Data", "when": imp.uploaded_at.date()})
    for imp in (db.query(SmartParkImport).filter(SmartParkImport.uploaded_at >= since,
                                                  SmartParkImport.status != "success")
                .order_by(SmartParkImport.uploaded_at.desc()).all()):
        warn = [w for w in (imp.warnings or "").splitlines() if w.strip()]
        rows.append({"area": "Imports", "severity": "watch",
                     "item": f"SmartPark {imp.status}: {imp.original_filename}",
                     "detail": f"{len(warn)} warning{'s' if len(warn) != 1 else ''}" + (f" -- {warn[0][:140]}" if warn else ""),
                     "page": "Import SmartPark Game", "game_id": imp.game_id, "when": imp.uploaded_at.date()})
    return rows


def _name_key(first, last):
    return re.sub(r"[^a-z]", "", f"{first or ''}{last or ''}".lower())


def roster_issues(db):
    rows = []
    players = db.query(Player).filter(Player.active.is_(True)).all()

    by_name = defaultdict(list)
    for p in players:
        by_name[_name_key(p.first_name, p.last_name)].append(p)
    for group in by_name.values():
        if len(group) > 1:
            p = group[0]
            rows.append({"area": "Roster", "severity": "watch",
                         "item": f"Possible duplicate: {p.first_name} {p.last_name} ({len(group)} active players)",
                         "detail": "Player IDs " + ", ".join(str(x.player_id) for x in group)
                                   + " -- merge or deactivate the extra in Player setup.",
                         "page": "Player setup"})

    pitcher_ids = [p.player_id for p in players if p.is_pitcher]
    with_arsenal = {pid for (pid,) in db.query(PlayerPitchArsenal.player_id)
                    .filter(PlayerPitchArsenal.player_id.in_(pitcher_ids), PlayerPitchArsenal.active.is_(True))
                    .distinct().all()} if pitcher_ids else set()
    no_arsenal = sorted((p for p in players if p.is_pitcher and p.player_id not in with_arsenal),
                        key=lambda p: (p.last_name, p.first_name))
    if no_arsenal:
        rows.append({"area": "Roster", "severity": "watch",
                     "item": f"{len(no_arsenal)} pitcher{'s' if len(no_arsenal) != 1 else ''} with no pitch arsenal",
                     "detail": ", ".join(f"{p.first_name} {p.last_name}" for p in no_arsenal[:6])
                               + (f" +{len(no_arsenal) - 6}" if len(no_arsenal) > 6 else "")
                               + " -- Game Tracking's pitch-type list falls back to every pitch type.",
                     "page": "Player setup"})

    unlinked = (db.query(User).join(Role, Role.role_id == User.role_id)
                .filter(Role.role_name == "Player", User.active.is_(True), User.player_id.is_(None))
                .order_by(User.last_name).all())
    if unlinked:
        rows.append({"area": "Roster", "severity": "overdue",
                     "item": f"{len(unlinked)} player account{'s' if len(unlinked) != 1 else ''} not linked to a player",
                     "detail": ", ".join(f"{u.first_name} {u.last_name}" for u in unlinked[:6])
                               + " -- they log in to an empty page until linked in User Management.",
                     "page": "User Management"})
    return rows


def error_issues(db, today=None):
    today = today or date.today()
    since = datetime.combine(today - timedelta(days=ERROR_LOOKBACK_DAYS), datetime.min.time())
    groups = (db.query(AppError.fingerprint, func.count(AppError.error_id), func.max(AppError.created_at))
              .filter(AppError.created_at >= since).group_by(AppError.fingerprint)
              .order_by(func.count(AppError.error_id).desc()).all())
    rows = []
    for fp, n, last in groups:
        e = (db.query(AppError).filter(AppError.fingerprint == fp)
             .order_by(AppError.created_at.desc()).first())
        msg = (e.message or "").strip().splitlines()
        rows.append({"area": "App errors", "severity": "overdue" if n >= 5 else "watch",
                     "item": f"{e.error_type or 'Error'} on {e.page or e.output_name or 'unknown page'} ({n}x)",
                     "detail": (msg[0][:140] if msg else "") + (f" -- {e.location}" if e.location else ""),
                     "page": None, "when": last.date() if last else None})
    return rows


def quality_queue(db, today=None, check_range=None):
    """Every to-fix row, worst first. A part that fails shows as its own row
    instead of taking the dashboard down."""
    rows = []
    for name, fn in (("Game charting", lambda: game_issues(db, today, check_range)),
                     ("Imports", lambda: import_issues(db, today)),
                     ("Roster", lambda: roster_issues(db)),
                     ("App errors", lambda: error_issues(db, today))):
        try:
            rows.extend(fn())
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            rows.append({"area": name, "severity": "watch", "item": f"{name} check couldn't run",
                         "detail": str(exc)[:160], "page": None})
    rows.sort(key=lambda r: (STATUS_ORDER.get(r["severity"], 9), r["area"]))
    return rows


# =============================================================================
# 3. Deployed version
# =============================================================================

def read_build_info(path=BUILD_INFO_PATH):
    """build_info.json is rewritten by the pre-commit hook
    (scripts/build_stamp.py) on every commit: the commit it was built on
    top of ("parent") and when. Missing file -> None."""
    try:
        with open(path) as f:
            info = json.load(f)
        return info if info.get("parent") else None
    except (OSError, ValueError):
        return None


def _github_compare(parent, timeout=4):
    url = f"https://api.github.com/repos/{GITHUB_REPO}/compare/{parent}...{GITHUB_BRANCH}"
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "GBO-admin-dashboard"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


_cache = {"at": 0.0, "key": None, "value": None}
CACHE_SECONDS = 600   # GitHub allows 60 unauthenticated calls/hour


def version_status(info=None, fetch=None, now=None):
    """{"status", "headline", "detail", "stamp"}. The running commit is the
    one right after `parent`, so GitHub being `ahead_by` N commits from
    parent means N-1 newer commits than what's running."""
    info = info if info is not None else read_build_info()
    if not info:
        return {"status": "info", "headline": "No build stamp yet",
                "detail": "Appears after your next commit (the pre-commit hook writes build_info.json).", "stamp": None}
    stamp = info.get("committed_at")
    now = now or time.time()
    key = info.get("parent")
    if fetch is None:
        if _cache["key"] == key and now - _cache["at"] < CACHE_SECONDS and _cache["value"] is not None:
            return _cache["value"]
        fetch = _github_compare
    try:
        data = fetch(key)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            out = {"status": "watch", "headline": "This version isn't on GitHub",
                   "detail": "It was committed locally but not pushed yet (or the commit was amended).", "stamp": stamp}
        else:
            out = {"status": "info", "headline": "Couldn't check GitHub", "detail": f"GitHub said {exc.code}.", "stamp": stamp}
        return out
    except Exception as exc:  # noqa: BLE001 -- offline, timeout, etc.
        return {"status": "info", "headline": "Couldn't check GitHub", "detail": str(exc)[:120], "stamp": stamp}

    newer = max(int(data.get("ahead_by") or 0) - 1, 0)
    commits = data.get("commits") or []
    latest = commits[-1] if commits else None
    latest_msg = ((latest or {}).get("commit", {}).get("message") or "").splitlines()[0][:90] if latest else ""
    latest_when = (latest or {}).get("commit", {}).get("committer", {}).get("date") if latest else None
    if newer == 0:
        out = {"status": "ok", "headline": "Up to date with GitHub",
               "detail": f"Running the newest commit on {GITHUB_BRANCH}.", "stamp": stamp}
    else:
        out = {"status": "overdue", "headline": f"Redeploy needed: {newer} newer commit{'s' if newer != 1 else ''} on GitHub",
               "detail": f"Newest: \"{latest_msg}\"" + (f" ({latest_when[:10]})" if latest_when else "")
                         + ". Redeploy on Posit Connect Cloud.", "stamp": stamp}
    _cache.update(at=now, key=key, value=out)
    return out
