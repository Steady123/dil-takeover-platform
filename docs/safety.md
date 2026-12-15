# Safety Reference

This document describes how the software reacts to driver interventions and to
technical faults, and where these mechanisms have limits. Read
[`state_machine.md`](state_machine.md) first.

It covers the software only. For work with the real wheel also read
[`infrastructure/hardware/README.md`](../infrastructure/hardware/README.md), and ask
the lab supervisor for the operating rules of the rig. Do not rely on the software
as the only protection.

---

## Safety architecture overview

| Mechanism | Detects | Reaction | Delay with default values |
|---|---|---|---|
| Takeover detector (`ThresholdTakeoverModel`) | Driver steers, brakes or uses full throttle | `DRIVER_OVERRIDE`, then `MANUAL_DRIVING` | 100 ms (`hard_enter_cycles`); not active in the first second of `AUTOMATED_DRIVING` |
| `SafetyWatchdog` | Technical faults and implausible wheel behaviour | Torque 0 in the same cycle, `FAULT` in the next | depends on the check, see below |
| Emergency-stop button (`WARN`) | Button press | `FAULT` in the same cycle, torque fades to 0 | none for the state, 0.3 s for the torque |

The toggle button (`SET_SPEED`) also returns control from `AUTOMATED_DRIVING` to the
driver at any time.

`FAULT` is final. The platform stops sending torque, steering and pedal commands, but
it does not brake the simulated vehicle. After 5 s in `FAULT` the program ends by
itself (`stuck_fault_max_cycles`, `auto_shutdown_enabled`).

A normal driver intervention should end in `DRIVER_OVERRIDE`, not in `FAULT`. So the
takeover detector has to react **before** the watchdog. The section
[Takeover before watchdog](#takeover-before-watchdog) shows when that holds, and
[Known limitations](#known-limitations) when it does not.

---

## Watchdog checks

`SafetyWatchdog.monitor()` (`infrastructure/safety/watchdog.py`) runs once per cycle
after `SteeringOrchestrator.step()`. The checks run in the order shown, and the first
fault ends the evaluation. The codes (A1, B1, ...) are used in the code comments and
in the `validate_profile()` messages.

| Order | Code | Fault | Active in | Trigger |
|---|---|---|---|---|
| 1 | D1 | `SENSOR_INVALID` | all states | Torque, wheel angle or wheel velocity is NaN or infinite; immediate |
| 2 | A1 | `LOOP_OVERRUN` | all states | `dt_raw > max_loop_dt_s` for `loop_overrun_max_cycles` consecutive cycles |
| 3 | A2 | `STALE_SIMULATOR` | automated | `sim.update_seq` unchanged for `stale_sim_max_cycles` cycles; also counts samples older than `max_sample_age_s` if that is > 0 |
| 4 | B1 | `TORQUE_EXCEEDED` | all states | Torque above `HardwareConfig.MAX_SAFE_TORQUE_COMMAND` (32000); immediate |
| 5 | B2 | `TORQUE_AT_ENDSTOP` | all states | Wheel within `endstop_buffer_deg` of the endstop (540 deg) and torque pushing further out, for `endstop_max_cycles` cycles |
| 6 | B3 | `TORQUE_VS_STALL` | automated | Torque above `stall_torque_threshold` while the wheel is slower than `stall_velocity_threshold` (pinch protection), for `stall_max_cycles` cycles |
| 7 | C1 | `TORQUE_DIRECTION_MISMATCH` | automated, no driver intervention | Wheel moves against the torque, both above their `mismatch_*` thresholds, for `mismatch_max_cycles` cycles |
| 8 | C2 | `RUNAWAY_ANGLE` | automated, no driver intervention | Wheel angle changes faster than `runaway_angle_rate_deg` per cycle against the torque, for `runaway_max_cycles` cycles |
| 9 | C3 | `STUCK_IN_FAULT` | `FAULT` | `FAULT` lasts `stuck_fault_max_cycles` cycles, whatever its cause; requests the shutdown |

- **"Automated"** means `AUTOMATED_DRIVING` and `RE_ENGAGING`.
- **"No driver intervention"**: C1 and C2 are skipped while `takeover_detected` is
  True or soft accel is active. The PID working against the driver is normal then.
  B3 is not skipped.
- **The torque in these checks is one cycle old.** The watchdog compares the current
  wheel angle and velocity with the command that was sent in the *previous* cycle.
  A problem in the current command is therefore found one cycle later.
- **B1 is a second line of defence.** The SDL2 wheel backend already limits the force
  to the same value before it is sent.
- **C2 and slow angle updates:** identical angle readings do not reset the counter
  immediately, only after a gap of more than twice the last update interval.

### Parameters (`WatchdogConfig`)

JSON path: `safety.watchdog`. Cycle counts and the two per-cycle values
(`max_loop_dt_s`, `runaway_angle_rate_deg`) refer to 100 Hz and are scaled at runtime,
see [`config/run_profile/README.md`](../config/run_profile/README.md).

| Parameter | Default | At 100 Hz |
|---|---|---|
| `enabled` | `True` | `False` switches off all checks, including the shutdown after `FAULT` |
| `max_loop_dt_s` | 0.020 s | |
| `loop_overrun_max_cycles` | 5 | 50 ms |
| `stale_sim_max_cycles` | 50 | 500 ms |
| `max_sample_age_s` | 0.0 s | age check off |
| `endstop_buffer_deg` | 30.0 deg | |
| `endstop_max_cycles` | 20 | 200 ms |
| `stall_torque_threshold` | 25000.0 SDL2 force units | |
| `stall_velocity_threshold` | 5.0 deg/s | |
| `stall_max_cycles` | 50 | 500 ms |
| `mismatch_torque_threshold` | 25000.0 SDL2 force units | |
| `mismatch_velocity_threshold` | 50.0 deg/s | |
| `mismatch_max_cycles` | 50 | 500 ms |
| `runaway_angle_rate_deg` | 1.5 deg per cycle | 150 deg/s |
| `runaway_max_cycles` | 20 | 200 ms |
| `stuck_fault_max_cycles` | 500 | 5 s |
| `auto_shutdown_enabled` | `True` | |

SDL2 force units are the integer range of the force-feedback interface, at most 32767.

---

## Startup centering

Before the simulation starts, `application/startup_centering.py` turns the wheel slowly
to the centre. At this time neither the state machine nor the watchdog is running, so the
routine has its own protection. The parameters are in `hardware.startup_centering`, see
[`config/run_profile/README.md`](../config/run_profile/README.md#hardwarestartup_centering).

| Situation | Reaction | Start continues |
|---|---|---|
| Any time | Force limited to `max_torque` (4000, about 12 % of full scale), target speed limited to `max_rate_deg_s` (10 deg/s) | - |
| Wheel is held or blocked for `max_tracking_error_s` (2 s) | Force 0 | yes |
| Wheel does not settle within `settle_timeout_s` (5 s) after the movement | Force 0 | yes |
| Emergency-stop button | Force 0 at once | no |
| Ctrl+C or a hardware error | Force 0 at once | no |
| The SDL2 steering axis has only reported 0 so far, so the real angle is unknown | Wheel is not moved | yes |
| CarMaker is started outside the platform, so the simulation may already be running | Wheel is not moved | yes |

A hand that holds the wheel is pushed with at most `max_torque` until the platform gives
up. If the wheel is not centred afterwards, the
[start ramp](state_machine.md#start-of-automated-driving) still moves it smoothly.

---

## Takeover before watchdog

Once the detector's startup grace is over, the default values give this order for a
driver who works against the PID while the target is steady. The thresholds of the
detector are in [`algorithms.md`](algorithms.md#3-thresholdtakeovermodel). Profiles can
override these values, and then the order can change.

| Watchdog check | Why the takeover comes first |
|---|---|
| C2, fast turn against the torque | At 1.5 deg per cycle, `ABS_ANGLE` (10 deg) is crossed after 7 cycles and latches 10 cycles later. C2 needs 20 cycles. |
| C1, slower turn against the torque | More than 50 deg/s for 500 ms changes the angle by more than 25 deg, so `ABS_ANGLE` fires earlier. |
| B3, wheel held still | A torque of 25000 from the P term alone means about 22 deg of error, so `ABS_ANGLE` fires earlier. For small offsets see [Known limitations](#known-limitations). |

The condition for C2 is checked by `validate_profile()`:

```
runaway_max_cycles > ceil(max_angle_error_abs_deg / runaway_angle_rate_deg) + hard_enter_cycles
defaults:       20 > ceil(10 / 1.5) + 10 = 17
```

### TORQUE_OVERRIDE channel

`TORQUE_OVERRIDE` is the fifth HARD takeover channel. The name is misleading: no
torque is measured. `TorqueEstimator` computes a **kinematic proxy** from the motion
of the wheel relative to the effective target:

```
raw = angle_gain * angle_error + vel_gain * velocity_error + accel_gain * wheel_acceleration
```

Angle and velocity errors inside their deadbands count as zero, and the result is
low-pass filtered. The value has its own unit. It is neither Nm nor an SDL2 force, so
do not compare it with the watchdog torque thresholds.

With the default gains (100 / 40 / 5) and the threshold 20000, an angle error of 10 deg
contributes only 1000. The channel therefore reacts to strong, fast jerks, not to a
wheel that is held still. Check `to_torque_est` in the telemetry before you change
`torque_hard_threshold`.

---

## Known limitations

These are properties of the current code with the default profile. Keep them in mind
when you design an experiment or interpret its data.

1. **A takeover during `RE_ENGAGING` does not abort the hand-back.** `grace_cycles` (100)
   is larger than `validation_cycles` plus `release_check_cycles` (20 + 20), so
   `RE_ENGAGING` ends before the `TAKEOVER` abort is evaluated. The
   [release check](state_machine.md#release-check) only compares the wheel angle with the
   simulator target. See the [timeline](state_machine.md#hand-back).

2. **A driver who intervenes in the first second of `AUTOMATED_DRIVING` can cause a
   `FAULT`.** This applies after the start and after every hand-back. During
   `startup_grace_cycles` (100) the detector forces the takeover flags off. The watchdog
   then sees no driver intervention, so C1 and C2 stay active. An offline calculation
   with the default profile and a fixed target (wheel motion prescribed, no real wheel)
   gives these results for an action that starts at the beginning of the grace period:

   | Driver action | Result | Same action after the grace period |
   |---|---|---|
   | turns the wheel at 200 deg/s against the PID | C2 after about 0.2 s | `DRIVER_OVERRIDE` |
   | turns the wheel at 60 deg/s against the PID | C1 after about 0.8 s | `DRIVER_OVERRIDE` |
   | holds the wheel 25 deg away from the target | B3 after about 0.7 s | `DRIVER_OVERRIDE` |

   If the action starts so late that the grace period ends first, the takeover is
   detected as usual. The one-cycle-old torque only shifts these times by one cycle. The
   toggle button works in this period.

3. **Holding the wheel still close to the target can cause a `FAULT`.** An offset below
   2 deg is under every takeover threshold and inside the deadband of `TORQUE_OVERRIDE`,
   but the PID integrator keeps growing (`integration_zone_deg` is 2 deg). When the
   torque exceeds 25000 for 0.5 s, B3 triggers. In the same calculation this took about
   14 s at 1 deg offset and 7 s at 1.9 deg.

4. **Emergency stop and simulator `FATAL_ERROR` do not remove the torque at once.** The
   state changes to `FAULT` immediately, but `TorqueBlender` fades the torque to 0 over
   `torque_blend_time_s` (0.3 s). Only a watchdog fault sets it to 0 in the same cycle.

5. **The steering angle sent to the simulator can jump after a takeover.** The blend from
   the vehicle's steering angle to the wheel angle is cancelled when `DRIVER_OVERRIDE`
   ends, which is one cycle after the takeover by default (`min_override_dwell_cycles` is
   0). The step is largest in `NO_MOVEMENT` and `MINOR_MOVEMENT`, where wheel and vehicle
   can have very different angles. See
   [`state_machine.md`](state_machine.md#blending-and-torque-transitions).

---

## `validate_profile()` checks

`validate_profile()` in `application/profile_validation.py` runs in
`app_builder.build()`. Invalid values for the hardware setup, the CarMaker start delay,
the fault injection, the startup centering, the start ramp and the audio cues raise a
`ValueError` and stop the start. The
safety checks below only issue a `UserWarning`; the session still starts.

| Check | Warns when | Risk |
|---|---|---|
| Takeover vs. C1 | `max_vel_error_deg_s > mismatch_velocity_threshold` **and** `torque_hard_threshold == 0.0` | Driver intervention is reported as a fault |
| Takeover vs. C2 | `runaway_max_cycles <= ceil(max_angle_error_abs_deg / runaway_angle_rate_deg) + hard_enter_cycles` | Driver intervention is reported as a fault |
| B3 | `stall_torque_threshold > MAX_SAFE_TORQUE_COMMAND` | B3 can never trigger |
| C1 | `mismatch_torque_threshold > MAX_SAFE_TORQUE_COMMAND` | C1 can never trigger |
| B2 | `endstop_buffer_deg >= MAX_WHEEL_ROTATION_DEG / 2` | B2 also triggers near the centre |
| C2 | `runaway_angle_rate_deg <= 0` | C2 counts every movement against the torque, however slow |

Only for the restricted modes (`NO_MOVEMENT`, `MINOR_MOVEMENT`), it also warns below
these 100 Hz reference values:

| Parameter (JSON path) | Recommended minimum | Risk below it |
|---|---|---|
| `transitions.re_engage.grace_cycles` | 20 | The takeover abort is active before the wheel has reached the target |
| `transitions.re_engage.validation_cycles` | 10 | Hand-back too short |
| `algorithms.takeover.threshold.startup_grace_cycles` | 50 | False takeover right after entering `AUTOMATED_DRIVING` |
| `transitions.dwell.min_override_dwell_cycles` | 20 | Rapid changes between the manual states |
| `transitions.dwell.min_manual_dwell_cycles` | 20 | A quick second button press starts a re-engage |

It does not check the situations listed under
[Known limitations](#known-limitations).

---

## Checklist for a new profile

1. Change the takeover thresholds first, then the watchdog thresholds.
2. Validate the profile without opening any hardware, and look at every warning:

   ```python
   from application.profile_validation import validate_profile
   from config.run_profile.profile_io import load_profile

   validate_profile(load_profile("path/to/profile.json"))
   ```

3. Run the profile with the mock wheel and the mock simulator.
4. After a test run, check `events.csv` for `safety_fault` rows and for unexpected
   `takeover_start` rows.
5. Plot the loop timing and the takeovers with `tools/plots/plot_loop_health.py` and
   `tools/plots/plot_takeover_detected.py`, see [`tools/README.md`](../tools/README.md).

---

## Controlled steering fault injection

The profile group `fault_injection.steering` injects a deliberate fault for
experiments. It is disabled by default. Use it only in supervised experiments.

The fault starts in `AUTOMATED_DRIVING` when `sim.distance_from_start_m` exceeds
`trigger_distance_m`. In the mode `ANGLE_OFFSET` it waits for the end of a running start
or re-engage ramp. It ends when `AUTOMATED_DRIVING` is left. With
`once_per_run = true` (default) it does not start again until the next run segment
(after `IDLE`).

| `mode` | Effect |
|---|---|
| `ANGLE_OFFSET` (default) | Moves the effective target by `target_delta_deg` within `ramp_time_s`, starting from the target at the trigger. The offset is limited to `max_abs_delta_deg` (at most 90 deg). The wheel and the simulated vehicle both get the faulty target. |
| `DRIVER_OVERRIDE` | Raises an artificial HARD takeover, so control goes to the driver |
| `ALERT_ONLY` | No effect on the steering, warnings only |

All fields: [`config/run_profile/README.md`](../config/run_profile/README.md).

### Warning triangle overlay

With `warning_triangle_enabled = true` the cluster display shows a warning triangle
when the fault starts, or `warn_delay_s` later. It stays for
`warning_triangle_max_duration_s` (default 5 s), even if the driver takes over in the
meantime. `INIT`, `IDLE` and `FAULT` remove it earlier.

### Audio cues

With `audio_cues.enabled = true` the platform plays MP3 files through `pygame.mixer`,
outside the control thread:

- **Indicator:** when the indicator is switched on, and repeatedly while it is on. The
  period is 0.5 s, but the default cooldown of 0.51 s blocks every second attempt, so the
  sound repeats about every 1.0 s.
- **Fault warning:** once when an injected fault starts, or `warn_delay_s` later. It does
  not depend on `warning_triangle_enabled`.

| Parameter (`audio_cues.*`) | Default | Meaning |
|---|---|---|
| `enabled` | `false` | Master switch |
| `continue_on_init_failure` | `true` | If the audio output or a file cannot be opened, start without sound; `false` stops the start |
| `sample_rate_hz` | 48000 | Playback sample rate |
| `master_volume` | 1.0 | Multiplied with the volume of each cue |
| `indicator_period_s` | 0.5 s | Repetition of the indicator cue |
| `indicator.enabled`, `fault_warning.enabled` | `true` | Switch for each cue |
| `indicator.volume`, `fault_warning.volume` | 0.8, 1.0 | Volume of the cue |
| `indicator.cooldown_s`, `fault_warning.cooldown_s` | 0.51 s, 0.5 s | Minimum time between two starts of the cue |
| `indicator.max_duration_s`, `fault_warning.max_duration_s` | 0.0 s | Limits the playback time; 0.0 means no limit |
| `indicator.file_path`, `fault_warning.file_path` | empty | Own MP3 file; empty uses the bundled file in `infrastructure/audio/` |
