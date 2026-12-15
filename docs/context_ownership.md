# ControlLoopContext Field Ownership

`ControlLoopContext` in `core/context.py` is the shared data object of the control
loop. Every component reads from it, and several write to it. This table answers
"who writes this field, and when?".

**Rule: one writer per field.** If you need a second writer, add a new field
instead. Update this table when you add a field. The exceptions that exist today are
listed below.

The phases are the steps of one cycle in
[`orchestration_flow.md`](orchestration_flow.md#where-the-step-sits-in-the-control-loop):
*reset*, *read inputs*, *orchestrate*, *watchdog*.

## Top-level fields

| Field | Writer | Phase |
|---|---|---|
| `dt`, `dt_raw`, `dt_clamped` | `ControlLoop._update_dt` | reset |
| `wheel` (`WheelState`) | wheel adapter; exception: `torque_estimate`, see below | read inputs |
| `pedals` (`PedalState`) | wheel adapter | read inputs |
| `buttons` (`ButtonState`) | wheel adapter | read inputs |
| `sim` (`SimulatorState`) | simulator adapter; exception: `effective_target_*`, see below | read inputs |
| `flags` (`SystemFlags`) | several, see below | orchestrate, watchdog |
| `strategy_debug` | active strategy, then the fault-injector values, then `GearShiftController` | orchestrate |
| `takeover_debug` | takeover detector | orchestrate |
| `watchdog_debug` | `SafetyWatchdog` | watchdog |

`reset_flags()` empties `strategy_debug` and `takeover_debug` at the start of every
cycle. The PID and the steering-feel model **replace** the `strategy_debug`
dictionary, so anything written to it before the strategy runs is lost.

## Wheel and simulator exceptions

| Field | Writers, in order |
|---|---|
| `wheel.torque_estimate` | `TorqueEstimator`, called by the takeover detector. The detector sets it to 0.0 in cycles in which the estimator does not run (manual states, startup grace). |
| `sim.effective_target_angle`, `sim.effective_target_velocity` | 1. simulator adapter (initial value) -> 2. `SteeringTargetMapper` -> 3. `ReEngageSetpointTrajectory` (preview) -> 4. `SteeringOrchestrator.step()` (restore) -> 5. `ReEngageSetpointTrajectory` (reapply) -> 6. `SteeringFaultInjector` (`ANGLE_OFFSET` only) |

Three similar names are easy to mix up (CarMaker adapter):

| Field | Content |
|---|---|
| `sim.target_angle_raw` | Steering angle as received from CarMaker, in deg |
| `sim.target_angle` | The same value, low-pass filtered |
| `sim.effective_target_angle` | What the PID follows: after target mode, re-engage ramp and fault injection |

The mock simulator fills only the last two.

## `SystemFlags` fields

| Field | Writer | Lifetime |
|---|---|---|
| `takeover_detected`, `takeover_level`, `takeover_reason`, `soft_accel_intensity` | takeover detector; `SteeringFaultInjector` (`DRIVER_OVERRIDE` mode) can overwrite them afterwards | reset every cycle |
| `takeover_suppressed_by_grace` | `StateMachine` | reset every cycle |
| `requested_action` | `ButtonHandler` | reset every cycle |
| `system_state` | `StateMachine` **only** | kept |
| `re_engage_progress`, `re_engage_rejection` | `StateMachine` | kept |
| `safety_fault`, `safety_reason` | `SafetyWatchdog` sets them and clears them again when no check fires outside `FAULT`; `StateMachine` only reads `safety_fault` | kept; read by the state machine in the next cycle |
| `safety_request_shutdown` | `SafetyWatchdog` | kept; ends the control loop |

## Guidance for new fields

- Group several related outputs in a small dataclass, as in
  `domain/primitives/debug_snapshots.py`, instead of adding loose values.
- Debug values reach `telemetry.csv` automatically:
  - `strategy_debug["x"]` becomes the column `dbg_x`,
  - `takeover_debug["to_x"]` keeps its name, so include the prefix yourself,
  - `wd_*` columns come from `SafetyWatchdog.snapshot()`, not from `watchdog_debug`.
