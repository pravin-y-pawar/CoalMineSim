import pandas as pd
d = "data/benchmark/v2/"
ep = pd.read_csv(d + "episodes.csv")
lab = pd.read_csv(d + "labels.csv")
flt = pd.read_csv(d + "faults.csv")
print(pd.crosstab(ep.scenario, ep.split))
haz = lab.groupby("episode_id").hazard.any()
ep["has_hazard"] = ep.episode_id.map(haz)
print(ep.groupby("scenario").has_hazard.mean().round(2).to_string())
sensors = [c for c in flt.columns if c not in ("episode_id", "minute", "timestamp")]
m = flt[sensors].values
total = m.size
for name, bit in [("drift", 1), ("spike", 2), ("stuck", 4), ("missing", 8), ("invalid", 16)]:
    print(f"{name:8s} {(m & bit > 0).sum():7d} readings  ({(m & bit > 0).mean()*100:.2f} %)")
print("any fault", f"{(m > 0).mean()*100:.1f} % of", total, "readings")
