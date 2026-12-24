"""
GBO -- Check Game Tracking's positions against the official box score
(Dec 21 2026, Ryker).

The box score's batting tables list every position each player played
("c", "2b/ss", "ph", "pr"). This compares that, player by player, with every
position GBO had him at during the game (lineup + subs + position switches)
and lists anything that doesn't match. Pinch hitters/runners, DH and pitchers
are skipped: only the eight field positions are compared.
"""
from __future__ import annotations

import re

from analytics.xbt_import import _Tables, _get, SITE

import defense_positions as dp

FIELD = {p.lower(): p for p in dp.FIELD_POSITIONS}


def parse_lineups(html: str):
    """[{"team": "Pittsburg St.", "rows": [{"name": "McNealy, Jadyn", "positions": ["2B", "SS"], "raw": "2b/ss"}]}]"""
    p = _Tables()
    p.feed(html)
    out, seen = [], set()
    for t in p.tables:
        rows = t["rows"]
        if not rows or not rows[0] or rows[0][0].strip().lower() != "position":
            continue
        team = re.sub(r"\s+\d+$", "", t["cap"]).strip()
        if team in seen:
            continue
        seen.add(team)
        lineup = []
        for cells in rows[1:]:
            if len(cells) < 2:
                continue
            raw = cells[0].strip().lower()
            name = cells[1].strip()
            if raw and name.lower().startswith(raw):
                name = name[len(raw):].strip()
            if not name or name.lower().startswith("totals"):
                continue
            lineup.append({"name": name, "raw": raw,
                           "positions": [FIELD[x] for x in raw.split("/") if x in FIELD]})
        out.append({"team": team, "rows": lineup})
    return out


SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}
PARTICLES = {"van", "von", "de", "del", "della", "der", "den", "da", "di", "dos", "du", "la", "le", "st", "san", "mac"}


def _clean(s):
    words = [w for w in re.split(r"[\s.]+", (s or "").lower()) if w and w.strip(",") not in SUFFIXES]
    return re.sub(r"[^a-z]", "", "".join(words))


def _split_box_name(name):
    """('mcnealy', 'j') from 'McNealy, Jadyn' or 'J. McNealy'."""
    n = name.strip()
    if "," in n:
        last, first = n.split(",", 1)
        return _clean(last), _clean(first)[:1]
    parts = n.replace(".", ". ").split()
    if len(parts) >= 2:
        return _clean(" ".join(parts[1:])), _clean(parts[0])[:1]
    return _clean(n), ""


def match_name(box_name, people):
    """people: {id: (first, last)} -- the players GBO has for that side. Box
    scores cut long names ('M. Kobuszews'), so a box last name that starts a
    GBO last name counts (5+ letters), with the first initial when given."""
    last, fi = _split_box_name(box_name)
    exact, prefix = [], []
    for pid, (first, gbo_last) in people.items():
        L = _clean(gbo_last)
        if not L or not last:
            continue
        if fi and _clean(first) and _clean(first)[:1] != fi:
            continue
        if L == last:
            exact.append(pid)
        elif len(last) >= 5 and L.startswith(last):
            prefix.append(pid)
    # Dec 24 2026: an exact last name wins ("Smith" is Smith, not Smithers)
    hits = exact or prefix
    return hits[0] if len(hits) == 1 else None


def split_display_name(name):
    """(first, last) from how an opponent's name is stored: 'Van Dyke, John' ->
    ('John', 'Van Dyke'); 'Garcia, Juan Carlos' -> ('Juan Carlos', 'Garcia');
    'John Van Dyke' -> ('John', 'Van Dyke'); 'Smith' -> ('', 'Smith')."""
    n = " ".join((name or "").split())
    if "," in n:
        last, first = n.split(",", 1)
        return first.strip(), last.strip()
    parts = n.split(" ")
    if len(parts) == 1:
        return "", parts[0]
    # last name = the last word (a Jr./III stays with it), plus a particle
    # before it: "Juan Carlos Garcia" -> Garcia, "John A. Smith" -> Smith,
    # "John Van Dyke" -> Van Dyke
    end = len(parts) - 1
    if end > 1 and parts[end].lower().strip(".,") in SUFFIXES:
        end -= 1
    start = end
    while start > 1 and parts[start - 1].lower().strip(".") in PARTICLES:
        start -= 1
    return " ".join(parts[:start]), " ".join(parts[start:])


def gbo_positions_by_player(slots, position_names, field_pitch_sequences):
    """{player_id: set of field positions he held}, counting only the pitches
    where this team was in the field (so pinch hitters/runners don't count)."""
    held = {}
    for seq in field_pitch_sequences:
        for slot in slots:
            player, pos_id = dp.slot_state_at(slot, seq)
            name = position_names.get(pos_id)
            if player is not None and name in dp.FIELD_POSITIONS:
                held.setdefault(player, set()).add(name)
    return held


def compare(box_rows, gbo_held, people, label):
    """Plain-English mismatches for one team."""
    problems = []
    matched = set()
    for r in box_rows:
        if not r["positions"]:
            continue
        pid = match_name(r["name"], people)
        if pid is None:
            problems.append(f"{label}: box score has {r['name']} at {'/'.join(r['positions'])}, but he isn't in GBO's lineup for this game.")
            continue
        matched.add(pid)
        box_set, gbo_set = set(r["positions"]), gbo_held.get(pid, set())
        if box_set - gbo_set:
            problems.append(f"{label}: box score has {r['name']} at {', '.join(sorted(box_set - gbo_set))}; GBO never had him there.")
        if gbo_set - box_set:
            problems.append(f"{label}: GBO had {r['name']} at {', '.join(sorted(gbo_set - box_set))}; the box score doesn't.")
    for pid, gset in gbo_held.items():
        if pid not in matched and gset:
            first, last = people.get(pid, ("", "?"))
            problems.append(f"{label}: GBO had {first} {last} at {', '.join(sorted(gset))}, but he isn't in the box score at a field position.")
    return problems


def fetch(url: str) -> str:
    if url.startswith("/"):
        url = SITE + url
    return _get(url)
