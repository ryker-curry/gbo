"""
GBO -- Administrator dashboard (Dec 20 2026, Ryker). Replaces the generic
staff view for the Administrator role only: platform health instead of
team data. Data comes from analytics/admin_dashboard.py; this file only
renders it.

Order: deployed-version strip, data freshness row, data quality queue.
Every "Open" link carries data-page (a sidebar page title) and, for
games, data-game-id; dashboard.py's admin_go effect does the navigation.
"""

from shiny import ui

import ui_helpers
from analytics import admin_dashboard as adm

CHIP = {"ok": ("good", "OK"), "watch": ("watch", "Check"), "overdue": ("flag", "Overdue"), "info": ("neutral", "Info")}
QUEUE_LIMIT = 40


def _chip(status):
    cls, label = CHIP.get(status, ("neutral", status))
    return ui_helpers.status_chip(cls, label)


def _go(page, game_id=None, label="Open", player_id=None, small=True):
    """Link handled by dashboard.py's admin_go effect (shared by the
    Sports Scientist dashboard). player_id opens that player's profile."""
    if not page and not player_id:
        return None
    attrs = {"href": "#", "class": "gbo-admin-go" + (" small" if small else ""), "data-page": page or "Player Profile"}
    if game_id:
        attrs["data-game-id"] = str(game_id)
    if player_id:
        attrs["data-player-id"] = str(player_id)
    return ui.tags.a(label, **attrs)


def version_strip(v):
    stamp = v.get("stamp")
    return ui_helpers.card(
        ui.div(
            _chip(v["status"]),
            ui.strong(v["headline"]),
            ui.span(v.get("detail") or "", class_="text-muted small"),
            ui.span(f"Live build committed {stamp[:16].replace('T', ' ')} UTC" if stamp else "",
                    class_="text-muted small", style="margin-left:auto;"),
            style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;",
        ),
        title="Deployed version", small=True,
    )


def freshness_row(items):
    tiles = []
    for it in items:
        tiles.append(ui.div(
            ui.div(ui.strong(it["label"]), _chip(it["status"]),
                   style="display:flex;justify-content:space-between;align-items:center;gap:8px;"),
            ui.div(f"Last in: {it['last_text']}", style="font-size:1.05rem;font-weight:700;margin:6px 0 4px;"),
            ui.div(it["detail"], class_="text-muted small", style="min-height:2.4em;"),
            ui.div(_go(it.get("page")), style="margin-top:6px;"),
            class_="gbo-card sm",
        ))
    return ui.div(
        ui_helpers.section_title("Data freshness", "Flags only when a recent game or event is missing its data"),
        ui.div(*tiles, style="display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:12px;"),
        style="margin-top:16px;",
    )


def quality_queue(rows):
    counts = {}
    for r in rows:
        counts[r["area"]] = counts.get(r["area"], 0) + 1
    summary = " · ".join(f"{a}: {n}" for a, n in counts.items()) or None
    if not rows:
        body = ui_helpers.empty_state("Nothing to fix right now.")
    else:
        trs = []
        for r in rows[:QUEUE_LIMIT]:
            trs.append(ui.tags.tr(
                ui.tags.td(_chip(r["severity"])),
                ui.tags.td(r["area"], class_="text-muted small"),
                ui.tags.td(ui.strong(r["item"]), ui.div(r.get("detail") or "", class_="text-muted small")),
                ui.tags.td(r["when"].strftime("%b %d") if r.get("when") else "", class_="text-muted small"),
                ui.tags.td(_go(r.get("page"), r.get("game_id"), "Fix") if r.get("page") else ""),
            ))
        body = ui.div(
            ui.tags.table(
                ui.tags.thead(ui.tags.tr(*(ui.tags.th(h) for h in ("", "Area", "What", "When", "")))),
                ui.tags.tbody(*trs),
                class_="table table-sm gbo-table",
            ),
            ui.p(f"Showing {QUEUE_LIMIT} of {len(rows)}.", class_="text-muted small") if len(rows) > QUEUE_LIMIT else None,
            class_="table-responsive",
        )
    return ui.div(
        ui_helpers.section_title("Data quality queue", summary),
        ui_helpers.card(body, ui.div(_go("Data Health", label="Open Data Health for every game check"),
                                     style="margin-top:6px;")),
        style="margin-top:16px;",
    )


def click_script(root_id, input_id):
    return ui.tags.script(f"""
    (function(){{
      var root = document.getElementById('{root_id}'); if (!root || root.__gboAdmin) return; root.__gboAdmin = true;
      root.addEventListener('click', function(e){{
        var a = e.target.closest ? e.target.closest('.gbo-admin-go') : null;
        if (!a) return;
        e.preventDefault();
        var gid = a.getAttribute('data-game-id'), pid = a.getAttribute('data-player-id');
        Shiny.setInputValue('{input_id}', {{page: a.getAttribute('data-page'), game_id: gid ? parseInt(gid) : null,
                                           player_id: pid ? parseInt(pid) : null, t: Date.now()}}, {{priority: 'event'}});
      }});
    }})();""")


def build(db, ns):
    """All three sections; each one fails on its own without taking the
    dashboard down."""
    out = []
    try:
        out.append(version_strip(adm.version_status()))
    except Exception as exc:  # noqa: BLE001
        out.append(ui_helpers.empty_state(f"Version check unavailable: {exc}"))
    try:
        out.append(freshness_row(adm.freshness(db)))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        out.append(ui_helpers.empty_state(f"Data freshness unavailable: {exc}"))
    try:
        out.append(quality_queue(adm.quality_queue(db)))
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        out.append(ui_helpers.empty_state(f"Data quality queue unavailable: {exc}"))
    out.append(click_script(ns("body"), ns("admin_go")))
    return ui.div(*out)
