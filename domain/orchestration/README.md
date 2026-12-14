# domain/orchestration

Manages the system state and coordinates all algorithms at the configured loop rate.
Full state-machine reference: [`docs/state_machine.md`](../../docs/state_machine.md)

## Modules

| File | Class | Responsibility |
|---|---|---|
| `steering_orchestrator.py` | `SteeringOrchestrator` | Central orchestration – calls all other classes in the correct order |
| `state_machine.py` | `StateMachine` | Valid state transitions based on simulator status, takeover flags and button actions |
| `button_handler.py` | `ButtonHandler` | Maps physical button indices to semantic `ButtonAction` values (rising-edge detection) |
| `pedal_router.py` | `PedalRouter` | Routes pedal values and soft-accel override into `ControlCommand` |
| `torque_blender.py` | `TorqueBlender` | Linearly interpolates `constant_force` during state transitions |
| `steering_blender.py` | `SteeringBlender` | Interpolates `sim_steering_cmd` during transitions between manual and automated modes |

## Per-cycle call order (`SteeringOrchestrator.step`)

```
1. TakeoverDetector.evaluate()      – Check for driver intervention → context.flags
2. ButtonHandler.evaluate()         – Button rising edges → context.flags.requested_action
3. StateMachine.update()            – Compute state transitions → context.flags.system_state
4. _reset_strategies_on_transition  – Reset integrators on strategy switch
5. _get_raw_strategy_command()      – Compute active strategy output → ControlCommand
6. PedalRouter.apply()              – Mix in pedal values and soft-accel override
7. TorqueBlender.blend()            – Blend constant_force
8. SteeringBlender.blend()          – Blend sim_steering_cmd
```

## Strategy groups

`AUTO_STATES` and `MANUAL_STATES` in `core/enums.py` determine which strategy is active:

- `AUTO_STATES = {AUTOMATED_DRIVING, RE_ENGAGING}` → `auto_control_strategy` (PID)
- `MANUAL_STATES = {MANUAL_DRIVING, DRIVER_OVERRIDE}` → `steering_feel_strategy`
- `INIT`, `IDLE`, `FAULT` → no strategy active (FFB = 0); there is no separate PAUSED state

## Internal bundle config: `StateMachineConfig`

`StateMachineConfig` (defined in `state_machine.py` alongside its sole consumer) is the internal parameter bundle that `SteeringOrchestrator` assembles from the `RunProfile`: `OrchestratorConfig` supplies `target_mode` and `post_init_state`, while `ReEngageConfig` and `StateDwellConfig` are forwarded as-is. The type intentionally carries no defaults for `target_mode` / `post_init_state` so that the state machine cannot silently diverge from the profile. Users should therefore configure these values exclusively via `RunProfile.orchestrator` (see [`config/run_profile/README.md`](../../config/run_profile/README.md)).

## Mode-flutter protection

`StateDwellConfig` (`config/run_profile/orchestration_configs.py`) enforces minimum dwell times for `DRIVER_OVERRIDE` and `MANUAL_DRIVING`:

- The `DRIVER_OVERRIDE → MANUAL_DRIVING` transition is only permitted once `min_override_dwell_cycles` have elapsed.
- A `TOGGLE_AUTOPILOT` press in `MANUAL_DRIVING` is rejected with `re_engage_rejection = MIN_DWELL_NOT_REACHED` until `min_manual_dwell_cycles` have elapsed.

Both defaults are `0` (legacy behaviour); the values can be increased per study to suppress mode-flutter near the takeover threshold.
