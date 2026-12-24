"""Dec 21 2026: box score position check (analytics/position_check.py)."""
from datetime import datetime
from types import SimpleNamespace as NS

from analytics import position_check as pc

HTML = """<table><caption>Pittsburg St. 11</caption>
<tr><th>Position</th><th>Player</th><th>AB</th></tr>
<tr><td>2b/ss</td><td><span>2b/ss </span><a>McNealy, Jadyn</a></td><td>2</td></tr>
<tr><td>c</td><td><span>c </span><a>Smith, Bo</a></td><td>3</td></tr>
<tr><td>ph</td><td><span>ph </span><a>Jones, Al</a></td><td>1</td></tr>
<tr><td></td><td>Totals</td><td>6</td></tr></table>
<table><caption>Missouri Western State University 2</caption>
<tr><th>Position</th><th>Player</th><th>AB</th></tr>
<tr><td>cf</td><td>cf M. Kobuszews</td><td>4</td></tr></table>"""


def test_parse_lineups():
    t = pc.parse_lineups(HTML)
    assert [x["team"] for x in t] == ["Pittsburg St.", "Missouri Western State University"]
    assert t[0]["rows"][0] == {"name": "McNealy, Jadyn", "raw": "2b/ss", "positions": ["2B", "SS"]}
    assert t[0]["rows"][2]["positions"] == [] and len(t[0]["rows"]) == 3
    assert t[1]["rows"][0]["name"] == "M. Kobuszews"


def test_match_truncated_and_initial():
    people = {1: ("Matt", "Kobuszewski"), 2: ("Mike", "Kobe")}
    assert pc.match_name("M. Kobuszews", people) == 1
    assert pc.match_name("McNealy, Jadyn", {5: ("Jadyn", "McNealy"), 6: ("Josh", "McNeal")}) == 5


def test_compare_flags_both_directions():
    t = datetime(2027, 1, 1)
    names = {2: "C", 3: "1B", 4: "2B", 6: "SS"}
    slots = [NS(player_id=5, starting_position_id=4, substitutions=[], position_switches=[]),  # McNealy 2B whole game
             NS(player_id=7, starting_position_id=3, substitutions=[], position_switches=[
                 NS(pitch_sequence_at_entry=50, created_at=t, new_position_id=2)])]  # Smith 1B then C
    held = pc.gbo_positions_by_player(slots, names, range(1, 101))
    assert held == {5: {"2B"}, 7: {"1B", "C"}}
    rows = pc.parse_lineups(HTML)[0]["rows"]
    lines = pc.compare(rows, held, {5: ("Jadyn", "McNealy"), 7: ("Bo", "Smith")}, "Pitt State")
    assert any("McNealy" in x and "SS" in x and "never had him" in x for x in lines)
    assert any("Smith" in x and "1B" in x and "doesn't" in x for x in lines)
    assert len(lines) == 2


def test_match_single_name_and_suffix():
    assert pc.match_name("J. Smith", {9: ("", "Smith")}) == 9
    assert pc.match_name("Smith Jr., John", {3: ("John", "Smith")}) == 3


def test_pinch_hitter_not_counted_when_batting():
    t = datetime(2027, 1, 1)
    names = {6: "SS"}
    # SS slot: pinch hitter 9 comes in after pitch 10 (inherits SS), team bats pitches 11-15
    slot = NS(player_id=4, starting_position_id=6, position_switches=[],
              substitutions=[NS(player_id=9, pitch_sequence_at_entry=10, created_at=t, new_position_id=None)])
    assert pc.gbo_positions_by_player([slot], names, range(1, 11)) == {4: {"SS"}}


def test_exact_last_name_beats_prefix():
    """Dec 24 2026: 'Smith, John' is John Smith even with a Jim Smithers on the team."""
    people = {1: ("John", "Smith"), 2: ("Jim", "Smithers")}
    assert pc.match_name("Smith, John", people) == 1
    assert pc.match_name("Smithe, J", people) == 2


def test_two_word_names_split_whole():
    assert pc.split_display_name("Van Dyke, John") == ("John", "Van Dyke")
    assert pc.split_display_name("Garcia, Juan Carlos") == ("Juan Carlos", "Garcia")
    assert pc.split_display_name("John Van Dyke") == ("John", "Van Dyke")
    assert pc.split_display_name("Smith") == ("", "Smith")
    assert pc.split_display_name("Juan Carlos Garcia") == ("Juan Carlos", "Garcia")
    assert pc.split_display_name("John A. Smith") == ("John A.", "Smith")
    assert pc.split_display_name("John Smith Jr.") == ("John", "Smith Jr.")
    assert pc.match_name("Garcia, Juan", {9: pc.split_display_name("Juan Carlos Garcia")}) == 9
    assert pc.match_name("Smith, John", {10: pc.split_display_name("John A. Smith")}) == 10
    assert pc.match_name("Smith, John", {11: pc.split_display_name("John Smith Jr.")}) == 11
    assert pc.match_name("Van Dyke, John", {7: pc.split_display_name("John Van Dyke")}) == 7
    assert pc.match_name("Garcia, Juan Carlos", {8: pc.split_display_name("Garcia, Juan Carlos")}) == 8
