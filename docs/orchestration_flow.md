# Orchestration Flow

`SteeringOrchestrator.step()` turns the inputs of one control cycle into one
command. This document explains the order of its sub-steps and why that order
matters: a wrong order does not crash, it shifts events by one cycle and distorts
experiment data without any error message.

Read [`system_tour.md`](system_tour.md) and [`state_machine.md`](state_machine.md)
first.

## Where the step sits in the control loop

`ControlLoop.step()` in `application/control_loop.py` runs once per cycle (100 Hz
by default):

```mermaid
flowchart LR
    A[Reset flags,<br/>update dt] --> B[Read simulator<br/>and wheel]
    B --> C[SteeringOrchestrator.step]
    C --> D[Seat relay, audio,<br/>run rotation]
    D --> E[SafetyWatchdog.monitor]
    E --> F[Zero torque if<br/>safety_fault]
    F --> G[Send command to<br/>wheel and simulator]
    G --> H[Log telemetry<br/>and events]
```

The watchdog runs after the orchestrator. It can remove the torque in the same
cycle, but the state machine sees the fault only in the next cycle.

## One step in detail

| Pass | Call | Purpose |
|---|---|---|
| 1 Preview | `target_mapper.apply()` | Raw simulator target -> effective target (`SteeringTargetMode`) |
| | save the effective target | Needed for the restore below |
| | `re_engage_trajectory.apply(preview_only=True)` | Shape the target for the *current* state |
| 2 Perceive | `takeover_detector.evaluate()` | Compare the wheel with the shaped target |
| | `button_handler.evaluate()` | Button press -> `requested_action` |
| | `fault_injector.apply_before_state_machine()` | Pre-hook |
| | `state_machine.update()` | May change `flags.system_state` |
| | restore the effective target | Undo the preview |
| 3 Reapply | `re_engage_trajectory.apply()` | Shape the target for the *new* state and advance its time |
| Command | `fault_injector.apply_after_state_machine()` | Post-hook |
| | `_select_command()` | Run the strategy of the new state |
| | `_finalise_command()` | Pedals, gear, blending, vibration |

The *effective target* (`sim.effective_target_angle`, `sim.effective_target_velocity`)
is what the PID and the takeover detector work with.

## Why three passes?

**The detector must see the shaped target.** After a re-engage the PID target moves
along an S-curve from the wheel angle to the real target. This ramp runs through
`RE_ENGAGING` and continues in `AUTOMATED_DRIVING`. Compared with the unshaped
target, the wheel would appear to be far off, and the detector could report a
takeover that the driver did not make. So pass 1 shapes the target before the
detector runs.

**The command must match the new state.** Pass 2 can change the state. The target
shaped for the old state is then wrong, so it is restored and shaped again in
pass 3. The strategy reacts to a transition in the same cycle.

**The preview must not change anything.** Both passes call
`ReEngageSetpointTrajectory.apply()`. With `preview_only=True` it only writes the
effective target and leaves its own state (`_elapsed_s`, `_active`, `_last_state`)
untouched. Otherwise the ramp would run at double speed. The rate limit of the ramp
(`re_engage_setpoint_max_slew_deg_s`) also reads its last value in the preview but does
not update it.
`tests/domain/test_orchestration_flow.py` checks this.

With `re_engage_setpoint_ramp_time_s = 0.0` the trajectory is disabled and passes 1
and 3 leave the mapped target unchanged. The default is 1.2 s.

## Steering command during the release check

In `RE_ENGAGING` the platform sends the effective target as steering angle to the
simulator. During the [release check](state_machine.md#release-check) at the end of this
state it sends no steering command. `_get_raw_strategy_command()` reads
`StateMachine.re_engage_steering_released` for this. The state machine sets the value in
pass 2, so the command always matches the phase chosen in the same cycle.

## Fault-injection hooks

`SteeringFaultInjector` can inject a deliberate fault for an experiment, see
[`safety.md`](safety.md#controlled-steering-fault-injection). Its mode decides which
hook does the work:

| Mode | Hook | Why there |
|---|---|---|
| `DRIVER_OVERRIDE` | `apply_before_state_machine()` | Sets `takeover_detected`, `takeover_level` and `takeover_reason`. The state machine must react in the same cycle, so the hook runs after the detector and before the state machine. |
| `ANGLE_OFFSET` | `apply_after_state_machine()` | Rewrites the effective target. It must not influence the transition decision, but the strategy has to see the faulty target. |
| `ALERT_ONLY` | `apply_after_state_machine()` | Changes neither flags nor target. It only marks the fault as active for warnings and telemetry. |

## Strategy reset

`_select_command()` resets a strategy before its first use after a hand-over:

- manual -> automated: the PID (clears the integrator),
- automated -> manual: the steering feel (clears the slew limiter).

There is no reset after `IDLE`. If the simulator is paused in `AUTOMATED_DRIVING` and
then continues, the PID keeps its integrator value.

## The `_finalise_command` pipeline

The order is fixed:

| Order | Component | What it does |
|---|---|---|
| 1 | `PedalRouter` | Sets the pedal commands, or the soft-accel share in `AUTOMATED_DRIVING` |
| 2 | `GearShiftController` | Turns the `RIGHT_UP` / `RIGHT_DOWN` buttons into gear-selector commands; accepts new requests only in `MANUAL_DRIVING` |
| 3 | `TorqueBlender` | Fades `constant_force` after a state change |
| 4 | `SteeringBlender` | Fades the steering angle sent to the simulator |
| 5 | `TakeoverVibrationCue` | Adds the sine effect after a takeover, next to the constant force |

Blend times and start values: [`state_machine.md`](state_machine.md#blending-and-torque-transitions).
