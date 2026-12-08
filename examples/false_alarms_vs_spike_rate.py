"""
Example 2: how false alarms grow as spikes become more frequent.

  python examples/false_alarms_vs_spike_rate.py              # 5 seeds, ~1 min
  python examples/false_alarms_vs_spike_rate.py --seeds 1    # quick check

The same 50 test shifts per seed (10 per scenario) are replayed with only spikes
switched on, at 0 (none), 0.5, 1, 2 and 4 times the default spike rate. Because the
true air is identical in every run, any change in false alarms is due to the spikes.

Two simple threshold alarms run on the raw readings (error tokens and blanks are
replaced by the last valid reading):
  single reading  alarm when any reading is beyond its limit
  2 of 3 min      alarm when one sensor is beyond its limit in 2 of the last 3 minutes
A false alarm is an alarm event (events < 5 min apart merged) in hazard-free time
before the hazard onset, or anywhere in a normal shift; reported per 8 hours.

Writes results/example_false_alarms.csv and results/example_false_alarms.png (+ .pdf).
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.v2 import generate_episode, load_config, scale_faults  # noqa: E402
from src.v2.physics import hazard_flags  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ["normal", "ventilation_failure", "methane_leak", "combustion", "dust_event"]
TEST = range(40, 50)          # test shifts of the default benchmark split (30 train / 10 val / 10 test)
RATES = [0.0, 0.5, 1.0, 2.0, 4.0]
ALARMS = {"single reading": (1, 1), "2 of 3 min": (2, 3)}
MERGE_GAP = 5


def alarm_events(a):
    starts = np.flatnonzero(a & ~np.r_[False, a[:-1]])
    if len(starts) == 0:
        return starts
    ends = np.flatnonzero(a & ~np.r_[a[1:], False])
    keep = [0] + [i for i in range(1, len(starts)) if starts[i] - ends[i - 1] >= MERGE_GAP]
    return starts[keep]


def threshold_alarm(cfg, readings, k, n):
    flags = hazard_flags(cfg, {c: readings[c].values for c in readings.columns})
    a = np.zeros(len(readings), dtype=bool)
    for v in flags.values():
        a |= (pd.Series(v.astype(int)).rolling(n, min_periods=1).sum().values >= k) if n > 1 else v
    return a


def run(seed, rate, base):
    cfg = scale_faults(base, rate, only="spike") if rate else scale_faults(base, 0.0)
    events = {name: 0 for name in ALARMS}
    quiet_minutes = 0
    for si, sc in enumerate(SCENARIOS):
        for k in TEST:
            eid = si * 50 + k
            ep = generate_episode(cfg, sc, seed=seed * 100_000 + eid, episode_id=eid)
            r = ep.noisy[base.sensors].apply(pd.to_numeric, errors="coerce").ffill().bfill()
            y = ep.labels["hazard"].values.astype(bool)
            onset = ep.info["onset_minute"]
            quiet = (np.ones(len(y), bool) if onset is None else np.arange(len(y)) < onset) & ~y
            quiet_minutes += int(quiet.sum())
            for name, (kk, n) in ALARMS.items():
                ev = alarm_events(threshold_alarm(base, r, kk, n))
                events[name] += int(quiet[ev].sum()) if len(ev) else 0
    return {name: events[name] / (quiet_minutes / 480) for name in ALARMS}


def main(seeds):
    base = load_config()
    rows = []
    for seed in seeds:
        for rate in RATES:
            for name, fa in run(seed, rate, base).items():
                rows.append({"seed": seed, "spike_rate": rate, "alarm": name, "false_alarms_per_8h": fa})
        print(f"seed {seed} done", flush=True)
    d = pd.DataFrame(rows)
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    d.to_csv(out / "example_false_alarms.csv", index=False)
    s = d.groupby(["alarm", "spike_rate"]).false_alarms_per_8h.agg(["mean", "std"]).round(2)
    print("\nfalse alarms per 8-h shift (mean, std over seeds)\n", s.unstack("alarm").to_string())

    plt.rcParams.update({"font.size": 7.5, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                         "grid.color": "#e4e3de", "grid.linewidth": 0.5, "axes.edgecolor": "#6b6a64",
                         "xtick.color": "#6b6a64", "ytick.color": "#6b6a64", "legend.frameon": False})
    fig, ax = plt.subplots(figsize=(3.5, 2.2))
    for (name, colour, mk) in [("single reading", "#2a78d6", "o"), ("2 of 3 min", "#eb6834", "s")]:
        g = d[d.alarm == name].groupby("spike_rate").false_alarms_per_8h.agg(["mean", "std"])
        ax.errorbar(g.index, g["mean"], yerr=g["std"].fillna(0), color=colour, marker=mk, ms=3.5, lw=1.1,
                    capsize=1.5, elinewidth=0.6, label=f"threshold alarm, {name}")
    ax.set_xticks(RATES, ["none", "0.5x", "1x", "2x", "4x"])
    ax.set_xlabel("spike rate (multiple of the default rate)", fontsize=7)
    ax.set_ylabel("false alarms per 8-h shift", fontsize=7)
    ax.set_ylim(0, 22)
    ax.legend(loc="upper left", fontsize=6.3, handlelength=1.6)
    fig.tight_layout(pad=0.3)
    fig.savefig(out / "example_false_alarms.png", dpi=300)
    fig.savefig(out / "example_false_alarms.pdf")
    print("saved", out / "example_false_alarms.png")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    main(ap.parse_args().seeds)
