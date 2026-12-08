"""Score a hazard detector on the benchmark's test shifts against the true hazard labels."""
import numpy as np
import pandas as pd
 
d = "data/benchmark/v2/"
eps = pd.read_csv(d + "episodes.csv")
noisy = pd.read_csv(d + "noisy.csv")
labels = pd.read_csv(d + "labels.csv")
test_ids = eps.loc[eps.split == "test", "episode_id"]
 
def my_detector(readings: pd.DataFrame) -> np.ndarray:
    """Replace this with your own method. Here: CH4 reading above 1.25 %vol."""
    ch4 = pd.to_numeric(readings["CH4"], errors="coerce").ffill().bfill()
    return (ch4 > 1.25).values
 
rows = []
for eid in test_ids:
    r = noisy[noisy.episode_id == eid]
    y = labels.loc[labels.episode_id == eid, "hazard"].values.astype(bool)
    a = my_detector(r)
    scen = eps.loc[eps.episode_id == eid, "scenario"].item()
    first = int(np.argmax(y)) if y.any() else None
    hit = first is not None and a[max(0, first - 5):].any()
    rows.append({"scenario": scen, "hazard": y.any(), "detected": hit,
                 "alarm_minutes_without_hazard": int((a & ~y).sum())})
res = pd.DataFrame(rows)
print(res.groupby("scenario").agg(shifts=("hazard", "size"), with_hazard=("hazard", "sum"),
                                  detected=("detected", "sum"),
                                  false_alarm_minutes=("alarm_minutes_without_hazard", "sum")).to_string())
