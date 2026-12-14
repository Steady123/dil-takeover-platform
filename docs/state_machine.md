# State Machine – Reference

This document describes all system states, transitions and safety mechanisms of the steer-by-wire system.  
Source code: `domain/orchestration/state_machine.py`  
Enum definitions: `core/enums.py`

---

## State diagram

```mermaid
stateDiagram-v2
    [*] --> INIT

    INIT --> AUTOMATED_DRIVING   : Sim ≥ INIT_DONE
    IDLE --> AUTOMATED_DRIVING   : Sim ≥ INIT_DONE

    AUTOMATED_DRIVING --> DRIVER_OVERRIDE  : Hard Takeover OR Toggle-Button
    AUTOMATED_DRIVING --> IDLE             : Sim < INIT_DONE
    AUTOMATED_DRIVING --> FAULT            : Safety Fault / Emergency Stop / Sim FATAL_ERROR

    DRIVER_OVERRIDE --> MANUAL_DRIVING     : Takeover ended AND override_dwell ≥ min_override_dwell_cycles
    DRIVER_OVERRIDE --> IDLE               : Sim < INIT_DONE
    DRIVER_OVERRIDE --> FAULT              : Safety Fault / Emergency Stop

    MANUAL_DRIVING --> RE_ENGAGING         : Toggle-Button + manual_dwell ≥ min_manual_dwell_cycles + preconditions OK
    MANUAL_DRIVING --> IDLE                : Sim < INIT_DONE
    MANUAL_DRIVING --> FAULT               : Safety Fault / Emergency Stop

    RE_ENGAGING --> AUTOMATED_DRIVING      : Validation passed (N cycles)
    RE_ENGAGING --> MANUAL_DRIVING         : Aborted (Takeover / Sim-loss / Angle error)
    RE_ENGAGING --> IDLE                   : Sim < INIT_DONE
    RE_ENGAGING --> FAULT                  : Safety Fault / Emergency Stop

    FAULT --> FAULT                        : Remains (no auto-recovery)
```

ASCII variant for environments without Mermaid:

```
          ┌──────────────────────────────────────────────────────────────────────┐
          │                         FAULT (any → FAULT)                          │
          └──────────────────────────────────────────────────────────────────────┘
               ▲ Safety Fault / Emergency Stop / Sim FATAL_ERROR

  [Start] ──► INIT ──► AUTOMATED_DRIVING ◄──────────────────────────┐
                            │   ▲   │                                 │
                            │   │   │  ▼                              │
                Sim < 0 ──► │   │   ▼           Toggle-Button         │
                          IDLE  │   DRIVER_OVERRIDE ──► MANUAL_DRIVING ───────┘
                                 │                  (dwell-gated)
                                 │   Takeover ended (dwell-gated)
                                 │
                                └──────── RE_ENGAGING ──────────────────────┐
                                                │                            │
                                                │ N validation cycles        │
                                                └────► AUTOMATED_DRIVING ◄──┘
```

---

## State reference

### INIT

| Property | Value |
|---|---|
| Entry condition | System start |
| Active strategy | none |
| FFB output | 0 |
| Sim steering angle | not set |
| Possible transitions | → `AUTOMATED_DRIVING` (sim ready), → `FAULT` |

Wait state at startup. The simulator is not yet ready. No torque.

---

### IDLE

| Property | Value |
|---|---|
| Entry condition | Simulator loses `INIT_DONE` status during operation |
| Active strategy | none |
| FFB output | 0 |
| Sim steering angle | not set |
| Possible transitions | → `AUTOMATED_DRIVING` (sim ready again), → `FAULT` |

The simulator is stopped or paused. The system waits for a new simulation start.

---

### AUTOMATED_DRIVING

| Property | Value |
|---|---|
| Entry condition | Simulator active (`status ≥ INIT_DONE`) and previously `INIT`/`IDLE`, or re-engage completed |
| Active strategy | `auto_control_strategy` (e.g. `PidAngleController`) |
| FFB output | PID torque (tracks the setpoint angle) |
| Sim steering angle | `None` (IPGDriver controls) |
| Pedals | IPGDriver controls; soft-accel override possible |
| Possible transitions | → `DRIVER_OVERRIDE`, → `IDLE`, → `FAULT` |

The PID controller follows `context.sim.effective_target_angle`, which is the raw simulator setpoint after `SteeringTargetMode` mapping. The driver feels resistance whenever they deviate from that effective setpoint angle. Soft accel (`TakeoverLevel.SOFT_ACCEL`) does **not** trigger a state change – only `sim_accel_override` is set.

**Entry from `INIT` / `IDLE`.** The PID is reset, and `ReEngageSetpointTrajectory` starts the effective setpoint at the current wheel angle and moves it to the live target with a smoothstep S-curve. Duration: `max(auto_entry_setpoint_min_ramp_time_s, 1.5 * |target - wheel| / auto_entry_setpoint_max_rate_deg_s)`, so the ramp itself never moves faster than `auto_entry_setpoint_max_rate_deg_s`; a moving CarMaker target adds its own velocity on top (defaults: 1.0 s, 30 deg/s, `transitions.blending`). An `ANGLE_OFFSET` steering fault that is due during the ramp starts only after it. This removes the jolt when the simulation starts or resumes after a pause with the wheel away from the target. `auto_entry_setpoint_max_rate_deg_s = 0.0` restores the legacy behaviour (setpoint jumps to the target, only the torque blend softens it).

---

### DRIVER_OVERRIDE

| Property | Value |
|---|---|
| Entry condition | Hard takeover in `AUTOMATED_DRIVING` OR toggle button in `AUTOMATED_DRIVING` |
| Active strategy | `steering_feel_strategy` |
| FFB output | Steering-feel torque (centring, damping, friction) |
| Sim steering angle | `wheel.angle` (driver controls the simulator) |
| Pedals | Driver pedals routed straight to the simulator |
| Possible transitions | → `MANUAL_DRIVING` (takeover ended), → `IDLE`, → `FAULT` |

Transition phase: the driver has taken over the steering wheel. `TorqueBlender` linearly fades the PID torque out into the steering-feel torque. Once `takeover_detected = False`, the state switches to `MANUAL_DRIVING`.

---

### MANUAL_DRIVING

| Property | Value |
|---|---|
| Entry condition | `DRIVER_OVERRIDE` ends (no takeover active any more) |
| Active strategy | `steering_feel_strategy` |
| FFB output | Steering-feel torque |
| Sim steering angle | `wheel.angle` (configurable via `ManualWriteConfig`) |
| Pedals | configurable (`manual_write_accel`, `manual_write_brake`) |
| Possible transitions | → `RE_ENGAGING` (toggle button), → `IDLE`, → `FAULT` |

Full manual control. The toggle button starts the re-engage sequence when the preconditions are met. The steering-feel model is reset on every entry into `MANUAL_DRIVING` / `DRIVER_OVERRIDE` from a non-manual state, including `INIT` / `IDLE` with `post_init_state = MANUAL_DRIVING`.

---

### RE_ENGAGING

| Property | Value |
|---|---|
| Entry condition | Toggle button in `MANUAL_DRIVING` + `\|wheel.angle\| ≤ max_wheel_center_deviation_deg` + (FULL_RANGE only) `\|wheel.angle - sim.target_angle\| ≤ max_angle_error_deg` + sim active |
| Active strategy | `auto_control_strategy` (PID tracks effective setpoint angle) |
| FFB output | PID torque (faded in via `TorqueBlender`) |
| Sim steering angle | `sim.effective_target_angle` (faded in via `SteeringBlender`) during validation; `None` (released, IPGDriver steers) during the release check |
| Pedals | IPGDriver controls |
| Possible transitions | → `AUTOMATED_DRIVING` (validation and release check passed), → `MANUAL_DRIVING` (aborted), → `IDLE` (sim stops/pauses), → `FAULT` |

Validation phase before the autopilot fully takes over. See the re-engage flow below.

---

### FAULT

| Property | Value |
|---|---|
| Entry condition | Safety watchdog fault, emergency stop, `CarMakerSimStatus.FATAL_ERROR` |
| Active strategy | none |
| FFB output | 0 (forced by `ControlLoop`) |
| Sim steering angle | not set |
| Possible transitions | none (final until restart) |

Safety shutdown state. No automatic recovery is implemented. After `stuck_fault_max_cycles` cycles in FAULT the watchdog sets `safety_request_shutdown = True` (when `auto_shutdown_enabled = True`).

**Triggers (SafetyFault enum):**

| Category | Fault | Trigger |
|---|---|---|
| D – Sensor integrity | `SENSOR_INVALID` | Non-finite (NaN/Inf) on torque, wheel angle or wheel velocity – **immediate**, checked first; all downstream threshold comparisons silently evaluate to `False` for NaN and would otherwise mask faults |
| A – System health | `LOOP_OVERRUN` | Loop timing exceeded continuously (`max_loop_dt_s` for `loop_overrun_max_cycles` cycles) |
| A – System health | `STALE_SIMULATOR` | Simulator `update_seq` stops advancing for `stale_sim_max_cycles` consecutive cycles. Optional complement: when `max_sample_age_s > 0` a cycle is also counted as stale if `context.sim.sample_age_s > max_sample_age_s` (catches adapters that increment the sequence counter but deliver duplicated data). Default `max_sample_age_s = 0.0` (disabled). |
| B – Torque safety | `TORQUE_EXCEEDED` | `|torque| > MAX_SAFE_TORQUE_COMMAND` (immediate, no counter) |
| B – Torque safety | `TORQUE_AT_ENDSTOP` | Wheel at the end stop, torque pushing in the same direction (`endstop_max_cycles` cycles) |
| B – Torque safety | `TORQUE_VS_STALL` | High torque but no motion – pinch protection (`stall_max_cycles` cycles). Not suppressed during driver intervention. |
| C – Plausibility | `TORQUE_DIRECTION_MISMATCH` | Torque and motion direction disagree continuously (`mismatch_max_cycles` cycles). Suppressed when `takeover_detected = True` or `SOFT_ACCEL` active (PID opposing the driver is the expected closed-loop behaviour). |
| C – Plausibility | `RUNAWAY_ANGLE` | Uncontrolled angle drift against the torque (`runaway_max_cycles` cycles). Suppressed during driver intervention for the same reason as C1. |
| C – Plausibility | `STUCK_IN_FAULT` | System stays in FAULT without shutdown → `safety_request_shutdown = True` |

---

## Transitions table

| From | To | Condition | Set by |
|---|---|---|---|
| `INIT` / `IDLE` | `AUTOMATED_DRIVING` | `sim.status ≥ INIT_DONE` (PID reset, setpoint ramp from the wheel angle, see AUTOMATED_DRIVING) | `StateMachine` (level 1) |
| `AUTOMATED_DRIVING` | `DRIVER_OVERRIDE` | `flags.takeover_detected = True` OR `requested_action = TOGGLE_AUTOPILOT` | `StateMachine` (level 2 / 2.5) |
| `DRIVER_OVERRIDE` | `MANUAL_DRIVING` | `flags.takeover_detected = False` AND `override_dwell ≥ min_override_dwell_cycles` | `StateMachine` (level 2) |
| `MANUAL_DRIVING` | `RE_ENGAGING` | `requested_action = TOGGLE_AUTOPILOT` AND `manual_dwell ≥ min_manual_dwell_cycles` AND preconditions OK (sim active, `\|wheel.angle\| ≤ max_wheel_center_deviation_deg`, FULL_RANGE: `\|wheel.angle - sim.target_angle\| ≤ max_angle_error_deg`) | `StateMachine` (level 3) |
| `RE_ENGAGING` | `AUTOMATED_DRIVING` | `re_engage_counter >= validation_cycles` AND `release_counter >= release_check_cycles` (release check only in FULL_RANGE) | `StateMachine` (level 3) |
| `RE_ENGAGING` | `MANUAL_DRIVING` | Abort condition (takeover / sim loss / angle, including the release check) | `StateMachine` (level 3) |
| any (≠ INIT/IDLE/FAULT) | `IDLE` | `sim.status < INIT_DONE` (includes CarMaker PAUSED = -8) | `StateMachine` (level 1) |
| any | `FAULT` | `flags.safety_fault = True` / emergency stop / `FATAL_ERROR` | `StateMachine` (level -1 / 0 / 1) |

**Priority order (highest first):**

1. Safety watchdog fault → `FAULT`
2. Emergency stop → `FAULT`
3. Sim `FATAL_ERROR` → `FAULT`
4. Sim status: ready / not ready → `AUTOMATED_DRIVING` / `IDLE`
5. Takeover (hard) / disengage button → `DRIVER_OVERRIDE`
6. Takeover ended → `MANUAL_DRIVING`
7. Re-engage → `RE_ENGAGING` / `AUTOMATED_DRIVING` / abort

At most **one** state change occurs per `update()` call.

---

## Re-engage flow

```
MANUAL_DRIVING
     │
     │ Toggle-Button
     ▼
  Precondition check (_check_re_engage_preconditions)
  ├─ Sim not active → Reject: SIM_NOT_READY (stays in MANUAL)
  ├─ |wheel.angle| > max_wheel_center_deviation_deg
  │                       → Reject: SDL2_WHEEL_NOT_CENTERED (all modes)
  ├─ FULL_RANGE: |wheel.angle - sim.target_angle| > max_angle_error_deg
  │                                              → Reject: ANGLE_TOO_LARGE
  ├─ NO_MOVEMENT / MINOR_MOVEMENT: angle-delta check skipped
  │                                (PID converges to the clamped set-point)
  └─ OK →
     │
     ▼
RE_ENGAGING (counter = 0, grace_counter = 0)
     │
     │ each configured control cycle:
     │   grace_counter++
     │   run _check_re_engage_abort():
     │     ├─ ALWAYS: Emergency Stop → EMERGENCY
     │     ├─ ALWAYS: Sim not active → SIM_LOST
     │     ├─ release check active (no grace): |wheel.angle - sim.target_angle|
     │     │                       > max_angle_error_deg -> ANGLE_TOO_LARGE
     │     └─ after grace period (grace_counter > grace_cycles):
     │          ├─ takeover_detected → TAKEOVER (primary intervention guard in restricted modes)
     │          └─ FULL_RANGE: |wheel.angle - sim.target_angle|
     │                          > max_angle_error_deg → ANGLE_TOO_LARGE
     │             NO_MOVEMENT / MINOR_MOVEMENT: angle-delta check skipped
     │
     ├─ abort condition met → MANUAL_DRIVING (re_engage_rejection = reason)
     │
     │   validation phase: re_engage_counter++
     │     (counter reaches validation_cycles -> release check starts,
     │      FULL_RANGE and release_check_cycles > 0 only)
     │   release check: release_counter++, steering write released
     │   re_engage_progress = (counter + release_counter)
     │                        / (validation_cycles + release_check_cycles)
     │
     └─ counter >= validation_cycles and release_counter >= release_check_cycles ->
          AUTOMATED_DRIVING (re_engage_progress = 1.0)
```

### Release check (end of RE_ENGAGING)

CarMaker reads and writes the same quantity `DM.Steer.Ang`. While the steering
DVA write is active (`MANUAL_DRIVING` and the validation phase of
`RE_ENGAGING`), the read-back `sim.target_angle` only echoes our own command.
The entry gate therefore compares the wheel with itself and cannot see the
IPGDriver demand. Without further protection the demand appears only after
`AUTOMATED_DRIVING` releases the write, and the PID then pulls the wheel
towards an angle that may be far away.

The release check closes this gap. Once `validation_cycles` have passed, the
state machine sets `StateMachine.re_engage_steering_released` and the
orchestrator stops writing the steering angle for `release_check_cycles`
cycles. During these cycles `|wheel.angle - sim.target_angle| >
max_angle_error_deg` aborts to `MANUAL_DRIVING` with `ANGLE_TOO_LARGE`, without
grace period. The check runs in `FULL_RANGE` only; restricted modes skip the
phase because their angle check is disabled. `release_check_cycles = 0`
restores the previous timing.

The vehicle receives the IPGDriver demand during the release check, so an
abort cannot prevent a short steering command on the simulator side. The
`AUTO -> MANUAL` steering blend then starts from `sim.target_angle` and returns
the simulator to the wheel angle at the configured slew cap.

The re-engage setpoint trajectory adds a second safeguard on the wheel side.
`re_engage_setpoint_max_slew_deg_s` limits how fast the shaped PID setpoint may
move, also after the trajectory's `ramp_time_s`, until it has caught up with
the live target. A late jump of the target therefore never makes the wheel
snap.

> **Safety corridor in restricted modes:** In `NO_MOVEMENT` / `MINOR_MOVEMENT` the `ANGLE_TOO_LARGE` check is disabled in both the entry gate and the abort gate. After the grace period, the take-over detector (`DYN_RESISTANCE`, `BRAKE_PEDAL`, `FULL_THROTTLE`, `TORQUE_OVERRIDE`) is the primary driver-intervention path, while the watchdog remains the fallback escalation path to `FAULT`. `TORQUE_OVERRIDE` is enabled by default (`torque_hard_threshold = 20000.0`) and is disabled only when the threshold is set to `0.0`. Tune `ThresholdDetectorConfig.max_angle_error_deg`, `max_angle_error_abs_deg`, and `max_vel_error_deg_s` conservatively. Cycle-count recommendations are stated at the 100 Hz reference rate and scaled at runtime.

### Parameters of the re-engage flow

| Parameter | Configuration | Default | Description |
|---|---|---|---|
| `validation_cycles` | `ReEngageConfig` | 20 | Number of cycles (200 ms at the 100 Hz reference rate) |
| `max_angle_error_deg` | `ReEngageConfig` | 45.0 | Maximum `\|wheel.angle - sim.target_angle\|` for re-engage entry and abort (FULL_RANGE only) |
| `max_wheel_center_deviation_deg` | `ReEngageConfig` | 45.0 | Maximum `\|wheel.angle\|` from centre (0°) for re-engage entry (all modes, entry gate only) |
| `grace_cycles` | `ReEngageConfig` | 100 | Cycles after entry without takeover/angle checks (1 s at reference rate) |
| `release_check_cycles` | `ReEngageConfig` | 20 | Cycles at the end of `RE_ENGAGING` with the steering write released and the angle check active without grace (200 ms at the reference rate, FULL_RANGE only, `0` = disabled) |
| `re_engage_setpoint_ramp_time_s` | `BlendingConfig` | 1.2 | Duration in s of the smoothstep from the hand-over angle to the live target (`0.0` disables the trajectory and its slew cap) |
| `re_engage_setpoint_max_slew_deg_s` | `BlendingConfig` | 60.0 | Maximum rate in deg/s of the shaped re-engage setpoint (`0.0` = no cap). A 45 deg hand-over within 1.2 s peaks at about 56 deg/s and is not affected. |
| `min_override_dwell_cycles` | `StateDwellConfig` | 0 | Minimum hold time of `DRIVER_OVERRIDE` before falling back to `MANUAL_DRIVING` (mode-flutter suppression). Restricted modes (`NO_MOVEMENT` / `MINOR_MOVEMENT`) should set at least `20` reference cycles (200 ms). |
| `min_manual_dwell_cycles` | `StateDwellConfig` | 0 | Minimum hold time of `MANUAL_DRIVING` before a `TOGGLE_AUTOPILOT` press is accepted. Toggle presses arriving earlier are rejected with `MIN_DWELL_NOT_REACHED`; restricted modes (`NO_MOVEMENT` / `MINOR_MOVEMENT`) should set at least `20` reference cycles (200 ms). |
| `enabled`, `duration_ms`, `frequency_hz`, `amplitude` | `TakeoverVibrationConfig` | `True`, 700, 12.0, 5000 | SDL2 sine vibration cue emitted immediately on `AUTOMATED_DRIVING` → `DRIVER_OVERRIDE`. The profile config accepts `frequency_hz` in Hz; the cue converts it to the SDL2 wrapper’s existing internal centihertz (`Hz * 100`) representation before issuing the effect. |
| `abs_angle_release_deg` | `ThresholdDetectorConfig` | 8.0 | Hysteresis on the `ABS_ANGLE` take-over channel: once latched, the channel only releases when `|angle_error|` falls below this value. `0.0` disables the hysteresis (legacy single-threshold behaviour). |

### Behaviour during RE_ENGAGING

1. **Grace period** (`grace_cycles` cycles): `context.flags.takeover_suppressed_by_grace` is set so downstream consumers know the take-over signal is intentionally being ignored. The take-over flag itself is **not** mutated; the original detector output stays observable in the telemetry. The PID controller builds up torque and pulls the steering wheel towards the setpoint angle.
2. **Validation phase**: from cycle `grace_cycles+1` up to `validation_cycles` – normal monitoring is active. `re_engage_progress` rises linearly from 0.0 to 1.0 across the validation phase and the release check.
3. **Release check** (`FULL_RANGE`, `release_check_cycles > 0`): the steering write is released for `release_check_cycles` cycles and the angle check runs against the real simulator target without grace period (see "Release check" above).
4. **Success**: after `validation_cycles + release_check_cycles` cycles → `AUTOMATED_DRIVING`.
5. **Abort**: any abort condition sets `re_engage_rejection` and returns to `MANUAL_DRIVING`.

### SteeringBlender during RE_ENGAGING

The `SteeringBlender` detects the `MANUAL → RE_ENGAGING` transition and linearly interpolates `sim_steering_cmd` from `wheel.angle` to `sim.effective_target_angle` over `steering_blend_time_s`. This effective target is the mode-clamped set-point the PID is actually regulating to, and prevents a steering jolt during handback.

For the reverse direction (`AUTO → MANUAL`) the blender starts the interpolation at `sim.effective_target_angle` – i.e. the (mode-clamped) angle the PID was actually regulating to, not the raw simulator angle. In restricted modes (`NO_MOVEMENT` / `MINOR_MOVEMENT`) raw and effective target can diverge widely; using the effective value is essential to avoid a subjective steering jolt in the vehicle model.

---

## Button semantics

| Action | State | Result |
|---|---|---|
| `TOGGLE_AUTOPILOT` | `MANUAL_DRIVING` | Starts re-engage (when conditions are OK) |
| `TOGGLE_AUTOPILOT` | `AUTOMATED_DRIVING` | Starts disengage → `DRIVER_OVERRIDE` |
| `TOGGLE_AUTOPILOT` | all others | Ignored |
| `EMERGENCY_STOP` | any | Immediately → `FAULT` |

The `ButtonHandler` only detects **rising edges** (button-down events). A held button does not retrigger the action.

---

## Debugging notes

### Telemetry columns (`telemetry.csv`)

All relevant flags live in `context.flags` and are logged every cycle in the telemetry CSV. Newer columns are grouped by prefix and emitted in alphabetical order within their group (`dbg_*`, `wd_*`, `blend_*`, `to_*`).

| Field | Meaning |
|---|---|
| `system_state` | Current system state (string) |
| `takeover_detected` | True if a hard takeover is active |
| `takeover_level` | `NONE` / `SOFT_ACCEL` / `HARD` |
| `takeover_reason` | `ABS_ANGLE`, `DYN_RESISTANCE`, `BRAKE_PEDAL`, `FULL_THROTTLE`, `TORQUE_OVERRIDE`, `SOFT_ACCEL` |
| `takeover_suppressed_by_grace` | True while the RE_ENGAGING grace period is suppressing take-over reactions |
| `takeover_flag` | Public 0/1 marker the take-over is currently latched |
| `re_engage_progress` | 0.0–1.0 (validation progress) |
| `re_engage_rejection` | Last rejection reason: `NONE`, `SIM_NOT_READY`, `ANGLE_TOO_LARGE`, `SDL2_WHEEL_NOT_CENTERED`, `MIN_DWELL_NOT_REACHED`, `EMERGENCY`, `SIM_LOST`, `TAKEOVER` |
| `safety_fault` | True if the watchdog has triggered |
| `safety_reason` | Which fault category from the `SafetyFault` enum |
| `dt`, `dt_raw`, `dt_clamped` | Plausibilised and raw per-cycle timing (H8). `dt_clamped == 1` means `dt_raw` was outside the configured factors and `dt` fell back to the nominal period. |
| `target_loop_hz` | Configured loop rate used to interpret timing and reference-cycle thresholds in this run |
| `loop_deadline_misses`, `loop_miss_rate_pct` | Cumulative loop-timing health |
| `sim_age_ms` | Age of the most recent simulator sample at the start of the cycle, in milliseconds. Always present; `plot_loop_health.py` falls back to a `sim_update_seq × dt` approximation for legacy runs that pre-date this column. |
| `sim_cmd_queue_age_ms` | Time in milliseconds between a DVA command being enqueued and the control-loop cycle reading it. Measures internal command-queue latency. Always present in new runs; for in-process simulators it is typically `0.0`, and it is only meaningful/non-zero when the CarMaker adapter is active. |
| `sim_snapshot_age_at_cmd_ms` | Age of the simulator snapshot at the moment `_apply_dva_commands` completes, in milliseconds. Captures how stale the data is at the point of command dispatch. Always present in new runs; for in-process simulators it is typically `0.0`, and it is only meaningful/non-zero when the CarMaker adapter is active. |
| `wd_*` | Per-check watchdog counters and latched fault flags |
| `blend_*` | Torque- and steering-blender state (`blend_alpha`, `blend_active`, `blend_kind`, …) |
| `to_*` | Take-over detector internal counters and per-channel latches (incl. ABS_ANGLE hysteresis state) |
| `dbg_*` | Per-algorithm debug terms (PID p/i/d/ff, ScheduledFeel centring/damping/friction/lateral, etc.) |

### Discrete event log (`events.csv`)

Edge-only event stream written in parallel with the high-rate CSV by `infrastructure/telemetry/event_logger.py`. Each row carries `time`, `frame`, `kind`, `details`. Currently emitted kinds:

| Kind | When |
|---|---|
| `state_change` | Any `system_state` transition (details = new state) |
| `takeover_start` / `takeover_end` | Rising / falling edge of `takeover_detected` (details = reason or last reason) |
| `re_engage_start` | Entering `RE_ENGAGING` (details = origin state) |
| `re_engage_rejection` | Each rejected re-engage episode: either a blocked `TOGGLE_AUTOPILOT` press in `MANUAL_DRIVING` or an in-flight `RE_ENGAGING` abort. Repeated button-press rejections with the same latched enum still emit once per attempt. Details = rejection enum value. |
| `safety_fault` | Rising edge of `safety_fault` (details = `SafetyFault` value) |

### Per-run artefact directory

`RunManager` allocates `runs/<YYYYmmdd_HHMMSS>__<wheel>_<sim>/` per session and populates it with:

| File | Producer | Notes |
|---|---|---|
| `run_metadata.json` | `RunManager` (run-dir allocation) | Schema versions and RAM-only final-flush policy |
| `profile.json` | `RunManager` (start) | Snapshot of the active `RunProfile` |
| `telemetry.csv` | `DataLogger.save_to_csv` (shutdown) | Read-only after shutdown (L2) |
| `events.csv` | `EventLogger.save_to_csv` (shutdown) | Read-only after shutdown (L2) |
| `app.log` | `infrastructure/logging_setup.py` | Mirrors the stderr stream handler |
| `kpis.json` | `python -m tools.analysis.compute_kpis <run_dir>` | Optional, post-hoc |
| `plots/*.png` | `python -m tools.plots.plot_run <run_dir> all` | Optional, post-hoc |

---

## Valid State × Mode Combinations

The `SteeringTargetMode` is a profile-level constant that applies for the entire session. The matrix below shows how each `SystemState` behaves under each mode.

| State \\ Mode | `FULL_RANGE` | `NO_MOVEMENT` | `MINOR_MOVEMENT` | Notes |
|---|---|---|---|---|
| `INIT` / `IDLE` | ✅ | ✅ | ✅ | No actuators active; mode irrelevant. |
| `AUTOMATED_DRIVING` | ✅ Standard | ✅ Wheel held at 0° | ✅ Wheel held at ±limit | PID active in every mode. |
| `DRIVER_OVERRIDE` | ✅ | ✅ | ✅ | Steering-feel model active; mode only influences the previous AUTO set-point (via SteeringBlender start angle). |
| `MANUAL_DRIVING` | ✅ | ✅ | ✅ | Mode becomes relevant again at the next re-engage attempt. |
| `RE_ENGAGING` | ✅ Angle-check active, release check | ⚠️ No angle-delta check, TAKEOVER only | ⚠️ No angle-delta check, TAKEOVER only | In restricted modes subject protection relies solely on `ThresholdDetectorConfig` and the release check is skipped. Center-proximity check (`SDL2_WHEEL_NOT_CENTERED`) and the setpoint slew cap are always active. |
| `FAULT` | ✅ | ✅ | ✅ | Torque forced to 0; mode irrelevant. |

**Legend:** ✅ = recommended, ⚠️ = supported with increased tuning responsibility, ❌ = not tested.

**Risk notes:**

- ⚠️ `RE_ENGAGING` + `NO_MOVEMENT` / `MINOR_MOVEMENT`: `ANGLE_TOO_LARGE` is disabled; `grace_cycles ≥ 20` (200 ms at the 100 Hz reference rate) and conservative `ThresholdDetectorConfig.max_angle_error_deg` / `max_angle_error_abs_deg` / `max_vel_error_deg_s` are required. `startup_grace_cycles ≥ 50` (500 ms at the reference rate) prevents spurious HARD take-over triggers right after entering `AUTOMATED_DRIVING`. Keep `torque_hard_threshold > 0` (default: 20000.0) to retain the `TORQUE_OVERRIDE` hard-takeover channel as an additional safety layer.
- ⚠️ `AUTO → MANUAL` transition in restricted modes: the `SteeringBlender` starts at `effective_target_angle`; `steering_auto_to_manual_blend_time_s` (≥ 0.3 s recommended) smooths the transition to the driver position.

A non-blocking profile validation (`validate_profile()` in `application/profile_validation.py`) emits warnings at profile build time when these companion parameters are configured too loosely.
