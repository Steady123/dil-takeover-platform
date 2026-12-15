# State Machine Reference

The state machine decides who steers: the automation, the driver, or nobody.
It has seven states and runs once per control cycle.

- Code: `domain/orchestration/state_machine.py`, enums in `core/enums.py`
- Related: [`orchestration_flow.md`](orchestration_flow.md) (what happens around
  the state machine in one cycle), [`safety.md`](safety.md) (what triggers
  `FAULT`), [`handbook.md`](handbook.md#glossary) (glossary)

All cycle counts in this document are 100 Hz reference counts, so 1 cycle is
10 ms. They are scaled at runtime if `SystemConfig.LOOP_HZ` is changed.

---

## State diagram

```mermaid
stateDiagram-v2
    [*] --> INIT

    INIT --> AUTOMATED_DRIVING : simulator ready
    IDLE --> AUTOMATED_DRIVING : simulator ready

    AUTOMATED_DRIVING --> DRIVER_OVERRIDE : HARD takeover or toggle button
    DRIVER_OVERRIDE --> MANUAL_DRIVING : next cycle, or after the override dwell
    MANUAL_DRIVING --> RE_ENGAGING : toggle button and preconditions OK
    RE_ENGAGING --> AUTOMATED_DRIVING : validation and release check finished
    RE_ENGAGING --> MANUAL_DRIVING : aborted
```

Three transitions are left out of the diagram to keep it readable:

- **Any state -> `FAULT`** on a watchdog fault, the emergency-stop button or a
  simulator `FATAL_ERROR`.
- **Any driving state -> `IDLE`** when the simulator is no longer ready, for
  example stopped or paused.
- **`INIT` / `IDLE` -> `MANUAL_DRIVING`** instead of `AUTOMATED_DRIVING` when the
  profile sets `orchestrator.post_init_state` to `MANUAL_DRIVING`.

"Simulator ready" means `sim.status >= INIT_DONE` (0). CarMaker reports all other
conditions, including `PAUSED` (-8), as negative values.

## States

| State | Meaning | Active strategy | Steering sent to the simulator | Pedals sent to the simulator |
|---|---|---|---|---|
| `INIT` | Start of the program, simulator not ready yet | none, torque 0 | none | none |
| `IDLE` | Simulator stopped or paused after it was ready | none, torque 0 | none | none |
| `AUTOMATED_DRIVING` | Automation steers; the wheel follows the target angle | `auto_control_strategy` (PID) | none: the CarMaker driver model steers the vehicle (exception: an active `ANGLE_OFFSET` fault injection) | none, except the soft-accel share (see below) |
| `DRIVER_OVERRIDE` | Short transition state right after a takeover | `steering_feel_strategy` | wheel angle, start of the steering blend | driver pedals |
| `MANUAL_DRIVING` | Driver steers | `steering_feel_strategy` | wheel angle | driver pedals |
| `RE_ENGAGING` | Hand-back to the automation is being checked | `auto_control_strategy` (PID) | effective target angle; none during the [release check](#release-check) | none |
| `FAULT` | Safety shutdown; no way back without a restart | none, torque 0 (see [torque transitions](#blending-and-torque-transitions)) | none | none |

"None" means the platform releases the channel and the simulator's own driver
model controls it. A `FAULT` therefore does not brake or stop the simulated
vehicle.

`manual_writes.manual_write_steering`, `manual_write_accel` and
`manual_write_brake` can switch off the individual channels in the two manual
states. Two state groups in `core/enums.py` select the strategy:
`AUTO_STATES` = {`AUTOMATED_DRIVING`, `RE_ENGAGING`} and
`MANUAL_STATES` = {`MANUAL_DRIVING`, `DRIVER_OVERRIDE`}.

**Soft accel:** light throttle in `AUTOMATED_DRIVING` (`TakeoverLevel.SOFT_ACCEL`)
does not change the state. It only sets `sim_accel_override`.

## Transitions table

Handlers run in this order in `StateMachine._update_impl()`. The first one that
decides ends the evaluation, so there is at most **one** transition per cycle.

| Priority | From | Condition | To |
|---|---|---|---|
| 1 | any except `FAULT` | `flags.safety_fault` is set (by the watchdog in the previous cycle) | `FAULT` |
| 2 | any | emergency-stop button pressed | `FAULT` |
| 3 | any | `sim.status == FATAL_ERROR` | `FAULT` |
| 4 | `INIT`, `IDLE` | `sim.status >= INIT_DONE` | `orchestrator.post_init_state` (default `AUTOMATED_DRIVING`) |
| 5 | `AUTOMATED_DRIVING`, `DRIVER_OVERRIDE`, `MANUAL_DRIVING`, `RE_ENGAGING` | `sim.status < INIT_DONE`; unknown values count as not ready | `IDLE` |
| 6 | `AUTOMATED_DRIVING` | `flags.takeover_detected` | `DRIVER_OVERRIDE` |
| 7 | `DRIVER_OVERRIDE` | `takeover_detected` is False **and** the override dwell has elapsed | `MANUAL_DRIVING` |
| 8 | `AUTOMATED_DRIVING` | toggle button pressed | `DRIVER_OVERRIDE` |
| 9 | `MANUAL_DRIVING` | toggle button pressed and all [preconditions](#re-engage-flow) OK | `RE_ENGAGING` |
| 10 | `RE_ENGAGING` | abort condition | `MANUAL_DRIVING` |
| 11 | `RE_ENGAGING` | `validation_cycles` cycles done, in `FULL_RANGE` also `release_check_cycles` cycles | `AUTOMATED_DRIVING` |

`FAULT` is final. After `stuck_fault_max_cycles` (500, 5 s) in `FAULT` the watchdog
requests a shutdown and the control loop ends.

## Buttons

`ButtonHandler` reacts to the moment a button goes down. Holding it does not
repeat the action. The button assignment is `HardwareConfig.ACTION_MAP`.

| Button (`BUTTON_MAP`) | Action | Effect |
|---|---|---|
| `SET_SPEED` (index 21) | `TOGGLE_AUTOPILOT` | `AUTOMATED_DRIVING` -> `DRIVER_OVERRIDE`; `MANUAL_DRIVING` -> `RE_ENGAGING` if allowed; ignored in all other states |
| `WARN` (index 2) | `EMERGENCY_STOP` | `FAULT` from any state |

---

## Lifecycle of a takeover and a hand-back

This is the part that is easiest to misread, so it is shown as a timeline.
**"Default" here means the default of the config dataclasses.** Some profiles in
[`examples/`](../examples/README.md) override these values, for example
`min_override_dwell_cycles` (20 in several of them) and `hard_enter_cycles`. Check the
profile you use.

### Start of automated driving

When the simulation starts or continues after a pause, the wheel may be far from the
target. On the change from `INIT` or `IDLE` to `AUTOMATED_DRIVING`, the PID is therefore
reset and its target moves along an S-curve from the wheel angle to the simulator target.
The ramp takes

```text
max(auto_entry_setpoint_min_ramp_time_s,
    1.5 * abs(target - wheel angle) / auto_entry_setpoint_max_rate_deg_s)
```

With the defaults (1.0 s, 30 deg/s), a distance of 60 deg takes 3 s. The speed limit
applies to the ramp; a moving simulator target adds its own speed. An `ANGLE_OFFSET` fault
that is due during the ramp starts after it.

The detector startup grace (1 s) runs at the same time: in the first second, steering or
braking is not detected as a takeover.

### Takeover

| Time | What happens |
|---|---|
| -100 ms | The driver crosses a HARD threshold, for example steering more than 10 deg away from the target or braking more than 10 %. |
| 0 | The condition has held for `hard_enter_cycles` (10). `takeover_detected` becomes True and the state changes to `DRIVER_OVERRIDE` in the same cycle. The vibration cue starts (700 ms). |
| +10 ms | The state changes to `MANUAL_DRIVING`. This ends the steering blend, so the steering angle sent to the simulator jumps to the wheel angle. |
| up to about +0.3 s | The torque fades from the PID output to the steering feel. |

**`DRIVER_OVERRIDE` lasts one cycle by default, whatever the driver does.** The
takeover detector only works in `AUTO_STATES`. In the cycle after the takeover it
clears `takeover_detected`, so the state machine moves on to `MANUAL_DRIVING` even if
the brake is still pressed. Consequences:

- Only `min_override_dwell_cycles` makes `DRIVER_OVERRIDE` longer.
- The `takeover_end` event always follows one cycle after `takeover_start`. It does not
  mark the moment the driver lets go. To measure driver behaviour, use the wheel and pedal columns.
- The steering blend is cut off, see
  [Blending and torque transitions](#blending-and-torque-transitions).

### Hand-back

The toggle button is pressed in `MANUAL_DRIVING` at time 0 and the preconditions are OK.
The times apply to `FULL_RANGE`. The restricted modes have no release check: the second
row does not apply, and all later times are 0.2 s earlier.

| Window | State | Driver steering and pedals | Toggle button | Emergency stop |
|---|---|---|---|---|
| 0 to 0.2 s | `RE_ENGAGING`, validation | detected, but ignored by the state machine (`grace_cycles`) | ignored | `FAULT` |
| 0.2 to 0.4 s | `RE_ENGAGING`, release check | as above; but a wheel too far from the simulator target leads back to manual | ignored | `FAULT` |
| 0.4 to 1.4 s | `AUTOMATED_DRIVING`, detector startup grace | **not detected** (`startup_grace_cycles`) | back to manual | `FAULT` |
| from 1.4 s | `AUTOMATED_DRIVING` | detected; a takeover needs 100 ms, so the earliest one is at about 1.5 s | back to manual | `FAULT` |

During the first 1.2 s the PID target also moves from the wheel angle to the real
target along an S-curve (`re_engage_setpoint_ramp_time_s`). The ramp starts with
`RE_ENGAGING` and continues in `AUTOMATED_DRIVING`. The PID target moves by at most
60 deg/s (`re_engage_setpoint_max_slew_deg_s`), so the ramp takes longer if the real
target is far away.

So within about 1.5 s after the button press, a takeover by steering or braking is not
possible. The toggle button works from 0.4 s on.
What this means for the watchdog is described in
[`safety.md`](safety.md#known-limitations).

---

## Re-engage flow

### Preconditions (checked once, when the button is pressed)

The checks run in this order. A failed check keeps the system in
`MANUAL_DRIVING` and stores the reason in `re_engage_rejection`.

| Check | Rejection reason |
|---|---|
| at least `min_manual_dwell_cycles` in `MANUAL_DRIVING` | `MIN_DWELL_NOT_REACHED` |
| `sim.is_active` (the last simulator sample is fresh) | `SIM_NOT_READY` |
| `abs(wheel.angle) <= max_wheel_center_deviation_deg` | `SDL2_WHEEL_NOT_CENTERED` |
| `abs(wheel.angle - sim.target_angle) <= max_angle_error_deg`, `FULL_RANGE` only | `ANGLE_TOO_LARGE` |

### Two counters that run in parallel

Every cycle in `RE_ENGAGING` increments both counters:

- **Validation counter:** at `validation_cycles` the release check starts, or the state
  changes to `AUTOMATED_DRIVING` if there is none. `re_engage_progress` rises from 0.0 to
  1.0 over both parts.
- **Grace counter:** while it is `<= grace_cycles`, the takeover and angle aborts are
  skipped. If a takeover is detected meanwhile, `takeover_suppressed_by_grace` is set.

The grace period is not a phase *before* the validation. The abort checks are only
evaluated from cycle `grace_cycles + 1` on. **With the defaults (grace 100, validation
20, release check 20) there are no such cycles**, so only a lost simulator or the
release check can abort the re-engage.

| Abort condition in `RE_ENGAGING` | Reason | Evaluated |
|---|---|---|
| `sim.is_active` is False while `sim.status` is still ready (stale data) | `SIM_LOST` | always |
| `takeover_detected` | `TAKEOVER` | after the grace period |
| `abs(wheel.angle - sim.target_angle) > max_angle_error_deg`, `FULL_RANGE` only | `ANGLE_TOO_LARGE` | after the grace period, and always during the release check |

An emergency stop during `RE_ENGAGING` leads to `FAULT`, and a simulator that is no
longer ready leads to `IDLE`, because both handlers have a higher priority. The
enum value `ReEngageRejection.EMERGENCY` is therefore not reached in normal
operation.

### Release check

CarMaker uses the same quantity, `DM.Steer.Ang`, for reading and writing the steering
angle. While the platform writes it, in `MANUAL_DRIVING` and during the validation,
`sim.target_angle` only repeats the platform's own command. The angle check at the
button press therefore compares the wheel with itself. The angle that the CarMaker
driver model really wants appears only when the platform stops writing.

For this reason the platform stops writing the steering angle after the validation, for
`release_check_cycles` cycles, and stays in `RE_ENGAGING`. If
`abs(wheel.angle - sim.target_angle)` exceeds `max_angle_error_deg` in this time, the
re-engage is aborted with `ANGLE_TOO_LARGE`. The grace period does not apply.

- The check runs in `FULL_RANGE` only, because the other modes do not compare these
  angles. `release_check_cycles = 0` turns it off.
- The driver model steers the simulated vehicle during the check. An abort therefore
  cannot prevent a short steering movement of the vehicle. The steering blend then leads
  the vehicle back to the wheel angle.
- If the target jumps later, the rate limit of the PID target keeps the wheel from
  following abruptly.

### Parameters

JSON path: `transitions.re_engage` and `transitions.dwell`.

| Parameter | Dataclass | Default | Meaning |
|---|---|---|---|
| `validation_cycles` | `ReEngageConfig` | 20 | Length of the validation |
| `release_check_cycles` | `ReEngageConfig` | 20 | Length of the release check, `FULL_RANGE` only; 0 turns it off |
| `grace_cycles` | `ReEngageConfig` | 100 | Cycles in `RE_ENGAGING` without takeover and angle aborts |
| `max_angle_error_deg` | `ReEngageConfig` | 45.0 deg | Largest allowed wheel-to-target difference, `FULL_RANGE` only |
| `max_wheel_center_deviation_deg` | `ReEngageConfig` | 45.0 deg | Largest allowed wheel angle from centre, all modes, entry only |
| `min_override_dwell_cycles` | `StateDwellConfig` | 0 | Minimum length of `DRIVER_OVERRIDE` |
| `min_manual_dwell_cycles` | `StateDwellConfig` | 0 | Minimum time in `MANUAL_DRIVING` before a toggle press counts |

The detector's `startup_grace_cycles` is listed in
[`algorithms.md`](algorithms.md#3-thresholdtakeovermodel).

---

## Blending and torque transitions

Two blenders smooth the commands when the state changes. `TorqueBlender` acts on the force
at the wheel, `SteeringBlender` on the steering angle sent to the simulator.

| Transition | Torque at the wheel | Steering angle sent to the simulator |
|---|---|---|
| `AUTOMATED_DRIVING` -> `DRIVER_OVERRIDE` -> `MANUAL_DRIVING` (takeover, toggle button) | linear from the last output to the new strategy output over `torque_blend_time_s` | the blend below starts in `DRIVER_OVERRIDE`, but the change to `MANUAL_DRIVING` **cancels** it; the command then jumps to the wheel angle |
| `RE_ENGAGING` -> `MANUAL_DRIVING` (abort) | same | linear from `sim.target_angle` to the wheel angle over `steering_auto_to_manual_blend_time_s`, or longer if the slew cap requires it |
| `MANUAL_DRIVING` -> `RE_ENGAGING` | same | no blend by default (`steering_manual_to_re_engage_blend_time_s` is 0.0); the command follows the S-curve target, which starts at the wheel angle, and ends with the release check |
| `INIT` or `IDLE` -> `AUTOMATED_DRIVING` | fades in over `torque_blend_time_s`; the PID target follows the [start ramp](#start-of-automated-driving) | none |
| `RE_ENGAGING` -> `AUTOMATED_DRIVING` | same | command ends; the simulator's driver model steers the vehicle again |
| Any driving state -> `IDLE` | fades to 0 over `torque_blend_time_s` | command ends in the same cycle |
| Any -> `FAULT`, watchdog fault | **0 immediately**, in the cycle in which the fault is detected | command ends one cycle later |
| Any -> `FAULT`, emergency stop or `FATAL_ERROR` | **fades to 0** over `torque_blend_time_s` | command ends in the same cycle |

Details that matter when you read the data:

- **The steering blend after a takeover is only as long as `DRIVER_OVERRIDE`.**
  `SteeringBlender` stops a running blend at every state change that is not a change
  between automated and manual. With `min_override_dwell_cycles = 0` the blend lasts one
  cycle, with 20 it lasts 0.2 s. If the wheel and the simulated vehicle have different
  steering angles at that moment, the rest of the difference is applied as a step.
- **Start angle.** The blend from automated to manual starts at `sim.target_angle`, not at
  the effective target. This is the (low-pass filtered) angle at which the simulated
  vehicle is being steered. In the restricted target modes the wheel can be far away from
  this angle.
- **Slew cap.** The planned length of the blend is
  `max(steering_auto_to_manual_blend_time_s, abs(wheel.angle - sim.target_angle) / auto_to_manual_max_slew_deg_s)`
  seconds. A difference of 180 deg gives 3 s. The cap does not prevent the step described
  above.
- **Every state change restarts the torque blend** from the last output value, also
  `DRIVER_OVERRIDE` -> `MANUAL_DRIVING` one cycle after a takeover.

JSON path: `transitions.blending` and `transitions.takeover_vibration`.

| Parameter | Dataclass | Default | Meaning |
|---|---|---|---|
| `torque_blend_time_s` | `BlendingConfig` | 0.3 s | Torque blend on every state change |
| `steering_auto_to_manual_blend_time_s` | `BlendingConfig` | 1.0 s | Planned minimum length of the steering blend, automated -> manual |
| `auto_to_manual_max_slew_deg_s` | `BlendingConfig` | 60.0 deg/s | Slew cap for that blend; 0.0 disables the cap |
| `steering_manual_to_re_engage_blend_time_s` | `BlendingConfig` | 0.0 s | Steering blend, manual -> `RE_ENGAGING` |
| `re_engage_setpoint_ramp_time_s` | `BlendingConfig` | 1.2 s | S-curve of the PID target after a re-engage; 0.0 disables it |
| `re_engage_setpoint_max_slew_deg_s` | `BlendingConfig` | 60.0 deg/s | Rate limit of the PID target during both S-curves; 0.0 disables the limit |
| `auto_entry_setpoint_max_rate_deg_s` | `BlendingConfig` | 30.0 deg/s | Speed of the S-curve at the start of automated driving; 0.0 disables it |
| `auto_entry_setpoint_min_ramp_time_s` | `BlendingConfig` | 1.0 s | Shortest duration of that S-curve |
| `steering_blend_time_s` | `BlendingConfig` | 0.0 s | No effect: the two direction-specific times always replace it |
| `enabled` | `TakeoverVibrationConfig` | `True` | Vibration cue on `AUTOMATED_DRIVING` -> `DRIVER_OVERRIDE` |
| `duration_ms` | `TakeoverVibrationConfig` | 700 ms | Length of the cue |
| `frequency_hz` | `TakeoverVibrationConfig` | 12.0 Hz | Sine frequency |
| `amplitude` | `TakeoverVibrationConfig` | 5000 | Sine amplitude in SDL2 units (max 32767) |

---

## Valid State / Mode Combinations

`orchestrator.target_mode` is fixed for a session. The modes are explained in
[`algorithms.md`](algorithms.md#steeringtargetmode). All states work in all three
modes; the differences are:

| State | `FULL_RANGE` | `NO_MOVEMENT` | `MINOR_MOVEMENT` |
|---|---|---|---|
| `AUTOMATED_DRIVING` | wheel follows the full target angle | wheel held at 0 deg | wheel follows the target within the angle limit |
| `RE_ENGAGING` | centre check, angle check and release check | centre check only | centre check only |
| automated -> manual | wheel and vehicle angle normally agree | vehicle angle can differ a lot from the wheel angle, so the step in the steering command can be large | as `NO_MOVEMENT` |
| all others | no difference | no difference | no difference |

`NO_MOVEMENT` and `MINOR_MOVEMENT` are the *restricted modes*. `validate_profile()`
recommends minimum cycle counts for them, see
[`safety.md`](safety.md#validate_profile-checks).

---

## Debugging

Start with these fields; every column is described in
[`telemetry_columns.md`](telemetry_columns.md).

| Question | Look at |
|---|---|
| Which state, and when did it change? | `system_state`; `state_change` in `events.csv` (details `OLD->NEW`) |
| Why did a takeover happen? | `takeover_reason`; `GRACE_PERIOD` means the detector is still in its startup grace |
| Why was a re-engage refused or aborted? | `re_engage_rejection` |
| Why `FAULT`? | `safety_reason`. `NONE` in the first 5 s of a `FAULT` means emergency stop or simulator `FATAL_ERROR`; after that it changes to `STUCK_IN_FAULT` |
| Is the steering blend active? | `blend_is_blending`, `blend_alpha` |

`INIT` and `IDLE` cycles are not logged.
