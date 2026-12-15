# Run profile reference

A run profile is a JSON file that configures one session: which wheel and
simulator to use, controller and takeover parameters, fault injection,
warnings, display and telemetry. This page documents every field, how profiles
are loaded, and what is validated.

```bash
python main.py --profile my_profile.json     # run with a profile
python main.py --dump-default-profile        # print all fields with their defaults
python -c "from config.run_profile import RunProfile, dump_profile; dump_profile(RunProfile(), 'my_profile.json')"
```

The last command writes the default profile to a file and works the same in
every shell. Ready-made profiles are in [`examples/`](../../examples/README.md).

- [How profiles work](#how-profiles-work)
- [Loading rules](#loading-rules)
- [Validation](#validation)
- [Loop rate and cycle counts](#loop-rate-and-cycle-counts)
- [Fields](#fields): [backends and hardware](#backends-and-hardware),
  [orchestrator](#orchestrator), [algorithms](#algorithms),
  [transitions](#transitions), [manual writes](#manual_writes),
  [simulators](#simulators), [fault injection](#fault_injectionsteering),
  [audio cues](#audio_cues), [watchdog](#safetywatchdog),
  [telemetry](#telemetry), [display](#display)
- [Settings for restricted target modes](#settings-for-restricted-target-modes)
- [Source files](#source-files)

## How profiles work

A profile is an overlay on the defaults: list only the fields you want to
change. This is a complete, valid profile:

```json
{
  "wheel": "MOCK",
  "simulator": "MOCK",
  "simulators": {
    "mock": {"maneuver": "SINE", "amplitude_deg": 30.0}
  }
}
```

Profiles hold what changes between experiments. Constants that belong to the
installation are in Python files:

| File | Contents |
|---|---|
| `config/hardware_config.py` | Named hardware setups, axes, button mapping (`ACTION_MAP`), wheel range, torque limit |
| `config/carmaker_config.py` | CarMaker host and port, names of the exchanged quantities, filters |
| `config/system_config.py` | Loop rate |

**A profile from a run directory cannot be loaded again.** The `profile.json`
in `runs/<run>/` is a snapshot of the values that were used. It has a different
(flat) layout, and `--profile` rejects it with an `unknown field` error. Keep
the original profile if you want to repeat a run.

## Loading rules

| Rule | Example of the error |
|---|---|
| Unknown or misspelled keys are rejected | `<file>: unknown field 'foo'` |
| Integer fields reject decimals, also `5.0`; float fields accept `5` and `5.0` | `...stall_max_cycles: expected int` |
| Booleans are `true` or `false`, not strings | `...enabled: expected bool` |
| Enum values are case-sensitive strings | `...wheel: unknown WheelBackend 'sdl2' (allowed: SDL2, MOCK)` |
| `schema_version` is optional; a higher version than the code supports is rejected | `...profile schema 2 is newer than the supported version 1` |

A loading error is printed as `Failed to load run profile: ...` and the program
exits with code 2. Two fields are not type-checked when loading:
`testrun_name` and `channels`.

Save profiles as UTF-8 without BOM. UTF-16 files also load.

## Validation

After loading, `validate_profile()` in `application/profile_validation.py`
checks the values. An error is printed as `Failed to build system: ...` and the
program exits with code 1. A `UserWarning` is printed and the session continues.

**Errors**

| Field | Rule | Checked when |
|---|---|---|
| all `*_cycles` fields | >= 0 | always |
| `simulators.carmaker_adapter.auto_start_delay_s` | >= 0 | always |
| `transitions.blending.auto_entry_setpoint_max_rate_deg_s`, `auto_entry_setpoint_min_ramp_time_s` | >= 0 | always |
| `hardware.startup_centering`: all fields except `target_deg` and `max_tracking_error_deg` | > 0 | centring enabled |
| `hardware.startup_centering`: `target_deg` plus `tolerance_deg` | less than half the wheel range (540 deg) | centring enabled |
| `hardware.startup_centering`: `max_tracking_error_deg` | larger than `tolerance_deg` | centring enabled |
| `hardware.startup_centering`: `max_torque` | <= 32000 (`MAX_SAFE_TORQUE_COMMAND`) | centring enabled |
| `fault_injection.steering.trigger_distance_m` | >= 0 | always |
| `fault_injection.steering.warn_delay_s` | finite and >= 0 | always |
| `fault_injection.steering.ramp_time_s` | >= 0 | mode `ANGLE_OFFSET` |
| `fault_injection.steering.ramp_time_s` | > 0 | mode `ANGLE_OFFSET`, injection enabled, `target_delta_deg` not 0 |
| `fault_injection.steering.max_abs_delta_deg` | > 0 and <= 90 | mode `ANGLE_OFFSET` |
| `seat_relay_vibration`: `port` | not empty | relay enabled |
| `seat_relay_vibration`: `baudrate`, `timeout_s`, `pulse_duration_s` | > 0 | relay enabled |
| `seat_relay_vibration`: `alert_delay_s` | >= 0 | relay enabled |
| `seat_relay_vibration`: `channels` | at least one, each 1 to 4 | relay enabled |
| `audio_cues.sample_rate_hz` | >= 8000 | audio enabled |
| `audio_cues.master_volume` | 0.0 to 1.0 | audio enabled |
| `audio_cues.indicator_period_s` | > 0 | audio enabled |
| cue `volume` | 0.0 to 1.0 | audio and cue enabled |
| cue `cooldown_s`, `max_duration_s` | >= 0 | audio and cue enabled |
| cue `file_path` | empty or ending in `.mp3` | audio and cue enabled |

Two more errors come from the components that use the value:
`orchestrator.post_init_state` must be `AUTOMATED_DRIVING` or `MANUAL_DRIVING`,
and `warning_triangle_max_duration_s` must be >= 0 when the cluster display is
used.

**Warnings**

| Condition | Why it matters |
|---|---|
| `runaway_max_cycles` <= ceil(`max_angle_error_abs_deg` / `runaway_angle_rate_deg`) + `hard_enter_cycles` | The watchdog can report a driver takeover as fault `RUNAWAY_ANGLE` |
| `max_vel_error_deg_s` > `mismatch_velocity_threshold` while `torque_hard_threshold` is 0 | The watchdog can report a driver takeover as fault `TORQUE_DIRECTION_MISMATCH` |
| `stall_torque_threshold` or `mismatch_torque_threshold` > 32000 (`MAX_SAFE_TORQUE_COMMAND`) | The check can never fire; the torque limit fires first |
| `endstop_buffer_deg` >= 540 (half the wheel range) | The endstop check would fire even at the centre |
| `runaway_angle_rate_deg` <= 0 | The runaway check would misfire |
| `startup_centering.max_torque` > 8000 | The driver may not be able to hold the wheel |
| `startup_centering.max_rate_deg_s` > 30 | The centring is meant to be slow |
| Restricted target mode with too small cycle counts | See [Settings for restricted target modes](#settings-for-restricted-target-modes) |

The relation between takeover detection and the watchdog is explained in
[`docs/safety.md`](../../docs/safety.md).

## Loop rate and cycle counts

The loop rate is `SystemConfig.LOOP_HZ` in `config/system_config.py` (default
100 Hz). It is not a profile field.

Some profile fields count control cycles. They are always written for 100 Hz,
so 20 cycles mean 200 ms. At another loop rate the program converts them when
it starts; the profile file stays unchanged.

| Fields | Conversion | Example at 200 Hz |
|---|---|---|
| All fields ending in `_cycles` (in `algorithms.takeover.threshold`, `transitions.re_engage`, `transitions.dwell`, `safety.watchdog`) | `ceil(value * LOOP_HZ / 100)` | 20 -> 40 |
| `safety.watchdog.max_loop_dt_s`, `safety.watchdog.runaway_angle_rate_deg` | `value * 100 / LOOP_HZ` | 0.020 -> 0.010 |

All other fields, including every other time in seconds or milliseconds, are
used as written. Each run stores its rate as `target_loop_hz` in
`run_metadata.json` and `telemetry.csv`.

## Fields

Conventions in the tables:

- Angles are steering-wheel angles in deg; positive is to the left.
- "raw" is the force-feedback command sent to the wheel, from -32767 to 32767.
  It is not a torque in Nm.
- "fraction" is a value from 0.0 to 1.0.
- "cycles" are 100 Hz cycles as described above.
- Field names are relative to the JSON path in the heading.

### Backends and hardware

| JSON path | Type | Default | Meaning |
|---|---|---|---|
| `schema_version` | int | `1` | Layout version of the file; optional |
| `wheel` | enum | `"MOCK"` | `SDL2` (real wheel) or `MOCK` |
| `simulator` | enum | `"MOCK"` | `CARMAKER` or `MOCK` |
| `hardware.setup` | enum | `"DRIVING_SIMULATOR_HM"` | `DRIVING_SIMULATOR_HM` or `CSL_DD_SETUP`; only matters with `wheel: "SDL2"` |

- `DRIVING_SIMULATOR_HM` is the driving-simulator rig of Hochschule Muenchen,
  with the pedals connected as a separate USB device.
- `CSL_DD_SETUP` is a Fanatec CSL DD wheel with the pedals connected to the
  wheel base.

Device and axis numbers of each setup are in `_PEDAL_SETUPS` in
`config/hardware_config.py`. How to check them:
[`infrastructure/hardware/README.md`](../../infrastructure/hardware/README.md).

#### `hardware.startup_centering`

Turns the wheel slowly to the centre before the simulation starts. What happens and how
to stop it: [`infrastructure/hardware/README.md`](../../infrastructure/hardware/README.md#movement-at-startup).
`python main.py --no-wheel-centering` turns it off for one run. With CarMaker it only
runs if the platform starts the simulation itself (`auto_start` is `true` and
`testrun_name` is set).

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `enabled` | bool | `true` | | Turn the centring on or off |
| `target_deg` | float | `0.0` | deg | Target angle |
| `tolerance_deg` | float | `5.0` | deg | A wheel that is this close to the target is not moved |
| `max_rate_deg_s` | float | `10.0` | deg/s | Largest speed of the target angle |
| `max_torque` | float | `4000.0` | raw | Force limit, about 12 % of full scale |
| `max_tracking_error_deg` | float | `15.0` | deg | Above this difference between target and wheel, the wheel counts as blocked |
| `max_tracking_error_s` | float | `2.0` | s | Stop after the wheel was blocked or held for this long |
| `settle_velocity_deg_s` | float | `5.0` | deg/s | Below this speed the wheel counts as standing still |
| `settle_time_s` | float | `0.3` | s | Time for which the wheel must stand still near the target |
| `settle_timeout_s` | float | `5.0` | s | Extra time after the movement before the platform gives up |

### `orchestrator`

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `target_mode` | enum | `"FULL_RANGE"` | | How the steering target from the simulator is used; see below |
| `target_angle_limit_deg` | float | `20.0` | deg | Limit for `MINOR_MOVEMENT` |
| `post_init_state` | enum | `"AUTOMATED_DRIVING"` | | First driving state: `AUTOMATED_DRIVING` or `MANUAL_DRIVING` |

| `target_mode` | Steering target during automated driving |
|---|---|
| `FULL_RANGE` | The simulator target, unchanged |
| `MINOR_MOVEMENT` | The simulator target, smoothly limited to +/- `target_angle_limit_deg` |
| `NO_MOVEMENT` | Constant 0 deg |

The controller stays active in all three modes. With `NO_MOVEMENT` it holds the
wheel firmly at the centre; the wheel does not turn freely.

### `algorithms`

Each algorithm has a selector and a parameter block. There is one
implementation of each, so each selector has one allowed value. Formulas and
tuning advice are in [`docs/algorithms.md`](../../docs/algorithms.md).

| JSON path | Type | Default | Parameter block |
|---|---|---|---|
| `algorithms.auto_control.strategy` | enum | `"PID_CONTROLLER"` | `algorithms.auto_control.pid` |
| `algorithms.takeover.strategy` | enum | `"THRESHOLD"` | `algorithms.takeover.threshold` |
| `algorithms.steering_feel.model` | enum | `"SCHEDULED_STEERING_FEEL"` | `algorithms.steering_feel.scheduled` |

#### `algorithms.auto_control.pid`

Turns the wheel to the target angle during automated driving.

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `Kp` | float | `1147.5` | raw/deg | Proportional gain |
| `Ki` | float | `1800.0` | raw/(deg*s) | Integral gain |
| `Kd` | float | `65.0` | raw/(deg/s) | Derivative gain |
| `max_output_torque` | float | `32000.0` | raw | Output limit |
| `friction_ff_enabled` | bool | `false` | | Add a constant push against friction |
| `friction_ff_offset` | float | `200.0` | raw | Size of that push |
| `friction_ff_deadzone_deg` | float | `1.0` | deg | No push below this angle error |
| `friction_ff_smooth_deg` | float | `0.5` | deg | Width of the smooth transition |
| `conditional_integration_enabled` | bool | `true` | | Integrate only near the target and at low wheel speed |
| `integration_zone_deg` | float | `2.0` | deg | Integrate only below this angle error |
| `integration_max_velocity_deg_s` | float | `50.0` | deg/s | Integrate only below this wheel speed |
| `rate_limit_enabled` | bool | `false` | | Limit how fast the output changes |
| `max_torque_rate_per_s` | float | `250000.0` | raw/s | That limit |
| `zero_cross_reset_enabled` | bool | `true` | | Clear the integral when the error changes sign |
| `vel_ff_enabled` | bool | `true` | | Use velocity feedforward |
| `Kff` | float | `30.0` | raw/(deg/s) | Velocity feedforward gain |
| `derivative_on_measurement` | bool | `false` | | Use only the wheel speed, not the target speed, in the derivative term |
| `back_calc_enabled` | bool | `true` | | Reduce the integral while the output is at its limit |
| `Kb` | float | `0.5` | 1/s | Strength of that reduction |
| `d_fade_enabled` | bool | `true` | | Fade out the derivative term at low speed and small error |
| `d_fade_velocity_deg_s` | float | `10.0` | deg/s | Speed scale of the fade; minimum 0.1 |
| `d_fade_error_deg` | float | `1.5` | deg | Error scale of the fade; minimum 0.1 |

#### `algorithms.takeover.threshold`

Detects that the driver takes over. Errors are differences between the wheel
and its target.

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `max_angle_error_deg` | float | `5.0` | deg | Takeover if this and `max_vel_error_deg_s` are both exceeded |
| `max_vel_error_deg_s` | float | `50.0` | deg/s | See above |
| `max_angle_error_abs_deg` | float | `10.0` | deg | Takeover if the angle error alone exceeds this value |
| `abs_angle_release_deg` | float | `8.0` | deg | The angle condition stays active until the error is below this value; 0 turns the hysteresis off |
| `brake_takeover_threshold` | float | `0.1` | fraction | Takeover if the brake pedal exceeds this value |
| `hard_accel_threshold` | float | `0.95` | fraction | Takeover if the accelerator reaches this value |
| `soft_accel_threshold` | float | `0.05` | fraction | Above this value the driver's accelerator input is passed on while automated steering continues |
| `torque_hard_threshold` | float | `20000.0` | raw | Takeover if the estimated driver torque exceeds this value; 0 turns the check off |
| `startup_grace_cycles` | int | `100` | cycles | No detection for this long after entering `AUTOMATED_DRIVING` |
| `hard_enter_cycles` | int | `10` | cycles | Consecutive cycles until a takeover is reported |
| `hard_exit_cycles` | int | `20` | cycles | Consecutive cycles until it is released |
| `soft_enter_cycles` | int | `5` | cycles | As `hard_enter_cycles`, for the accelerator pass-through |
| `soft_exit_cycles` | int | `10` | cycles | As `hard_exit_cycles`, for the accelerator pass-through |
| `estimator_angle_gain` | float | `100.0` | raw/deg | Torque estimate: weight of the angle error |
| `estimator_vel_gain` | float | `40.0` | raw/(deg/s) | Torque estimate: weight of the velocity error |
| `estimator_accel_gain` | float | `5.0` | raw/(deg/s^2) | Torque estimate: weight of the wheel acceleration |
| `estimator_accel_noise_floor_deg_s2` | float | `0.0` | deg/s^2 | Amount subtracted from the acceleration as noise |
| `estimator_tau` | float | `0.05` | s | Filter time constant of the estimate |
| `estimator_deadband_deg` | float | `2.0` | deg | Angle error below this value is ignored |
| `estimator_deadband_vel_deg_s` | float | `20.0` | deg/s | Velocity error below this value is ignored |

#### `algorithms.steering_feel.scheduled`

Calculates the wheel forces during manual driving.

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `spring_stiffness_low` | float | `250.0` | raw/deg | Centring stiffness, lower end of the speed range |
| `spring_stiffness_high` | float | `900.0` | raw/deg | Centring stiffness from `full_force_speed_kmh` on |
| `angle_softsat_deg` | float | `16.0` | deg | Centring force levels off around this angle; minimum 0.1 |
| `damper_low` | float | `32.0` | raw/(deg/s) | Damping, lower end of the speed range |
| `damper_high` | float | `62.0` | raw/(deg/s) | Damping from `full_force_speed_kmh` on |
| `velocity_damping_gain` | float | `2.0` | raw/(deg/s) | Extra damping for fast wheel movement |
| `velocity_damping_threshold_deg_s` | float | `30.0` | deg/s | Wheel speed above which it applies |
| `friction_static` | float | `750.0` | raw | Friction when the wheel starts to move |
| `friction_coulomb` | float | `420.0` | raw | Friction of the moving wheel |
| `friction_vs_deg_s` | float | `18.0` | deg/s | Speed scale between the two; minimum 0.1 |
| `friction_smooth_deg_s` | float | `10.0` | deg/s | Smoothing around zero speed; minimum 0.1 |
| `standstill_speed_kmh` | float | `5.0` | km/h | Below this vehicle speed the wheel is held where it is instead of centred |
| `full_force_speed_kmh` | float | `40.0` | km/h | Full stiffness and damping from this vehicle speed on |
| `standstill_factor` | float | `0.15` | fraction | Position in the low-to-high range at `standstill_speed_kmh`; also scales the holding force below it |
| `min_wheel_velocity_deg_s` | float | `20.0` | deg/s | At standstill, the held position follows the wheel above this wheel speed |
| `lateral_ff_enabled` | bool | `true` | | Add a force from the lateral acceleration of the vehicle |
| `lateral_ff_gain` | float | `1050.0` | raw/(m/s^2) | Gain of that force |
| `lateral_ff_max_force` | float | `8000.0` | raw | Limit of that force |
| `total_max_force` | float | `30000.0` | raw | Limit of the total force |
| `final_slew_rate` | float | `88000.0` | raw/s | Limit for changes of the total force; minimum 1 |
| `dt_min` | float | `0.0001` | s | Lower limit of the time step used in the calculation |
| `dt_max` | float | `0.05` | s | Upper limit of the time step used in the calculation |

### `transitions`

What happens between automated and manual driving. The states are described in
[`docs/state_machine.md`](../../docs/state_machine.md).

#### `transitions.blending`

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `torque_blend_time_s` | float | `0.3` | s | Fade between the wheel forces of two states |
| `steering_auto_to_manual_blend_time_s` | float | `1.0` | s | Fade of the vehicle steering angle from automated to manual. After a takeover it ends early, when `DRIVER_OVERRIDE` ends (see `min_override_dwell_cycles`) |
| `auto_to_manual_max_slew_deg_s` | float | `60.0` | deg/s | Extends that fade when the angle difference is large, so that the average change is at most this fast; 0 turns this off |
| `steering_manual_to_re_engage_blend_time_s` | float | `0.0` | s | Fade of the vehicle steering angle from manual to automated |
| `re_engage_setpoint_ramp_time_s` | float | `1.2` | s | Time to move the wheel target from the current wheel angle to the simulator target when re-engaging; 0 turns the ramp off |
| `re_engage_setpoint_max_slew_deg_s` | float | `60.0` | deg/s | Largest speed of the wheel target during this ramp. If the simulator target is still far away after the ramp time, the target keeps moving at this speed until it has caught up; 0 turns the limit off. Also applies to the next ramp |
| `auto_entry_setpoint_max_rate_deg_s` | float | `30.0` | deg/s | Speed of the ramp that moves the wheel target from the wheel angle to the simulator target when automated driving starts from `INIT` or `IDLE`; 0 turns this ramp off |
| `auto_entry_setpoint_min_ramp_time_s` | float | `1.0` | s | Shortest duration of that ramp |
| `steering_blend_time_s` | float | `0.0` | s | No effect: the two direction-specific fields always take precedence |

#### `transitions.re_engage`

Conditions for switching back to automated driving.

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `validation_cycles` | int | `20` | cycles | Duration of the first part of the `RE_ENGAGING` state |
| `release_check_cycles` | int | `20` | cycles | Duration of the [release check](../../docs/state_machine.md#release-check) at the end of `RE_ENGAGING`; `FULL_RANGE` only, 0 turns it off |
| `max_angle_error_deg` | float | `45.0` | deg | Largest allowed difference between wheel and target; `FULL_RANGE` only |
| `max_wheel_center_deviation_deg` | float | `45.0` | deg | Largest allowed wheel angle when the driver requests it |
| `grace_cycles` | int | `100` | cycles | For this long after the start of `RE_ENGAGING`, a takeover or an angle error does not abort it. With the defaults this covers the whole state. The release check is not affected |

#### `transitions.dwell`

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `min_override_dwell_cycles` | int | `0` | cycles | Minimum time in `DRIVER_OVERRIDE` |
| `min_manual_dwell_cycles` | int | `0` | cycles | Minimum time in `MANUAL_DRIVING` before the driver can re-engage |

#### `transitions.takeover_vibration`

Short steering-wheel vibration when the state changes from `AUTOMATED_DRIVING`
to `DRIVER_OVERRIDE`. It is on by default.

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `enabled` | bool | `true` | | Turn the vibration on or off |
| `duration_ms` | int | `700` | ms | Duration |
| `frequency_hz` | float | `12.0` | Hz | Frequency |
| `amplitude` | int | `5000` | raw | Strength, limited to 0 to 32767 |

### `manual_writes`

Which driver inputs are sent to the simulator in `MANUAL_DRIVING` and
`DRIVER_OVERRIDE`.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `manual_write_steering` | bool | `true` | Send the steering-wheel angle |
| `manual_write_accel` | bool | `true` | Send the accelerator |
| `manual_write_brake` | bool | `true` | Send the brake |

### `simulators`

Only the block of the selected `simulator` is used.

#### `simulators.mock`

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `maneuver` | enum | `"LANE_CHANGE"` | | `SINE`, `STEP`, `CURVE` or `LANE_CHANGE` |
| `amplitude_deg` | float | `90.0` | deg | Largest steering target |
| `vehicle_speed_kmh` | float | `100.0` | km/h | Constant vehicle speed |
| `maneuver_delay_s` | float | `2.0` | s | Start time; not used by `SINE` |
| `maneuver_duration_s` | float | `6.0` | s | See below; must be > 0 |

| `maneuver` | Steering target |
|---|---|
| `SINE` | Endless sine; `maneuver_duration_s` is one period |
| `STEP` | Jumps to the amplitude after the delay and stays there; duration not used |
| `CURVE` | Ramps to the amplitude within the duration and stays there |
| `LANE_CHANGE` | One sine period within the duration, then 0 deg |

#### `simulators.carmaker_adapter`

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `testrun_name` | string or null | `null` | | CarMaker TestRun to load |
| `auto_start` | bool | `true` | | Start the loaded TestRun automatically |
| `auto_start_delay_s` | float | `5.0` | s | Wait before the automatic start |
| `worker_sleep_s` | float | `0.001` | s | Pause of the CarMaker background thread when it has no command to send |
| `warmup_reads` | int | `3` | count | Reads to discard after connecting |
| `stale_timeout_s` | float | `0.1` | s | If the latest CarMaker data is older, the simulator counts as inactive and automated steering applies no force |

How to use the first three fields:
[`docs/carmaker_testrun_selection.md`](../../docs/carmaker_testrun_selection.md).

### `fault_injection.steering`

Triggers a steering fault, a warning, or both at a given position on the road.

> This makes the wheel or the vehicle behave unexpectedly on purpose. Use it
> only in supervised experiments. See [`docs/safety.md`](../../docs/safety.md).

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `enabled` | bool | `false` | | Turn the injection on |
| `mode` | enum | `"ANGLE_OFFSET"` | | See below |
| `trigger_distance_m` | float | `0.0` | m | Triggers when the vehicle position is greater than this value |
| `once_per_run` | bool | `true` | | See below |
| `target_delta_deg` | float | `0.0` | deg | `ANGLE_OFFSET` only: size of the offset; positive is to the left |
| `ramp_time_s` | float | `1.0` | s | `ANGLE_OFFSET` only: time to build up the offset |
| `max_abs_delta_deg` | float | `90.0` | deg | `ANGLE_OFFSET` only: limit for the offset |
| `warn_delay_s` | float | `0.0` | s | Delay from trigger to warning triangle and warning sound. It does not delay the fault |
| `warning_triangle_enabled` | bool | `false` | | Show a warning triangle in the instrument cluster; needs `display.mode` `CLUSTER` or `BOTH` |
| `warning_triangle_max_duration_s` | float | `5.0` | s | Longest display time of the triangle; 0 never shows it |

| `mode` | Effect at the trigger |
|---|---|
| `ANGLE_OFFSET` | Steers away from the intended path. The steering target at the trigger moment is stored, moved smoothly by `target_delta_deg` and then held. The target from the simulator is ignored while the fault is active. Wheel and vehicle both follow the faulty target |
| `DRIVER_OVERRIDE` | Forces the change to the `DRIVER_OVERRIDE` state, as if the driver had taken over. The steering target is not changed |
| `ALERT_ONLY` | Does not touch the steering. Only the configured warnings are given |

**Trigger.** The fault triggers only in `AUTOMATED_DRIVING` and ends when that
state is left. An `ANGLE_OFFSET` fault waits until a running start or re-engage ramp
of the wheel target has finished. The position comes from the CarMaker quantity `Car.Road.sRoad`
and is recorded as `sim_distance_from_start_m` in `telemetry.csv`. To find a
trigger value, drive the scenario once and read this column at the desired
place. With the mock simulator the position is speed multiplied by time.

**Repetition.** With `once_per_run: true` the injection is switched off as soon
as `AUTOMATED_DRIVING` is left, even if it has not triggered yet. If the driver
takes over before the trigger position, the fault does not occur in that run.
It is ready again after the simulation has stopped. With `false` it can trigger
again after each re-engage.

**Warnings** work with every mode and are independent of each other: the
triangle, the sound ([`audio_cues.fault_warning`](#audio_cues)) and the seat
vibration below. Triangle and sound can still appear after a takeover that
happens within `warn_delay_s`.

#### `fault_injection.steering.seat_relay_vibration`

Seat vibration motors on a USB relay board. If the board is enabled but its
serial port cannot be opened, the session does not start.

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `enabled` | bool | `false` | | Use the relay board |
| `port` | string | `"COM3"` | | Serial port |
| `baudrate` | int | `9600` | baud | Serial speed |
| `timeout_s` | float | `2.0` | s | Serial timeout |
| `channels` | list of int | `[1, 2]` | | Relays to switch, 1 to 4 |
| `pulse_duration_s` | float | `3.0` | s | Vibration time; one pulse per run |
| `alert_delay_s` | float | `0.0` | s | Delay from trigger to vibration; independent of `warn_delay_s` |

### `audio_cues`

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `enabled` | bool | `false` | | Turn all sounds on |
| `continue_on_init_failure` | bool | `true` | | `true`: continue without sound if audio cannot start or a file is missing. `false`: do not start the session |
| `sample_rate_hz` | int | `48000` | Hz | Playback rate |
| `master_volume` | float | `1.0` | fraction | Multiplied with the volume of each cue |
| `indicator_period_s` | float | `0.5` | s | Interval of the indicator sound while an indicator is on; `cooldown_s` can make it longer |

There are two cues with the same fields: `audio_cues.indicator` (turn signal
tick) and `audio_cues.fault_warning` (played once when the fault warning
starts).

| Field | Type | Default `indicator` | Default `fault_warning` | Unit | Meaning |
|---|---|---|---|---|---|
| `enabled` | bool | `true` | `true` | | Turn this cue on; also needs `audio_cues.enabled` |
| `volume` | float | `0.8` | `1.0` | fraction | Volume |
| `cooldown_s` | float | `0.51` | `0.5` | s | Minimum time between two plays |
| `max_duration_s` | float | `0.0` | `0.0` | s | Stop after this time; 0 plays the whole file |
| `file_path` | string | `""` | `""` | | MP3 file; empty uses the bundled sound in `infrastructure/audio/`. Relative paths start at the directory in which you run `main.py` |

### `safety.watchdog`

The watchdog switches to the `FAULT` state when something looks wrong. Read
[`docs/safety.md`](../../docs/safety.md) before you change these values. Two of
its nine checks have no profile field: the torque limit
(`MAX_SAFE_TORQUE_COMMAND` in `config/hardware_config.py`) and the check for
invalid sensor values.

| Field | Type | Default | Unit | Meaning |
|---|---|---|---|---|
| `enabled` | bool | `true` | | Turn all checks on. Keep it on with a real wheel |
| `max_loop_dt_s` | float | `0.02` | s | Loop overrun: cycle time limit, for 100 Hz |
| `loop_overrun_max_cycles` | int | `5` | cycles | Loop overrun: consecutive cycles until fault |
| `stale_sim_max_cycles` | int | `50` | cycles | Consecutive cycles without new simulator data until fault |
| `max_sample_age_s` | float | `0.0` | s | Data older than this also counts as missing; 0 turns this check off |
| `endstop_buffer_deg` | float | `30.0` | deg | Endstop: size of the zone before the endstop |
| `endstop_max_cycles` | int | `20` | cycles | Endstop: cycles with torque towards the endstop until fault |
| `stall_torque_threshold` | float | `25000.0` | raw | Stall: torque above this value ... |
| `stall_velocity_threshold` | float | `5.0` | deg/s | ... while the wheel is slower than this value |
| `stall_max_cycles` | int | `50` | cycles | Stall: cycles until fault |
| `mismatch_torque_threshold` | float | `25000.0` | raw | Direction mismatch: torque above this value ... |
| `mismatch_velocity_threshold` | float | `50.0` | deg/s | ... while the wheel moves the other way faster than this value |
| `mismatch_max_cycles` | int | `50` | cycles | Direction mismatch: cycles until fault |
| `runaway_angle_rate_deg` | float | `1.5` | deg/cycle | Runaway: wheel movement against the torque per 100 Hz cycle (1.5 = 150 deg/s) |
| `runaway_max_cycles` | int | `20` | cycles | Runaway: cycles until fault |
| `stuck_fault_max_cycles` | int | `500` | cycles | Time in `FAULT` until the program ends |
| `auto_shutdown_enabled` | bool | `true` | | End the program after `stuck_fault_max_cycles` |

### `telemetry`

| Field | Type | Default | Meaning |
|---|---|---|---|
| `file` | string | `"default.csv"` | Where telemetry is saved. Keep the default |

With the default, each run gets its own directory
`runs/<YYYYmmdd_HHMMSS>__<wheel>_<simulator>/` with `telemetry.csv`,
`events.csv`, `run_metadata.json`, `profile.json` and `app.log`. Data is kept in
memory and written when the run ends: when the simulation stops, or when you end
the program with Ctrl+C. If the program is killed, the data of the current run
is lost. `telemetry.csv` and `events.csv` are set to read-only.

Any other value is used as a fixed file path. Avoid this for experiments:

- No `run_metadata.json` and no `profile.json` are written, so `--participant`
  and `--condition` are not stored.
- The file can be written only once. A second run in the same session, or a
  later session with the same path, is not saved.

Columns: [`docs/telemetry_columns.md`](../../docs/telemetry_columns.md).

### `display`

| Field | Type | Default | Meaning |
|---|---|---|---|
| `mode` | enum | `"CONSOLE"` | `CONSOLE` (status line in the terminal), `CLUSTER` (instrument cluster in a browser), `BOTH` or `NONE` |
| `cluster_host` | string | `"127.0.0.1"` | Address of the cluster server. `127.0.0.1` allows this PC only; `0.0.0.0` allows every device in the network |
| `cluster_port` | int | `8765` | Port of the cluster server |

The cluster server has no password. Use `0.0.0.0` only in a trusted network.
See [`cluster_ui/README.md`](../../cluster_ui/README.md).

## Settings for restricted target modes

With `NO_MOVEMENT` and `MINOR_MOVEMENT` the angle check
`transitions.re_engage.max_angle_error_deg` is skipped, so other settings become
more important. The minimum values below are checked; smaller values cause a
warning. The two dwell fields are 0 by default, so you need to set them.

| Field | Minimum | Reason |
|---|---|---|
| `transitions.re_engage.grace_cycles` | 20 | The controller needs time to reach the target before a takeover can abort the re-engage |
| `transitions.re_engage.validation_cycles` | 10 | Gives a stable handover |
| `algorithms.takeover.threshold.startup_grace_cycles` | 50 | Prevents false takeovers right after `AUTOMATED_DRIVING` starts |
| `transitions.dwell.min_override_dwell_cycles` | 20 | Prevents rapid changes between `DRIVER_OVERRIDE` and `MANUAL_DRIVING` |
| `transitions.dwell.min_manual_dwell_cycles` | 20 | Prevents an immediate re-engage when the button is pressed twice |

```json
{
  "orchestrator": {"target_mode": "NO_MOVEMENT"},
  "transitions": {
    "dwell": {"min_override_dwell_cycles": 20, "min_manual_dwell_cycles": 20}
  }
}
```

How each state behaves in each mode:
[`docs/state_machine.md`](../../docs/state_machine.md).

## Source files

For developers. How to add a field: [`docs/extending.md`](../../docs/extending.md).

| File | Contents |
|---|---|
| `run_profile.py` | `RunProfile`, the top-level class, and the loop-rate conversion |
| `profile_io.py` | JSON layout (`_LAYOUT`), loading and saving |
| `backends.py` | Enums for backends, algorithms, target mode, display mode and mock manoeuvres |
| `hardware_setup_config.py` | Enum of hardware setups |
| `algorithm_configs.py` | Controller, takeover detection and steering feel |
| `orchestration_configs.py` | Orchestrator, transitions and manual writes |
| `mock_sim_config.py`, `carmaker_adapter_config.py` | Simulator parameters |
| `fault_injection_config.py` | Fault injection, its modes and the seat relay |
| `audio_cues_config.py` | Audio cues |
| `safety_configs.py` | Watchdog |

`RunProfile` uses flatter names than the JSON file. For example,
`algorithms.takeover.threshold` in JSON is `profile.takeover` in Python.
