# ControlLoopContext Field Ownership

`core/context.py` is the shared blackboard of the configured control loop: every
component reads from it, and several mutate it. This table makes the implicit
write-ownership explicit so "who writes this field, and when?" has a
documented answer. **Rule of thumb: one writer per field.** If you need a
second writer, prefer adding a new field (or a focused result struct) over
sharing one.

The loop phases below refer to the 8-step `ControlLoop.step()`
(`application/control_loop.py`) and the orchestrator passes described in
[`orchestration_flow.md`](orchestration_flow.md).

## Top-level fields

| Field | Writer | Phase |
|---|---|---|
| `dt`, `dt_raw`, `dt_clamped` | `ControlLoop._reset_cycle` / `_update_dt` | 1 — reset |
| `wheel` (`WheelState`) | wheel input adapter via `ControlLoop._read_inputs` | 2 — read inputs |
| `pedals` (`PedalState`) | wheel/pedal input adapter | 2 — read inputs |
| `buttons` (`ButtonState`) | wheel input adapter | 2 — read inputs |
| `sim` (`SimulatorState`) | simulator adapter (snapshot fields); see below for the effective-target exception | 2 — read inputs |
| `flags` (`SystemFlags`) | multiple owners — see below | 3 — orchestrate |
| `strategy_debug` | strategies + orchestrator sub-components (`dbg_*` telemetry) | 3 — orchestrate |
| `takeover_debug` | takeover detector (`to_*` telemetry) | 3 — orchestrate |
| `watchdog_debug` | `SafetyWatchdog` (`wd_*` counters) | 6 — safety override |

All three debug dicts are cleared by `reset_flags()` at the start of every
cycle except `watchdog_debug`, which the watchdog rewrites after its check.

## `SimulatorState` exceptions

Most `sim.*` fields are owned by the simulator adapter and treated as
read-only by the domain. The two exceptions are the effective targets:

| Field | Writers | Order |
|---|---|---|
| `sim.effective_target_angle` / `sim.effective_target_velocity` | 1. `SteeringTargetMapper.apply` (mode clamping) → 2. `ReEngageSetpointTrajectory.apply` (re-engage and INIT/IDLE -> AUTO entry shaping; preview + live pass) → 3. `SteeringFaultInjector` (ANGLE_OFFSET mode only) | within `SteeringOrchestrator.step()` |

These are *derived* setpoints recomputed from `sim.target_*` every cycle —
no writer carries state across cycles through them.

## `SystemFlags` fields

| Field | Writer | Notes |
|---|---|---|
| `takeover_detected`, `takeover_level`, `takeover_reason`, `takeover_suppressed_by_grace`, `soft_accel_intensity` | takeover detector; `SteeringFaultInjector` (DRIVER_OVERRIDE mode) may override afterwards | cleared by `reset()` each cycle |
| `requested_action` | `ButtonHandler` | one-shot, cleared by `reset()` |
| `system_state` | `StateMachine.update()` **only** | the single most-read field; never write it elsewhere |
| `re_engage_progress`, `re_engage_rejection` | `StateMachine` (re-engage handlers) | persists across cycles |
| `safety_fault`, `safety_reason`, `safety_request_shutdown` | `SafetyWatchdog`; `StateMachine` reads `safety_fault` to enter `FAULT` and clears it on recovery | written in phase 6, consumed next cycle |

## Guidance for new work

* Document the writer in this table when adding a field.
* New multi-value outputs should be grouped into a small dataclass (like the
  nested state objects here, or `domain/primitives/debug_snapshots.py`)
  rather than added as loose scalars.
* Debug/diagnostic values belong in the appropriate debug dict with the
  matching prefix (`dbg_*` / `to_*` / `wd_*`), which routes them into the
  telemetry CSV automatically.
