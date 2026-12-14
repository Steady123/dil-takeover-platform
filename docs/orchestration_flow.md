# Orchestration Flow

This document makes two pieces of formerly-tribal knowledge explicit:

1. the **three-pass step** in `SteeringOrchestrator.step()` around the
   re-engage setpoint trajectory, and
2. the **pre/post state-machine ordering contract** of the steering fault
   injector hooks.

Both encode ordering invariants that, if broken by a refactor, do not crash —
they silently corrupt experiment timing or introduce a one-cycle setpoint lag.

## One configured-frequency step at a glance

`application/control_loop.py` calls `SteeringOrchestrator.step(context)` once
per tick. Internally the step runs:

```
step(context)
│
│  Pass 1 — PREVIEW
├─ target_mapper.apply(context)            map raw sim target -> effective target
├─ stash effective_target_angle/velocity   (live values saved)
├─ re_engage_trajectory.apply(preview_only=True)
│     shapes the effective target for the *current* state without
│     advancing trajectory time or mutating trajectory state
│
│  Pass 2 — PERCEIVE (on the shaped setpoint)
├─ _run_perception(context)
│   ├─ takeover_detector.evaluate()        sees the setpoint the driver is
│   │                                      actually being driven towards
│   ├─ button_handler.evaluate()
│   ├─ fault_injector.apply_before_state_machine()   ← pre-hook
│   └─ state_machine.update()              may change flags.system_state
│
│  RESTORE
├─ effective_target_angle/velocity := stashed live values
│
│  Pass 3 — REAPPLY (for the new state)
├─ re_engage_trajectory.apply(current_state)
│     advances trajectory time and shapes the setpoint for the state the
│     state machine just selected
│
│  Command production
├─ fault_injector.apply_after_state_machine()        ← post-hook
├─ raw_command = _select_command(current_state)      strategy per state family
└─ return _finalise_command(current_state, raw_command)
      pedal_router -> gear_shift_controller -> torque_blender
      -> steering_blender -> takeover_vibration_cue
```

## Why three passes?

**Problem A — perception must see the shaped setpoint.** During
`RE_ENGAGING`, the PID setpoint is not the raw simulator target but the
smoothstep-shaped trajectory from the driver's hand-over angle towards it. If
the takeover detector compared the wheel against the *raw* target it would
see a large artificial angle error at the start of every re-engage and
immediately re-trigger a takeover. Hence **pass 1** shapes the setpoint
*before* perception runs.

**Problem B — the command must not lag the transition by one cycle.** The
state machine in pass 2 may change the system state (e.g. `MANUAL_DRIVING ->
RE_ENGAGING`). The trajectory shaping that is correct for the *old* state is
not correct for the *new* one. Hence the stash/restore pair plus **pass 3**:
the live target is restored and the trajectory re-applied for the
post-perception state, so the strategies act on this cycle's transition.

**Why `preview_only`?** Pass 1 and pass 3 both call
`ReEngageSetpointTrajectory.apply()`. If pass 1 also advanced trajectory time
(`_elapsed_s`) or latched state (`_active`, `_last_state`), each tick would
double-step the ramp. `preview_only=True` therefore:

* does **not** advance `_elapsed_s`,
* does **not** update `_last_state` / `_active`,
* only writes `context.sim.effective_target_angle/velocity` — which the
  orchestrator restores before pass 3.

This makes the preview pass **idempotent**: previewing any number of times
must leave the trajectory state untouched and (after restore) the context
unchanged. `tests/domain/test_orchestration_flow.py` asserts this invariant.

The slew cap (`BlendingConfig.re_engage_setpoint_max_slew_deg_s`) limits each
step relative to the last setpoint of a **live** pass. The preview pass reads
that value but never updates it, so the preview stays idempotent and shows at
most one capped step.

Note: with `BlendingConfig.re_engage_setpoint_ramp_time_s = 0.0` (default
`1.2`) the trajectory, including its slew cap, is disabled entirely and all
three passes degenerate to no-ops on the effective target.

## Steering release during the re-engage release check

`_get_raw_strategy_command()` writes `sim_steering_cmd` in `RE_ENGAGING` only
while `StateMachine.re_engage_steering_released` is `False`. The flag is set
by `state_machine.update()` in pass 2, so the command released in a cycle
always matches the phase the state machine selected in that same cycle. See
`docs/state_machine.md` -> "Release check" for the reason (CarMaker reads and
writes the same `DM.Steer.Ang`).

## Fault-injection hook ordering contract

`SteeringFaultInjector` splits its work into two hooks whose placement
relative to `StateMachine.update()` is part of the experiment design:

| Hook | Mode | Position | Why |
|---|---|---|---|
| `apply_before_state_machine()` | `DRIVER_OVERRIDE` | after takeover detector, **before** state machine | It raises `flags.takeover_detected` / `takeover_reason` so the state machine reacts in the *same* cycle. Moving it after the state machine delays the injected override by one tick. |
| `apply_after_state_machine()` | `ANGLE_OFFSET` | **after** state machine, before `_select_command` | It rewrites the effective steering target for the control strategies. It must not influence transition decisions, but the strategies must see the faulted target. |

A broken reorder does not raise — it shifts injected events by one control
cycle and quietly skews study data. If you touch `_run_perception()` or
`step()`, re-read this table.

## Strategy reset on state-family transitions

`_select_command` resets the auto-control strategy when transitioning
manual→auto and the steering-feel strategy when transitioning auto→manual,
*before* asking the strategy for a command, so stale integrators never leak
across a hand-over.

## The `_finalise_command` pipeline

The post-strategy pipeline order is fixed and has been the subject of a merge
conflict before — keep it exactly as:

```
pedal_router -> gear_shift_controller -> torque_blender
   -> steering_blender -> takeover_vibration_cue
```

* pedal routing must happen first (it decides which pedal demands reach the
  simulator at all),
* gear shifting consumes the routed pedal state,
* torque, then steering blending smooth state-family transitions,
* the takeover vibration cue is additive and must modulate the final,
  already-blended FFB command.
