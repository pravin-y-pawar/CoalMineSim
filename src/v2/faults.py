"""
Sensor error model for simulator v2: what a faulty sensor reports.

  reading = clean x (1 + gain error) + offset error   (calibration accuracy + ageing
            + measurement noise                       since last calibration; always on,
                                                      not labelled)
          + drift offset   (fault event, ramps up)    -> DRIFT
          + spike          (single-minute jump)       -> SPIKE
          -> clip to sensor range -> quantise to resolution
          -> stuck         (value frozen)              -> STUCK
          -> missing       (blank, may come in bursts) -> MISSING
          -> invalid       (text token like "ERR")     -> INVALID

Every fault is recorded in an integer bit mask per sensor per minute, so the
benchmark knows exactly where the readings were corrupted.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

import numpy as np

from .config import SimConfig

# Fault bit flags (combine with |, test with &)
DRIFT, SPIKE, STUCK, MISSING, INVALID = 1, 2, 4, 8, 16
FAULT_BITS = {"drift": DRIFT, "spike": SPIKE, "stuck": STUCK, "missing": MISSING, "invalid": INVALID}


def decode_mask(value: int) -> List[str]:
    """faults.csv value -> list of fault names, e.g. 5 -> ['drift', 'stuck']."""
    return [name for name, bit in FAULT_BITS.items() if int(value) & bit]


def _per_tick(p_per_hour: float, tick_minutes: float) -> float:
    p = min(max(float(p_per_hour), 0.0), 1.0)
    return 1.0 - (1.0 - p) ** (tick_minutes / 60.0)


def _events(T: int, p_start: float, dur_range, rng: np.random.Generator,
            tick_minutes: float = 1.0) -> List[Tuple[int, int]]:
    """Non-overlapping [start, end) intervals; each idle tick starts one with probability p_start."""
    if p_start <= 0:
        return []
    lo, hi = dur_range if isinstance(dur_range, (list, tuple)) else (dur_range, dur_range)
    out, t = [], 0
    while t < T:
        if rng.random() < p_start:
            dur = max(1, int(round(rng.uniform(lo, hi) / tick_minutes)))
            out.append((t, min(T, t + dur)))
            t += dur
        else:
            t += 1
    return out


def _extremeness(cfg: SimConfig, name: str, values: np.ndarray) -> np.ndarray:
    """0 = at normal level, 1 = at (or beyond) the alarm limit."""
    mu = float(cfg.features[name]["baseline"]["mean"])
    return np.clip(np.abs(values - mu) / max(cfg.margin(name), 1e-9), 0.0, 1.0)


_STREAMS = {"measurement": 0, "drift": 1, "spike": 2, "stuck": 3, "missing": 4, "invalid": 5, "gateway": 6,
            "calibration": 7}


def _rng(seed: int, sensor_idx: int, kind: str) -> np.random.Generator:
    """Independent random stream per (sensor, fault type): turning one fault type on or off,
    or changing its frequency, never changes the draws used by the others."""
    return np.random.default_rng(np.random.SeedSequence([int(seed), int(sensor_idx), _STREAMS[kind]]))


def inject_faults(cfg: SimConfig, clean: Dict[str, np.ndarray], seed: int,
                  tick_minutes: float = 1.0):
    """
    Returns (noisy, mask, events):
      noisy  : name -> object array (floats, NaN for missing, str for invalid)
      mask   : name -> int array of fault bits
      events : list of dicts describing each fault event (for the manifest)
    """
    T = len(next(iter(clean.values())))
    noisy: Dict[str, np.ndarray] = {}
    mask: Dict[str, np.ndarray] = {}
    events: List[Dict[str, Any]] = []

    # ---- per-sensor value corruption (drift, spike, stuck)
    for idx, (name, x) in enumerate(clean.items()):
        feat = cfg.features[name]
        sc = cfg.faults[name]
        meas, fl = sc["measurement"], sc.get("faults", {})
        margin = cfg.margin(name)
        hazard_sign = -1.0 if feat.get("direction", "above") == "below" else 1.0
        m = np.zeros(T, dtype=np.int64)

        # -- always-on, unlabelled imperfections (datasheet-based) ---------------
        # calibration error: the sensor's accuracy spec, fixed for this sensor (episode)
        # ageing: zero and span drift accumulated since the last calibration
        rc = _rng(seed, idx, "calibration")
        cal = sc.get("calibration", {})
        off_cal = rc.uniform(-1, 1) * float(cal.get("offset", 0.0))
        gain_cal = rc.uniform(-1, 1) * float(cal.get("gain", 0.0))
        age = sc.get("ageing", {})
        interval = float(cfg.global_faults.get("calibration_interval_days", 31))
        days = rc.uniform(0, interval) + np.arange(T) * tick_minutes / 1440.0
        off_age = rc.choice([-1.0, 1.0]) * rc.uniform(0, 1) * float(age.get("zero_drift_per_day", 0.0)) * days
        gain_age = -rc.uniform(0, 1) * float(age.get("span_drift_per_year", 0.0)) * days / 365.0  # sensitivity is lost, not gained
        # each reading is the mean of n raw samples (e.g. 60 x 1-Hz samples per minute), so noise shrinks by sqrt(n)
        n_avg = max(1, int(cfg.global_faults.get("samples_per_reading", 1)))
        noise_std = float(meas.get("noise_std", 0.0)) / math.sqrt(n_avg)
        y = (x * (1.0 + gain_cal + gain_age) + off_cal + off_age + float(meas.get("bias", 0.0))
             + noise_std * _rng(seed, idx, "measurement").standard_normal(T))
        if cal or age:
            events.append({"sensor": name, "fault": "calibration_state", "days_since_calibration": float(days[0]),
                           "offset": float(off_cal + off_age[0]), "gain": float(gain_cal + gain_age[0])})

        # -- labelled faults ------------------------------------------------------
        d = fl.get("drift", {})
        if d.get("enabled"):
            rng = _rng(seed, idx, "drift")
            kind = d.get("kind", "offset")
            for s, e in _events(T, _per_tick(d["probability_per_hour"], tick_minutes), d["duration_minutes"], rng, tick_minutes):
                hours = np.arange(1, e - s + 1) * tick_minutes / 60.0
                if kind == "gain":
                    # sensitivity loss (e.g. catalytic sensor poisoning): reads a shrinking fraction of the true value
                    rate = rng.uniform(*d["sensitivity_loss_per_hour"])
                    y[s:e] -= np.minimum(rate * hours, 1.0) * x[s:e]
                else:
                    rate = rng.uniform(*d["rate_frac_per_hour"]) * margin * rng.choice([-1.0, 1.0])
                    y[s:e] += rate * hours
                m[s:e] |= DRIFT
                events.append({"sensor": name, "fault": "drift", "kind": kind, "start": s, "end": e, "rate_per_hour": float(rate)})

        sp = fl.get("spike", {})
        if sp.get("enabled"):
            rng = _rng(seed, idx, "spike")
            hits = np.flatnonzero(rng.random(T) < float(sp["probability"]))
            for t in hits:
                sign = hazard_sign if rng.random() < float(sp.get("toward_hazard_prob", 0.5)) else -hazard_sign
                y[t] += sign * rng.uniform(*sp["magnitude_frac"]) * margin
                m[t] |= SPIKE
            if len(hits):
                events.append({"sensor": name, "fault": "spike", "count": int(len(hits))})

        lo, hi = feat["range"]
        y = np.clip(y, lo, hi)
        res = float(meas.get("resolution", 0.0))
        if res > 0:
            decimals = max(0, -int(math.floor(math.log10(res)))) + 1
            y = np.round(np.round(y / res) * res, decimals)

        st = fl.get("stuck", {})
        if st.get("enabled"):
            rng = _rng(seed, idx, "stuck")
            for s, e in _events(T, _per_tick(st["probability_per_hour"], tick_minutes), st["duration_minutes"], rng, tick_minutes):
                y[s:e] = y[s]
                m[s:e] = STUCK
                events.append({"sensor": name, "fault": "stuck", "start": s, "end": e})

        noisy[name], mask[name] = y, m

    # ---- whole-gateway freeze (all sensors at once), optional
    gf = cfg.global_faults.get("gateway_freeze", {})
    if gf.get("enabled"):
        rng = _rng(seed, 0, "gateway")
        for s, e in _events(T, _per_tick(gf["probability_per_hour"], tick_minutes), gf["duration_minutes"], rng, tick_minutes):
            for name in noisy:
                noisy[name][s:e] = noisy[name][s]
                mask[name][s:e] = STUCK
            events.append({"sensor": "*", "fault": "gateway_freeze", "start": s, "end": e})

    # ---- data-path faults (missing, invalid)
    out: Dict[str, np.ndarray] = {}
    for idx, (name, y) in enumerate(noisy.items()):
        fl = cfg.faults[name].get("faults", {})
        m = mask[name]
        obj = y.astype(object)

        ms = fl.get("missing", {})
        if ms.get("enabled"):
            rng = _rng(seed, idx, "missing")
            p = np.full(T, float(ms["probability"]))
            mech = str(ms.get("mechanism", "MCAR")).upper()
            k = float(ms.get("strength", 2.0))
            if mech == "MAR" and ms.get("auxiliary_feature") in clean:
                aux = ms["auxiliary_feature"]
                p = p * (1.0 + k * _extremeness(cfg, aux, clean[aux]))
            elif mech == "MNAR":
                p = p * (1.0 + k * _extremeness(cfg, name, clean[name]))
            burst = ms.get("burst_minutes", [1, 1])
            t, n_bursts = 0, 0
            while t < T:
                if rng.random() < p[t]:
                    dur = max(1, int(round(rng.uniform(*burst) / tick_minutes)))
                    obj[t:t + dur] = np.nan
                    m[t:t + dur] = MISSING
                    t += dur
                    n_bursts += 1
                else:
                    t += 1
            if n_bursts:
                events.append({"sensor": name, "fault": "missing", "mechanism": mech, "count": n_bursts})

        iv = fl.get("invalid", {})
        if iv.get("enabled"):
            rng = _rng(seed, idx, "invalid")
            tokens = iv.get("tokens", ["ERR"])
            hits = np.flatnonzero((rng.random(T) < float(iv["probability"])) & (m != MISSING))
            for t in hits:
                obj[t] = str(tokens[rng.integers(len(tokens))])
                m[t] = INVALID
            if len(hits):
                events.append({"sensor": name, "fault": "invalid", "count": int(len(hits))})

        out[name] = obj
    return out, mask, events
