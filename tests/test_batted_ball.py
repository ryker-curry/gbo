"""Dec 14 2026: SmartPark batted balls graded the Statcast way; charted
seasons keep the clicked calls (batted_ball.py); pitch-call import."""
from types import SimpleNamespace as S

import pytest

import batted_ball as bb
from services import pitch_call_import as pci


@pytest.mark.parametrize("ev,la", [(98, 26), (98, 30), (99, 25), (99, 31), (100, 24), (100, 33), (116, 8), (116, 50)])
def test_mlb_barrel_anchors(ev, la):
    assert bb.statcast_category(ev, la) == "Barrel"


@pytest.mark.parametrize("ev,la", [(98, 25), (98, 31), (97, 28), (100, 34)])
def test_just_outside_barrel(ev, la):
    assert bb.statcast_category(ev, la) != "Barrel"


def test_other_categories():
    assert bb.statcast_category(55, 20) == "Weak"
    assert bb.statcast_category(100, -5) == "Topped"
    assert bb.statcast_category(85, 60) == "Under"
    assert bb.statcast_category(96, 10) == "Flare/Burner"
    assert bb.statcast_category(98, 32) == "Solid Contact"
    assert bb.statcast_category(None, 20) is None


def test_launch_angle_types():
    assert [bb.batted_ball_type_from_la(a) for a in (-5, 9.9, 10, 24.9, 25, 50, 50.1)] == [
        "Ground Ball", "Ground Ball", "Line Drive", "Line Drive", "Fly Ball", "Fly Ball", "Pop Up"]


def test_hard_hit_switches_by_source():
    assert bb.is_hard_hit(S(exit_velo=95.0, launch_angle=-10, contact_quality="Topped"))
    assert not bb.is_hard_hit(S(exit_velo=94.9, launch_angle=20, contact_quality="Flare/Burner"))
    assert bb.is_hard_hit(S(exit_velo=None, contact_quality="Solid"))
    assert not bb.is_hard_hit(S(contact_quality="Weak"))           # old rows have no exit_velo attr at all
    assert bb.is_barrel(S(exit_velo=100, launch_angle=28, contact_quality="Barrel"))
    assert bb.is_barrel(S(exit_velo=None, contact_quality="Barreled/Squared Up"))
    assert not bb.is_barrel(S(exit_velo=100, launch_angle=60, contact_quality="Under"))


def test_parse_calls():
    assert pci.parse_calls("214, 13\n- 325") == [(2, 1, 4), (1, None, 3), None, (3, 2, 5)]
    for bad in ("514", "219", "2x4", ""):
        with pytest.raises(pci.PitchCallError):
            pci.parse_calls(bad)


def _gp(type_name):
    return S(pitch_type=S(type_name=type_name), intended_plate_x=None, intended_plate_z=None, intended_zone=None)


def test_plan_count_mismatch_saves_nothing():
    res = pci.plan([_gp("4-Seam Fastball")] * 3, pci.parse_calls("214 214"))
    assert not res["ok"]
    with pytest.raises(pci.PitchCallError):
        pci.apply(res)


def test_plan_apply_and_sign_check():
    ps = [_gp("4-Seam Fastball"), _gp("Slider"), _gp("Changeup")]
    res = pci.plan(ps, pci.parse_calls("214 335 -"))
    assert res["ok"] and not res["warnings"]
    assert pci.apply(res) == 2
    assert ps[0].intended_plate_x is not None and ps[2].intended_plate_x is None
    res = pci.plan(ps, pci.parse_calls("214 214 214"))
    assert len(res["warnings"]) == 2   # slider and changeup logged under a fastball sign
