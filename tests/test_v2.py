"""Sanity tests for simulator v2.  Run:  python -m pytest -q tests"""

import numpy as np
import pandas as pd
import pytest

from src.v2 import (DRIFT, INVALID, MISSING, SPIKE, STUCK, decode_mask,
                    generate_episode, load_config, scale_faults)


@pytest.fixture(scope="module")
def cfg():
    return load_config()


def _sensors(cfg):
    return cfg.sensors


def test_same_seed_same_output(cfg):
    a = generate_episode(cfg, "methane_leak", seed=7)
    b = generate_episode(cfg, "methane_leak", seed=7)
    pd.testing.assert_frame_equal(a.clean, b.clean)
    pd.testing.assert_frame_equal(a.faults, b.faults)
    assert a.noisy.astype(str).equals(b.noisy.astype(str))


def test_clean_data_independent_of_fault_settings(cfg):
    base = generate_episode(cfg, "combustion", seed=11)
    for c in (scale_faults(cfg, 0.0), scale_faults(cfg, 3.0), scale_faults(cfg, 1.0, only="stuck")):
        pd.testing.assert_frame_equal(base.clean, generate_episode(c, "combustion", seed=11).clean)


def test_normal_operation_has_no_hazard(cfg):
    for s in range(20):
        assert generate_episode(cfg, "normal", seed=s).labels["hazard"].sum() == 0


@pytest.mark.parametrize("scenario", ["methane_leak", "combustion", "dust_event", "ventilation_failure"])
def test_hazard_scenarios_usually_cause_hazard(cfg, scenario):
    hits = [generate_episode(cfg, scenario, seed=s).info["hazard_minutes"] > 0 for s in range(20)]
    assert np.mean(hits) >= 0.6


def test_no_hazard_before_onset(cfg):
    for s in range(10):
        lab = generate_episode(cfg, "methane_leak", seed=s).labels
        assert not lab.loc[~lab["scenario_active"], "hazard"].any()


def test_baseline_is_smooth(cfg):
    ch4 = generate_episode(cfg, "normal", seed=1).clean["CH4"].values
    assert np.corrcoef(ch4[:-1], ch4[1:])[0, 1] > 0.8


def test_unfaulted_cells_only_have_measurement_errors(cfg):
    """Where no fault is labelled, reading = true x (1+gain) + offset + noise (calibration/ageing state logged)."""
    ep = generate_episode(cfg, "dust_event", seed=5)
    state = {e["sensor"]: e for e in ep.info["fault_events"] if e["fault"] == "calibration_state"}
    for n in _sensors(cfg):
        meas = cfg.faults[n]["measurement"]
        ok = ep.faults[n].values == 0
        x = ep.clean[n].values[ok]
        st = state.get(n, {"gain": 0.0, "offset": 0.0})
        expected = x * (1 + st["gain"]) + st["offset"]
        y = pd.to_numeric(ep.noisy[n], errors="coerce").values[ok]
        age = cfg.faults[n].get("ageing", {})
        drift_8h = age.get("zero_drift_per_day", 0) / 3 + age.get("span_drift_per_year", 0) / 1095 * np.abs(x)
        n_avg = cfg.global_faults.get("samples_per_reading", 1)
        tol = 6 * meas["noise_std"] / np.sqrt(n_avg) + meas["resolution"] + drift_8h + 1e-9
        lo, hi = cfg.features[n]["range"]
        tol = np.broadcast_to(tol, x.shape)
        inside = (expected > lo + tol) & (expected < hi - tol)   # saturated readings excluded
        assert np.all(np.abs(y - expected)[inside] <= tol[inside]), n


def test_calibration_errors_within_datasheet_spec(cfg):
    for seed in range(5):
        ep = generate_episode(cfg, "normal", seed=seed)
        for e in ep.info["fault_events"]:
            if e["fault"] != "calibration_state":
                continue
            sc = cfg.faults[e["sensor"]]
            cal, age = sc.get("calibration", {}), sc.get("ageing", {})
            days = e["days_since_calibration"]
            assert 0 <= days <= cfg.global_faults["calibration_interval_days"]
            assert abs(e["offset"]) <= cal.get("offset", 0) + age.get("zero_drift_per_day", 0) * days + 1e-9
            assert abs(e["gain"]) <= cal.get("gain", 0) + age.get("span_drift_per_year", 0) * days / 365 + 1e-9


def test_methane_poisoning_drift_under_reads(cfg):
    c = scale_faults(cfg, 20.0, only="drift")
    ep = generate_episode(c, "methane_leak", seed=8)
    ev = [e for e in ep.info["fault_events"] if e["sensor"] == "CH4" and e["fault"] == "drift"]
    assert ev and all(e["kind"] == "gain" for e in ev)
    late = [e for e in ev if e["end"] - e["start"] > 60]
    for e in late:
        s, t = e["start"], e["end"] - 1
        y = pd.to_numeric(ep.noisy["CH4"].iloc[t], errors="coerce")
        if ep.faults["CH4"].iat[t] == 1 and ep.clean["CH4"].iat[t] > 1.0:
            assert y < ep.clean["CH4"].iat[t]


def test_temperature_alarm_uses_wet_bulb(cfg):
    from src.v2.physics import wet_bulb
    assert abs(float(wet_bulb(np.array([20.0]), np.array([50.0]))[0]) - 13.7) < 0.1   # Stull (2011) example
    s = {n: np.array([cfg.features[n]["baseline"]["mean"]]) for n in cfg.sensors}
    s["Temperature"], s["Humidity"] = np.array([35.0]), np.array([40.0])   # hot but dry: wet bulb ~24 C
    from src.v2.physics import hazard_flags
    assert not hazard_flags(cfg, s)["Temperature"][0]
    s["Temperature"], s["Humidity"] = np.array([35.0]), np.array([95.0])   # hot and humid: wet bulb ~34 C
    assert hazard_flags(cfg, s)["Temperature"][0]


def test_mask_matches_missing_and_invalid(cfg):
    c = scale_faults(cfg, 5.0)
    ep = generate_episode(c, "normal", seed=2)
    for n in _sensors(cfg):
        vals, m = ep.noisy[n], ep.faults[n].values
        is_missing = vals.apply(lambda v: isinstance(v, float) and np.isnan(v)).values
        is_text = vals.apply(lambda v: isinstance(v, str)).values
        assert np.array_equal(is_missing, m == MISSING), n
        assert np.array_equal(is_text, m == INVALID), n


def test_stuck_cells_are_frozen(cfg):
    c = scale_faults(cfg, 10.0, only="stuck")
    ep = generate_episode(c, "methane_leak", seed=3)
    found = False
    for n in _sensors(cfg):
        m = ep.faults[n].values == STUCK
        v = ep.noisy[n].values
        # inside each stuck run the value never changes
        runs = np.split(np.arange(len(m)), np.flatnonzero(np.diff(m.astype(int))) + 1)
        for r in runs:
            if m[r[0]] and len(r) > 1:
                found = True
                assert len(set(v[r])) == 1, n
    assert found


@pytest.mark.parametrize("ftype,bit", [("drift", DRIFT), ("spike", SPIKE), ("stuck", STUCK),
                                       ("missing", MISSING), ("invalid", INVALID)])
def test_only_fault_injects_only_that_type(cfg, ftype, bit):
    c = scale_faults(cfg, 5.0, only=ftype)
    f = generate_episode(c, "normal", seed=4).faults[_sensors(cfg)].values
    assert (f & bit).any()
    assert not (f & ~bit).any()


def test_more_severity_means_more_faults_and_nested_spikes(cfg):
    lo = generate_episode(scale_faults(cfg, 1.0, only="spike"), "normal", seed=9).faults[_sensors(cfg)].values
    hi = generate_episode(scale_faults(cfg, 3.0, only="spike"), "normal", seed=9).faults[_sensors(cfg)].values
    assert (hi > 0).sum() > (lo > 0).sum()
    assert np.all((hi > 0)[lo > 0])  # every spike at 1x is still there at 3x


def test_zero_scale_means_no_faults(cfg):
    f = generate_episode(scale_faults(cfg, 0.0), "combustion", seed=1).faults[_sensors(cfg)].values
    assert f.sum() == 0


def test_decode_mask():
    assert decode_mask(0) == []
    assert decode_mask(DRIFT | STUCK) == ["drift", "stuck"]
