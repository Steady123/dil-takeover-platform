# tools

Programs for the time before and after a run: analyse recordings, draw plots,
find and test hardware.

Run all commands from the repository root with the project environment active.
The plotters, `compare_fault_runs` and `analyze_surt.py` need the `plotting` extra,
the hardware tools the `hardware` extra (installation: root
[`README.md`](../README.md)).

1. [I just recorded a run, now what?](#1-i-just-recorded-a-run-now-what)
2. [Tool overview](#2-tool-overview)
3. [Analysis tools](#3-analysis-tools)
4. [Hardware tools](#4-hardware-tools)
5. [Other tools](#5-other-tools)
6. [Add a tool](#6-add-a-tool)

## 1. I just recorded a run, now what?

### Find the run directory

The platform writes a run to `runs/<YYYYmmdd_HHMMSS>__<wheel>_<simulator>/` below
the directory in which you started `main.py`. It creates the directory when the
recording **ends**, so the time in the name is the time of saving.

- **The recording ends** when you stop `main.py` with Ctrl+C, or when the
  simulation stops or pauses. If `main.py` is killed, the data is lost.
- **One session can give several run directories.** Each time the simulation
  continues after a stop or pause, a new recording starts.
- A custom telemetry file in the profile disables this layout. Keep the default,
  otherwise profile and metadata are not saved with the run.

| File | Content |
|---|---|
| `telemetry.csv` | One row per control cycle. See [`telemetry_columns.md`](../docs/telemetry_columns.md). |
| `events.csv` | Takeovers, state changes, faults. See the same document. |
| `run_profile.json` | Profile of the run. [Repeat the run](../config/run_profile/README.md#how-profiles-work) with `main.py --profile` and this file. |
| `profile.json` | The same settings in a flat layout, read by the analysis tools. `main.py --profile` does not accept it. |
| `run_metadata.json` | Save time, backends, schema versions, participant and condition (from `main.py --participant` and `--condition`). |
| `app.log` | Log messages from the moment of saving onwards, not from the recording itself. |

`telemetry.csv` and `events.csv` are write-protected. Do not change them. Write
your results to new files.

### Evaluate the run

```bash
# 1. Compute the key figures. Writes kpis.json into the run directory.
python -m tools.analysis.compute_kpis runs/<run-dir>/

# 2. Look at the whole run. Opens a window.
python tools/plots/plot_general_view.py runs/<run-dir>/

# 3. Browse all plots in one window with tabs.
python tools/plots/plot_tabbed.py runs/<run-dir>/

# 4. Save the focused plots as PNG into <run-dir>/plots/.
python -m tools.plots.plot_run runs/<run-dir>/ all

# 5. Only for runs with an injected fault. Writes <run-dir>/fault_response.png.
python tools/plots/plot_fault_response.py runs/<run-dir>/
```

Then choose a plotter by your question in
[`plots/README.md`](plots/README.md). Read "Read this before you analyse a run" in
[`telemetry_columns.md`](../docs/telemetry_columns.md) and the first section of
[`kpis.md`](../docs/kpis.md) before you compute your own results.

### Compare several runs

Run step 1 for each run directory, then:

```bash
python -m tools.analysis.compare_fault_runs runs/ --out comparison/ --group-by condition
```

Details are in [section 3](#3-analysis-tools).

### No run at hand?

Record one without hardware: start `python main.py` (mock wheel and mock
simulator), wait some seconds and stop it with Ctrl+C. Vehicle signals such as
lateral deviation are constant 0 in such a run.

## 2. Tool overview

`RUN` is a run directory or the path of a `telemetry.csv`. `[RUN]` is optional:
without it, the tool takes the newest recording in `runs/`.

### Analysis

| Command | Output |
|---|---|
| `python -m tools.analysis.compute_kpis RUN_DIR [--out FILE]` | Key figures. Default: `RUN_DIR/kpis.json` |
| `python -m tools.analysis.compare_fault_runs RUNS_ROOT [--out DIR] [--group-by KEY]` | CSV tables and a figure for several runs. Default: `RUNS_ROOT/comparison/` |

### Plots

All plotters are described in [`plots/README.md`](plots/README.md).

| Command | Output |
|---|---|
| `python tools/plots/plot_general_view.py [RUN] [--out FILE]` | Overview of the whole run |
| `python tools/plots/plot_kpi_dashboard.py [RUN] [--out FILE]` | Key figures on one page |
| `python tools/plots/plot_takeover_detected.py [RUN] [--out FILE] [--pad-s S]` | One figure per takeover, PNG or PDF |
| `python tools/plots/plot_fault_response.py RUN [--out FILE]` | Reaction to an injected fault. Default: `fault_response.png` in the run directory |
| `python tools/plots/plot_steering_control.py [RUN] [--out FILE]` | Steering controller |
| `python tools/plots/plot_steering_feel.py [RUN] [--out FILE]` | Steering feel |
| `python tools/plots/plot_ffb_analysis.py [RUN] [--out FILE]` | Force-feedback output |
| `python tools/plots/plot_driver_dynamics.py [RUN] [--out FILE]` | Relations between wheel, pedals and vehicle |
| `python tools/plots/plot_scenario_auto.py [RUN] [--out FILE]` | Distributions in automated driving |
| `python tools/plots/plot_scenario_manual.py [RUN] [--out FILE]` | Distributions in manual driving |
| `python tools/plots/plot_re_engage_deep.py [RUN] [--out FILE]` | All re-engage attempts |
| `python tools/plots/plot_loop_health.py [RUN] [--out FILE]` | Timing of the control loop |
| `python tools/plots/plot_tabbed.py [RUN]` | All of the above in one window |
| `python -m tools.plots.plot_run RUN_DIR COMMAND [--out DIR]` | Single PNG files. Default: `RUN_DIR/plots/` |

Without `--out` a plotter opens a window. With `--out` it saves the figure and
opens no window; use this on computers without a display. Exceptions:
`plot_fault_response.py` and `plot_run` never open a window, `plot_tabbed.py` always
does.

### Hardware and other tools

| Command | Purpose |
|---|---|
| `python tools/hardware/discover_hardware.py [--device N] [--duration S] [--system-only] [--scan-pi] [--pi-ping-timeout-ms MS]` | Find wheel, pedals, relay port and network |
| `python tools/hardware/relay_selftest.py [--port COMx] [--channels N ...] [--pause S] [--baudrate B]` | Test the seat vibration relay |
| `python tools/surt_task/analyze_surt.py CSV [--window N] [--max-rt MS] [--no-show]` | Evaluate the SURT secondary task |
| `python tools/build_docs_handbook.py [--out FILE]` | Build `docs/handbook.html` |

`dev_scripts/` contains manual bench scripts without support, see
[`dev_scripts/README.md`](dev_scripts/README.md).

## 3. Analysis tools

### compute_kpis

Reads `telemetry.csv` and, if present, `events.csv`, and writes one JSON file with
the groups `autonomy`, `takeover`, `re_engage`, `manual_feel`, `system_health`,
`fault_response` and `intervention`. An existing file is overwritten. Definitions
and limits are in [`kpis.md`](../docs/kpis.md).

`plot_fault_response.py` and `compare_fault_runs` read `kpis.json`. Run this tool
first.

### compare_fault_runs

Collects the group `fault_response` from `kpis.json` of all run directories directly
below `RUNS_ROOT`. Directories without `kpis.json` or without an injected fault are
skipped. It writes:

| File | Content |
|---|---|
| `fault_comparison.csv` | One row per run with all `fault_response` values |
| `participant_reaction_times.csv` | Reaction times, deviation and score per run with participant and condition |
| `condition_summary.csv` | Mean, standard deviation and number of runs per condition. The standard deviation divides by N, not N - 1. |
| `fault_comparison.png` | Reaction times per group, deviation over reaction time, smoothness score per run |

`--group-by` only affects the figure. Useful values are
`warning_triangle_enabled` (default), `condition`, `participant_id` and
`fault_mode`. Other profile fields are not available and put all runs into one
group "unknown". `condition_summary.csv` always groups by `condition`.

The averages include every run that has a value. Check the limits of the reaction
times in [`kpis.md`](../docs/kpis.md) first.

## 4. Hardware tools

### discover_hardware

Use it before the first run with a real wheel and again after you changed the USB
connections, because the device numbers can change.

```bash
python tools/hardware/discover_hardware.py                          # everything
python tools/hardware/discover_hardware.py --device 0 --duration 15 # live values of device 0
python tools/hardware/discover_hardware.py --system-only            # ports and network only
python tools/hardware/discover_hardware.py --system-only --scan-pi  # also search a Raspberry Pi
```

- SDL2 devices are listed with their number, axes, buttons and force-feedback
  support. The wheel must support force feedback; separate pedals need not.
- Likely ports of the seat relay are marked. The tool sends nothing to the ports.
- `--scan-pi` sends a ping to every address of the local network segments. Ask
  before you use it in a network that is not your own.

The device numbers and pedal axes belong to a named hardware setup in
`_PEDAL_SETUPS` in `config/hardware_config.py`:

| Setup | Wheel | Pedals |
|---|---|---|
| `DRIVING_SIMULATOR_HM` (driving-simulator rig of Hochschule Muenchen) | Device 2 | Separate device 0 |
| `CSL_DD_SETUP` (pedals connected to the wheel base) | Device 1 | Same device as the wheel |

The profile field `hardware.setup` selects the setup. Bring-up and safety are
described in
[`../infrastructure/hardware/README.md`](../infrastructure/hardware/README.md).

### relay_selftest

Switches the channels of the USB-RELAY04 board one by one, then together, then off.
It uses the same driver as the seat vibration during a run.

```bash
python tools/hardware/relay_selftest.py --port COM5 --channels 1 2 --pause 2.0
```

Always pass the port that `discover_hardware.py` shows. Listen to the relays or
watch them: the board does not answer, so "PASSED" only means that the commands
could be sent.

## 5. Other tools

- **SURT secondary task.** A browser page with a visual search task and an
  evaluation script. See [`surt_task/README.md`](surt_task/README.md).
- **build_docs_handbook.** Combines `docs/handbook.md` and the reference documents in
  `docs/` into `docs/handbook.html` (not versioned). The README files next to the
  code are not included.

## 6. Add a tool

| Directory | Use it for |
|---|---|
| `analysis/` | Evaluations without plots. Add a test in `tests/tools/`. |
| `plots/` | Plots. Add a test in `tests/tools/`, see "Add a plotter" in [`plots/README.md`](plots/README.md). |
| `hardware/` | Maintained bench tools |
| `dev_scripts/` | One-off checks. Add a line to [`dev_scripts/README.md`](dev_scripts/README.md). |

`tools/`, `analysis/`, `plots/` and `hardware/` are Python packages.
`surt_task/` and `dev_scripts/` are plain script folders without `__init__.py`.
Shared code: `_run_paths.py` finds the newest run, `_data_helpers.py` reads CSV files
and computes time to lane crossing and time to collision.
