"""
Figures for the paper / progress report.

  python experiments/plot_examples.py                       # both figures
  python experiments/plot_examples.py --scenario methane_leak --seed 12

  results/fig_v1_vs_v2.png        methane in normal operation: v1 vs v2
  results/fig_episode_<sc>.png    one episode: true value vs sensor output, faults marked
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.v2 import DRIFT, INVALID, MISSING, SPIKE, STUCK, generate_episode, load_config  # noqa: E402

# Palette: validated categorical slots (light mode); text/grid in neutral inks.
BLUE, ORANGE, AQUA, YELLOW, MAGENTA = "#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"
INK, INK2, GRID = "#1f1f1e", "#6b6a64", "#e4e3de"

plt.rcParams.update({
    "font.size": 9, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
    "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "legend.frameon": False,
})


def _limit(ax, cfg, name):
    ax.axhline(cfg.features[name]["limit"], color=INK2, ls="--", lw=1)
    ax.text(1.0, cfg.features[name]["limit"], " limit", color=INK2, va="center", ha="left",
            transform=ax.get_yaxis_transform(), fontsize=8)


def fig_v1_vs_v2(cfg, out: Path, seed: int = 1) -> Path:
    from src.config_loader import load_features_config, load_scenarios_config
    from src.streaming_simulator import StatefulSensorSimulator
    sim = StatefulSensorSimulator(load_features_config(str(ROOT / "config/features.json")), {},
                                  random_state=seed, scenario="normal",
                                  scenario_config=load_scenarios_config(str(ROOT / "config/scenarios.json")))
    v1 = np.array([sim.next_row()["CH4"] for _ in range(480)])
    v2 = generate_episode(cfg, "normal", seed=seed).clean["CH4"].values
    hours = np.arange(480) / 60

    fig, axes = plt.subplots(2, 1, figsize=(6.5, 3.8), sharex=True, sharey=True)
    for ax, y, title in [(axes[0], v1, "Simulator v1: independent random draw every minute"),
                         (axes[1], v2, "Simulator v2: slowly varying ambient level")]:
        ax.plot(hours, y, color=BLUE, lw=1.2)
        _limit(ax, cfg, "CH4")
        ax.set_title(title, loc="left", fontsize=9, color=INK)
        ax.set_ylabel("CH$_4$ (%vol)")
    axes[1].set_xlabel("Hours into shift (normal operation, no hazard)")
    fig.tight_layout()
    path = out / "fig_v1_vs_v2.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return path


def fig_episode(cfg, scenario: str, seed: int, out: Path, sensors=None) -> Path:
    ep = generate_episode(cfg, scenario, seed=seed)
    sensors = sensors or {"methane_leak": ["CH4", "O2", "CO2", "PM2.5"],
                          "combustion": ["CO", "CO2", "O2", "PM2.5"],
                          "ventilation_failure": ["CH4", "CO2", "O2", "Temperature"],
                          "dust_event": ["PM2.5", "PM10", "CO", "NO2"]}.get(scenario, ["CH4", "CO", "O2", "PM2.5"])
    hours = ep.clean["minute"].values / 60
    onset = ep.info["onset_minute"]

    fig, axes = plt.subplots(len(sensors), 1, figsize=(6.5, 1.55 * len(sensors) + 0.6), sharex=True)
    for ax, n in zip(axes, sensors):
        m = ep.faults[n].values
        y = pd.to_numeric(ep.noisy[n], errors="coerce").values.astype(float)
        y[(m & INVALID) > 0] = np.nan
        # shade drift / stuck periods
        for bit, color in [(DRIFT, ORANGE), (STUCK, YELLOW)]:
            on = (m & bit) > 0
            if on.any():
                ax.fill_between(hours, 0, 1, where=on, color=color, alpha=0.18, lw=0,
                                transform=ax.get_xaxis_transform(), step="mid")
        ax.plot(hours, ep.clean[n].values, color=INK, lw=1.4, label="true value")
        ax.plot(hours, y, color=BLUE, lw=0.9, alpha=0.9, label="sensor output")
        for bit, color, mk in [(SPIKE, MAGENTA, "o")]:
            idx = np.flatnonzero((m & bit) > 0)
            ax.scatter(hours[idx], y[idx], s=14, color=color, zorder=3, marker=mk, edgecolor="white", lw=0.6)
        gaps = np.flatnonzero((m & (MISSING | INVALID)) > 0)
        ax.scatter(hours[gaps], np.full(len(gaps), 0.02), s=10, marker="|", color=AQUA,
                   transform=ax.get_xaxis_transform(), zorder=3)
        if onset is not None:
            ax.axvline(onset / 60, color=INK2, lw=1)
        if cfg.features[n].get("alarm", True):
            _limit(ax, cfg, n)
        ax.set_ylabel(f"{n}\n({cfg.features[n]['unit']})", fontsize=8)

    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    handles = [Line2D([], [], color=INK, lw=1.4, label="true value"),
               Line2D([], [], color=BLUE, lw=0.9, label="sensor output"),
               Patch(color=ORANGE, alpha=0.3, label="drift"), Patch(color=YELLOW, alpha=0.3, label="stuck"),
               Line2D([], [], marker="o", ls="", color=MAGENTA, markeredgecolor="white", label="spike"),
               Line2D([], [], marker="|", ls="", color=AQUA, label="missing / invalid")]
    axes[0].legend(handles=handles, ncol=6, loc="lower left", bbox_to_anchor=(0, 1.02), fontsize=7.5,
                   handlelength=1.5, columnspacing=1.0)
    axes[-1].set_xlabel(f"Hours into shift ({scenario.replace('_', ' ')} starts at the vertical line)")
    fig.tight_layout()
    path = out / f"fig_episode_{scenario}.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return path


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--scenario", default=None, help="Default: all four hazard scenarios")
    p.add_argument("--seed", type=int, default=3)
    p.add_argument("--out", default=str(ROOT / "results"))
    a = p.parse_args()
    cfg = load_config()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    print(fig_v1_vs_v2(cfg, out))
    for sc in ([a.scenario] if a.scenario else ["methane_leak", "combustion", "ventilation_failure", "dust_event"]):
        print(fig_episode(cfg, sc, a.seed, out))


if __name__ == "__main__":
    main()
