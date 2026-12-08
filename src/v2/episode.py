"""
One simulated episode = one stretch of mine operation (e.g. an 8-hour shift).

The episode is 'normal' until `onset_minute`, then the chosen scenario starts.
It produces four aligned tables (one row per minute):

  clean   - true air conditions
  noisy   - what the (faulty) sensors report
  faults  - which fault bits were injected, per sensor per minute (0 = none)
  labels  - ground truth: scenario active? true hazard? which sensors over limit?

Two random streams are used: one for the clean signal, one for the faults.
So the SAME seed always gives the SAME clean data, whatever fault settings are
used. That lets you compare fault severities on identical underlying conditions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from .config import SimConfig
from .faults import inject_faults
from .physics import (ambient_baseline, apply_correlations, apply_diurnal,
                      apply_scenario, clip_to_range, hazard_flags)


@dataclass
class Episode:
    clean: pd.DataFrame
    noisy: pd.DataFrame
    faults: pd.DataFrame
    labels: pd.DataFrame
    info: Dict[str, Any] = field(default_factory=dict)


def generate_episode(cfg: SimConfig, scenario: str = "normal", *, duration_minutes: int = 480,
                     onset_minute: Optional[int] = None, seed: int = 0, episode_id: int = 0,
                     tick_minutes: float = 1.0, start_time: Optional[datetime] = None) -> Episode:
    T = int(round(duration_minutes / tick_minutes))
    ss = np.random.SeedSequence(int(seed))
    rng_clean = np.random.default_rng(ss.spawn(1)[0])
    fault_seed = int(ss.generate_state(1)[0])

    # When does the episode start (affects the day/night cycle) and when does trouble begin?
    start_minute_of_day = float(rng_clean.integers(0, 1440))
    if scenario == "normal":
        onset = None
    elif onset_minute is None:
        onset = int(rng_clean.integers(int(0.25 * duration_minutes), int(0.5 * duration_minutes) + 1))
    else:
        onset = int(onset_minute)

    minutes = np.arange(T) * tick_minutes
    elapsed = minutes - onset if onset is not None else np.full(T, -1.0)

    s = ambient_baseline(cfg, T, rng_clean, tick_minutes)
    apply_diurnal(cfg, s, start_minute_of_day + minutes)
    params = apply_scenario(cfg, s, scenario, elapsed, rng_clean)
    apply_correlations(cfg, s)
    clip_to_range(cfg, s)

    noisy, mask, fault_events = inject_faults(cfg, s, fault_seed, tick_minutes)

    if start_time is None:
        start_time = datetime(2026, 1, 1) + timedelta(days=int(episode_id), minutes=start_minute_of_day)
    ts = pd.date_range(start_time, periods=T, freq=pd.Timedelta(minutes=tick_minutes))
    index_cols = {"episode_id": np.full(T, episode_id), "minute": minutes, "timestamp": ts}

    clean_df = pd.DataFrame({**index_cols, **s})
    noisy_df = pd.DataFrame({**index_cols, **noisy})
    faults_df = pd.DataFrame({**index_cols, **mask})

    hz = hazard_flags(cfg, s)
    hz_any = np.zeros(T, dtype=bool)
    for v in hz.values():
        hz_any |= v
    over = [";".join(n for n, v in hz.items() if v[t]) for t in range(T)]
    labels_df = pd.DataFrame({
        **index_cols,
        "scenario": scenario,
        "onset_minute": onset if onset is not None else -1,
        "scenario_active": elapsed >= 0,
        "hazard": hz_any,
        "sensors_over_limit": over,
        **{f"hazard_{n}": v for n, v in hz.items()},
    })

    first_hazard = int(minutes[np.argmax(hz_any)]) if hz_any.any() else None
    info = {
        "episode_id": episode_id, "seed": int(seed), "scenario": scenario,
        "duration_minutes": duration_minutes, "tick_minutes": tick_minutes,
        "onset_minute": onset, "first_hazard_minute": first_hazard,
        "hazard_minutes": int(hz_any.sum() * tick_minutes),
        "scenario_params": params, "fault_events": fault_events,
    }
    return Episode(clean_df, noisy_df, faults_df, labels_df, info)
