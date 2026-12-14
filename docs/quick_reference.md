# Quick reference

Compact operational reference for the steer-by-wire research platform. This
file is intentionally short; use the linked documents for full explanations.

Deep references:

- [README.md](../README.md)
- [docs/handbook.md](handbook.md)
- [tools/README.md](../tools/README.md)
- [config/run_profile/README.md](../config/run_profile/README.md)
- [docs/state_machine.md](state_machine.md)
- [docs/safety.md](safety.md)
- [docs/extending.md](extending.md)

## 1. Fast start

Python steer-by-wire platform for Fanatec / SDL2-compatible wheels, physical or
mock pedals, mock simulation, and IPG CarMaker integration.

| Layer | Purpose |
|---|---|
| `config/` | Hardware constants, CarMaker quantities, `RunProfile` |
| `domain/` | Control algorithms, state orchestration, core DTOs |
| `infrastructure/` | Hardware, simulator, safety, telemetry adapters |
| `application/` | Composition root and configurable-frequency control loop |
| `tools/` | Offline analysis, plots, hardware discovery |

Requirements:

- Python 3.11
- `pip`
- Optional hardware: SDL2-compatible wheel / pedals
- Optional simulator: IPG CarMaker + `pycarmaker`

Common editable install:

```bash
python3.11 -m pip install -e ".[dev,hardware,audio,plotting]"
```

Windows:

```bat
py -3.11 -m pip install -e ".[dev,hardware,audio,plotting]"
setup.bat
.venv\Scripts\activate
```

Hardware-free smoke run:

```bash
python main.py
```

## 2. Main commands

| Command | Use |
|---|---|
| `python main.py` | Run with the default `RunProfile` (hardware-free mock wheel + mock simulator). |
| `python main.py --dump-default-profile > my_profile.json` | Print a full JSON `RunProfile` template. |
| `python main.py --profile my_profile.json` | Run with a JSON profile overlay. Omitted fields keep defaults. |
| `python main.py --profile my_profile.json --participant P01 --condition with_warning` | Run with study metadata labels written to `run_metadata.json`. |
| `dil-takeover-platform --profile my_profile.json` | Same entry point after an editable/package install. |

## 3. Profiles

`RunProfile` is the session-level configuration. Prefer profile JSON overlays
over editing `main.py` for routine experiments.

| Field | Purpose |
|---|---|
| `wheel` | `MOCK` or `SDL2` |
| `simulator` | `MOCK` or `CARMAKER` |
| `orchestrator.target_mode` | `FULL_RANGE`, `NO_MOVEMENT`, `MINOR_MOVEMENT` |
| `pid` | Autonomous steering PID parameters |
| `takeover` | Driver takeover thresholds |
| `watchdog` | Safety watchdog thresholds and counters |
| `telemetry_file` | Default run directory marker or explicit CSV path |

Full reference: [config/run_profile/README.md](../config/run_profile/README.md)

CarMaker TestRun auto-start profile fields (`simulators.carmaker_adapter.testrun_name`,
`auto_start`, `auto_start_delay_s`) are documented in
[docs/carmaker_testrun_selection.md](carmaker_testrun_selection.md).

Ready-to-use overlays live in [`examples/`](../examples/README.md). Minimal mock
profile:

```json
{
  "wheel": "MOCK",
  "simulator": "MOCK"
}
```

## 4. Warn / no-warn profile toggles

For study conditions that differ by warning modality, map profile toggles as
follows:

| Warning modality | Profile toggle(s) |
|---|---|
| Visual warning triangle | `fault_injection.steering.warning_triangle_enabled` (+ optional `warning_triangle_max_duration_s`) |
| Seat-relay haptic cue | `fault_injection.steering.seat_relay_vibration.enabled` (+ seat-relay config) |
| Audio warning cues | `audio_cues.enabled`, `audio_cues.fault_warning.enabled` (and optional `audio_cues.indicator.enabled`) |

Representative examples:

- [`examples/fault_injection/steering_fault_relay_quick_test.json`](../examples/fault_injection/steering_fault_relay_quick_test.json)
- [`examples/profiles/carmaker_with_testrun_example.json`](../examples/profiles/carmaker_with_testrun_example.json)
- Study profiles live under [`studies/`](../studies/README.md), one folder per study.

## 5. Hardware discovery

Hardware constants live in
[config/hardware_config.py](../config/hardware_config.py). Select the physical
setup with `HardwareConfig.HARDWARE_SETUP`.

| Setup | Meaning |
|---|---|
| `DRIVING_SIMULATOR_HM` | Wheel on SDL2 device 2, pedals on device 0 |
| `CSL_DD_SETUP` | Wheel on SDL2 device 1, pedals through wheel |

Discover connected SDL2 devices:

```bash
python tools/hardware/discover_hardware.py
python tools/hardware/discover_hardware.py --system-only
python tools/hardware/discover_hardware.py --system-only --scan-pi
python tools/hardware/discover_hardware.py --device 2 --duration 15
python tools/hardware/discover_hardware.py --device 0 --duration 15
```

Re-run discovery after unplugging/replugging USB devices because SDL2 device
indices can change.

## 6. Runtime artefacts

Default runs create:

```text
runs/<YYYYmmdd_HHMMSS>__<wheel>_<sim>/
```

| File | Purpose |
|---|---|
| `telemetry.csv` | Per-cycle control, simulator, wheel, and debug data |
| `events.csv` | State changes, takeover, re-engage, safety events |
| `kpis.json` | KPI summary, usually generated by `tools/analysis/compute_kpis.py` |
| `profile.json` | Full `RunProfile` snapshot for the run |
| `run_metadata.json` | Schema versions and flush policy |
| `app.log` | Central application log |
| `plots/*.png` | Optional generated plots |

CarMaker run folders rotate on fresh session starts from `INIT`/`IDLE` into
active driving after true-stop statuses. `PAUSED` resumes do not split runs.

## 7. Safety and state-machine checks

State machine:

| State | Meaning |
|---|---|
| `INIT` | Startup wait state; no torque |
| `IDLE` | Simulator stopped/paused; wait for readiness |
| `AUTOMATED_DRIVING` | PID follows simulator target angle |
| `DRIVER_OVERRIDE` | Driver takeover latched; steering feel active |
| `MANUAL_DRIVING` | Driver controls simulator steering directly |
| `RE_ENGAGING` | Validation phase before automated driving |
| `FAULT` | Safety fault; torque forced to zero |

Full reference: [docs/state_machine.md](state_machine.md)

Three safety layers run every configured control cycle:

| Layer | Effect |
|---|---|
| `ThresholdTakeoverModel` | Driver intervention -> `DRIVER_OVERRIDE` |
| `SafetyWatchdog` | System faults -> `FAULT` |
| `EMERGENCY_STOP` button | Immediate `FAULT` |

Watchdog categories include sensor integrity, loop overrun, stale simulator,
torque exceeded, torque at endstop, stall/entrapment, torque direction
mismatch, runaway angle, and stuck in `FAULT`. Important invariant: driver
takeover should latch before watchdog plausibility checks escalate normal
intervention to `FAULT`.

Full reference: [docs/safety.md](safety.md)

## 8. KPI and plot commands

```bash
python -m tools.analysis.compute_kpis runs/<run-dir>/
python tools/plots/plot_general_view.py runs/<run-dir>/ --out general_view.png
python tools/plots/plot_steering_control.py runs/<run-dir>/ --out steering_control.png
python tools/plots/plot_steering_feel.py runs/<run-dir>/ --out steering_feel.png
python tools/plots/plot_kpi_dashboard.py runs/<run-dir>/ --out kpi_dashboard.png
python tools/plots/plot_tabbed.py runs/<run-dir>/
```

Focused batch plots:

```bash
python -m tools.plots.plot_run runs/<run-dir>/ all
python -m tools.plots.plot_run runs/<run-dir>/ autonomy_tracking
python -m tools.plots.plot_run runs/<run-dir>/ takeover_sequence
python -m tools.plots.plot_run runs/<run-dir>/ re_engage_sequence
python -m tools.plots.plot_run runs/<run-dir>/ manual_feel_spectrum
```

Most interactive plotters also accept no argument and auto-pick the newest
`runs/*/telemetry.csv`. Use `--out` on CI or remote machines without a display.

Development commands:

```bash
pytest
ruff check .
interrogate -c pyproject.toml .
codespell --toml pyproject.toml
```

## 9. Troubleshooting

| Symptom | Action |
|---|---|
| SDL2 device index changed | Run `python tools/hardware/discover_hardware.py` and update `config/hardware_config.py`. |
| No telemetry found | Run `python main.py` first, or pass a run directory / `telemetry.csv` path to the plotting tool explicitly. |
| Profile load or build failure | Check JSON syntax, enum strings, and field names against [config/run_profile/README.md](../config/run_profile/README.md). |
| CarMaker paused or stopped | The system falls back to `IDLE` and resumes when the simulator reports ready. |
| Missing display on CI / remote machine | Use plotter `--out` paths for headless PNG export. |
