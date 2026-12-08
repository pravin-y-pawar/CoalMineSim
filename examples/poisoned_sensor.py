"""
Example 1: a poisoned methane sensor that gives no sign of a fault.

  python examples/poisoned_sensor.py            # -> results/example_poisoned_sensor.png (+ .pdf)

One simulated methane leak (seed 3) is read by
  - the simulated healthy sensor (its readings as generated), and
  - the same sensor losing `rate` (default 50 %) of its sensitivity per hour,
    starting `lead` (default 30) minutes before the first hazardous minute.
Catalytic methane sensors lose sensitivity this way when silicones or other
compounds poison the catalyst. Uses only the simulator: true air, readings, labels.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.v2 import generate_episode, load_config  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INK, INK2, GRID = "#1f1f1e", "#6b6a64", "#e4e3de"


def poison(readings, true, start, rate):
    """Sensitivity loss: from `start`, the reading drops by min(rate * hours, 1) x the true value."""
    p = readings.copy()
    hours = np.arange(len(p) - start) / 60
    p[start:] = np.round(np.clip(p[start:] - np.minimum(rate * hours, 1) * true[start:], 0, None), 2)
    return p


def main(seed=3, rate=0.5, lead=30):
    cfg = load_config()
    ep = generate_episode(cfg, "methane_leak", seed=seed)
    true = ep.clean["CH4"].values
    first = int(np.argmax(ep.labels["hazard"].values))           # first hazardous minute (truth)
    healthy = pd.to_numeric(ep.noisy["CH4"], errors="coerce").values
    poisoned = poison(healthy, true, first - lead, rate)
    limit = float(cfg.features["CH4"]["limit"])

    alarm_h = np.flatnonzero(healthy[first - 5:] > limit)
    alarm_p = np.flatnonzero(poisoned[first - 5:] > limit)
    print(f"first hazardous minute: {first}")
    print(f"healthy sensor : first reading above {limit} %vol {alarm_h[0] - 5 if len(alarm_h) else 'never'} min after it")
    print(f"poisoned sensor: first reading above {limit} %vol {alarm_p[0] - 5 if len(alarm_p) else 'never'}"
          f"{' min after it' if len(alarm_p) else ''}")

    plt.rcParams.update({"font.size": 7.5, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                         "grid.color": GRID, "grid.linewidth": 0.5, "axes.edgecolor": INK2, "xtick.color": INK2,
                         "ytick.color": INK2, "legend.frameon": False})
    a, b = first - 60, first + 150
    t = np.arange(len(true)) - first
    fig, ax = plt.subplots(figsize=(3.5, 1.85))
    ax.plot(t[a:b], true[a:b], color=INK, lw=1.4, label="true methane")
    ax.plot(t[a:b], healthy[a:b], color="#2a78d6", lw=0.9, label="healthy sensor: alarm after 3 min")
    ax.plot(t[a:b], poisoned[a:b], color="#eb6834", lw=1.1, label="poisoned sensor: no alarm, no warning")
    ax.axhline(limit, color=INK2, ls="--", lw=0.8)
    ax.text(-58, limit + 0.05, f"limit {limit} %vol", ha="left", va="bottom", fontsize=6.5, color=INK2)
    ax.axvline(-lead, color=INK2, lw=0.6, ls=":")
    ax.text(-lead + 1, 4.3, "poisoning starts", fontsize=6.3, color=INK2, va="top")
    ax.set_xlabel("minutes from first hazardous minute", fontsize=7)
    ax.set_ylabel("CH$_4$ (%vol)", fontsize=7)
    ax.set_xlim(t[a], t[b - 1])
    ax.set_ylim(0, 4.4)
    ax.legend(loc="upper right", fontsize=6.2, bbox_to_anchor=(1.0, 1.04), handlelength=1.4)
    fig.tight_layout(pad=0.3)
    out = ROOT / "results" / "example_poisoned_sensor.png"
    out.parent.mkdir(exist_ok=True)
    fig.savefig(out, dpi=300)
    fig.savefig(out.with_suffix(".pdf"))
    print("saved", out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=3)
    ap.add_argument("--rate", type=float, default=0.5, help="sensitivity lost per hour (0.5 = 50 %%)")
    ap.add_argument("--lead", type=int, default=30, help="minutes before the hazard when poisoning starts")
    a = ap.parse_args()
    main(a.seed, a.rate, a.lead)
