"""
GBO -- Sports Scientist dashboard (Dec 20 2026, Ryker). Data:
analytics/sports_science_dashboard.py; this file only renders it.

Sports Scientists see it once stats-only mode is off; until then the
Administrator previews it from the Admin dashboard's view picker.
Sections: testing coverage, decline watch, readiness and workload,
research data status. Links reuse admin_dashboard_display's admin_go
click handling (pages and player profiles).
"""

from shiny import ui

import ui_helpers
from admin_dashboard_display import _go, click_script
from analytics import sports_science_dashboard as ssd


def _pct_bar(pct):
    pct = pct or 0
    cls = "good" if pct >= 90 else "watch" if pct >= 60 else "flag"
    return ui.div(ui.div(style=f"width:{pct}%;height:100%;background:var(--gbo-status-{cls});border-radius:4px;"),
                  style="width:120px;height:8px;background:var(--gbo-border);border-radius:4px;display:inline-block;"
                        "vertical-align:middle;margin-right:8px;")


def _table(headers, rows):
    return ui.div(ui.tags.table(
        ui.tags.thead(ui.tags.tr(*(ui.tags.th(h) for h in headers))),
        ui.tags.tbody(*(ui.tags.tr(*(ui.tags.td(c) for c in r)) for r in rows)),
        class_="table table-sm gbo-table"), class_="table-responsive")


def _signed(v, spec="{:+.1f}"):
    return "—" if v is None else spec.format(v)


# ---- 1. Testing coverage ------------------------------------------------------

def coverage_section(cov):
    right = None
    title = f"Testing coverage -- {cov['shown']}" if cov.get("shown") else "Testing coverage"
    if not cov.get("shown"):
        return ui.div(ui_helpers.section_title(title, right), ui_helpers.empty_state("No tests entered yet."))
    note = (ui.p(f"No {cov['current']} tests yet -- showing {cov['shown']}.", class_="text-muted small")
            if cov.get("fallback") else None)
    cat_rows = [(c["category"], ui.span(_pct_bar(c["pct"]), f"{c['tested']} of {c['eligible']}"))
                for c in cov["categories"]]
    miss = cov["missing"]
    miss_rows = [(_go(None, player_id=r["player_id"], label=r["name"], small=False),
                  "Nothing tested yet" if r["none"] else ", ".join(r["missing"]))
                 for r in miss[:ssd.MISSING_LIST_LIMIT]]
    return ui.div(
        ui_helpers.section_title(title, right),
        note,
        ui.div(
            ui_helpers.card(_table(("Category", "Tested"), cat_rows), title="By category"),
            ui_helpers.card(
                _table(("Player", "Missing"), miss_rows) if miss_rows
                else ui_helpers.empty_state("Everyone has every test this period."),
                ui.p(f"Showing {ssd.MISSING_LIST_LIMIT} of {len(miss)}.", class_="text-muted small")
                if len(miss) > ssd.MISSING_LIST_LIMIT else None,
                title=f"Missing a test ({len(miss)})", right=_go("Assessments", label="Assessments")),
            style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px;",
        ),
    )


# ---- 2. Decline watch -----------------------------------------------------------

LEVEL_CHIP = {"Both down": "flag", "Velo down": "watch", "Test down": "watch"}


def decline_section(dw):
    link = _go("Athlete vs Performance", label="Athlete vs Performance")
    if not dw.get("from"):
        body = ui_helpers.empty_state("Needs two testing periods to compare"
                                      + (f" -- only {dw['to']} so far." if dw.get("to") else "."))
        sub = None
    else:
        sub = f"{dw['from']} → {dw['to']} · {dw['n_compared']} pitchers tested in both"
        rows = []
        for r in dw["rows"]:
            drops = ", ".join(f"{k} {v:+.0f}%" for k, v in r["drops"]) or "—"
            rows.append((_go(None, player_id=r["pid"], label=r["name"], small=False),
                         ui_helpers.status_chip(LEVEL_CHIP.get(r["level"], "watch"), r["level"]),
                         _signed(r["velo_change"]) + (" mph" if r["velo_change"] is not None else ""), drops))
        body = (_table(("Pitcher", "Flag", "Fastball velo", "Key tests down"), rows) if rows
                else ui_helpers.empty_state("No one is down 1.5 mph or 5% on a key force plate test."))
    return ui.div(ui_helpers.section_title("Decline watch", sub),
                  ui_helpers.card(body, ui.p("Velo down 1.5+ mph, or CMJ peak power/kg, RSI-mod, IMTP/kg or jump "
                                             "height down 5%+.", class_="text-muted small"), right=link,
                                  title="Flagged pitchers"),
                  style="margin-top:16px;")


# ---- 3. Readiness and workload --------------------------------------------------

def readiness_section(rd):
    c = rd["whoop_counts"]
    tiles = ui.div(
        ui_helpers.kpi_tile("Ready", str(c.get(rd["good"], 0)), status="good" if c.get(rd["good"]) else None),
        ui_helpers.kpi_tile("Monitor", str(c.get(rd["watch"], 0)), status="watch" if c.get(rd["watch"]) else None),
        ui_helpers.kpi_tile("Back off", str(c.get(rd["flag"], 0)), status="flag" if c.get(rd["flag"]) else None),
        ui_helpers.kpi_tile("WHOOP connected", str(rd["whoop_connected"])),
        class_="gbo-kpi-row",
    )
    w_rows = []
    for r in rd["whoop_rows"]:
        notes = []
        if r["health"]:
            notes.append("Health: " + ", ".join(r["health"]))
        if r["stale_days"] is not None and r["stale_days"] >= 2:
            notes.append(f"No data for {r['stale_days']} days")
        cls = {rd["flag"]: "flag", rd["watch"]: "watch"}.get(r["status"], "neutral")
        w_rows.append((_go(None, player_id=r["player_id"], label=r["name"], small=False),
                       ui_helpers.status_chip(cls, r["label"]),
                       "—" if r["recovery"] is None else f"{r['recovery']:.0f}%",
                       "—" if r["sleep_avg_7d"] is None else f"{r['sleep_avg_7d']:.1f} h",
                       "; ".join(notes) or "—"))
    whoop_card = ui_helpers.card(
        tiles,
        _table(("Player", "Readiness", "Recovery", "Sleep (7-day)", "Notes"), w_rows) if w_rows
        else ui.p("No one to watch." if rd["whoop_connected"] else "No players connected to WHOOP yet.",
                  class_="text-muted small", style="margin-top:8px;"),
        title="WHOOP readiness", right=_go("Recovery Board", label="Recovery Board"))

    t_rows = [(_go(None, player_id=r["player_id"], label=r["name"], small=False),
               ui_helpers.status_chip("flag" if r["zone"] == "Outside" else "watch", r["zone"]),
               f"{r['ratio']:.2f}", "—" if r["last7"] is None else f"{r['last7']:.0f}",
               "—" if r["chronic_week"] is None else f"{r['chronic_week']:.0f}")
              for r in rd["workload_rows"]]
    workload_card = ui_helpers.card(
        _table(("Pitcher", "Zone", "Ratio", "Throws (7 days)", "Usual week"), t_rows) if t_rows
        else ui.p(f"All {rd['workload_tracked']} tracked pitchers are in range (0.8-1.2)." if rd["workload_tracked"]
                  else "No throwing workload tracked yet.", class_="text-muted small"),
        title="Throwing workload", right=_go("Throwing Workload", label="Throwing Workload"))
    return ui.div(ui_helpers.section_title("Readiness and workload", "Soreness check-ins join here once they're built"),
                  ui.div(whoop_card, workload_card,
                         style="display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:12px;"),
                  style="margin-top:16px;")


# ---- 4. Research data status ----------------------------------------------------

def research_section(rs, can_open_velo=False):
    pr = rs["progress"] or {}
    n = pr.get("n_pitchers") or 0
    tiles = ui.div(
        ui_helpers.kpi_tile("Active pitchers", str(n)),
        ui_helpers.kpi_tile("With fastball velo", f"{pr.get('velo', 0)} / {n}"),
        ui_helpers.kpi_tile("With any test", f"{pr.get('tested_any', 0)} / {n}"),
        ui_helpers.kpi_tile("Both (usable)", f"{pr.get('both_any', 0)} / {n}"),
        class_="gbo-kpi-row",
    )
    lv = rs.get("last_vald")
    vald_line = (f"Last VALD import: {lv['system']}, {lv['when'].strftime('%b %d')}"
                 + (f" (tests through {lv['through'].strftime('%b %d')})" if lv.get("through") else "")
                 if lv else "No VALD file imported yet.")
    low = sorted(((t, k) for _c, t, k in pr.get("rows", [])), key=lambda x: x[1])[:5]
    low_line = ("Fewest pitchers tested: " + ", ".join(f"{t} ({k})" for t, k in low)) if low else None
    data_card = ui_helpers.card(tiles, ui.p(vald_line, class_="text-muted small", style="margin-top:8px;"),
                                ui.p(low_line, class_="text-muted small") if low_line else None,
                                title="Study data collected", right=_go("Research Project", label="Research Project"))

    o_rows = [(_go(None, player_id=r["player_id"], label=r["name"], small=False), r["read"],
               _signed(r["gap"]) + " mph",
               "—" if r["predicted"] is None else f"{r['predicted']:.1f}",
               "—" if r["actual"] is None else f"{r['actual']:.1f}")
              for r in rs["velo_outliers"]]
    band = rs.get("velo_band")
    velo_card = ui_helpers.card(
        _table(("Pitcher", "Read", "vs staff gap", "Predicted", "Actual max"), o_rows) if o_rows
        else ui.p(f"All {rs['velo_scored']} scored pitchers are in line with their testing." if rs["velo_scored"]
                  else "No pitchers scored yet (needs a CMJ and fall fastballs).", class_="text-muted small"),
        ui.p(f"Outside ±{band:.1f} mph of what force plate testing predicts, after the staff-wide gap."
             if band else "", class_="text-muted small"),
        title="Velo vs testing: over and under",
        right=_go("Velo vs Testing", label="Velo vs Testing") if can_open_velo else None)
    return ui.div(ui_helpers.section_title("Research data status"),
                  ui.div(data_card, velo_card,
                         style="display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:12px;"),
                  style="margin-top:16px;")


def build(db, ns, role_name=None):
    """role_name: Velo vs Testing is an Administrator-only page for now,
    so its link only shows for Administrator."""
    out = []
    for name, data_fn, render_fn in (
            ("Testing coverage", ssd.testing_coverage, coverage_section),
            ("Decline watch", ssd.decline_watch, decline_section),
            ("Readiness and workload", ssd.readiness, readiness_section),
            ("Research data status", ssd.research_status,
             lambda rs: research_section(rs, can_open_velo=role_name == "Administrator"))):
        try:
            out.append(render_fn(data_fn(db)))
        except Exception as exc:  # noqa: BLE001 -- one section never takes the dashboard down
            db.rollback()
            out.append(ui.div(ui_helpers.section_title(name),
                              ui_helpers.empty_state(f"{name} unavailable: {exc}"), style="margin-top:16px;"))
    out.append(click_script(ns("body"), ns("admin_go")))
    return ui.div(*out)
