# Telemetry and events reference

This document describes the two recordings in a run directory:

- `telemetry.csv`: one row per control cycle (100 Hz).
- `events.csv`: one row per discrete event (takeover, state change, fault, ...).

The column names are defined in `infrastructure/telemetry/columns.py` and
written by `infrastructure/telemetry/data_logger.py`. KPI formulas are in
[`kpis.md`](kpis.md), the tools that read these files in
[`../tools/README.md`](../tools/README.md). For terms such as *re-engage* or
*takeover*, see [`handbook.md`](handbook.md).

## 1. Read this before you analyse a run

- **Only active cycles are recorded.** Cycles in the states `INIT` and `IDLE`
  are not logged, so `state` never contains these values.
- **There is no simulation time and no absolute time.** `time` counts seconds
  on the clock of the host PC. `created_at` in `run_metadata.json` is the moment
  the files were saved, not the start of the recording.
- **`time` does not start at 0.** It counts from the moment the logger was
  created or reset and includes the waiting time before the first logged row.
- **Join the two files on `frame`, not on `time`.** Both files use the same clock,
  but an event is logged slightly after its row. In recordings with
  `events_schema_version` 1 (see `run_metadata.json`), the files have separate
  clocks: in the first run directory after a start of `main.py`, event times are
  offset by the rest of the program start-up, for example 0.4 s.
- **An empty cell means "no value in this cycle".** It is not zero. The
  optional simulator signals, the command columns and the debug columns use it.
  Most plotters in `tools/plots/` replace an empty cell with 0 (or `NONE`).
- **A zero can also mean "not available".** Most simulator signals fall back to
  0 when CarMaker does not deliver them. The mock simulator only provides target
  angle and velocity, speed, distance, selector and status; its other signals
  are constant 0 or empty.
- **Values are rounded.** Torques and `dbg_*` values have one decimal, angles,
  angular speeds, accelerations and pedals two, most other values three, `time`
  and `dt` four. This limits what you can compute from differences between
  neighbouring rows.

Load both files with pandas (not a dependency of this project):

```python
import pandas as pd

telemetry = pd.read_csv("runs/<run-dir>/telemetry.csv")
events = pd.read_csv("runs/<run-dir>/events.csv", keep_default_na=False)
joined = events.merge(telemetry, on="frame", suffixes=("_event", ""))
```

`pandas` reads the text `NONE` as a string but an empty cell as `NaN`.

## 2. Columns of telemetry.csv

Units: angles in deg, angular speeds in deg/s, vehicle speed in **km/h**. Flags
are `0` or `1`.

### Timing and state

| Column | Type | Unit | Description |
|---|---|---|---|
| `time` | float | s | Host clock since the logger was created or reset, see section 1. |
| `frame` | int | - | Row number within this run directory, starting at 0. |
| `dt` | float | s | Cycle time used by the controllers. Equals `dt_raw` unless `dt_clamped` is 1. |
| `dt_raw` | float | s | Measured time since the previous cycle. |
| `dt_clamped` | 0/1 | - | `1` if `dt_raw` was shorter than 0.5 or longer than 2 nominal cycles. `dt` is then the nominal cycle time. |
| `state` | str | - | System state, for example `AUTOMATED_DRIVING`. See [`state_machine.md`](state_machine.md). |
| `sim_status` | int | - | Simulator status: `1` running, `0` initialised, negative = not running. All running values are reported as 1. |
| `target_loop_hz` | float | Hz | Configured loop rate. |
| `loop_deadline_misses` | int | - | Cycles that missed their deadline since the start of `main.py`. Includes unlogged cycles and earlier run directories of the session. |
| `loop_miss_rate_pct` | float | % | The same count as a share of all cycles since the start of `main.py`. |

### Simulator signals

The CarMaker quantity names are defined in `config/carmaker_config.py`.
CarMaker delivers rad, rad/s and m/s; the adapter converts to the units below.

| Column | Type | Unit | CarMaker quantity | Description |
|---|---|---|---|---|
| `sim_target_angle` | float | deg | `DM.Steer.Ang` | Target steering angle, low-pass filtered. |
| `sim_target_angle_raw` | float | deg | `DM.Steer.Ang` | Target steering angle, unfiltered. Constant 0 with the mock simulator. |
| `sim_target_velocity` | float | deg/s | `Driver.Steer.AngVel` | Target steering speed, low-pass filtered. |
| `sim_target_velocity_raw` | float | deg/s | `Driver.Steer.AngVel` | Target steering speed, unfiltered. Constant 0 with the mock simulator. |
| `sim_effective_target_angle` | float | deg | - | Target the controller follows: after the target mode, the re-engage trajectory and an injected `ANGLE_OFFSET` fault. |
| `sim_effective_target_velocity` | float | deg/s | - | Matching target speed. |
| `sim_vehicle_gas` | float | 0-1 | `VC.Gas` | Throttle reported by CarMaker. |
| `sim_selector_ctrl` | int | - | `VC.SelectorCtrl` | Gear selector: -9 = P, -1 = R, 0 = N, 1 = D. |
| `sim_selector_ctrl_label` | str | - | - | `P`, `R`, `N`, `D` or `NONE`. |
| `sim_distance_from_start_m` | float | m | `Car.Road.sRoad` | Position along the road. Triggers the fault injection. |
| `sim_is_active` | 0/1 | - | - | `1` if the last sample is fresh. |
| `sim_update_seq` | int | - | - | Counter of samples read. A constant value means no new data. |
| `sim_age_ms` | float | ms | - | Age of the sample used in this cycle. |
| `sim_cmd_queue_age_ms` | float | ms | - | Waiting time of the last command before it was sent. |
| `sim_snapshot_age_at_cmd_ms` | float | ms | - | Age of the sample when the last command was sent. |
| `sim_yaw_rate` | float | deg/s | `Car.YawRate` | Vehicle yaw rate. |
| `sim_vehicle_ay` | float | m/s^2 | `Car.ay` | Lateral acceleration. |
| `sim_lateral_deviation_m` | float | m | `Car.Road.Path.DevDist` | Deviation from the path, positive = left. |
| `sim_steering_torque_nm` | float | Nm | `VC.Steer.Trq` | Steering torque reported by CarMaker. Not measured at the physical wheel. |
| `sim_vehicle_ax` | float | m/s^2 | `Car.ax` | Longitudinal acceleration. |
| `sim_vehicle_speed` | float | **km/h** | `Car.v` | Vehicle speed. |
| `sim_heading_error_rad` | float | rad | `Car.Road.Path.DevAng` | Heading error relative to the path. |
| `sim_road_lat_slope_rad` | float | rad | `Car.Road.Path.LatSlope` | Lateral road slope. |
| `sim_indicator_left` | int or empty | - | `VC.Lights.IndL` | Left indicator. |
| `sim_indicator_right` | int or empty | - | `VC.Lights.IndR` | Right indicator. |
| `sim_speed_limit_m_s` | float or empty | **m/s** | `DM.SpeedLimit` | Speed limit. Note the unit. |
| `sim_lane_right_type` | int or empty | - | `Car.Road.Lane.OnRight.Type` | Type code of the lane to the right. |
| `sim_lane_right_width_m` | float or empty | m | `Car.Road.Lane.OnRight.Width` | Width of the lane to the right. |
| `sim_lane_left_type` | int or empty | - | `Car.Road.Lane.OnLeft.Type` | Type code of the lane to the left. |
| `sim_lane_left_width_m` | float or empty | m | `Car.Road.Lane.OnLeft.Width` | Width of the lane to the left. |
| `sim_obj_left_dist_m` | float or empty | m | `Sensor.ObjByLane...LanesL...sMax` | Distance to the nearest object in the left lane. |
| `sim_obj_center_dist_m` | float or empty | m | `Sensor.ObjByLane...LanesC...sMax` | Distance to the nearest object in the own lane. |
| `sim_obj_right_dist_m` | float or empty | m | `Sensor.ObjByLane...LanesR...sMax` | Distance to the nearest object in the right lane. |

### Wheel and pedals

| Column | Type | Unit | Description |
|---|---|---|---|
| `real_wheel_angle` | float | deg | Angle of the physical (or mock) wheel. |
| `real_wheel_velocity` | float | deg/s | Angular speed of the wheel. |
| `real_wheel_acceleration` | float | deg/s^2 | Angular acceleration of the wheel. |
| `real_wheel_jerk` | float | deg/s^3 | Angular jerk of the wheel. Constant 0 with the mock wheel. |
| `real_wheel_torque_estimate` | float | not Nm | Strength of the conflict between wheel and target, in the units of the takeover threshold `torque_hard_threshold`. Positive = wheel angle above the target. Only computed while the takeover detector is active: in `AUTOMATED_DRIVING` (after the start-up grace period) and `RE_ENGAGING`. Otherwise 0.0. The detector runs before the state change, so the first row of a new state still follows the rule of the previous state. **In recordings with `telemetry_schema_version` 4 or older (see `run_metadata.json`), the column keeps its last value instead of 0.0.** |
| `pedal_accelerator` | float | 0-1 | Accelerator pedal. |
| `pedal_brake` | float | 0-1 | Brake pedal. |
| `pedal_clutch` | float | 0-1 | Clutch pedal. |

### Force feedback and commands to the simulator

Force-feedback (FFB) values are SDL2 device counts (nominal range -32767 to
32767), not Nm.

| Column | Type | Unit | Description |
|---|---|---|---|
| `ffb_constant_force` | float | counts | Torque command of this cycle, before the hardware layer applies the axis direction and the limit of +/-32000. |
| `ffb_spring_coeff` | int | counts | Spring coefficient. |
| `ffb_damper_coeff` | int | counts | Damper coefficient. |
| `ffb_friction_coeff` | int | counts | Friction coefficient. |
| `ffb_sine_amplitude` | int | counts | Amplitude of the vibration effect. |
| `sim_accel_cmd` | float or empty | 0-1 | Throttle command in the manual states. |
| `sim_brake_cmd` | float or empty | 0-1 | Brake command in the manual states. |
| `sim_selector_cmd` | int or empty | - | Gear selector command, same values as `sim_selector_ctrl`. |
| `sim_selector_cmd_label` | str | - | `P`, `R`, `N`, `D` or `NONE`. |
| `sim_accel_override` | float or empty | 0-1 | Driver throttle sent while the automation stays active (soft acceleration). |

### Takeover, re-engage and safety

| Column | Type | Unit | Description |
|---|---|---|---|
| `takeover_flag` | 0/1 | - | `1` in cycles in which a hard takeover is detected. The detector only runs in `AUTOMATED_DRIVING` and `RE_ENGAGING`, so a takeover from `AUTOMATED_DRIVING` gives a pulse of **one cycle**. Use `state` to find out how long the driver was in control. |
| `takeover_suppressed_by_grace` | 0/1 | - | `1` if a takeover was detected but ignored in the grace period at the start of `RE_ENGAGING`. |
| `takeover_level` | str | - | `NONE`, `SOFT_ACCEL` (accelerator pressed, automation stays active) or `HARD`. |
| `takeover_reason` | str | - | `NONE`, `GRACE_PERIOD`, `SOFT_ACCEL`, `ABS_ANGLE`, `DYN_RESISTANCE`, `BRAKE_PEDAL`, `FULL_THROTTLE`, `TORQUE_OVERRIDE` or `FAULT_INJECTION_DRIVER_OVERRIDE`. |
| `soft_accel_intensity` | float | 0-1 | Strength of the soft acceleration. |
| `requested_action` | str | - | Wheel-button action in this cycle: `NONE`, `TOGGLE_AUTOPILOT` or `EMERGENCY_STOP`. |
| `re_engage_progress` | float | 0-1 | Progress of the current or last re-engage. Keeps its last value afterwards. |
| `re_engage_rejection` | str | - | `NONE` or why the last re-engage was refused or aborted: `ANGLE_TOO_LARGE`, `SDL2_WHEEL_NOT_CENTERED`, `SIM_LOST`, `TAKEOVER`, `EMERGENCY`, `SIM_NOT_READY`, `MIN_DWELL_NOT_REACHED`. Keeps its last value. |
| `safety_fault` | 0/1 | - | `1` while the watchdog reports a fault. |
| `safety_reason` | str | - | Fault category or `NONE`. See [`safety.md`](safety.md). |
| `event_state_change` | 0/1 | - | `1` in the first row of a new state. Always 0 in the first row of the file. |
| `event_takeover_start` | 0/1 | - | `1` in the row in which a takeover starts. |
| `event_re_engage_start` | 0/1 | - | `1` in the first row of `RE_ENGAGING`. |

## 3. Debug columns

Debug columns come after the columns above, grouped by prefix and sorted by
name. They describe the inside of a component and can change without a new
schema version. A file contains only the columns that were written in at least
one of its rows. A run without automated driving, for example, has no
`dbg_p_term` column.

| Prefix | Written by | Empty when | Decimals |
|---|---|---|---|
| `dbg_` | Active steering algorithm, fault injector, gear-shift controller | See below | 1 |
| `ffbq_` | Force-feedback output, SDL2 wheel only | Column is missing with the mock wheel | integers |
| `wd_` | Safety watchdog | Never | integers |
| `blend_` | Steering blender | Never | 3 |
| `to_` | Takeover detector | Outside `AUTOMATED_DRIVING` and `RE_ENGAGING`, and in the start-up grace period | 1 |

Members of the `dbg_` family (all prefixed with `dbg_`):

| Group | Filled in | Members |
|---|---|---|
| PID controller | `AUTOMATED_DRIVING`, `RE_ENGAGING` | `error_angle`, `effective_target_angle`, `effective_target_velocity`, `p_term`, `i_term`, `d_term_raw`, `d_term`, `d_fade`, `ff_vel_term`, `ff_friction_term`, `raw_output`, `clamped_output`, `integral_error`, `is_saturated`, `rate_limited`, `zero_cross_fired`, `cond_int_active` |
| Steering feel | `MANUAL_DRIVING`, `DRIVER_OVERRIDE` | `speed_factor`, `kp`, `kd`, `angle_soft`, `centering_torque`, `damping_torque`, `velocity_damping`, `friction_torque`, `lateral_torque`, `total_before_clamp`, `total_after_clamp`, `total_after_slew`, `fallback_active` |
| Gear shift | `MANUAL_DRIVING`, `DRIVER_OVERRIDE` | `gear_shift_current`, `gear_shift_requested`, `gear_shift_accepted`, `gear_shift_blocked`, `gear_shift_both_hold_s`, `gear_shift_selector_hold_active` |
| Fault injection | All states | `fault_steering_*`, see the next table |

The algorithm terms are explained in [`algorithms.md`](algorithms.md).

The fault-injection columns are used by the event log, the KPIs and the plots.
All names start with `dbg_fault_steering_`:

| Suffix | Meaning |
|---|---|
| `enabled`, `armed`, `active`, `disarmed` | Fault configured; waiting for the trigger; active in this cycle; finished for this run (0/1). |
| `mode`, `mode_is_driver_override` | `ANGLE_OFFSET`, `DRIVER_OVERRIDE` or `ALERT_ONLY`; the second column is the same information as 0/1. |
| `phase` | `INACTIVE`, `ARMED`, `RAMPING`, `STEADY` or `ENDED`. |
| `progress`, `elapsed_s` | Progress of the ramp (0-1) and time since the trigger in s. |
| `original_target_deg`, `faulty_target_deg` | Target angle at the trigger (constant while an `ANGLE_OFFSET` fault is active) and the manipulated target. |
| `delta_deg`, `target_delta_deg`, `velocity_delta_deg_s` | Current offset, configured offset after the limit, and target speed during the ramp. |
| `distance_m`, `trigger_distance_m` | Current distance and configured trigger distance. |
| `warning_active` | `1` while the warning signal is on (0/1). It can stay on after the fault has ended. |
| `takeover_reason`, `takeover_reason_is_driver_override` | Reason injected by `DRIVER_OVERRIDE`, as text and as 0/1. |

Members of the other families:

| Prefix | Members |
|---|---|
| `wd_` | Cycle counters `loop_overrun_count`, `stale_sim_count`, `endstop_count`, `stall_count`, `mismatch_count`, `runaway_count`, `stuck_fault_count`, and `fault_count` (cycles in which a fault was reported since the start of `main.py`). See [`safety.md`](safety.md). |
| `blend_` | `is_blending` (0/1), `alpha` (0-1), `start_angle` (deg), `elapsed_s`, `active_time_s`. |
| `ffbq_` | `updates` (effects sent to the device in this cycle), `last_constant_force` (counts, after axis direction and limit). |
| `to_` | Debounce counters `hard_enter`, `hard_exit`, `soft_enter`, `soft_exit`; `hard_latched`, `soft_latched`, `raw_is_hard`, `raw_is_soft` (0/1); `torque_est` (same value as `real_wheel_torque_estimate`). |

## 4. events.csv

`infrastructure/telemetry/event_logger.py` writes one row per event.

| Column | Type | Description |
|---|---|---|
| `time` | float | Seconds on the same clock as `telemetry.csv`. Not in recordings with `events_schema_version` 1, see section 1. |
| `frame` | int | `frame` of the matching row in `telemetry.csv`. |
| `kind` | str | Event type, see below. |
| `details` | str | Content depends on `kind`. |

| `kind` | Written when | `details` |
|---|---|---|
| `state_change` | The system state changes | `OLD->NEW`, for example `AUTOMATED_DRIVING->DRIVER_OVERRIDE` |
| `takeover_start` | `takeover_flag` changes to 1 | `takeover_reason` |
| `takeover_end` | `takeover_flag` changes to 0 | Reason of the takeover |
| `re_engage_start` | `RE_ENGAGING` is entered | `RE_ENGAGING` |
| `re_engage_rejection` | A re-engage is refused or aborted | `re_engage_rejection` |
| `safety_fault` | `safety_fault` changes to 1 | `safety_reason` |
| `fault_injection_start` | The injected fault becomes active | `mode=...;trigger_distance_m=...;target_delta_deg=...` |
| `fault_injection_end` | The injected fault stops | empty |
| `fault_warning_shown` | The warning signal turns on. Only with `warning_triangle_enabled` in the profile. | Same as `fault_injection_start` |
| `haptic_alert_fired` | The seat vibration starts. Only with `seat_relay_vibration` enabled. | empty |

Notes for the analysis:

- `takeover_end` follows `takeover_start` after one cycle when the takeover
  happens in `AUTOMATED_DRIVING`. It does not mean that the driver gave control
  back. Use the `state_change` events to measure how long the driver drove.
- Switching the automation off with the wheel button changes the state to
  `DRIVER_OVERRIDE` without a `takeover_start`.
- An injected fault is only active in `AUTOMATED_DRIVING`. It therefore ends
  (`fault_injection_end`) in the cycle in which the takeover starts, or one
  cycle later in the mode `DRIVER_OVERRIDE`.
- Events of the same frame have a fixed order: `state_change` and
  `takeover_start` come before `fault_injection_start`.

## 5. Schema versions

`run_metadata.json` stores the versions of the file formats
(`telemetry_schema_version`, `events_schema_version`,
`run_metadata_schema_version`). Their current values are in
`infrastructure/telemetry/run_schema.py`.
