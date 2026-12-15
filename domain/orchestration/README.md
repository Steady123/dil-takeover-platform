# domain/orchestration

Coordinates one control cycle: detect takeovers, update the system state, run the
active strategy and shape the final command.

- States and transitions: [`docs/state_machine.md`](../../docs/state_machine.md)
- Call order within a cycle and the reasons for it:
  [`docs/orchestration_flow.md`](../../docs/orchestration_flow.md). Read it before you
  change `SteeringOrchestrator.step()`.

## Modules

| File | Class | Responsibility |
|---|---|---|
| `steering_orchestrator.py` | `SteeringOrchestrator` | Calls all other classes in the correct order |
| `steering_target_mapper.py` | `SteeringTargetMapper` | Simulator target -> effective target, depending on `SteeringTargetMode` |
| `re_engage_setpoint_trajectory.py` | `ReEngageSetpointTrajectory` | Moves the PID target along an S-curve after a re-engage |
| `button_handler.py` | `ButtonHandler` | Button press -> `ButtonAction` |
| `steering_fault_injector.py` | `SteeringFaultInjector` | Optional fault injection for experiments |
| `state_machine.py` | `StateMachine` | State transitions; only writer of `flags.system_state` |
| `pedal_router.py` | `PedalRouter` | Pedal commands and soft accel |
| `gear_shift_controller.py` | `GearShiftController` | Shift buttons -> gear-selector command in manual driving |
| `torque_blender.py` | `TorqueBlender` | Fades `constant_force` after a state change |
| `steering_blender.py` | `SteeringBlender` | Fades the steering angle sent to the simulator between automated and manual states |
| `takeover_vibration_cue.py` | `TakeoverVibrationCue` | Short vibration after a takeover |

The takeover detector and the control strategies are in
[`domain/algorithms`](../algorithms/README.md).

## Configuration

The orchestrator is configured through the profile sections `orchestrator`,
`transitions`, `manual_writes` and `fault_injection.steering`, see
[`config/run_profile/README.md`](../../config/run_profile/README.md).
`StateMachineConfig` in `state_machine.py` is an internal bundle that
`SteeringOrchestrator` builds from these sections. Do not set it yourself.

Tests: `tests/domain/`, for example `test_state_machine.py` and
`test_orchestration_flow.py`.
