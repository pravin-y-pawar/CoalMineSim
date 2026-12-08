"""
Multi-day realism check against the Mendeley underground-mine data.

Step 1 (once, slow for a large .xlsx):
  python experiments/realism_multiday.py convert Mendeley_7_Days.xlsx data/real/mendeley_1min.csv
Step 2:
  python experiments/realism_multiday.py compare data/real/mendeley_1min.csv
Optional, one day for plotting with realism_check.py:
  python experiments/realism_multiday.py day data/real/mendeley_1min.csv 2014-03-06 data/real/day_2014-03-06.csv

'compare' computes, for every real sensor and every complete day, the same
statistics as realism_check.py, then compares the spread across days with
24-hour simulated windows (true value, readings without fault events rounded
to the meter resolution, readings with faults). It also lists short isolated
single-meter methane excursions above the limit (likely calibration / bump tests).
Writes results/realism_multiday_*.csv.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.realism_check import quantise, stats  # noqa: E402
from src.v2 import generate_episode, load_config, scale_faults  # noqa: E402

GROUPS = {
    "CH4": (["MM211", "MM252", "MM256", "MM261", "MM262", "MM263", "MM264"], 0.1),
    "Temperature": (["TP1711", "TP1721"], 0.1),
    "Humidity": (["RH1712", "RH1722"], 1.0),
}


def convert(src: str, dst: str) -> None:
    d = pd.read_excel(src, engine="openpyxl") if src.endswith((".xlsx", ".xls")) else pd.read_csv(src, encoding="utf-8-sig")
    parts = ["year", "month", "day", "hour", "minute", "second"]
    d.index = pd.to_datetime(d[parts]).rename("ts")
    m = d.drop(columns=parts).resample("1min").mean()
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    m.to_csv(dst)
    print(f"{len(d):,} rows -> {m.dropna(how='all').shape[0]:,} one-minute rows -> {dst}")


def excursions(m: pd.DataFrame, cols, limit: float) -> pd.DataFrame:
    rows = []
    for c in cols:
        over = m[c] > limit
        if not over.any():
            continue
        run_id = (over != over.shift()).cumsum()
        for _, g in m[c][over].groupby(run_id[over]):
            others = [o for o in cols if o != c]
            rows.append({"meter": c, "start": g.index[0], "minutes": len(g), "peak_%vol": round(float(g.max()), 2),
                         "other_meters_over_limit": bool((m.loc[g.index, others] > limit).any().any())})
    return pd.DataFrame(rows).sort_values("start") if rows else pd.DataFrame()


def compare(path: str, n_sim: int = 20) -> None:
    m = pd.read_csv(path, index_col=0, parse_dates=True)
    cfg = load_config()
    nofault = scale_faults(cfg, 0.0)
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    days = [d for d, g in m.groupby(m.index.date) if g.dropna(how="all").shape[0] >= 1400]
    summary = []
    for sensor, (cols, res) in GROUPS.items():
        limit = float(cfg.features[sensor]["limit"])
        lim = limit if cfg.features[sensor].get("hazard_metric") is None else 1e9
        real_rows = []
        for c in cols:
            if c not in m:
                continue
            for d in days:
                x = m.loc[str(d), c]
                real_rows.append({"sensor": c, "day": d, **stats(x.values, lim)})
        real = pd.DataFrame(real_rows)
        real.to_csv(out / f"realism_multiday_{sensor}_real.csv", index=False, float_format="%.4g")
        sims = {
            "sim true value": lambda i: generate_episode(cfg, "normal", seed=i, duration_minutes=1440).clean[sensor].values,
            "sim readings, no fault events": lambda i: quantise(generate_episode(nofault, "normal", seed=i, duration_minutes=1440).noisy[sensor].values, res),
            "sim readings, with faults": lambda i: generate_episode(cfg, "normal", seed=i, duration_minutes=1440).noisy[sensor].values,
        }
        for label, gen in sims.items():
            s = pd.DataFrame([stats(gen(i), lim) for i in range(n_sim)])
            summary.append({"group": sensor, "source": label, **_band(s)})
        summary.append({"group": sensor, "source": f"real ({len(cols)} sensors x {len(days)} days)", **_band(real)})
    res_df = pd.DataFrame(summary)
    res_df.to_csv(out / "realism_multiday_summary.csv", index=False)
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(res_df.to_string(index=False))
    ex = excursions(m, GROUPS["CH4"][0], float(cfg.features["CH4"]["limit"]))
    ex.to_csv(out / "realism_multiday_ch4_excursions.csv", index=False)
    print("\nCH4 excursions above limit:\n", ex.to_string(index=False) if len(ex) else "none")


def _band(df: pd.DataFrame) -> dict:
    """median and 10-90 % range across windows for each statistic."""
    out = {}
    for k in ["mean", "std", "lag1_autocorr", "lag10_autocorr", "share_over_limit"]:
        v = df[k].dropna()
        out[k] = f"{v.median():.3g} [{v.quantile(.1):.3g}-{v.quantile(.9):.3g}]" if len(v) else "-"
    return out


def one_day(src: str, day: str, dst: str) -> None:
    m = pd.read_csv(src, index_col=0, parse_dates=True)
    m.index.name = "ts"
    d = m.loc[day]
    d.reset_index().to_csv(dst, index=False)
    print(f"{len(d)} minutes of {day} -> {dst}")


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "convert":
        convert(sys.argv[2], sys.argv[3])
    elif len(sys.argv) >= 5 and sys.argv[1] == "day":
        one_day(sys.argv[2], sys.argv[3], sys.argv[4])
    elif len(sys.argv) >= 3 and sys.argv[1] == "compare":
        compare(sys.argv[2])
    else:
        print(__doc__)
