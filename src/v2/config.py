"""
Configuration loading for simulator v2.

All four config files live in config/v2/. Keys starting with "_" are comments.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

FAULT_TYPES = ("drift", "spike", "stuck", "missing", "invalid")
CONFIG_DIR = Path(__file__).resolve().parents[2] / "config" / "v2"


def _strip_comments(d: Any) -> Any:
    if isinstance(d, dict):
        return {k: _strip_comments(v) for k, v in d.items() if not str(k).startswith("_")}
    return d


def _load(path: Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return _strip_comments(json.load(f))


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


@dataclass
class SimConfig:
    features: Dict[str, Dict[str, Any]]
    faults: Dict[str, Dict[str, Any]]          # per-sensor, defaults already merged
    global_faults: Dict[str, Any]
    scenarios: Dict[str, Dict[str, Any]]
    correlations: Dict[str, Any]

    @property
    def sensors(self) -> List[str]:
        return list(self.features.keys())

    def margin(self, name: str) -> float:
        """Distance from the baseline mean to the alarm limit (used to scale fault sizes)."""
        f = self.features[name]
        return abs(float(f["limit"]) - float(f["baseline"]["mean"]))


def load_config(config_dir: Optional[str] = None) -> SimConfig:
    d = Path(config_dir) if config_dir else CONFIG_DIR
    features = _load(d / "features.json")
    fault_cfg = _load(d / "faults.json")
    defaults = fault_cfg.get("defaults", {})
    per_sensor = {}
    for name in features:
        per_sensor[name] = _deep_merge(defaults, fault_cfg.get("sensors", {}).get(name, {}))
        per_sensor[name].setdefault("measurement", {"noise_std": 0.0, "bias": 0.0, "resolution": 0.0})
    return SimConfig(
        features=features,
        faults=per_sensor,
        global_faults=fault_cfg.get("global", {}),
        scenarios=_load(d / "scenarios.json"),
        correlations=_load(d / "correlations.json"),
    )


def scale_faults(cfg: SimConfig, scale: float = 1.0, only: Optional[str] = None,
                 measurement_noise: bool = True) -> SimConfig:
    """
    Return a copy of cfg with fault frequency scaled.

    scale multiplies how OFTEN each fault type occurs (0 = no faults, 2 = twice as often).
    only = one of FAULT_TYPES keeps that fault type and disables the others.
    measurement_noise=False turns off the always-on noise/bias/quantisation too.
    """
    if only is not None and only not in FAULT_TYPES:
        raise ValueError(f"only must be one of {FAULT_TYPES}, got {only!r}")
    new = copy.deepcopy(cfg)
    for name, sc in new.faults.items():
        for ftype, fc in sc.get("faults", {}).items():
            if only is not None and ftype != only:
                fc["enabled"] = False
                continue
            for key in ("probability", "probability_per_hour"):
                if key in fc:
                    fc[key] = min(1.0, float(fc[key]) * scale)
            if scale <= 0:
                fc["enabled"] = False
        if not measurement_noise:
            sc["measurement"] = {"noise_std": 0.0, "bias": 0.0, "resolution": 0.0}
            sc["calibration"] = {}
            sc["ageing"] = {}
    if only is not None or scale <= 0:
        for gc in new.global_faults.values():
            if isinstance(gc, dict):
                gc["enabled"] = False
    return new


def sample_param(value: Any, rng: np.random.Generator) -> Any:
    """[lo, hi] -> uniform draw; dict -> recurse; anything else returned unchanged."""
    if isinstance(value, dict):
        return {k: sample_param(v, rng) for k, v in value.items()}
    if isinstance(value, (list, tuple)) and len(value) == 2 and all(isinstance(x, (int, float)) for x in value):
        return float(rng.uniform(value[0], value[1]))
    return value
