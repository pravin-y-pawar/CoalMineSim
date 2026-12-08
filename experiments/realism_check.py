"""
Realism check: compare simple time-series statistics of the simulated 'normal'
signal (v1 and v2) with a real sensor recording.

  python experiments/realism_check.py                                   # v1 vs v2 only
  python experiments/realism_check.py --real path/to/real.csv --column CH4 \
         --time-column timestamp --resample-minutes 1

Statistics (all on one sensor, one reading per minute):
  mean, std            level and spread
  lag1_autocorr        how similar each minute is to the previous one (real sensors: close to 1)
  lag10_autocorr       same, 10 minutes apart
  roughness            median |change per minute| / std  (random noise ~ 1.1, smooth signals << 1)
  share_over_limit     fraction of minutes above the alarm limit (normal operation: ~0)

Writes results/realism_<sensor>.csv and prints a table you can paste into the paper.
The real dataset (e.g. Mendeley 'Methane - Underground Coal Mine Sensor Dataset')
must be downloaded by you; pass its path with --real.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.v2 import generate_episode, load_config, scale_faults  # noqa: E402


def stats(x: np.ndarray, limit: float) -> dict:
    x = pd.to_numeric(pd.Series(x), errors="coerce")
    x = np.asarray(x[x > -999].dropna(), dtype=float)   # -999 is a sensor error code, not a reading
    def ac(k):
        a_, b_ = x[:-k], x[k:]
        if len(x) <= k + 2 or a_.std() == 0 or b_.std() == 0:
            return float("nan")          # constant window: correlation undefined
        return float(np.corrcoef(a_, b_)[0, 1])
    sd = x.std()
    return {
        "n_minutes": len(x), "mean": x.mean(), "std": sd,
        "lag1_autocorr": ac(1), "lag10_autocorr": ac(10),
        "roughness": float(np.median(np.abs(np.diff(x))) / sd) if sd > 0 else float("nan"),
        "share_over_limit": float((x > limit).mean()),
    }


def quantise(x, res):
    v = pd.to_numeric(pd.Series(x), errors="coerce").values.astype(float)
    v[v <= -999] = np.nan
    return np.round(v / res) * res


def plot_traces(cfg, a, real, out: Path) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ink, ink2, grid, blue, orange = "#1f1f1e", "#6b6a64", "#e4e3de", "#2a78d6", "#eb6834"
    plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.color": grid, "grid.linewidth": 0.6,
                         "axes.edgecolor": ink2, "xtick.color": ink2, "ytick.color": ink2})
    n = len(real) if real is not None else 180
    real_cols = list(real.columns) if real is not None else []
    v1 = v1_series(a.sensor, n, 1)
    ep = generate_episode(scale_faults(cfg, 0.0), "normal", seed=1, duration_minutes=max(n, 2))
    v2 = pd.to_numeric(ep.noisy[a.sensor], errors="coerce").values.astype(float)
    v2[v2 <= -999] = np.nan
    if a.match_resolution:
        v2 = quantise(v2, a.match_resolution)
    panels = [("Simulator v1", v1, blue), ("Simulator v2, sensor output without fault events" + (f" ({a.match_resolution:g} resolution)" if a.match_resolution else ""), v2, blue)]
    if real is not None:
        panels.append((f"Real mine data: {len(real_cols)} sensor(s) " + ", ".join(real_cols), real.values, orange))
    fig, axes = plt.subplots(len(panels), 1, figsize=(6.5, 1.5 * len(panels) + 0.5), sharex=True, sharey=True)
    lim = float(cfg.features[a.sensor]["limit"])
    t = np.arange(n) / 60
    show_limit = cfg.features[a.sensor].get("hazard_metric") is None
    for ax, (title, y, c) in zip(np.atleast_1d(axes), panels):
        y = np.asarray(y)
        if y.ndim == 2:
            for k in range(y.shape[1]):
                ax.plot(t, y[:n, k], color=c, lw=1.0, alpha=0.85)
        else:
            ax.plot(t, y[:n], color=c, lw=1.1)
        if show_limit:
            ax.axhline(lim, color=ink2, ls="--", lw=1)
        ax.set_title(title, loc="left", fontsize=9, color=ink)
        ax.set_ylabel(f"{a.sensor} ({cfg.features[a.sensor]['unit']})", fontsize=8)
    np.atleast_1d(axes)[-1].set_xlabel("Hours (normal operation, 1-min values; dashed line = alarm limit)")
    fig.tight_layout()
    path = out / f"fig_realism_{a.sensor}.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return path


def v1_series(sensor: str, minutes: int, seed: int) -> np.ndarray:
    from src.config_loader import (load_correlations_config, load_features_config,
                                   load_noise_config, load_scenarios_config)
    from src.streaming_simulator import StatefulSensorSimulator
    cdir = ROOT / "config"
    feats = load_features_config(str(cdir / "features.json"))
    sim = StatefulSensorSimulator(
        feats, {}, random_state=seed, scenario="normal",
        scenario_config=load_scenarios_config(str(cdir / "scenarios.json")),
        correlation_config=load_correlations_config(str(cdir / "correlations.json")))
    return np.array([sim.next_row()[sensor] for _ in range(minutes)], dtype=float)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sensor", default="CH4")
    p.add_argument("--episodes", type=int, default=20, help="Simulated normal windows to average over (length = real record, else 8 h)")
    p.add_argument("--real", default=None, help="CSV of real readings")
    p.add_argument("--column", nargs="+", default=None, help="Column(s) in the real CSV (default: --sensor); one row each")
    p.add_argument("--time-column", default=None, help="Timestamp column, used for resampling")
    p.add_argument("--resample-minutes", type=float, default=None, help="Resample real data to this interval (mean)")
    p.add_argument("--match-resolution", type=float, default=None,
                   help="Also report simulator readings rounded to the real sensor's resolution (e.g. 0.1)")
    p.add_argument("--plot", action="store_true", help="Save results/fig_realism_<sensor>.png (real vs simulated trace)")
    p.add_argument("--out", default=str(ROOT / "results"))
    a = p.parse_args()

    cfg = load_config()
    cfg_nofault = scale_faults(cfg, 0.0)   # keeps noise, calibration and ageing; removes labelled fault events
    limit = float(cfg.features[a.sensor]["limit"])
    rows = []
    real = None
    if a.real:
        df = pd.read_csv(a.real, encoding="utf-8-sig")
        cols = a.column or [a.sensor]
        parts = ["year", "month", "day", "hour", "minute", "second"]
        if a.time_column is None and all(c in df.columns for c in parts):
            df["_ts"] = pd.to_datetime(df[parts])          # Mendeley format: separate date/time columns
            a.time_column = "_ts"
        frame = df[cols].apply(pd.to_numeric, errors="coerce")
        if a.time_column and a.resample_minutes:
            frame.index = pd.to_datetime(df[a.time_column])
            frame = frame.resample(pd.Timedelta(minutes=a.resample_minutes)).mean()
        real = frame

    # simulate windows as long as the real record, so spread statistics are comparable
    win = len(real) if real is not None else 480

    for label, gen in [
        ("simulator v1 (clean)", lambda i: v1_series(a.sensor, win, i)),
        ("simulator v2 (clean)", lambda i: generate_episode(cfg, "normal", seed=i, duration_minutes=win).clean[a.sensor].values),
        ("simulator v2 (sensor output, with faults)", lambda i: generate_episode(cfg, "normal", seed=i, duration_minutes=win).noisy[a.sensor].values),
        ("simulator v2 (sensor output, no fault events)", lambda i: generate_episode(cfg_nofault, "normal", seed=i, duration_minutes=win).noisy[a.sensor].values),
    ] + ([(f"simulator v2 (no fault events, {a.match_resolution:g} resolution)",
           lambda i: quantise(generate_episode(cfg_nofault, "normal", seed=i, duration_minutes=win).noisy[a.sensor].values, a.match_resolution))]
         if a.match_resolution else []):
        per_ep = pd.DataFrame([stats(gen(i), limit) for i in range(a.episodes)])
        r = per_ep.mean().to_dict()
        r["n_minutes"] = int(per_ep["n_minutes"].sum())
        rows.append({"source": label, **r})

    if real is not None:
        for col in real.columns:
            rows.append({"source": f"real: {Path(a.real).name} [{col}]", **stats(real[col].values, limit)})
    res = pd.DataFrame(rows)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    res.to_csv(out / f"realism_{a.sensor}.csv", index=False, float_format="%.4g")
    with pd.option_context("display.width", 160, "display.float_format", "{:.3g}".format):
        print(res.to_string(index=False))
    print(f"\nSaved {out / f'realism_{a.sensor}.csv'}")
    if a.plot:
        print("Saved", plot_traces(cfg, a, real, out))


if __name__ == "__main__":
    main()
