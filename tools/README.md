# tools

Offline analysis scripts and hardware diagnostics utilities.

## Directory layout

```
tools/
├── _data_helpers.py         ← pure data utilities shared by plots + analysis
├── _run_paths.py            ← telemetry CSV resolver (no matplotlib dep)
├── build_docs_handbook.py   ← renders docs/handbook.html from the Markdown docs
├── plots/                   ← Matplotlib plotters and shared helpers
│   ├── _common.py           ← STATE_COLORS, figure layout, CSV coercion
│   ├── _loader.py           ← TelemetrySchema/ColumnSpec + load_telemetry (single CSV loader)
│   └── plot_*.py
├── analysis/                ← Non-visual KPI / statistics scripts
│   ├── compute_kpis.py      ← per-run KPIs (kpis.json)
│   └── compare_fault_runs.py
├── hardware/                ← Bench diagnostics for the lab hardware
│   ├── discover_hardware.py ← SDL2 devices, seat-relay COM ports, network
│   └── relay_selftest.py    ← USB-RELAY04 seat-relay self-test
├── surt_task/               ← Browser-based SURT secondary task + analyzer
└── dev_scripts/             ← Unmaintained bring-up / scratch diagnostics
```

`tools/`, `plots/`, `analysis/`, and `hardware/` are importable packages (the
tests import them, and the analysis scripts run with `python -m tools...`).
`surt_task/` and `dev_scripts/` are plain script folders without `__init__.py`.

**Where does a new script go?** A reusable, tested analysis or plot goes into
`analysis/` or `plots/` with a test under `tests/tools/`. A one-off bench or
debugging script goes into `dev_scripts/` and is listed in
[`dev_scripts/README.md`](dev_scripts/README.md).

Only the sub-package paths are supported; the product has not shipped with the
old flat CLI paths.

Every plotter loads `telemetry.csv` through the shared, schema-driven
[`tools/plots/_loader.py`](plots/_loader.py): the plotter declares a
`TelemetrySchema` (output keys + source columns + coercion) and calls
`load_telemetry()`. Column names come from
`infrastructure.telemetry.columns.TelemetryColumns` — the same constants the
`DataLogger` writes with — so a telemetry schema change is a single edit, not
a sweep across a dozen plotters.

The interactive `tools/plots/plot_*.py` scripts share the same conventions
(exceptions: `plot_run.py` always requires an explicit `<run_dir>` plus
a sub-command and writes PNGs to `<run_dir>/plots/`; `plot_tabbed.py`
is interactive-only and has no `--out`):

* **Argument** – a run directory (`runs/<YYYYmmdd_HHMMSS>__<wheel>_<sim>/`),
  a CSV path, or no argument at all (auto-picks the most recent
  `runs/*/telemetry.csv`).
* **`--out <path>`** – save headlessly with the `Agg` backend instead
  of opening an interactive window. Use this on CI / servers without a
  display. Not supported by `plot_tabbed.py` (interactive only) or
  `plot_run.py` (always headless; writes into `<run_dir>/plots/`).
* **State colouring** – every panel that shows time-series data shades
  the background by `SystemState` using the shared
  [`STATE_COLORS`](plots/_common.py) palette, with a single bold title +
  legend ribbon at the top of every figure.
* **Steering fault-injection visibility** – relevant plotters shade
  `dbg_fault_steering_active` windows as `STEERING FAULT ACTIVE` and
  include `fault_injection.steering` parameters / observed max delta in
  summary boxes where available.
* **Graceful degradation** – missing optional columns or empty runs
  produce a friendly notice in-panel and exit code 0; they never crash.

## Quick reference

| Script | One-line purpose |
|---|---|
| [`plots/plot_general_view.py`](#plot_general_viewpy) | Full-run telemetry overview (the "what happened?" plot). |
| [`plots/plot_kpi_dashboard.py`](#plot_kpi_dashboardpy) | 3x3 single-glance KPI dashboard (autonomy / takeover / health / intervention). |
| [`plots/plot_fault_response.py`](#plot_fault_responsepy) | 7-panel fault-response figure with TTLC/TTC and driver reaction. |
| [`plots/plot_steering_control.py`](#plot_steering_controlpy) | PID controller debug terms (P / I / D / FF). |
| [`plots/plot_steering_feel.py`](#plot_steering_feelpy) | Steering-feel torque decomposition (centering / damping / friction / lateral). |
| [`plots/plot_ffb_analysis.py`](#plot_ffb_analysispy) | Force-feedback pipeline deep-dive (components, saturation, modulation). |
| [`plots/plot_driver_dynamics.py`](#plot_driver_dynamicspy) | Vehicle / wheel / pedal correlations (scatter & phase portraits). |
| [`plots/plot_scenario_auto.py`](#plot_scenario_autopy) | Histogram-based scenario analysis for `AUTOMATED_DRIVING`. |
| [`plots/plot_scenario_manual.py`](#plot_scenario_manualpy) | Histogram-based scenario analysis for manual driving. |
| [`plots/plot_loop_health.py`](#plot_loop_healthpy) | Control-loop timing, deadline misses, watchdog budget. |
| [`plots/plot_takeover_detected.py`](#plot_takeover_detectedpy) | Per-episode inspector around every detected driver takeover. |
| [`plots/plot_re_engage_deep.py`](#plot_re_engage_deeppy) | Cross-episode overlay of every re-engage attempt. |
| [`plots/plot_tabbed.py`](#plot_tabbedpy) | Hosts every plotter in one MATLAB-style tabbed window. |
| [`plots/plot_run.py`](#plot_runpy) | Focused single-aspect plots (`autonomy_tracking`, `takeover_sequence`, …). |
| [`analysis/compute_kpis.py`](#compute_kpispy) | Computes `kpis.json` from `telemetry.csv` + `events.csv`. |
| [`analysis/compare_fault_runs.py`](#compare_fault_runspy) | Aggregates the fault-response KPIs of several runs into a CSV and a comparison figure. |
| [`hardware/discover_hardware.py`](#discover_hardwarepy) | Lists SDL2 joystick devices for `hardware_config.py`. |
| [`hardware/relay_selftest.py`](#relay_selftestpy) | Cycles the USB-RELAY04 seat-relay channels through the production driver. |
| [`surt_task/surt_single_task.html`](#surttasksurt_single_taskhtml) | Browser-based SURT single-task tool with configurable timing and CSV export. |
| [`build_docs_handbook.py`](#build_docs_handbookpy) | Renders the Markdown documentation into one `docs/handbook.html`. |

---

## Plotters

### `plots/plot_general_view.py`

Full-run telemetry overview. The "where do I start?" plot.

**Panels**

1. Steering angle (target / wheel / vehicle) with state-coloured background.
2. Tracking error trace + RMS / p95 / max histogram (AUTO frames only).
3. Driver torque, FFB constant force, system state strip.
4. Takeover flags (`event_takeover_start`, level, `to_torque_est`).
5. Lateral dynamics (`ay`, yaw rate) – only when those columns exist.

A `RunProfile` summary box appears in the top-right corner when
`profile.json` is present in the run directory.
With steering fault-injection telemetry, active windows are shaded, the
angle panel overlays original/faulty target traces, and the summary
includes configured trigger / delta / ramp parameters plus observed
active duration and max delta.

```bash
python tools/plots/plot_general_view.py                            # newest run
python tools/plots/plot_general_view.py runs/<run-dir>/
python tools/plots/plot_general_view.py runs/<run-dir>/ --out general_view.png
```

### `plots/plot_kpi_dashboard.py`

3x3 single-glance KPI dashboard. Renders the same numbers
`compute_kpis.py` writes to `kpis.json`, so reviewers do not have to
open the JSON.

**Panels**

1. Tracking-quality gauge: RMS / mean / max |angle error| with
   green / amber / red triage bands.
2. Takeover summary: bar per reason + total count and mean / max
   episode duration (from `events.csv`).
3. Re-engage funnel: attempts → successes plus a small rejection
   pie chart.
4. System health: cumulative loop-miss % trend and `dt`-clamped frame
   fraction.
5. State dwell: horizontal stacked bar of fraction of run time spent
   in each `SystemState`.
6. Profile summary: parsed `profile.json` snippet (backends, gains,
   safety thresholds).
7. **Intervention Quality**: shows pass/fail thresholds for the 6
   intervention-quality KPIs (max lateral deviation, min TTLC, min TTC,
   max |ax|, peak driver torque, torque reaction time).

The profile panel also reports `fault_injection.steering` parameters and
observed fault-active duration / max delta when those telemetry columns
are present.

```bash
python tools/plots/plot_kpi_dashboard.py
python tools/plots/plot_kpi_dashboard.py runs/<run-dir>/ --out kpi_dashboard.png
```

### `plots/plot_steering_control.py`

PID debug terms for `PidAngleController` – the plot you open when the
wheel oscillates or fails to reach its target.

**Panels**

1. Target vs. actual angle, with a phase-portrait inset
   (error vs. d(error)/dt, AUTO frames only).
2. Tracking error trace.
3. PID terms: `p_term`, `i_term`, `d_term`, `ff_vel_term`.
4. `integral_error` over time.
5. `dbg_cond_int_active` strip (green = integrator on, red = held)
   with zero-cross events as vertical lines.
6. Output torque command before / after limits.
7. Saturation & rate-limit summary with a traffic-light badge
   (<5 % green, <20 % amber, otherwise red).

Fault-active windows are shaded on every controller time-series panel;
the angle panel overlays original/faulty target traces when logged, and
the side stats box reports observed fault duration / max delta.

```bash
python tools/plots/plot_steering_control.py
python tools/plots/plot_steering_control.py runs/<run-dir>/ --out steering_control.png
```

### `plots/plot_steering_feel.py`

Debug terms for `ScheduledSteeringFeelModel` – the plot you open while
tuning manual feel.

**Panels**

1. Wheel angle and velocity (state-shaded background).
2. `centering_torque`, `damping_torque`, `friction_torque`,
   `lateral_torque` decomposition.
3. `speed_factor` and the scheduled gains over time.
4. Effective gains (`speed_factor × Kp/Kd`).
5. Driver torque vs. modelled torque comparison.
6. `dbg_fallback_active` strip (strong red when the safety fallback
   feel kicked in).
7. Torque budget – signed share of each term as a stacked area.

A right-side text box renders the active feel parameters from
`profile.json`.

```bash
python tools/plots/plot_steering_feel.py
python tools/plots/plot_steering_feel.py runs/<run-dir>/ --out steering_feel.png
```

### `plots/plot_ffb_analysis.py`

Force-feedback pipeline deep-dive. Breaks the aggregated
`ffb_constant_force` command into its underlying terms and surfaces
queue-pipeline activity.

**Panels**

1. FFB component time series: signed `ffb_constant_force` plus
   spring / damper / friction coefficients on a secondary axis.
2. Component magnitude envelope: |spring|, |damper|, |friction|
   stacked area – spots runaway gains.
3. FFB queue activity: `ffbq_updates` per cycle with rolling mean
   (only shown when the column is present).
4. Output saturation strip: highlights frames where the constant
   force hit the configured |max_constant_force|.
5. Speed-modulation scatter: spring & damper coefficients vs. vehicle
   speed – "is the steering-feel scheduling actually working?".
6. Lissajous: `real_wheel_angle` vs. `ffb_constant_force` coloured
   by state – reveals centering-torque linearity.

Fault-active windows are shaded on the time-series FFB panels so PID/FFB
responses to an injected steering target are easy to correlate.

```bash
python tools/plots/plot_ffb_analysis.py
python tools/plots/plot_ffb_analysis.py runs/<run-dir>/ --out ffb_analysis.png
```

### `plots/plot_driver_dynamics.py`

Vehicle / driver coupling and feel inspector. Where the timeline
plotters show *what* happened, this one shows *how* the driver, the
wheel and the vehicle interact across the whole run – mostly scatters
and phase portraits.

**Panels (3x2 grid)**

1. Speed vs. effective target angle scatter (per-state colour).
2. Lateral-dynamics phase portrait: `ay` vs. yaw rate.
3. Manual steering hysteresis: `real_wheel_angle` vs. wheel-torque
   estimate (MANUAL_DRIVING / DRIVER_OVERRIDE only).
4. Wheel angle-velocity phase portrait (per-state colour).
5. Pedal-overlap heatmap: `pedal_brake` vs. `pedal_accelerator`.
6. Manual hysteresis density: 2-D histogram of `real_wheel_angle` vs.
   `real_wheel_torque_estimate` for MANUAL frames. *(The wheel-jerk
   timeline panel that used to live here moved into the new scenario
   plotters as a histogram.)*

```bash
python tools/plots/plot_driver_dynamics.py
python tools/plots/plot_driver_dynamics.py runs/<run-dir>/ --out driver_dynamics.png
```

### `plots/plot_scenario_auto.py`

Histogram-based scenario analysis for the `AUTOMATED_DRIVING` segments
of one telemetry run. Designed to be placed side-by-side with
`plot_scenario_manual.py` for a side-by-side comparison between
autonomous and manual driving.

Filters CSV rows to `state == AUTOMATED_DRIVING` and renders a 3x3
grid:

1. Histogram: angle tracking error (`real_wheel_angle − sim_effective_target_angle`),
   annotated with mean / RMS / p50 / p95 / p99 and optional safety
   threshold lines from `profile.json`.
2. Histogram: velocity tracking error (`real_wheel_velocity − sim_effective_target_velocity`),
   same statistics annotations.
3. Histogram: wheel angle distribution with a thin overlay of the
   effective target so the operating range is visible.
4. Histogram: wheel velocity (p95/p99 markers).
5. Histogram: wheel acceleration (p95/p99 markers).
6. Histogram: wheel jerk -- the "how dynamic the steering input is" indicator.
7. Histogram: vehicle speed (`sim_vehicle_speed`, km/h).
8. Histogram: lateral acceleration `ay` (degrades gracefully when the
   column is not logged).
9. Scatter: |angle error| vs. `sim_vehicle_speed` with a red binned-p95
   trend overlay -- shows whether tracking degrades at higher speeds.

Bin counts are auto-sized via Freedman-Diaconis with a 50-bin fallback
through the shared `plot_hist_with_stats` helper.
When fault-injection telemetry is present, tracking-error panels show
fault-active vs. baseline RMS/p95 statistics, and the scatter panel gets
a compact fault configuration / observed summary.

```bash
python tools/plots/plot_scenario_auto.py
python tools/plots/plot_scenario_auto.py runs/<run-dir>/ --out scenario_auto.png
```

### `plots/plot_scenario_manual.py`

Mirror of `plot_scenario_auto.py` for `MANUAL_DRIVING` /
`DRIVER_OVERRIDE` segments. 3x3 grid:

1. Histogram: HW vs. CM angle offset
   (`real_wheel_angle − sim_effective_target_angle`).
2. Time-series: HW vs. CM angle, with the offset shaded between the
   two traces and per-state background colouring.
3. Histogram: HW vs. CM velocity offset.
4. Time-series: pedal accelerator + brake (with optional
   `sim_accel_cmd` / `sim_brake_cmd` overlays when present).
5. Stacked accelerator / brake distributions plus an annotation of the
   "both pedals >10 %" overlap fraction.
6. Histogram: wheel velocity.
7. Histogram: wheel acceleration.
8. Histogram: wheel jerk -- the dynamism companion to the autonomous
   panel 6.
9. Histogram: vehicle speed for the manual segment.

```bash
python tools/plots/plot_scenario_manual.py
python tools/plots/plot_scenario_manual.py runs/<run-dir>/ --out scenario_manual.png
```

### `plots/plot_loop_health.py`

Control-loop timing and system-health overview – catches timing and
watchdog regressions immediately without opening `app.log`.

**Panels**

1. Loop period over time with a 1-second jitter envelope.
2. Period histogram (p50 / p95 / p99 / target).
3. Deadline-miss rate: rolling % and cumulative.
4. Simulator-adapter freshness (`sim_age_ms`,
   `sim_cmd_queue_age_ms`, `sim_snapshot_age_at_cmd_ms`) with
   `is_active` strip.
5. Watchdog budget per check (% remaining against `WatchdogConfig`
   defaults).
6. FFB pipeline activity (`ffbq_updates` / cycle) – when the column
   is present.

Falls back to a `sim_update_seq × dt` approximation for legacy runs
without the `sim_age_ms` column.

```bash
python tools/plots/plot_loop_health.py
python tools/plots/plot_loop_health.py runs/<run-dir>/ --out loop_health.png
```

### `plots/plot_takeover_detected.py`

Per-episode inspector. Slices the telemetry around each detected driver
takeover (`event_takeover_start` → `event_re_engage_start`, ±2 s
context) and renders a 7-panel figure per episode.

**Panels (per episode)**

1. State timeline.
2. Wheel angle and velocity vs. their threshold lines from
   `profile.json`.
3. `to_torque_est` with latch bands.
4. Driver torque and pedal traces.
5. Re-engage progress and `blend_alpha`.
6. Episode waterfall across all events (small recap).
7. Per-episode statistics text box.

Fault-active windows are shaded inside episode slices. The stats box
shows whether the episode overlapped fault injection, max fault delta,
and time from fault activation to the event.

**Output modes**

* `--out *.pdf` → single multi-page PDF (one page per episode).
* `--out *.png` → one `<stem>_ep{N}.png` per episode.
* No `--out` → interactive (one window per episode).

Exits cleanly with a note when there are no takeover events.

```bash
python tools/plots/plot_takeover_detected.py
python tools/plots/plot_takeover_detected.py runs/<run-dir>/ --out takeover.pdf --pad-s 2.0
```

### `plots/plot_re_engage_deep.py`

Cross-episode overlay of every re-engage attempt. Where
`plot_takeover_detected` inspects one episode at a time, this one
overlays every attempt on a normalised 0..1 time axis so systematic
patterns ("most rejections happen at alpha ≈ 0.3") become visible.

**Panels (2x2 grid)**

1. Overlaid `re_engage_progress` curves – successful episodes green,
   rejected ones red.
2. Overlaid `blend_alpha` curves on the same normalised axis.
3. Rejection histogram: bar per `re_engage_rejection` reason.
4. Episode-duration distribution: stacked successful vs. rejected
   histogram.

```bash
python tools/plots/plot_re_engage_deep.py
python tools/plots/plot_re_engage_deep.py runs/<run-dir>/ --out re_engage_deep.png
```

### `plots/plot_tabbed.py`

Tabbed launcher – the Python/matplotlib equivalent of MATLAB's tabbed
figure window. Hosts every plotter in one `tkinter` notebook so
operators can flip between Overview / Steering Control / Steering Feel
/ Takeover / Loop Health / KPI Dashboard / Driver Dynamics /
Scenario (Auto) / Scenario (Manual) / FFB Analysis / Re-Engage Deep
without juggling several windows. Each tab
keeps its own panel layout, shared X-axes and toolbar (zoom / pan /
save).

`plot_takeover_detected` produces one figure per episode; the launcher
creates one sub-tab per episode (`Takeover ep1`, `ep2`, …). There is
no `--out` mode – the launcher is interactive by definition.

```bash
python tools/plots/plot_tabbed.py                       # newest run
python tools/plots/plot_tabbed.py runs/<run-dir>/
```

### `plots/plot_run.py`

Focused single-aspect plots (used by automated reports rather than
interactive review). Sub-commands: `autonomy_tracking`,
`takeover_sequence`, `re_engage_sequence`, `transitions`,
`manual_feel_spectrum`, `scenario_auto`, `scenario_manual`, `all`.
The time-series focused plots shade steering fault-active windows when
`dbg_fault_steering_active` is logged.

```bash
python -m tools.plots.plot_run runs/<run-dir>/ all
```

---

## Companion scripts

### `analysis/compute_kpis.py`

Reads `<run_dir>/telemetry.csv` (and `events.csv` if present) and
writes a KPI summary to `<run_dir>/kpis.json` (autonomy, takeover,
re-engage, manual feel, system health). Used by `plot_kpi_dashboard.py`
and CI reports.

```bash
python -m tools.analysis.compute_kpis runs/<run-dir>/
```

### `analysis/compare_fault_runs.py`

Collects `kpis.json → fault_response` from several run directories (run
`compute_kpis.py` first), writes a summary CSV, and draws a comparison figure.

```bash
python -m tools.analysis.compare_fault_runs runs/ --out comparison/ --group-by warning_triangle_enabled
```

### `hardware/discover_hardware.py`

Lists every SDL2 joystick device with its index, axis count and button
count. It also scans serial/network hardware for setup tasks:
- Detects likely USB-RELAY04 seat-relay COM ports from USB metadata
  (no bytes are sent to the ports — the board interprets written bytes
  as relay control and would switch relays ON).
- Lists Ethernet adapters with current IPv4 addresses and highlights
   USB-Ethernet candidates.
- Provides best-effort Raspberry Pi host detection from ARP cache
   (optionally with active ping sweep).

Use this to find `WHEEL_DEVICE_INDEX`, `PEDALS_DEVICE_INDEX`, seat-relay
`port` (for `seat_relay_vibration.port`), and cluster network IP settings.

```bash
python tools/hardware/discover_hardware.py
python tools/hardware/discover_hardware.py --system-only
python tools/hardware/discover_hardware.py --system-only --scan-pi
python tools/hardware/discover_hardware.py --device 2 --duration 15
python tools/hardware/discover_hardware.py --device 0 --duration 15
```

The default `HardwareConfig.HARDWARE_SETUP` in `config/hardware_config.py` is
`DRIVING_SIMULATOR_HM`: wheel/FFB on SDL2 device `2`,
ClubSport pedals as a separate input-only USB device on SDL2 device `0`,
accelerator axis `0`, brake axis `1`, and non-inverted pedal axes. For the
Alternative for Testing setup, set `HardwareConfig.HARDWARE_SETUP` inside the
`HardwareConfig` class body to `CSL_DD_SETUP`; this reads pedals
from the wheel on SDL2 device `1` (`PEDALS_DEVICE_INDEX = -1`) with
accelerator axis `1`, brake axis `4`, and inverted pedal axes.

The wheel device must support force feedback / haptics. A dedicated pedal
device may be input-only. Re-run discovery after replugging USB devices
because SDL2 device indices can change.

### `hardware/relay_selftest.py`

Hardware self-test for the USB-RELAY04 seat-relay board. It drives the
production `infrastructure.hardware.seat_relay.SeatRelay` class, so a passing
self-test means the in-app seat vibration works too. Channels are switched one
by one, then all together, then off.

```bash
python tools/hardware/relay_selftest.py                       # COM3, all channels
python tools/hardware/relay_selftest.py --port COM5 --channels 1 2 --pause 2.0
```

### `surt_task/surt_single_task.html`

Single-task SURT web tool provided in `tools/surt_task/`. Open
`tools/surt_task/surt_single_task.html` in a modern browser, configure
participant/trial parameters, and run the task by clicking any quadrant to
begin. Results are exported as CSV on stop/completion.

See [`tools/surt_task/README.md`](surt_task/README.md) for task-specific
details and parameter descriptions.

### `build_docs_handbook.py`

Renders the root README, the examples index, and every Markdown file under
`docs/` into one self-contained `docs/handbook.html` (git-ignored). Standard
library only.

```bash
python tools/build_docs_handbook.py
```

---

## `dev_scripts/`

Bring-up and debugging scripts that need real hardware or a running CarMaker.
They are not tested and not maintained; see
[`dev_scripts/README.md`](dev_scripts/README.md) for the full list.

---

## Typical workflow

```bash
# 1. Find hardware device index (one-off, before the first run).
python tools/hardware/discover_hardware.py

# 2. After a run: the orchestration writes
#    runs/<YYYYmmdd_HHMMSS>__<wheel>_<sim>/telemetry.csv (+ events.csv,
#    + run_metadata.json + profile.json). Plot scripts accept the run directory or the CSV
#    path; without an argument they pick the most recent run.

# 2a. One-window overview – fastest way to triage a run.
python tools/plots/plot_tabbed.py

# 2b. Or generate the headline KPI snapshot.
python tools/plots/plot_kpi_dashboard.py runs/<run-dir>/ \
    --out runs/<run-dir>/plots/kpi_dashboard.png

# 3. Drill into specific subsystems (all support --out for headless save).
python tools/plots/plot_general_view.py       runs/<run-dir>/
python tools/plots/plot_steering_control.py   runs/<run-dir>/
python tools/plots/plot_steering_feel.py      runs/<run-dir>/
python tools/plots/plot_ffb_analysis.py       runs/<run-dir>/
python tools/plots/plot_driver_dynamics.py    runs/<run-dir>/
python tools/plots/plot_loop_health.py        runs/<run-dir>/

# 4. Review takeover & re-engage behaviour.
python tools/plots/plot_takeover_detected.py  runs/<run-dir>/ \
    --out runs/<run-dir>/plots/takeover.pdf
python tools/plots/plot_re_engage_deep.py     runs/<run-dir>/ \
    --out runs/<run-dir>/plots/re_engage_deep.png

# 5. Scenario analysis (per driving mode) -- the
#    histogram / distribution view of the run.
python tools/plots/plot_scenario_auto.py      runs/<run-dir>/ \
    --out runs/<run-dir>/plots/scenario_auto.png
python tools/plots/plot_scenario_manual.py    runs/<run-dir>/ \
    --out runs/<run-dir>/plots/scenario_manual.png

# 6. Compute the KPI JSON for automated reports / regression diffs.
python -m tools.analysis.compute_kpis runs/<run-dir>/
```

---

## Intervention-Quality Analysis Workflow

When a run includes a **fault injection** episode (configured via
`fault_injection.steering` in the profile), the following workflow
analyses driver intervention quality:

### 1. Compute KPIs

```bash
python -m tools.analysis.compute_kpis runs/<run-dir>/
```

This produces `kpis.json` which now includes an `"intervention"` section
with these safety-critical metrics:

| KPI | Key | Unit |
|---|---|---|
| Max lateral deviation | `intervention.max_lateral_deviation_m` | m |
| Min TTLC | `intervention.min_ttlc_s` | s |
| Min TTC | `intervention.min_ttc_s` | s |
| Max |ax| | `intervention.max_abs_ax_m_s2` | m/s² |
| Peak driver torque | `intervention.peak_driver_torque_nm` | Nm |
| Torque reaction time | `intervention.driver_torque_reaction_time_s` | s |

### 2. Generate fault-response figure

```bash
python tools/plots/plot_fault_response.py runs/<run-dir>/ --out fault_response.png
```

The 7-panel figure shows:
1. Steering angles (original/effective/actual)
2. Angle error with peak annotation and fault-window shading
3. Driver inputs (wheel velocity + brake)
4. Torques (FFB + steering torque with peak annotation)
5. Lateral dynamics (ay + lateral deviation with peak annotation)
6. Longitudinal dynamics (ax + derived jerk)
7. **TTLC / TTC** time-series with danger thresholds (1.5 s / 2.0 s)

All panels include:
- Event markers (fault start/end, warning, takeover)
- **Driver reaction marker** — vertical line at the moment driver first
  applies corrective torque (|VC.Steer.Trq| > 0.5 Nm after fault onset)

### 3. Interpret results

See [`docs/kpis.md`](../docs/kpis.md) for detailed descriptions of each
metric, formulas, and recommended green/amber/red thresholds.

See [`docs/telemetry_columns.md`](../docs/telemetry_columns.md) for the
full CSV column reference.
