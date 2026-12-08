"""
Real-time replay of simulator v2 episodes, one row per tick, appended to a CSV.
Use it as the live input when testing a streaming/edge pipeline.

Each episode is generated in full (so drift, stuck runs and scenario timing are
consistent), then played out row by row. When it ends, the next episode starts.

  python stream_v2.py --scenario methane_leak --interval 1.0
  python stream_v2.py --scenario random --interval 0.1 --with-truth   # also write clean/faults/labels

--with-truth writes <output>.truth.csv alongside, with the true value, fault bits
and hazard label for every row, so a live pipeline can be scored afterwards.
"""

from __future__ import annotations

import argparse
import csv
import time
from pathlib import Path

import numpy as np

from src.v2 import generate_episode, load_config


def main() -> None:
    p = argparse.ArgumentParser(description="Stream simulator v2 readings to CSV in real time")
    p.add_argument("--scenario", default="random", help="Scenario name, or 'random' to vary per episode")
    p.add_argument("--output", default="data/stream/v2_stream.csv")
    p.add_argument("--interval", type=float, default=1.0, help="Seconds between rows (1 row = 1 simulated minute)")
    p.add_argument("--duration", type=int, default=480, help="Episode length in simulated minutes")
    p.add_argument("--episodes", type=int, default=0, help="Stop after this many episodes (0 = run forever)")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--with-truth", action="store_true")
    a = p.parse_args()

    cfg = load_config()
    names = cfg.sensors
    rng = np.random.default_rng(a.seed)
    out = Path(a.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    truth_path = out.with_suffix(".truth.csv")

    def open_writer(path, fields):
        new = not path.exists() or path.stat().st_size == 0
        f = open(path, "a", newline="", encoding="utf-8")
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        return f, w

    f_out, w_out = open_writer(out, ["episode_id", "timestamp", *names])
    f_tr = w_tr = None
    if a.with_truth:
        f_tr, w_tr = open_writer(truth_path, ["episode_id", "timestamp", "scenario", "scenario_active", "hazard",
                                              *[f"true_{n}" for n in names], *[f"fault_{n}" for n in names]])
    eid = 0
    try:
        while a.episodes == 0 or eid < a.episodes:
            sc = rng.choice(list(cfg.scenarios)) if a.scenario == "random" else a.scenario
            ep = generate_episode(cfg, sc, duration_minutes=a.duration, seed=a.seed * 100_000 + eid, episode_id=eid)
            print(f"episode {eid}: {sc}, onset at minute {ep.info['onset_minute']}")
            for i in range(len(ep.noisy)):
                row = {"episode_id": eid, "timestamp": ep.noisy.timestamp.iat[i].isoformat()}
                for n in names:
                    v = ep.noisy[n].iat[i]
                    row[n] = "" if isinstance(v, float) and np.isnan(v) else v
                w_out.writerow(row)
                f_out.flush()
                if w_tr:
                    lab = ep.labels.iloc[i]
                    w_tr.writerow({"episode_id": eid, "timestamp": row["timestamp"], "scenario": sc,
                                   "scenario_active": bool(lab.scenario_active), "hazard": bool(lab.hazard),
                                   **{f"true_{n}": round(float(ep.clean[n].iat[i]), 6) for n in names},
                                   **{f"fault_{n}": int(ep.faults[n].iat[i]) for n in names}})
                    f_tr.flush()
                time.sleep(max(0.0, a.interval))
            eid += 1
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        f_out.close()
        if f_tr:
            f_tr.close()


if __name__ == "__main__":
    main()
