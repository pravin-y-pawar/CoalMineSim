"""Draw the CoalMineSim architecture diagram: python experiments/architecture_figure.py -> docs/img/architecture.png"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INK, INK2 = "#1f1f1e", "#6b6a64"
FILL = {"in": "#eef3fb", "sim": "#e8f6f0", "out": "#fdf1e8", "use": "#f6eef6"}
EDGE = {"in": "#2a78d6", "sim": "#1baf7a", "out": "#eb6834", "use": "#a0559a"}


def box(ax, x, y, w, h, kind, title, body):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.01,rounding_size=0.015",
                                fc=FILL[kind], ec=EDGE[kind], lw=1.0))
    ax.text(x + w / 2, y + h - 0.022, title, ha="center", va="top", fontsize=7.4, weight="bold", color=INK)
    ax.text(x + w / 2, y + h - 0.068, body, ha="center", va="top", fontsize=6.1, color=INK, linespacing=1.3)


def arrow(ax, a, b):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=8, lw=0.9, color=INK2))


fig, ax = plt.subplots(figsize=(7.2, 3.7))
ax.set_xlim(0, 1)
ax.set_ylim(0, 1)
ax.axis("off")

# column labels
for x, t in [(0.105, "Configuration"), (0.385, "Simulator (src/v2)"), (0.655, "Outputs"), (0.89, "Uses")]:
    ax.text(x, 0.985, t, ha="center", va="top", fontsize=7.6, color=INK2, style="italic")

box(ax, 0.01, 0.53, 0.19, 0.40, "in", "config/v2/*.json",
    "alarm limits\n(CMR 2017, NIOSH/OSHA,\nNAAQS)\nsensor parameters\n(datasheets)\nhazard scenarios\nfault rates and sizes")
box(ax, 0.01, 0.07, 0.19, 0.36, "in", "Run settings",
    "scenario, seed,\nshift length,\nfault scale (0-4x),\nsingle fault type\n(--only-fault)")

box(ax, 0.26, 0.69, 0.25, 0.24, "sim", "1  True air (physics.py)",
    "mean-reverting level per channel\nhazard onset and growth\ncross-gas coupling, wet-bulb")
box(ax, 0.26, 0.38, 0.25, 0.24, "sim", "2  Sensor model",
    "noise, resolution,\ncalibration error,\nageing since calibration")
box(ax, 0.26, 0.07, 0.25, 0.24, "sim", "3  Fault injection (faults.py)",
    "drift / poisoning, spike, stuck,\nmissing (MCAR/MAR/MNAR),\ninvalid; bit mask per reading")
arrow(ax, (0.385, 0.69), (0.385, 0.62))
arrow(ax, (0.385, 0.38), (0.385, 0.31))
arrow(ax, (0.20, 0.73), (0.26, 0.81))
arrow(ax, (0.20, 0.73), (0.26, 0.50))
arrow(ax, (0.20, 0.25), (0.26, 0.19))

box(ax, 0.565, 0.40, 0.18, 0.53, "out", "Episode (episode.py)",
    "one 8-h shift, 1 min steps\n\nclean    true air\nnoisy    readings\nfaults   bit mask\nlabels   hazard per min\ninfo     onset, events\n\nsame seed = same shift")
box(ax, 0.565, 0.07, 0.18, 0.26, "out", "Writers",
    "generate_benchmark.py\n(labelled CSV benchmark)\nstream_v2.py\n(real-time replay)")
arrow(ax, (0.51, 0.19), (0.565, 0.60))
arrow(ax, (0.655, 0.40), (0.655, 0.33))

box(ax, 0.80, 0.69, 0.19, 0.24, "use", "Users' methods",
    "fault detectors, cleaners,\nimputation, hazard\npredictors, gateways")
box(ax, 0.80, 0.38, 0.19, 0.24, "use", "Examples",
    "poisoned methane sensor\nfalse alarms vs\nspike rate, notebook")
box(ax, 0.80, 0.07, 0.19, 0.24, "use", "Checks",
    "23 unit tests, CI on\n3 operating systems\nrealism vs real mine data")
for y in (0.81, 0.50, 0.19):
    arrow(ax, (0.745, 0.60 if y > 0.3 else 0.20), (0.80, y))

fig.tight_layout(pad=0.2)
out = ROOT / "docs" / "img" / "architecture.png"
out.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(out, dpi=300)
fig.savefig(out.with_suffix(".pdf"))  # vector copy for journals
print("saved", out)
