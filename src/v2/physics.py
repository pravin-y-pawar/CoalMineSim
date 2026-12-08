"""
Clean-signal model for simulator v2: what the air is really doing.

  clean = ambient baseline (mean-reverting random walk)
        + diurnal cycle
        + scenario effect (only after onset)
        -> cross-sensor rules (correlations, O2 dilution)
        -> clipped to the sensor's physical range

All functions work on whole time series at once (arrays of length T).
"""

from __future__ import annotations

import math
from typing import Any, Dict

import numpy as np

from .config import SimConfig, sample_param

Series = Dict[str, np.ndarray]


# ---------------------------------------------------------------- baseline
def ambient_baseline(cfg: SimConfig, T: int, rng: np.random.Generator, tick_minutes: float = 1.0) -> Series:
    """
    Ornstein-Uhlenbeck / AR(1) process per sensor:
        x[t] = mu + phi * (x[t-1] - mu) + sigma_e * eps,   phi = exp(-dt / tau)
    'std' is the long-run spread, 'tau_minutes' how slowly it wanders.
    """
    out: Series = {}
    for name, f in cfg.features.items():
        b = f["baseline"]
        mu, sd, tau = float(b["mean"]), float(b["std"]), max(float(b["tau_minutes"]), 1e-6)
        phi = math.exp(-tick_minutes / tau)
        sigma_e = sd * math.sqrt(1.0 - phi * phi)
        eps = rng.standard_normal(T)
        x = np.empty(T)
        x[0] = mu + sd * rng.standard_normal()
        for t in range(1, T):
            x[t] = mu + phi * (x[t - 1] - mu) + sigma_e * eps[t]
        out[name] = x
    return out


def apply_diurnal(cfg: SimConfig, s: Series, minutes_of_day: np.ndarray) -> None:
    d = cfg.scenarios.get("normal", {}).get("diurnal", {})
    if not d:
        return
    period = max(float(d.get("period_minutes", 1440)), 1.0)
    angle = 2.0 * np.pi * (minutes_of_day % period) / period
    if "Temperature" in s:
        s["Temperature"] += float(d.get("temperature_amplitude", 0.0)) * np.sin(angle)
    if "Humidity" in s:
        phase = math.radians(float(d.get("humidity_phase_deg", 180)))
        s["Humidity"] += float(d.get("humidity_amplitude", 0.0)) * np.sin(angle + phase)


# ---------------------------------------------------------------- scenarios
def _ramp(elapsed: np.ndarray, rise_minutes: float) -> np.ndarray:
    """0 before onset, then 1 - exp(-t / rise): fast at first, levelling off."""
    return np.where(elapsed >= 0, 1.0 - np.exp(-np.maximum(elapsed, 0) / max(rise_minutes, 1e-6)), 0.0)


def _hours(elapsed: np.ndarray) -> np.ndarray:
    return np.maximum(elapsed, 0) / 60.0


def _add(s: Series, name: str, delta: np.ndarray) -> None:
    if name in s:
        s[name] = s[name] + delta


def apply_scenario(cfg: SimConfig, s: Series, scenario: str, elapsed: np.ndarray,
                   rng: np.random.Generator) -> Dict[str, Any]:
    """
    Add the scenario's effect. `elapsed` = minutes since onset (negative before onset).
    Returns the parameters actually drawn for this episode (saved in the manifest).
    """
    if scenario == "normal":
        return {}
    if scenario not in cfg.scenarios:
        raise ValueError(f"Unknown scenario {scenario!r}. Known: {list(cfg.scenarios)}")
    p = sample_param(cfg.scenarios[scenario], rng)
    mean = {n: float(f["baseline"]["mean"]) for n, f in cfg.features.items()}

    if scenario == "ventilation_failure":
        h = _hours(elapsed)
        for name, rate in p.get("rise_per_hour", {}).items():
            _add(s, name, rate * h)

    elif scenario == "methane_leak":
        k = _ramp(elapsed, p["rise_minutes"])
        _add(s, "CH4", p["ch4_peak"] * k)
        for name, gain in p.get("secondary_gain", {}).items():
            _add(s, name, mean.get(name, 0.0) * gain * k)
        for pm in ("PM2.5", "PM10"):
            _add(s, pm, mean.get(pm, 0.0) * p["pm_gain"] * k)

    elif scenario == "combustion":
        k = _ramp(elapsed, p["rise_minutes"])
        k_slow = _ramp(elapsed, p["rise_minutes"] * 1.5)
        co_added = p["co_peak"] * k
        _add(s, "CO", co_added)
        _add(s, "CO2", p["co2_peak"] * k_slow)
        _add(s, "O2", -p["o2_drop"] * k_slow)
        _add(s, "SO2", p["so2_peak"] * k)
        for pm in ("PM2.5", "PM10"):
            _add(s, pm, p["pm_per_co"] * co_added)
        for gas in ("NO", "NO2"):
            _add(s, gas, mean.get(gas, 0.0) * p["nox_gain"] * k)
        h = _hours(elapsed)
        _add(s, "Temperature", p["temperature_rise_per_hour"] * h)
        _add(s, "Humidity", -p["humidity_drop_per_hour"] * h)

    elif scenario == "dust_event":
        dur = max(p["event_duration_minutes"], 1.0)
        period = max(p["event_period_minutes"], dur + 1.0)
        phase = np.where(elapsed >= 0, np.maximum(elapsed, 0) % period, np.inf)
        w = np.where(phase <= dur, 1.0 - phase / dur, 0.0)   # sharp rise, linear settle
        _add(s, "PM2.5", p["pm25_peak"] * w)
        _add(s, "PM10", p["pm25_peak"] * p["pm10_ratio"] * w)
        _add(s, "CO", p["co_peak"] * w)
        for gas in ("NO", "NO2"):
            _add(s, gas, p["nox_peak"] * w * (0.2 if gas == "NO2" else 1.0))
        _add(s, "Humidity", -p["humidity_drop"] * w)
        _add(s, "Temperature", p["temperature_bump"] * w)

    else:
        raise NotImplementedError(f"Scenario {scenario!r} is in the config but has no handler in physics.py")
    return p


# ---------------------------------------------------------------- correlations
def apply_correlations(cfg: SimConfig, s: Series) -> None:
    c = cfg.correlations
    feats = cfg.features
    mean = {n: float(f["baseline"]["mean"]) for n, f in feats.items()}
    rng_width = {n: float(f["range"][1] - f["range"][0]) for n, f in feats.items()}

    for rule in c.get("pairwise", []):
        src, tgt = rule.get("source"), rule.get("target")
        if src not in s or tgt not in s:
            continue
        if rule.get("mode", "linear") == "ratio":
            blend = float(np.clip(rule.get("blend", 0.5), 0.0, 1.0))
            s[tgt] = blend * s[tgt] + (1.0 - blend) * s[src] * float(rule.get("ratio", 0.5))
        else:
            excess = (s[src] - mean[src]) / max(rng_width[src], 1e-9)
            s[tgt] = s[tgt] + excess * float(rule.get("coeff", 0.0)) * rng_width[tgt]

    he = c.get("humidity_effect")
    if he and "Humidity" in s:
        over = np.maximum(s["Humidity"] - float(he["threshold"]), 0.0)
        for t in he.get("targets", []):
            _add(s, t, over * float(he.get("strength", 0.0)))

    te = c.get("temperature_effect")
    if te and "Temperature" in s:
        delta = s["Temperature"] - float(te.get("baseline", mean.get("Temperature", 27.0)))
        for t in te.get("targets", []):
            _add(s, t, delta * float(te.get("strength", 0.0)))

    od = c.get("o2_dilution", {})
    if od.get("enabled") and "O2" in s:
        drop = np.zeros_like(s["O2"])
        for src, k in od.get("sources", {}).items():
            if src in s:
                drop += float(k) * np.maximum(s[src] - mean[src], 0.0)
        s["O2"] = s["O2"] - drop


def clip_to_range(cfg: SimConfig, s: Series) -> None:
    for name, f in cfg.features.items():
        lo, hi = f["range"]
        s[name] = np.clip(s[name], lo, hi)


def wet_bulb(temp_c: np.ndarray, rh_pct: np.ndarray) -> np.ndarray:
    """Wet-bulb temperature from dry-bulb temperature and relative humidity at ~sea-level
    pressure (Stull 2011, J. Appl. Meteor. Climatol. 50:2267; valid ~5-99 %RH, -20..50 degC)."""
    T, RH = np.asarray(temp_c, float), np.clip(np.asarray(rh_pct, float), 5.0, 99.0)
    return (T * np.arctan(0.151977 * np.sqrt(RH + 8.313659)) + np.arctan(T + RH) - np.arctan(RH - 1.676331)
            + 0.00391838 * RH ** 1.5 * np.arctan(0.023101 * RH) - 4.686035)


def hazard_value(cfg: SimConfig, s: Series, name: str) -> np.ndarray:
    """The quantity the alarm limit applies to (e.g. wet-bulb temperature for 'Temperature')."""
    if cfg.features[name].get("hazard_metric") == "wet_bulb":
        return wet_bulb(s[name], s["Humidity"])
    return s[name]


def hazard_flags(cfg: SimConfig, s: Series) -> Dict[str, np.ndarray]:
    """Per-sensor boolean: is the TRUE value beyond its alarm limit? (alarm sensors only)"""
    out = {}
    for name, f in cfg.features.items():
        if not f.get("alarm", True):
            continue
        lim = float(f["limit"])
        v = hazard_value(cfg, s, name)
        out[name] = v < lim if f.get("direction", "above") == "below" else v > lim
    return out
