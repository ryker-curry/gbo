"""
GBO -- Extra bases taken: load and update PSU's box-score plays (Dec 2026, Ryker).

Spring 2026 came from the Chrome box-score pull (scripts/build_xbt.py ->
data/xbt_psu_2026.csv -> migrations/migrate_xbt.py). From spring 2027 the
Running Game page's "Update from box scores" button calls update_from_site():
GBO reads PSU's schedule page on pittstategorillas.com, opens every box score
it hasn't loaded yet (home and road), and adds each extra-base chance.
Rules: analytics/xbt.py. Unclear plays come in as review_status 'needs_review'
and stay out of every number until staff count or drop them.
"""
from __future__ import annotations

import csv
import json
import os
import re
import urllib.request
from datetime import date, datetime
from html.parser import HTMLParser

from sqlalchemy import text

from analytics import xbt

SITE = "https://pittstategorillas.com"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"
D2_FILE = os.path.join(os.path.dirname(__file__), "xbt_d2_2026.json")
COLS = ["season", "game_date", "box_score_url", "half_no", "row_no", "inning", "bat_team", "field_team",
        "is_psu_batting", "runner_name", "player_id", "chance", "result", "hit_to", "flags", "play_text",
        "review_status"]


# ------------------------------------------------------------------ box-score HTML
class _Tables(HTMLParser):
    """Every <table>'s caption and its rows' cell texts."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self._t, self._row, self._cell, self._cap = [], None, None, None, None
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        elif tag == "table":
            self._t = {"cap": "", "rows": []}
        elif self._t is not None:
            if tag == "caption":
                self._cap = []
            elif tag == "tr":
                self._row = []
            elif tag in ("td", "th") and self._row is not None:
                self._cell = []

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif self._t is None:
            return
        elif tag == "caption" and self._cap is not None:
            self._t["cap"] = " ".join("".join(self._cap).split()); self._cap = None
        elif tag in ("td", "th") and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split())); self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self._t["rows"].append(self._row)
            self._row = None
        elif tag == "table":
            self.tables.append(self._t); self._t = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._cell is not None:
            self._cell.append(data)
        elif self._cap is not None:
            self._cap.append(data)


def parse_boxscore_html(html: str):
    """(title, halves) in the same shape as the Chrome pull: halves = [(caption, [[play, score_a, score_b], ...])]."""
    p = _Tables()
    p.feed(html)
    halves, seen = [], set()
    for t in p.tables:
        cap = t["cap"]
        if not re.search(r" - (Top|Bottom) of", cap) or cap in seen:
            continue
        seen.add(cap)
        rows = []
        for cells in t["rows"]:
            play = next((c for c in cells if len(c) > 8 and re.search(r"[a-z]", c)), None)
            nums = [c for c in cells if re.fullmatch(r"\d+", c)]
            if play and len(nums) >= 2:
                rows.append([play, nums[-2], nums[-1]])
        if rows:
            halves.append((cap, rows))
    return " ".join(p.title.split()), halves


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def schedule_links(season: int) -> list[str]:
    html = _get(f"{SITE}/sports/baseball/schedule/{season}")
    links = re.findall(r'href="(/sports/baseball/stats/\d{4}/[^"]+/boxscore/\d+)"', html)
    return list(dict.fromkeys(links))


# ------------------------------------------------------------------ names
def d2_teams() -> dict:
    try:
        return json.load(open(D2_FILE))["teams"]
    except (OSError, ValueError, KeyError):
        return {}


def _slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower().replace("&", "").replace("'", "")).strip("-")


def team_from_url(url: str, names) -> str | None:
    """The opponent in a box score's address ('/stats/2026/missouri-southern/boxscore/14886') -> D2 team name."""
    m = re.search(r"/stats/\d{4}/([^/]+)/boxscore", url or "")
    if not m:
        return None
    s = re.sub(r"-(\d+)$", "", m.group(1))
    slugs = {_slugify(t): t for t in names}
    if s in slugs:
        return slugs[s]
    c = {t for k, t in slugs.items() if s.startswith(k + "-") or k.startswith(s + "-") or (s.startswith(k) and len(k) >= 6)}
    return c.pop() if len(c) == 1 else None


def player_matcher(db):
    """name as written ('D. Brewer', 'Grant Nottlemann', 'Brewer, D') -> players.player_id, or None."""
    people = db.execute(text("SELECT player_id, first_name, last_name FROM players")).fetchall()

    def match(name):
        ln = re.sub(r"[^a-z]", "", xbt.last_name(name))
        n = xbt.clean_name(name)
        fi = (n.split(",")[1].strip()[:1] if "," in n else n.strip()[:1]).lower()
        hits = []
        for pid, first, last in people:
            L = re.sub(r"[^a-z]", "", (last or "").lower())
            if not L or not ln:
                continue
            if L == ln or (L[:6] == ln[:6] and abs(len(L) - len(ln)) <= 1 and len(ln) >= 5):
                if not fi or (first or "")[:1].lower() == fi:
                    hits.append(pid)
        return hits[0] if len(set(hits)) == 1 else None
    return match


# ------------------------------------------------------------------ rows
def rows_from_game(halves, title, url, match, season=None):
    names = d2_teams()
    opp = team_from_url(url, names)
    out = []
    for c in xbt.parse_game(halves, title, url):
        psu_bat = "pittsburg" in c["team"].lower()
        bat = "Pittsburg State" if psu_bat else (opp or c["team"])
        fld = (opp or c["fielding"]) if psu_bat else "Pittsburg State"
        out.append({
            "season": season or int((c["date"] or "0000")[:4]),
            "game_date": c["date"], "box_score_url": url, "half_no": c["half"], "row_no": c["row"],
            "inning": c["inning"], "bat_team": bat, "field_team": fld, "is_psu_batting": psu_bat,
            "runner_name": xbt.clean_name(c["runner"]), "player_id": match(c["runner"]) if psu_bat else None,
            "chance": c["chance"], "result": c["result"], "hit_to": c["hit_to"],
            "flags": "; ".join(c["flags"]) or None, "play_text": c["text"],
            "review_status": "needs_review" if c["flags"] else "auto",
        })
    return out


def insert_rows(db, rows) -> int:
    """New plays only: a play already in GBO (same box score, half, row, runner, chance) is left as it is,
    so staff decisions on unclear plays are never overwritten."""
    if not rows:
        return 0
    sql = text(f"""INSERT INTO xbt_chances ({', '.join(COLS)})
                   VALUES ({', '.join(':' + c for c in COLS)})
                   ON CONFLICT (box_score_url, half_no, row_no, runner_name, chance) DO NOTHING""")
    n = 0
    for r in rows:
        n += db.execute(sql, {k: r.get(k) for k in COLS}).rowcount or 0
    return n


def load_csv(db, path: str) -> int:
    """Spring 2026 rows from scripts/build_xbt.py (migration)."""
    match = player_matcher(db)
    rows = []
    for r in csv.DictReader(open(path, newline="")):
        psu_bat = r["bat_team"] == "Pittsburg State"
        rows.append({
            "season": int(r["game_date"][:4]), "game_date": r["game_date"], "box_score_url": r["box_score_url"],
            "half_no": int(r["half"]), "row_no": int(r["row"]), "inning": r["inning"],
            "bat_team": r["bat_team"], "field_team": r["field_team"], "is_psu_batting": psu_bat,
            "runner_name": r["runner"], "player_id": match(r["runner"]) if psu_bat else None,
            "chance": r["chance"], "result": r["result"], "hit_to": r["hit_to"],
            "flags": r["flags"] or None, "play_text": r["play_text"],
            "review_status": "needs_review" if r["flags"] else "auto",
        })
    return insert_rows(db, rows)


def update_from_site(db, season: int | None = None) -> dict:
    """Running Game button: add every PSU box score of the season not loaded yet."""
    season = season or date.today().year
    have = {u for (u,) in db.execute(text("SELECT DISTINCT box_score_url FROM xbt_chances WHERE season = :s"),
                                      {"s": season}).fetchall()}
    try:
        links = schedule_links(season)
    except Exception as e:                       # site down, blocked, no schedule yet
        return {"ok": False, "message": f"Couldn't read PSU's {season} schedule page ({type(e).__name__}: {str(e)[:120]})."}
    new = [l for l in links if l not in have]
    match = player_matcher(db)
    added, games, failed, review = 0, 0, [], 0
    for url in new:
        try:
            title, halves = parse_boxscore_html(_get(SITE + url))
        except Exception as e:
            failed.append(f"{url.split('/')[-3]} ({type(e).__name__})")
            continue
        if not halves:
            continue                              # game not played yet / no play-by-play
        rows = rows_from_game(halves, title, url, match, season)
        added += insert_rows(db, rows)
        review += sum(r["review_status"] == "needs_review" for r in rows)
        games += 1
    db.commit()
    msg = f"{games} new game{'s' if games != 1 else ''}, {added} plays added"
    if review:
        msg += f", {review} unclear play{'s' if review != 1 else ''} to check below"
    if failed:
        msg += ". Couldn't open: " + ", ".join(failed[:5])
    if not new:
        msg = "Already up to date: every box score on the schedule is loaded."
    return {"ok": True, "message": msg, "games": games, "added": added, "checked_at": datetime.now().isoformat()}
