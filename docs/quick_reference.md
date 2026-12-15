# Quick reference

For lookup while working. All commands assume an active `.venv` and the repository
root as the working directory (see the [root README](../README.md#install)).

## Run

| Command | Use |
|---|---|
| `python main.py` | Run with mock wheel and mock simulator |
| `python main.py --profile my_profile.json` | Run with a profile |
| `python main.py --profile my_profile.json --participant P01 --condition with_warning` | Also store two free-text labels in `run_metadata.json` |
| `python main.py --dump-default-profile` | Print all profile fields with their defaults |

Stop with **Ctrl+C**. Closing the window loses the data that is not yet written.

`dil-takeover-platform` is an installed command with the same options as
`python main.py`.

To save the default profile to a file, use the Windows command prompt (`cmd`) or a
Linux or macOS shell:

```bash
python main.py --dump-default-profile > my_profile.json
```

In Windows PowerShell 5.1, put it into `cmd`, because `>` writes UTF-16 there:

```powershell
cmd /c "python main.py --dump-default-profile > my_profile.json"
```

## Profile fields

The most used fields. Full list with defaults:
[`../config/run_profile/README.md`](../config/run_profile/README.md). Misspelled or
unknown fields stop the program with `unknown field`.

| JSON path | Values or meaning |
|---|---|
| `wheel` | `MOCK`, `SDL2` |
| `simulator` | `MOCK`, `CARMAKER` |
| `hardware.setup` | `DRIVING_SIMULATOR_HM`, `CSL_DD_SETUP` |
| `orchestrator.target_mode` | `FULL_RANGE`, `NO_MOVEMENT`, `MINOR_MOVEMENT` |
| `orchestrator.post_init_state` | `AUTOMATED_DRIVING`, `MANUAL_DRIVING` |
| `algorithms.auto_control.pid` | PID parameters |
| `algorithms.steering_feel.scheduled` | Steering-feel parameters |
| `algorithms.takeover.threshold` | Takeover thresholds |
| `simulators.mock` | Maneuver of the mock simulator: `SINE`, `STEP`, `CURVE`, `LANE_CHANGE` |
| `simulators.carmaker_adapter.testrun_name` | CarMaker TestRun to load, see [`carmaker_testrun_selection.md`](carmaker_testrun_selection.md) |
| `fault_injection.steering` | Injected steering fault or takeover |
| `safety.watchdog` | Watchdog limits |
| `telemetry.file` | Leave the default to get a run directory |
| `display.mode` | `CONSOLE`, `CLUSTER`, `BOTH`, `NONE` |

The dots stand for nested objects. `hardware.setup` is written as:

```json
{
  "hardware": {
    "setup": "CSL_DD_SETUP"
  }
}
```

Warnings for an injected fault:

| Warning | Fields |
|---|---|
| Warning triangle | `fault_injection.steering.warning_triangle_enabled`; visible only with `display.mode` `CLUSTER` or `BOTH` |
| Sound | `audio_cues.enabled` and `audio_cues.fault_warning.enabled` |
| Seat vibration | `fault_injection.steering.seat_relay_vibration.enabled` and `.port` |

## Hardware

The profile field `hardware.setup` selects the device setup:

| Setup | Wheel | Pedals |
|---|---|---|
| `DRIVING_SIMULATOR_HM` (default, driving-simulator rig of Hochschule Muenchen) | SDL2 device 2 | Separate, SDL2 device 0 |
| `CSL_DD_SETUP` | SDL2 device 1 | Connected to the wheel base |

| Command | Use |
|---|---|
| `python tools/hardware/discover_hardware.py` | List SDL2 devices, serial ports and network |
| `python tools/hardware/discover_hardware.py --device 2 --duration 15` | Show live axes and buttons of device 2 for 15 s |
| `python tools/hardware/discover_hardware.py --system-only --scan-pi` | Search for a Raspberry Pi in the network |
| `python tools/hardware/relay_selftest.py --port COM3` | Switch the seat-relay channels one after the other |

Device numbers can change when a USB device is plugged in again. The numbers of each
setup are in `_PEDAL_SETUPS` in `config/hardware_config.py`.

## Run directory

`runs/<YYYYmmdd_HHMMSS>__<wheel>_<sim>/`, named after the time of writing:

| File | Contents |
|---|---|
| `telemetry.csv` | One row per control cycle, see [`telemetry_columns.md`](telemetry_columns.md) |
| `events.csv` | State changes, takeovers, re-engage rejections, faults |
| `run_profile.json` | Profile of the run. Repeat the run with `python main.py --profile runs/<run>/run_profile.json`; pass `--participant` and `--condition` again and use the same software version and constants in `config/` |
| `profile.json` | The same settings in a flat layout for the analysis tools; not usable with `--profile` |
| `run_metadata.json` | Time, backends, loop frequency, schema versions, participant and condition |
| `app.log` | Log messages from the moment of writing onward; earlier warnings appear only in the console |
| `kpis.json` | Only after `compute_kpis` |
| `plots/` | Only after `plot_run` |

Each stop or pause of the simulation ends a segment; the next segment gets a new
directory.

## Analysis

| Command | Use |
|---|---|
| `python -m tools.analysis.compute_kpis runs/<run-dir>/` | Write `kpis.json` |
| `python -m tools.plots.plot_run runs/<run-dir>/ all` | Write all standard plots to `plots/` |
| `python -m tools.plots.plot_run runs/<run-dir>/ takeover_sequence` | Write one plot; `--help` lists the names |
| `python tools/plots/plot_general_view.py runs/<run-dir>/` | Open the overview in a window |
| `python tools/plots/plot_general_view.py runs/<run-dir>/ --out runs/<run-dir>/plots/general_view.png` | Save the overview instead |
| `python tools/plots/plot_tabbed.py runs/<run-dir>/` | Open all plots as tabs in one window |

Without a run directory, most scripts `tools/plots/plot_*.py` use the newest run;
`plot_run` and `plot_fault_response` always need one. All plots: [`../tools/README.md`](../tools/README.md).

## Checks before a pull request

```bash
python -m pytest
python -m ruff check .
```

More in [`../CONTRIBUTING.md`](../CONTRIBUTING.md).

## Common problems

| Problem | What to do |
|---|---|
| `ModuleNotFoundError` at start | Activate `.venv`; check that `python --version` prints 3.11 |
| `No module named 'pycarmaker'` | Install with `setup.bat`; needed only for `"simulator": "CARMAKER"` |
| `Failed to build system` with CarMaker | Start CarMaker first; it must answer on `localhost`, TCP port 16660 (`config/carmaker_config.py`) |
| `Failed to load run profile` | The message names the file and field. Check spelling and nesting. Save the file as UTF-8 without BOM. |
| Platform stays in `INIT` | The simulation is not running. Start the TestRun in CarMaker. |
| No run directory after a run | The program was killed, or the simulation never started. Cycles in `INIT` and `IDLE` are not recorded. |
| Platform ends up in `FAULT` | The status line shows the reason between `!!`. Look it up in [`safety.md`](safety.md), then restart the program. |
| Wrong device or no pedals | Run `discover_hardware.py`, compare with `hardware.setup` and `_PEDAL_SETUPS` |
| `Seat relay init failed` | Check the cable and `seat_relay_vibration.port`, or disable the relay in the profile |
| Plot window does not open | Use `--out` to save a PNG |
