"""
Generate a labelled benchmark dataset with simulator v2.

Writes, into --out:
  clean.csv        true sensor values            (one row per episode-minute)
  noisy.csv        what the faulty sensors report (blank = missing, text = invalid)
  faults.csv       fault bits per sensor per minute: 1 drift, 2 spike, 4 stuck, 8 missing, 16 invalid (0 = none)
  labels.csv       ground truth per minute: scenario_active, hazard, sensors_over_limit, hazard_<sensor>
  episodes.csv     one row per episode: scenario, onset, first hazard, train/val/test split, ...
  fault_events.csv one row per injected fault event
  manifest.json    exact settings + config snapshot, for reproducibility

Examples:
  python generate_benchmark.py                                   # default benchmark
  python generate_benchmark.py --episodes-per-scenario 100 --out data/benchmark/main
  python generate_benchmark.py --only-fault drift --fault-scale 2 --out data/sweeps/drift_x2
  python generate_benchmark.py --fault-scale 0 --out data/sweeps/no_faults

The same --seed gives the same clean data whatever the fault settings, so
sweeps over --fault-scale / --only-fault compare like with like.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd

from src.v2 import FAULT_TYPES, __version__, generate_episode, load_config, scale_faults


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Generate a labelled coal-mine sensor benchmark (simulator v2)")
    p.add_argument("--out", default="data/benchmark/v2", help="Output folder")
    p.add_argument("--config-dir", default=None, help="Folder with the v2 config files (default config/v2)")
    p.add_argument("--scenarios", nargs="+", default=None, help="Scenarios to include (default: all in config)")
    p.add_argument("--episodes-per-scenario", type=int, default=50)
    p.add_argument("--duration", type=int, default=480, help="Episode length in minutes (480 = one 8-hour shift)")
    p.add_argument("--tick-minutes", type=float, default=1.0)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--fault-scale", type=float, default=1.0, help="Multiply how often faults occur (0 = none)")
    p.add_argument("--only-fault", choices=FAULT_TYPES, default=None, help="Keep only this fault type")
    p.add_argument("--no-measurement-noise", action="store_true", help="Also switch off noise/bias/quantisation")
    p.add_argument("--split", nargs=3, type=float, default=[0.6, 0.2, 0.2], metavar=("TRAIN", "VAL", "TEST"))
    return p.parse_args(argv)


def _git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], stderr=subprocess.DEVNULL,
                                       cwd=Path(__file__).parent).decode().strip()
    except Exception:
        return "unknown"


def main(argv=None) -> None:
    args = parse_args(argv)
    cfg = load_config(args.config_dir)
    cfg = scale_faults(cfg, args.fault_scale, args.only_fault, measurement_noise=not args.no_measurement_noise)
    scenarios = args.scenarios or list(cfg.scenarios.keys())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    tables = {"clean": [], "noisy": [], "faults": [], "labels": []}
    ep_rows, ev_rows = [], []
    split_rng = np.random.default_rng(args.seed)
    t0 = time.time()
    eid = 0
    for scenario in scenarios:
        n = args.episodes_per_scenario
        n_tr, n_va = int(round(n * args.split[0])), int(round(n * args.split[1]))
        splits = np.array(["train"] * n_tr + ["val"] * n_va + ["test"] * (n - n_tr - n_va))
        split_rng.shuffle(splits)
        for k in range(n):
            seed = args.seed * 100_000 + eid
            ep = generate_episode(cfg, scenario, duration_minutes=args.duration, seed=seed,
                                  episode_id=eid, tick_minutes=args.tick_minutes)
            for name in tables:
                tables[name].append(getattr(ep, name))
            info = ep.info
            ep_rows.append({
                "episode_id": eid, "scenario": scenario, "split": splits[k], "seed": seed,
                "onset_minute": info["onset_minute"], "first_hazard_minute": info["first_hazard_minute"],
                "hazard_minutes": info["hazard_minutes"],
                "fault_cells": int((ep.faults.drop(columns=["episode_id", "minute", "timestamp"]).values > 0).sum()),
                "scenario_params": json.dumps(info["scenario_params"]),
            })
            for e in info["fault_events"]:
                ev_rows.append({"episode_id": eid, **e})
            eid += 1
        print(f"  {scenario:20s} {n} episodes")

    fmt = "%.6g"
    for name, parts in tables.items():
        pd.concat(parts, ignore_index=True).to_csv(out / f"{name}.csv", index=False, float_format=fmt)
    pd.DataFrame(ep_rows).to_csv(out / "episodes.csv", index=False)
    pd.DataFrame(ev_rows).to_csv(out / "fault_events.csv", index=False, float_format=fmt)

    manifest = {
        "simulator_version": __version__, "git_commit": _git_commit(),
        "command": " ".join([Path(sys.argv[0]).name] + (argv if argv is not None else sys.argv[1:])),
        "args": vars(args), "n_episodes": eid,
        "fault_bits": {"drift": 1, "spike": 2, "stuck": 4, "missing": 8, "invalid": 16},
        "config": asdict(cfg),
    }
    with open(out / "manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, default=str)
    print(f"Wrote {eid} episodes ({eid * int(args.duration / args.tick_minutes):,} rows) to {out}/ in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
