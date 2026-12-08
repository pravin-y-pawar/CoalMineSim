# Changes: v1 -> v2

## Problems in v1 that v2 fixes

| v1 behaviour | Why it matters | v2 |
|---|---|---|
| Every reading was a fresh random draw: 80% from the safe range, 20% from the unsafe range | No memory between minutes (lag-1 correlation of methane ~0). In "normal" operation methane was over the 1.25% limit ~21% of the time | Mean-reverting ambient level per sensor (lag-1 correlation ~0.97); normal operation never crosses a limit |
| Scenario effects started at minute 0 | No "before" period to detect a change against | Normal period, then onset at a random minute (25-50% into the shift) |
| Scenario strength fixed | Every leak identical, so detection would be too easy | Strengths drawn per episode from ranges |
| No record of where faults were injected | Could not score fault detection or measure the effect of each fault type | `faults.csv` bit mask + `fault_events.csv` |
| No ground-truth hazard label | No target for detectors | `labels.csv`: hazard from true values vs limits, plus scenario-active flag |
| MAR missingness (streaming) normalised the auxiliary sensor against the min/max of the *whole row*, mixing CO2 in ppm with CH4 in % | Probability effectively meaningless | Normalised against the auxiliary sensor's own normal level and alarm margin |
| MNAR missingness (streaming) was treated as MCAR | Mechanism silently wrong | Probability rises as the sensor's true value moves away from normal |
| "Stuck" froze all sensors at once | Single-sensor stuck faults are the common case | Per-sensor stuck faults; whole-gateway freeze kept as an option (off by default) |
| Drift was an always-on random walk | Hard to label, never resets | Drift *events* that ramp up and reset (recalibration), labelled |
| Outlier size relative to measurement noise (e.g. 4 x 0.01% CH4) | Spikes too small to matter | Spike size relative to the alarm margin, biased toward the hazardous side, so spikes can cause false alarms |
| No oxygen sensor | O2 deficiency is a primary coal-mine hazard | O2 added: alarm below 19%, falls with ventilation loss, combustion and dilution by CH4/CO2 |
| Ventilation failure raised gases by % of baseline per hour (CH4 never reached the limit in 8 h) | Scenario produced no hazard | Absolute rise rates per gas; ~100% of episodes reach a hazard, median ~2 h after onset |
| `batch_generator.py` called `create_default_noise_config` on every run | Overwrote any customised `noise_config.json` | Call removed (v1 otherwise unchanged) |
| Invalid readings were the number as a string (`"0.53"`) | Parse back to a valid number, so not really invalid | Error tokens: `ERR`, `-999`, `OVF` |

## New

* `src/v2/` — config, physics (true signal), faults (sensor errors), episode builder
* `generate_benchmark.py` — labelled dataset with train/val/test split; `--fault-scale`, `--only-fault`
* `stream_v2.py` — real-time replay with optional truth file
* `experiments/realism_check.py`, `experiments/plot_examples.py`
* `tests/test_v2.py` — 20 sanity checks (reproducibility, label consistency, fault isolation, ...)

## v2.1 — limits and sensor parameters from sources

* Alarm limits checked: CH4 1.25%, O2 19%, CO2 0.5% and **wet-bulb** 33.5 °C from CMR 2017 Reg. 153; CO, H2S, SO2, NO, NH3 from NIOSH/OSHA; PM from India NAAQS 2009. **NO2 changed 3 -> 5 ppm** (OSHA ceiling; v1 value matched no standard). Temperature alarm now uses wet-bulb temperature computed from T and RH (Stull 2011), as the regulation requires.
* Sensor model now datasheet-based: measurement noise, calibration accuracy (offset/gain, drawn per episode) and **ageing drift since last calibration** (0–31 days x datasheet zero/span drift). The old fixed "bias" is replaced by these.
* Methane drift fault is now **sensitivity loss** (catalytic sensor poisoning), so a poisoned sensor under-reads a leak.
* Ranges: CO2 0–10000 ppm (Senseair S8), PM2.5 0–1000 µg/m³ (SPS30); PM2.5 coupling coefficients doubled to keep the same effect.
* New `docs/sources.md` with every value and its source; 23 tests.

## v2.2 — checked against real mine data

* Compared with 3 h of real 1-Hz methane data (Mendeley, meter MM263). Real lag-1 autocorrelation 0.99; v1 -0.01; v2 readings (no fault events, 0.1 % resolution like the meter) 0.90.
* Each 1-min reading is now the mean of 60 one-second samples (`samples_per_reading`), so noise is datasheet noise / sqrt(60).
* CH4 time constant 45 -> 120 min (best match).
* `experiments/realism_check.py`: reads Mendeley date/time columns, `--match-resolution`, `--plot`, and a like-for-like "no fault events" row.

## v2.3 — all 7 real methane meters + temperature/humidity

* Realism check extended to 7 methane meters and 2 temperature/humidity stations (same 3-h window); simulated windows now match the real record length.
* Real methane level 0.05-0.61 %vol; v2's 0.3 % is within range, so the level is kept.
* Temperature and humidity were far too variable: now mean 26 degC / 48 %RH, spread 0.05 degC / 0.3 %RH, daily swing +/-0.2 degC / +/-0.5 %RH.
* `realism_check.py`: several `--column`s at once, all real sensors overlaid in the figure.

## v2.4 — 7 days of real mine data

* New `experiments/realism_multiday.py` (convert .xlsx -> 1-min CSV; per-meter, per-day comparison with 24-h simulated windows; lists methane excursions).
* 7 days, 7 methane meters: simulator methane level, spread and persistence within the real ranges.
* Found 8 short single-meter methane excursions (1.3-11.9 %), sequential across meters in day shifts: likely calibration/bump tests.
* Temperature/humidity retuned to the 7-day record (slower, larger day-to-day humidity changes; T tau 1000 min, RH std 2 %, tau 480 min); T/RH fault sizes reduced.

## Week 3 — lightweight edge cleaner (simulator unchanged, still v2.4)

* New `src/edge/cleaner.py`: streaming, per-reading cleaner (range check, gaps not filled, spike filter, stuck check, sensor-fault warnings); thresholds learned from fault-free data.
* New experiments: `cleaner_study.py` (naive vs cleaned, warnings, second CH4 sensor), `cleaner_report.py`, `cross_sensor_check.py`, `cleaner_cost.py`, `verify_week3.py`; 9 unit tests in `tests/test_cleaner.py`.
* Findings in the paper; replication guide `REPRODUCING.md`.

## v2.4.0 — development milestone (not published)

* Named **CoalMineSim**; authors Pawar, Narang, Anupama (see `CITATION.cff`).
* One-command install: `pip install -e ".[dev]"` (`pyproject.toml`).
* Automatic tests on GitHub Actions: Linux, Windows, macOS; Python 3.10–3.13; benchmark byte-identical
  to the reference (`experiments/check_reproducible.py`); C cleaner identical to the Python cleaner.
* `examples/quickstart.ipynb`: one shift, fault labels, cleaner, alarm.
* `experiments/common_cause.py`: second CH4 head poisoned independently, together with the primary
  (common cause) or partly; and why some alarms are late with no injected fault. Reference results in
  `results/reference_week3/common_cause.csv` and `no_fault_late.csv`.
* `experiments/paper_figures.py`: redraws the paper's figures.
* No change to the simulator or the cleaner: every result of the week 1–3 studies is unchanged.

## v2.5.0 — CoalMineSim first public release

* Scope reduced to data generation: the simulator, the labelled benchmark, the real-time replay
  and the realism check. This is the version described in the SoftwareX article.
* Removed from the public release (kept separately by the authors): the streaming cleaner and its
  C port and ESP32/STM32 firmware (`src/edge/`, `edge_device/`), the fault-impact, cleaner and
  common-cause studies (`run_week1-3.py`, `replicate_all.sh`, `experiments/fault_impact*.py`,
  `experiments/cleaner_*.py`, `experiments/common_cause.py`, `experiments/cross_sensor_check.py`,
  `experiments/real_threshold.py`, `experiments/verify_week*.py`), their reference results,
  REPRODUCING.md and docs/EXPERIMENT_WALKTHROUGH.md.
* New `examples/poisoned_sensor.py` and `examples/false_alarms_vs_spike_rate.py`: the two worked
  examples of the article, using only the simulator. The quick-start notebook no longer uses the cleaner.
* 23 unit tests (the 9 cleaner tests left with the cleaner). scikit-learn is no longer a dependency.
* No change to the simulator: the default benchmark is byte-identical to v2.4.0.
