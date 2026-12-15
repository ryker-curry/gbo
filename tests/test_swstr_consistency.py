"""Dec 14 2026, Ryker: one SwStr % formula everywhere -- whiffs / thrown
pitches (pitch clock violations and intentional walks, is_pitch=False, never
count)."""
from types import SimpleNamespace as S

import plate_discipline as pd


def _p(outcome, is_pitch=True):
    return S(pitch_outcome=outcome, is_pitch=is_pitch, actual_plate_x=0.0, actual_plate_z=2.5,
             pa_pitch_number=1, pitch_type=None)


def test_swstr_ignores_non_pitch_rows():
    ps = [_p("Swing and Miss"), _p("Foul"), _p("Ball"), _p("Called Strike"), _p("Clock Ball", False)]
    assert pd.swstr_pct(ps) == 25.0


def test_fouls_are_not_swinging_strikes():
    assert pd.swstr_pct([_p("Foul"), _p("Foul"), _p("Swing and Miss"), _p("Ball")]) == 25.0


def test_every_plate_discipline_view_matches():
    ps = [_p("Swing and Miss"), _p("Foul"), _p("Ball"), _p("Called Strike"), _p("Clock Ball", False)]
    assert pd.compute_hitter_discipline(ps)["SwStr %"] == pd.swstr_pct(ps)
    assert pd.compute_pitcher_command(ps)["SwStr % Induced"] == pd.swstr_pct(ps)
