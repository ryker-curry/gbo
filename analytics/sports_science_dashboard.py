"""
GBO -- Sports Scientist dashboard data (Dec 20 2026, Ryker).

Built now, shown to Sports Scientists once stats-only mode is turned off
(the Dashboard page is hidden from them until then); the Administrator can
preview it from the Admin dashboard. Four parts, all read-only, each one
reusing the module that already owns that logic:

  testing_coverage(db)  who's tested in the current testing period, by
                        category (+ VALD ForceDecks / ForceFrame) and who's
                        missing what.
  decline_watch(db)     analytics/athlete_performance.py between the two
                        most recent testing periods (velo -1.5 mph or a
                        key force plate test -5%).
  readiness(db)         WHOOP readiness (analytics/whoop_metrics.team_board)
                        and throwing workload ratio
                        (analytics/throwing_workload_queries.team_table).
  research_status(db)   research data-collection counts
                        (analytics/research_progress), the last VALD
                        import, and Velo vs Testing over/under performers.
"""

from collections import defaultdict
from datetime import date

from assessment_period import period_label

PERIOD_MONTHS = {"Fall": (8, 12), "Spring": (1, 7)}
MISSING_LIST_LIMIT = 12


def period_range(label):
    """"Fall 2026" -> (date(2026, 8, 1), date(2027, 1, 1)) half-open."""
    term, year = label.split()
    y = int(year)
    m0, m1 = PERIOD_MONTHS[term]
    end = date(y + 1, 1, 1) if m1 == 12 else date(y, m1 + 1, 1)
    return date(y, m0, 1), end


def _period_sort_key(label):
    term, year = label.split()
    return int(year), 1 if term == "Fall" else 0


# =============================================================================
# Testing coverage
# =============================================================================

def testing_coverage(db, today=None):
    from models import Assessment, AssessmentCategory, Player, ValdTest
    today = today or date.today()

    players = db.query(Player).filter(Player.active.is_(True)).all()
    by_id = {p.player_id: p for p in players}
    pitcher_ids = {p.player_id for p in players if p.is_pitcher}

    # every period with data, so an empty new period falls back to the last one
    a_dates = [d for (d,) in db.query(Assessment.assessment_date).distinct().all() if d]
    v_dates = [d for (d,) in db.query(ValdTest.test_date).distinct().all() if d]
    periods = sorted({period_label(d) for d in a_dates + v_dates}, key=_period_sort_key)
    current = period_label(today)
    shown = current if current in periods else (periods[-1] if periods else None)
    out = {"current": current, "shown": shown, "fallback": shown is not None and shown != current,
           "n_players": len(players), "categories": [], "missing": []}
    if shown is None:
        return out
    d0, d1 = period_range(shown)

    cats = {c.category_id: c for c in db.query(AssessmentCategory).all()}
    tested = defaultdict(set)   # label -> pids
    eligible = {}               # label -> pids it applies to
    for pid, cid in (db.query(Assessment.player_id, Assessment.category_id)
                     .filter(Assessment.assessment_date >= d0, Assessment.assessment_date < d1).distinct().all()):
        c = cats.get(cid)
        if c is None or pid not in by_id:
            continue
        tested[c.category_name].add(pid)
        eligible[c.category_name] = set(by_id) if c.is_universal else pitcher_ids
    for pid, system in (db.query(ValdTest.player_id, ValdTest.system)
                        .filter(ValdTest.test_date >= d0, ValdTest.test_date < d1).distinct().all()):
        if pid not in by_id:
            continue
        label = f"VALD {system}"
        tested[label].add(pid)
        eligible[label] = set(by_id)

    order = {c.category_name: c.display_order for c in cats.values()}
    for label in sorted(tested, key=lambda k: (k.startswith("VALD"), order.get(k, 99), k)):
        elig = eligible[label]
        done = tested[label] & elig
        out["categories"].append({"category": label, "tested": len(done), "eligible": len(elig),
                                  "pct": round(100 * len(done) / len(elig)) if elig else None})

    missing = defaultdict(list)
    for label in tested:
        for pid in eligible[label] - tested[label]:
            missing[pid].append(label)
    rows = []
    for pid, labels in missing.items():
        p = by_id[pid]
        rows.append({"player_id": pid, "name": f"{p.first_name} {p.last_name}", "last": p.last_name or "",
                     "missing": sorted(labels), "none": not any(pid in s for s in tested.values())})
    rows.sort(key=lambda r: (not r["none"], -len(r["missing"]), r["last"]))
    out["missing"] = rows
    return out


# =============================================================================
# Decline watch
# =============================================================================

def decline_watch(db, changes_fn=None, watch_fn=None):
    """Two most recent testing periods with tests -> athlete_performance's
    decline watch. {"from", "to", "rows", "n_compared"}; from/to None when
    there aren't two periods yet."""
    from analytics import athlete_performance as ap
    tests, _meta = ap.load_tests(db)
    periods = sorted({per for pers in tests.values() for per in pers}, key=_period_sort_key)
    if len(periods) < 2:
        return {"from": None, "to": periods[-1] if periods else None, "rows": [], "n_compared": 0}
    a, b = periods[-2], periods[-1]
    changes, _ = (changes_fn or ap.team_changes)(db, a, b)
    changes = [r for r in changes if r.get("active", True)]
    return {"from": a, "to": b, "rows": (watch_fn or ap.decline_watch)(changes), "n_compared": len(changes)}


# =============================================================================
# Readiness and workload
# =============================================================================

def readiness(db, today=None, board_fn=None, workload_fn=None):
    today = today or date.today()
    from analytics import whoop_metrics as wm
    board = (board_fn or wm.team_board)(db, today)
    counts = defaultdict(int)
    whoop_rows = []
    for r in board:
        rd = r["ready"]
        counts[rd["status"]] += 1
        stale = rd.get("stale_days")
        flagged_health = [h["label"] for h in rd.get("health") or [] if h["status"] in ("watch", "flag")]
        if rd["status"] in (wm.WATCH, wm.FLAG) or flagged_health or (stale is not None and stale >= 2):
            p = r["player"]
            whoop_rows.append({"player_id": p.player_id, "name": f"{p.first_name} {p.last_name}",
                               "status": rd["status"], "label": rd["label"],
                               "recovery": (rd.get("today") or {}).get("recovery"),
                               "sleep_avg_7d": rd.get("sleep_avg_7d"), "health": flagged_health, "stale_days": stale})

    if workload_fn is None:
        from analytics import throwing_workload_queries as twq
        workload_fn = twq.team_table
    workload = []
    n_tracked = 0
    for r in workload_fn(db, today):
        if r.get("ratio") is None:
            continue
        n_tracked += 1
        if r.get("zone") in ("Watch", "Outside"):
            p = r["player"]
            workload.append({"player_id": p.player_id, "name": f"{p.first_name} {p.last_name}",
                             "zone": r["zone"], "ratio": r["ratio"], "last7": r.get("last7"),
                             "chronic_week": r.get("chronic_week")})
    workload.sort(key=lambda r: (r["zone"] != "Outside", -abs((r["ratio"] or 1) - 1)))
    return {"whoop_connected": len(board), "whoop_counts": dict(counts), "whoop_rows": whoop_rows,
            "workload_tracked": n_tracked, "workload_rows": workload,
            "good": wm.GOOD, "watch": wm.WATCH, "flag": wm.FLAG}


# =============================================================================
# Research data status
# =============================================================================

def research_status(db, progress_fn=None, velo_fn=None):
    from models import ValdImport
    if progress_fn is None:
        from analytics import research_progress
        progress_fn = research_progress.progress
    prog = progress_fn(db)
    last_vald = db.query(ValdImport).order_by(ValdImport.created_at.desc()).first()

    if velo_fn is None:
        from analytics import velo_testing
        velo_fn = velo_testing.team
    try:
        rows, info = velo_fn(db)
    except Exception:  # noqa: BLE001 -- model file / data problems shouldn't hide the rest
        db.rollback()
        rows, info = [], {}
    outliers = []
    for r in rows:
        g = r.get("gap_vs_team")
        if g is None or r.get("read") == "In line with his testing":
            continue
        p = r.get("player")
        outliers.append({"player_id": r["player_id"], "name": f"{p.first_name} {p.last_name}" if p else str(r["player_id"]),
                         "gap": g, "read": r["read"], "predicted": r.get("predicted"), "actual": r.get("actual")})
    outliers.sort(key=lambda r: -r["gap"])
    return {"progress": prog,
            "last_vald": ({"when": last_vald.created_at, "system": last_vald.system,
                           "through": last_vald.last_test_date} if last_vald else None),
            "velo_scored": info.get("n_scored", 0), "velo_band": info.get("band"), "velo_outliers": outliers}
