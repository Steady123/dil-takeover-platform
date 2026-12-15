# tools/plots

What each plotter shows and when to use it. For the order of the steps after a
recording and for the options of all tools, see [`../README.md`](../README.md).
Column names are explained in
[`../../docs/telemetry_columns.md`](../../docs/telemetry_columns.md).

## Which plot answers my question?

| Question | Plotter |
|---|---|
| What happened in this run? | [General view](#general-view) |
| How good was the run overall? | [KPI dashboard](#kpi-dashboard) |
| Why did a takeover happen? | [Takeover episodes](#takeover-episodes) |
| How did the driver react to an injected fault? | [Fault response](#fault-response) |
| Does the wheel follow its target? | [Steering control](#steering-control), [Scenario, automated](#scenario-automated) |
| Why does the wheel feel wrong in manual driving? | [Steering feel](#steering-feel), [FFB analysis](#ffb-analysis) |
| How did the driver steer and use the pedals? | [Scenario, manual](#scenario-manual), [Driver dynamics](#driver-dynamics) |
| Why was a re-engage rejected? | [Re-engage overlay](#re-engage-overlay) |
| Did the control loop keep its 100 Hz? | [Loop health](#loop-health) |
| I need single PNGs for a report | [Focused plots](#focused-plots) |

## Common behaviour

- **Colours.** The background of time plots shows the system state. The legend
  at the top lists the colours. Injected faults are shaded red where a plotter
  supports them.
- **Missing data.** Missing columns give a note in the panel or a 0 line. A flat
  line at 0 can mean "not recorded", see
  [`telemetry_columns.md`](../../docs/telemetry_columns.md).
- **Interactive windows** have the matplotlib toolbar for zoom, pan and save.

## General view

`plot_general_view.py`. Start here. Six or seven panels on a common time axis:

1. Steering angle: simulator target, effective target, wheel. During a fault also
   the original and the manipulated target.
2. Tracking error, with a histogram of the automated phases next to it.
3. Steering speed: targets and wheel.
4. Force-feedback command. Red markers show takeovers with their reason.
5. Pedals and soft acceleration.
6. Lateral acceleration and yaw rate. Only if lateral acceleration was recorded.
7. Re-engage progress, safety faults, rejected re-engages and the fault ramp.

A text box summarises the profile.

## KPI dashboard

`plot_kpi_dashboard.py`. Nine panels on one page:

1. Tracking error in automated driving: RMS, mean, 95th percentile, maximum.
   Colours and limits: [`kpis.md`](../../docs/kpis.md), section 6.
2. Takeovers per reason, with the total and the time until the driver handed back,
   see [`kpis.md`](../../docs/kpis.md).
3. Re-engage attempts, successes, failures and the most frequent rejections.
4. Loop health: cumulative deadline misses and clamped cycles.
5. Share of time per state.
6. Excerpt of the run profile.
7. Intervention quality: only the **limits**, no measured values. The values are
   in `kpis.json`.
8. Tracking error over time (RMS over 2 s).
9. Timeline of the states.

The dashboard computes its values from the CSV files and does not read
`kpis.json`.

## Takeover episodes

`plot_takeover_detected.py`. One figure per takeover and per phase of soft
acceleration. It starts 2 s before the event and ends 2 s after the re-engage has
succeeded or failed. Without a re-engage it runs to the next takeover or the end
of the run. Change the 2 s with `--pad-s`.

1. Markers for takeover and re-engage on the state background.
2. Angle error with the takeover thresholds and debounce counters.
3. Speed error with its threshold, and the raw detector result.
4. Torque estimate, with shaded phases in which the detector was latched.
5. Pedals with their thresholds.
6. Re-engage progress and blending.
7. Overview of all episodes of the run with their duration and reason.

The thresholds come from `profile.json`. A text box lists duration, peaks and the
overlap with an injected fault. `--out x.pdf` writes one PDF with one page per
episode, `--out x.png` writes `x_ep1.png`, `x_ep2.png`, and so on. Without
episodes, no file is written.

## Fault response

`plot_fault_response.py`. For runs with an injected fault. Run `compute_kpis`
first: the figure then shows selected KPIs at the bottom. Seven panels:

1. Unfiltered simulator target, effective target and wheel angle.
2. Angle error, with the fault phase shaded.
3. Wheel speed and brake pedal.
4. Force-feedback command (counts) and CarMaker steering torque (Nm).
5. Lateral acceleration and lateral deviation.
6. Longitudinal acceleration and jerk.
7. Time to lane crossing and time to collision, with lines at 1.5 s and 2.0 s.

Vertical lines mark fault start, fault end, warning and takeover. "Driver
Reaction" is the first row with more than 0.5 Nm CarMaker steering torque after
the fault start. See [`kpis.md`](../../docs/kpis.md) for the limits of this
criterion.

The lines from `events.csv` are placed by event time. In the first run directory
after a start of `main.py` they are shifted against the curves, see
[`telemetry_columns.md`](../../docs/telemetry_columns.md), section 1. The shaded
fault phases in the other plotters come from `telemetry.csv` and are not affected.

Unlike the other plotters, this script needs a run directory, opens no window and
always writes a PNG.

## Steering control

`plot_steering_control.py`. For a wheel that oscillates or misses its target in
automated driving. Six panels and a phase portrait:

1. Target and wheel angle with the error. Next to it the phase portrait of the
   error.
2. Target speed, wheel speed and wheel acceleration.
3. Controller terms P, I, D and feed-forward, and the resulting command.
4. D term before and after fading, and the fade factor.
5. Integral error. Green = integrator active, red = held. Vertical lines mark
   resets at zero crossings.
6. Controller output before and after the limit, and the final command. Shaded:
   saturation, rate limit, blending.

Without automated driving in the run, the script prints a warning and writes
nothing. The terms are explained in [`algorithms.md`](../../docs/algorithms.md).

## Steering feel

`plot_steering_feel.py`. For tuning the feel in manual driving. Seven panels:

1. Simulator target, wheel angle and softened angle.
2. Wheel speed and vehicle speed.
3. Torque parts: centering, damping, friction, lateral, and the final command.
4. Speed factor, scheduled gains and effective gains (gain times speed factor).
5. Lateral acceleration and lateral torque.
6. Command before the limit, after the limit and after the slew-rate limit.
7. Share of each torque part.

## FFB analysis

`plot_ffb_analysis.py`. Force-feedback output to the wheel. Five panels:

1. Constant force, and spring, damper and friction coefficients.
2. Stacked coefficients.
3. Effects sent to the device per cycle. Only with the SDL2 wheel.
4. Saturation: cycles with at least 99 % of the torque limit (32000 counts).
5. Force over wheel angle, coloured by state.

## Driver dynamics

`plot_driver_dynamics.py`. Relations between signals, not a timeline. Six panels:

1. Effective target angle over vehicle speed.
2. Yaw rate over lateral acceleration.
3. Wheel torque estimate over wheel angle in the manual states.
4. Wheel speed over wheel angle.
5. Heatmap of both pedals, with the share of cycles in which both are above 10 %.
6. Density plot of panel 3.

Do not use panels 3 and 6 to judge the driver: the torque estimate is not updated
in the manual states and keeps its last value, and its unit is not Nm. See
`real_wheel_torque_estimate` in
[`telemetry_columns.md`](../../docs/telemetry_columns.md).

## Scenario, automated

`plot_scenario_auto.py`. Distributions over all rows in `AUTOMATED_DRIVING`. Nine
panels:

1. Angle error (wheel minus effective target).
2. Speed error.
3. Wheel angle, with the target as an outline.
4. Wheel speed.
5. Wheel acceleration.
6. Wheel jerk.
7. Vehicle speed.
8. Lateral acceleration.
9. Angle error over vehicle speed, with the 95th percentile per speed range.

With fault injection, panels 1 and 2 compare the cycles with and without the
fault.

## Scenario, manual

`plot_scenario_manual.py`. The same for `MANUAL_DRIVING` and `DRIVER_OVERRIDE`.
Nine panels:

1. Angle offset (wheel minus effective target).
2. Wheel and simulator angle over time.
3. Speed offset.
4. Pedals over time, with the commands sent to the simulator.
5. Distribution of both pedals.
6. Wheel speed.
7. Wheel acceleration.
8. Wheel jerk.
9. Gear selector, shift requests and vehicle speed over time.

## Re-engage overlay

`plot_re_engage_deep.py`. All re-engage attempts on a common time axis from 0 to
1. Green = success, red-orange = rejected, orange = run ended before completion.

1. Re-engage progress.
2. Blending factor.
3. Rejection reasons.
4. Duration of the attempts.

Requests that were refused before `RE_ENGAGING` started are not shown. Find them
as `re_engage_rejection` in `events.csv`.

## Loop health

`plot_loop_health.py`. Timing of the control loop. Five or six panels:

1. Cycle time and its jitter (standard deviation over 1 s).
2. Histogram of the cycle time with percentiles.
3. Deadline misses: rolling over 1 s and cumulative since the start of `main.py`.
4. Age of the simulator data and of the commands, with the stale limit.
5. Remaining budget of each watchdog counter. 0 % means that the check triggers.
   The limits come from `profile.json`.
6. Effects sent to the wheel per cycle. Only with the SDL2 wheel.

## Tabbed window

`plot_tabbed.py` opens all plotters above in one window with one tab per figure. It
needs a display and has no `--out`. It writes no files.

## Focused plots

`plot_run.py` writes single PNG files without opening a window:

| Command | Output files |
|---|---|
| `autonomy_tracking` | `autonomy_tracking.png`: target, wheel angle and error in automated driving |
| `takeover_sequence` | `takeover_sequence.png`: angles, force, pedals and takeover flag over the whole run |
| `re_engage_sequence` | `re_engage_sequence.png`: angles, progress and error over the whole run |
| `transitions` | One `transition_<nn>_<kind>_t<ms>ms.png` per change from automated to manual driving or to `RE_ENGAGING`, 1.5 s before and after. `transitions_none.png` if there is none. |
| `manual_feel_spectrum` | `manual_feel_spectrum.png`: force over wheel angle in manual driving |
| `scenario_auto`, `scenario_manual` | The figures of the two scenario plotters |
| `all` | Everything above |

Start it as a module (`python -m tools.plots.plot_run`). The direct path
`python tools/plots/plot_run.py` fails for `scenario_auto`, `scenario_manual` and
`all`.

## Add a plotter

A plotter is one file with a schema, a `build_figure()` and a short `main()`. This
example is complete. Save it as `tools/plots/plot_wheel_speed.py`:

```python
"""Wheel speed and vehicle speed over time."""
import sys
from pathlib import Path

import matplotlib.pyplot as plt

sys.path.append(str(Path(__file__).resolve().parents[2]))  # for a start by file path

from tools.plots._common import run_plotter
from tools.plots._loader import COL, ColumnSpec, TelemetrySchema

_SCHEMA = TelemetrySchema(
    tool_name="plot_wheel_speed",
    required_columns=(COL.REAL_WHEEL_VELOCITY, COL.SIM_VEHICLE_SPEED),
    columns=(
        ColumnSpec("wheel_speed", (COL.REAL_WHEEL_VELOCITY,)),
        ColumnSpec("vehicle_speed", (COL.SIM_VEHICLE_SPEED,)),
    ),
)


def build_figure(data: dict) -> plt.Figure:
    fig, (ax_wheel, ax_vehicle) = plt.subplots(2, 1, sharex=True)
    ax_wheel.plot(data["times"], data["wheel_speed"])
    ax_wheel.set_ylabel("wheel speed (deg/s)")
    ax_vehicle.plot(data["times"], data["vehicle_speed"])
    ax_vehicle.set_ylabel("vehicle speed (km/h)")
    ax_vehicle.set_xlabel("time (s)")
    return fig


def main(argv: list[str] | None = None) -> int:
    return run_plotter(argv, schema=_SCHEMA, build_figure=build_figure,
                       description="Plot wheel speed and vehicle speed for one run.")


if __name__ == "__main__":
    raise SystemExit(main())
```

```bash
python tools/plots/plot_wheel_speed.py runs/<run-dir>/ --out wheel_speed.png
```

`run_plotter()` reads the command line, finds the run, loads the columns of the
schema and saves or shows the figure. `data` holds one list per `ColumnSpec`, plus
`times` and `states`. Rows in `INIT` and `IDLE` are left out. A missing required
column stops the plotter with an error; any other missing column is filled with 0.

Then adapt it:

1. Take column names from `infrastructure/telemetry/columns.py` (`COL`). The options
   of a schema, such as `include_states` for single states, are in `_loader.py`.
2. Write one function per panel. `_common.py` has helpers for state colours, layout,
   histograms and empty panels (`empty_axes()`).
3. For data next to `telemetry.csv`, such as the profile or the events, pass
   `extra_inputs`. See `main()` in `plot_kpi_dashboard.py`.
4. Add a test in `tests/tools/` and a section in this file.
5. To show it in the tabbed window, add it to `_PLOTTERS` in `plot_tabbed.py`.

Some older plotters still contain their own command-line code. Do not copy it.
