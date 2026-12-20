"""
GBO -- Velo vs Testing (Dec 2026, Ryker).

Predicts each pitcher's max fastball velo from his force plate testing and
compares it with the velo he actually threw. Model: ridge regression fit on
Driveline's OpenBiomechanics college pitchers (250 athletes, latest test
each), coefficients in velo_testing_model.json -- no Driveline raw data is
stored in GBO.

Ryker's choices (Dec 15 2026):
  * Admin only for now, own staff page.
  * Inputs: body weight, CMJ jump height / peak power / RSI-mod, hop test
    jump height / RSI, IMTP net peak force (peak minus body weight -- VALD's
    "Peak Vertical Force (Net of BW)", which matches Driveline's net).
  * IMTP judged within PSU: our pull numbers sit well below Driveline's
    (possible setup difference), so each pitcher's IMTP is placed by where
    he ranks on our staff, mapped onto Driveline's spread.
  * Velo = max fall fastball (bullpens + games, Rapsodo, fastball types).
  * Over / under is judged against PSU's own average gap, so a staff-wide
    offset (device, setup) can't make everyone look over or under.

License: derived from The OpenBiomechanics Project (Driveline Baseball R&D;
Boddy, K.), CC BY-NC-SA 4.0. Non-commercial only -- keep out of any paid
version of GBO.
"""

import json
import os
import statistics

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "velo_testing_model.json")
LB_PER_KG = 2.20462
G = 9.80665
MIN_PSU_FOR_IMTP_RANK = 5

FEATURE_LABELS = {
    "body_weight_lb": "Body weight",
    "cmj_jump_height_cm": "CMJ jump height",
    "cmj_peak_power_w": "CMJ peak power",
    "cmj_rsi_mod": "CMJ RSI-mod",
    "hop_jump_height_cm": "Hop jump height",
    "hop_rsi": "Hop RSI",
    "imtp_net_pf_n": "IMTP strength",
}

# VALD ForceDecks column -> model feature
CMJ_KEYS = {
    "cmj_jump_height_cm": "Jump Height (Imp-Mom) [cm]",
    "cmj_peak_power_w": "Peak Power [W]",
    "cmj_rsi_mod": "RSI-modified (Imp-Mom) [m/s]",
}
HOP_KEYS = {
    "hop_jump_height_cm": "Jump Height (Flight Time) [cm]",
    "hop_rsi": "RSI (Jump Height/Contact Time) [m/s]",
}

_MODEL = None


def model():
    global _MODEL
    if _MODEL is None:
        with open(MODEL_PATH) as f:
            _MODEL = json.load(f)
    return _MODEL


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def imtp_net(values, bw_kg):
    """Net peak force = peak minus body weight (Driveline's definition)."""
    v = _num((values or {}).get("Peak Vertical Force (Net of BW) [N]"))
    if v is not None:
        return v
    pk = _num((values or {}).get("Peak Vertical Force [N]"))
    if pk is not None and bw_kg:
        return pk - bw_kg * G
    return None


def features_from_tests(cmj, hop, imtp):
    """cmj/hop/imtp: (values dict, body_weight_kg) or None -> feature dict
    (IMTP raw, before the within-PSU ranking)."""
    out = {}
    bw = None
    for t in (cmj, imtp, hop):
        if t and t[1] and t[1] > 30:
            bw = float(t[1])
            break
    if bw:
        out["body_weight_lb"] = bw * LB_PER_KG
    if cmj:
        for k, col in CMJ_KEYS.items():
            v = _num(cmj[0].get(col))
            if v is not None:
                out[k] = v
    if hop:
        for k, col in HOP_KEYS.items():
            v = _num(hop[0].get(col))
            if v is not None:
                out[k] = v
    if imtp:
        bw_i = imtp[1] if imtp[1] and imtp[1] > 30 else bw
        v = imtp_net(imtp[0], bw_i)
        if v is not None and v > 0:
            out["imtp_net_pf_n"] = v
    return out


def validate(feats):
    """-> (clean features, [flagged feature keys]). A value outside
    Driveline's plausible range (model valid_range) is a bad test: dropped
    (counts as average) and flagged to recheck. A bad hop height or hop
    RSI drops the whole hop test."""
    m = model()
    clean, flagged = dict(feats), []
    for k, spec in m["features"].items():
        rng = spec.get("valid_range")
        v = clean.get(k)
        if v is not None and rng and not (rng[0] <= v <= rng[1]):
            flagged.append(k)
            clean.pop(k)
    if any(k.startswith("hop_") for k in flagged):
        for k in ("hop_jump_height_cm", "hop_rsi"):
            if k in clean:
                clean.pop(k)
                flagged.append(k)
    return clean, flagged


def rank_imtp_within_team(feats_by_pid):
    """Place each pitcher's IMTP on Driveline's scale by his rank on our
    staff (z within PSU -> Driveline mean + z * sd). Leaves raw values if
    fewer than MIN_PSU_FOR_IMTP_RANK pitchers have an IMTP."""
    m = model()
    vals = [f["imtp_net_pf_n"] for f in feats_by_pid.values() if "imtp_net_pf_n" in f]
    if len(vals) < MIN_PSU_FOR_IMTP_RANK:
        return feats_by_pid, False
    mu, sd = statistics.mean(vals), statistics.stdev(vals)
    if not sd:
        return feats_by_pid, False
    out = {}
    for pid, f in feats_by_pid.items():
        f = dict(f)
        if "imtp_net_pf_n" in f:
            f["imtp_raw_n"] = f["imtp_net_pf_n"]
            z = (f["imtp_net_pf_n"] - mu) / sd
            f["imtp_net_pf_n"] = m["driveline_imtp_net_pf_mean"] + z * m["driveline_imtp_net_pf_sd"]
        out[pid] = f
    return out, True


def predict(feats):
    """-> (predicted mph, {feature: mph contribution}, [missing features]).
    A missing test counts as Driveline-average (contribution 0)."""
    m = model()
    pred = m["intercept"]
    contrib, missing = {}, []
    for k, spec in m["features"].items():
        v = feats.get(k)
        if v is None:
            missing.append(k)
            contrib[k] = 0.0
            continue
        c = spec["coef"] * (v - spec["mean"]) / spec["sd"]
        contrib[k] = c
        pred += c
    return pred, contrib, missing


def score_team(feats_by_pid, velo_by_pid, rank_imtp=True):
    """feats_by_pid: {pid: features}; velo_by_pid: {pid: (max_mph, n)}.
    -> (rows, info). Rows need a CMJ (the core inputs); gap_vs_team is
    actual - predicted minus the staff's average gap."""
    m = model()
    flagged_by_pid = {}
    cleaned = {}
    for p, f in feats_by_pid.items():
        cleaned[p], flagged_by_pid[p] = validate(f)
    feats_by_pid = {p: f for p, f in cleaned.items() if "cmj_peak_power_w" in f}
    ranked = False
    if rank_imtp:
        feats_by_pid, ranked = rank_imtp_within_team(feats_by_pid)
    rows = []
    for pid, f in feats_by_pid.items():
        pred, contrib, missing = predict(f)
        v = velo_by_pid.get(pid)
        actual, n = (v if v else (None, 0))
        rows.append(dict(player_id=pid, predicted=pred, actual=actual, n_fastballs=n,
                         raw_gap=(actual - pred) if actual is not None else None,
                         contrib=contrib, missing=missing, feats=f, flagged=flagged_by_pid.get(pid, [])))
    gaps = [r["raw_gap"] for r in rows if r["raw_gap"] is not None]
    team_gap = statistics.mean(gaps) if gaps else 0.0
    band = m["cv_mae_mph"]
    for r in rows:
        if r["raw_gap"] is None:
            r["gap_vs_team"], r["read"] = None, "No fall fastball yet"
            continue
        g = r["raw_gap"] - team_gap
        r["gap_vs_team"] = g
        r["read"] = ("Throws harder than his testing predicts" if g >= band
                     else "Leaves velo on the table" if g <= -band else "In line with his testing")
        order = sorted(((k, c) for k, c in r["contrib"].items() if k not in r["missing"]), key=lambda kc: kc[1])
        # Only name a test that moves his prediction by at least 0.2 mph.
        r["best"] = order[-1] if order and order[-1][1] >= 0.2 else None
        r["worst"] = order[0] if order and order[0][1] <= -0.2 else None
    rows.sort(key=lambda r: (r["gap_vs_team"] is None, -(r["gap_vs_team"] or 0)))
    return rows, dict(team_gap=team_gap, band=band, imtp_ranked=ranked, n_scored=len(gaps))


# ---------------------------------------------------------------------------
# DB loaders

def _season_window():
    import bucket_system as bs
    return bs.season_date_range(bs.current_season_label())


def load_tests(db, d0=None, d1=None):
    """{pid: features} for active pitchers: latest CMJ and hop test, best
    IMTP (Driveline reports a max) in the window."""
    from models import Player, ValdTest
    q = (db.query(ValdTest).join(Player, ValdTest.player_id == Player.player_id)
         .filter(Player.active.is_(True), Player.is_pitcher.is_(True), ValdTest.system == "ForceDecks",
                 ValdTest.test_type.in_(("CMJ", "HJ", "IMTP"))))
    if d0 is not None:
        q = q.filter(ValdTest.test_date >= d0)
    if d1 is not None:
        q = q.filter(ValdTest.test_date < d1)
    latest, best_imtp = {}, {}
    for t in q.all():
        vals = (t.metrics or {}).get("values") or {}
        bw = _num(t.body_weight_kg)
        key = (t.player_id, t.test_type)
        if t.test_type == "IMTP":
            net = imtp_net(vals, bw if bw and bw > 30 else None)
            cur = best_imtp.get(t.player_id)
            if net is not None and (cur is None or net > cur[2]):
                best_imtp[t.player_id] = (vals, bw, net)
        elif key not in latest or t.tested_at > latest[key][2]:
            latest[key] = (vals, bw, t.tested_at)
    pids = {k[0] for k in latest} | set(best_imtp)
    out = {}
    for pid in pids:
        cmj = latest.get((pid, "CMJ"))
        hop = latest.get((pid, "HJ"))
        im = best_imtp.get(pid)
        out[pid] = features_from_tests(cmj[:2] if cmj else None, hop[:2] if hop else None,
                                       im[:2] if im else None)
    return out


def load_max_fastballs(db, d0=None, d1=None):
    """{pid: (max mph, n)} -- every Rapsodo fastball (bullpens + games)."""
    from models import PitchType, RapsodoPitch
    from pitch_type_config import FASTBALL_TYPES
    q = (db.query(RapsodoPitch.player_id, RapsodoPitch.velocity)
         .join(PitchType, RapsodoPitch.pitch_type_id == PitchType.pitch_type_id)
         .filter(PitchType.type_name.in_(FASTBALL_TYPES), RapsodoPitch.velocity.isnot(None)))
    if d0 is not None:
        q = q.filter(RapsodoPitch.pitch_date >= d0)
    if d1 is not None:
        q = q.filter(RapsodoPitch.pitch_date < d1)
    by = {}
    for pid, v in q.all():
        v = _num(v)
        if v is not None and 60 <= v <= 100:
            by.setdefault(pid, []).append(v)
    return {pid: (max(v), len(v)) for pid, v in by.items()}


def team(db):
    d0, d1 = _season_window()
    rows, info = score_team(load_tests(db, d0, d1), load_max_fastballs(db, d0, d1))
    from models import Player
    ids = [r["player_id"] for r in rows]
    players = {p.player_id: p for p in db.query(Player).filter(Player.player_id.in_(ids)).all()} if ids else {}
    for r in rows:
        r["player"] = players.get(r["player_id"])
    return rows, info
