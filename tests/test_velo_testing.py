"""Dec 15 2026: Velo vs Testing (analytics/velo_testing.py)."""
from analytics import velo_testing as vt


def _f(bw=200, jh=42, pp=5270, rsi=0.62, hjh=31, hrsi=1.55, imtp=None):
    f = dict(body_weight_lb=bw, cmj_jump_height_cm=jh, cmj_peak_power_w=pp, cmj_rsi_mod=rsi,
             hop_jump_height_cm=hjh, hop_rsi=hrsi)
    if imtp is not None:
        f["imtp_net_pf_n"] = imtp
    return f


def test_model_loads_with_attribution():
    m = vt.model()
    assert m["n"] >= 200 and set(m["features"]) == set(vt.FEATURE_LABELS)
    assert "CC BY-NC-SA" in m["attribution"] and "no raw data" in m["attribution"]


def test_average_athlete_predicts_near_intercept_and_more_power_more_velo():
    m = vt.model()
    avg = {k: s["mean"] for k, s in m["features"].items()}
    p, _c, miss = vt.predict(avg)
    assert abs(p - m["intercept"]) < 1e-6 and miss == []
    hi, _, _ = vt.predict({**avg, "cmj_peak_power_w": avg["cmj_peak_power_w"] + 1000})
    assert hi > p


def test_missing_test_counts_as_average():
    p, c, miss = vt.predict({"cmj_peak_power_w": 5274})
    assert "imtp_net_pf_n" in miss and c["imtp_net_pf_n"] == 0.0


def test_imtp_net_uses_peak_minus_bodyweight():
    assert vt.imtp_net({"Peak Vertical Force (Net of BW) [N]": 2813, "Net Peak Vertical Force [N]": 2743}, 83.7) == 2813
    assert round(vt.imtp_net({"Peak Vertical Force [N]": 3633}, 83.71)) == round(3633 - 83.71 * vt.G)


def test_features_from_tests_units():
    f = vt.features_from_tests(({"Jump Height (Imp-Mom) [cm]": 37.2, "Peak Power [W]": 5394,
                                 "RSI-modified (Imp-Mom) [m/s]": 0.76}, 83.9),
                               ({"Jump Height (Flight Time) [cm]": 36.5, "RSI (Jump Height/Contact Time) [m/s]": 1.83}, 84.3),
                               ({"Peak Vertical Force (Net of BW) [N]": 2813}, 83.7))
    assert round(f["body_weight_lb"]) == 185 and f["cmj_peak_power_w"] == 5394 and f["imtp_net_pf_n"] == 2813


def test_imtp_ranked_within_team_onto_driveline_scale():
    m = vt.model()
    feats = {i: _f(imtp=2000 + 100 * i) for i in range(6)}       # all far below Driveline
    out, ranked = vt.rank_imtp_within_team(feats)
    assert ranked
    vals = [out[i]["imtp_net_pf_n"] for i in range(6)]
    assert abs(sum(vals) / 6 - m["driveline_imtp_net_pf_mean"]) < 1e-6   # team avg -> Driveline avg
    assert vals == sorted(vals) and out[0]["imtp_raw_n"] == 2000
    few, ranked2 = vt.rank_imtp_within_team({1: _f(imtp=2000)})
    assert not ranked2 and few[1]["imtp_net_pf_n"] == 2000


def test_gap_is_relative_to_team_and_reads():
    feats = {1: _f(), 2: _f(), 3: _f(), 4: _f(pp=4000)}
    base, _, _ = vt.predict(_f())
    velo = {1: (base + 2, 30), 2: (base + 2, 30), 3: (base + 2 + 8, 30), 5: (90, 10)}
    rows, info = vt.score_team(feats, velo, rank_imtp=False)
    by = {r["player_id"]: r for r in rows}
    assert 5 not in by                                  # no CMJ -> not scored
    assert by[4]["actual"] is None and by[4]["read"] == "No fall fastball yet"
    assert abs(info["team_gap"] - (2 + 2 + 10) / 3) < 1e-9
    assert by[3]["read"].startswith("Throws harder") and by[1]["read"].startswith("Leaves") is False
    assert rows[0]["player_id"] == 3 and rows[-1]["player_id"] == 4


def test_bad_hop_test_dropped_and_flagged():
    clean, bad = vt.validate(_f(hjh=6, hrsi=0.31))
    assert "hop_jump_height_cm" not in clean and "hop_rsi" not in clean
    assert set(bad) == {"hop_jump_height_cm", "hop_rsi"}
    clean2, bad2 = vt.validate(_f(imtp=1200))
    assert "imtp_net_pf_n" not in clean2 and bad2 == ["imtp_net_pf_n"]
    rows, _ = vt.score_team({1: _f(hjh=6, hrsi=0.31)}, {1: (85, 10)}, rank_imtp=False)
    assert "hop_rsi" in rows[0]["missing"] and "hop_rsi" in rows[0]["flagged"]
