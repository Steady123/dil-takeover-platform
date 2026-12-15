# Extending Guide

How to add a setting, an algorithm, a backend, a display or a system state, and which steps fail without an error message when you skip them.

Read [`system_tour.md`](system_tour.md) first; it explains one control cycle. How to submit your work is described in [`CONTRIBUTING.md`](../CONTRIBUTING.md).

## 1. Find your extension point

A run is configured by a `RunProfile`. `application/app_builder.py` turns the profile into components, and `application/control_loop.py` calls them once per cycle.

| You want to add | Base class | Put it in | Selector enum in `config/run_profile/backends.py` | Construct it in |
|---|---|---|---|---|
| A profile setting | - | `config/run_profile/` | - | its consumer, see section 2 |
| An automated steering controller | `BaseControlStrategy` | `domain/algorithms/steering_control/` | `AutoControlStrategy` | `build_steering_control()` |
| A steering-feel model | `BaseControlStrategy` | `domain/algorithms/steering_feel/` | `SteeringModel` | `build_steering_feel()` |
| A takeover detector | `BaseTakeoverDetector` | `domain/algorithms/takeover_detection/` | `TakeoverStrategy` | `build_takeover_model()` |
| A wheel backend | `BaseWheel` | `infrastructure/hardware/` | `WheelBackend` | `build_wheel()` |
| A simulator backend | `BaseSimulator` | `infrastructure/simulator/` | `SimulatorBackend` | `build_simulator()` |
| A display mode | `DisplaySink` protocol | `application/` | `DisplayMode` | `_build_display()` |

The algorithm base classes are in `domain/algorithms/base.py`, `BaseWheel` in `infrastructure/hardware/base_wheel.py`, `BaseSimulator` in `infrastructure/simulator/base_sim.py`, and `DisplaySink` in `application/control_loop_runtime.py`. The `build_*` functions are in `application/component_factories.py`; `_build_display()` is in `application/app_builder.py`.

Units and signs that every extension relies on:

| Quantity | Convention |
|---|---|
| Steering angles in the context | deg. `SteeringProcessor` negates the SDL2 axis, which grows to the right, so a positive wheel angle is a turn to the left |
| Angular velocity | deg/s |
| `ffb.constant_force` | Raw force-feedback units, not Nm; `HardwareConfig.MAX_SAFE_TORQUE_COMMAND` limits them to +/-32000. A positive value must move the wheel towards a larger angle |
| `context.sim.vehicle_speed` | km/h |
| Pedals | 0.0 to 1.0 |
| `context.dt` | s; use this time step in filters and integrators |

## 2. Adding a profile setting

This is the one checklist for every new setting. The other sections refer to it.

| # | Step | If you skip it |
|---|---|---|
| 1 | Add the field with a default to its dataclass in `config/run_profile/`. Choose a default that keeps the present behavior, because stored profiles do not contain the new field. | Existing profiles change their behavior |
| 2 | Give the default the right type. The JSON loader checks a value against the type of the default. | See the first table below |
| 3 | Pass the value to its consumer, see the second table below. | **Silent:** the field loads and dumps, but has no effect |
| 4 | If the field counts cycles (`*_cycles`) or is a limit per cycle, add it to `RunProfile.scaled_for_loop_hz()` in `config/run_profile/run_profile.py` and to `tests/config/test_loop_frequency_scaling.py`. Profile values refer to 100 Hz. | **Silent:** wrong duration when `SystemConfig.LOOP_HZ` is not 100 |
| 5 | Only for a new field on `RunProfile` itself: add an entry to `_LAYOUT` in `config/run_profile/profile_io.py`, and add the name to the set in `test_grouped_layout_covers_all_run_profile_fields` (`tests/config/test_run_profile_io.py`). | Without the `_LAYOUT` entry the setting cannot be loaded from JSON and is missing in the dump. The test does **not** detect this, because it compares field names and never reads `_LAYOUT` |
| 6 | Only for a new dataclass or enum: export it in `config/run_profile/__init__.py` (import and `__all__`). | `ImportError` in modules that import from `config.run_profile` |
| 7 | Check ranges and combinations in `application/profile_validation.py`. | Unsafe values are accepted |
| 8 | Document the field in [`config/run_profile/README.md`](../config/run_profile/README.md); algorithm parameters also in [`algorithms.md`](algorithms.md). | Nobody finds the setting |
| 9 | Add tests: load a value that differs from the default, build the session with `build(profile)`, and check that the component received the value. | Steps 3 and 5 stay unchecked |
| 10 | Run `python main.py --dump-default-profile` and find the new field in the output. | Same |

New enum members and new fields inside an existing dataclass need no change in `profile_io.py`. The loader derives both automatically.

**Step 2: what the loader accepts**

| Default | Accepted JSON |
|---|---|
| `0.5`, `0.0` | any number, converted to `float` |
| `0`, `10` | integers only; `0.5` is rejected. Write `0.0` if you mean a float |
| `True`, `"text"`, an enum member | the same type; an enum by its string value |
| `None`, a list | **anything, unchecked.** Validate the value in `profile_validation.py` |

**Step 3: how values reach their consumer**

| Dataclass or field | Path to the consumer |
|---|---|
| `PIDConfig`, `ScheduledSteeringFeelConfig`, `ReEngageConfig`, `StateDwellConfig`, `TakeoverVibrationConfig`, `WatchdogConfig`, `SteeringFaultInjectionConfig`, `AudioCuesConfig` | The component receives the whole object. Read the new field there |
| `ThresholdDetectorConfig` | Unpacked with `asdict()`. `ThresholdTakeoverModel` needs a field with the same name, otherwise building fails with a `TypeError` |
| `MockSimConfig`, `CarMakerAdapterConfig` | Field by field in `build_simulator()`. Add the argument there |
| `BlendingConfig`, `ManualWriteConfig`, `OrchestratorConfig` | Field by field in `SteeringOrchestrator.__init__()`. Add the argument there |
| `cluster_host`, `cluster_port` | Field by field in `_build_display()` |

`build()` gives the components a copy of the profile with scaled cycle counts (`runtime_profile`). `SessionComponents.profile` keeps the 100 Hz values, so do not read cycle counts from it.

**Renaming or removing a field** breaks every stored profile that contains it, because the loader rejects unknown fields and does not convert old ones. Raise `PROFILE_SCHEMA_VERSION` in `profile_io.py` and update the profiles in `examples/`. The profiles in `studies/` document a finished study and have to stay loadable and unchanged, so prefer adding a field.

## 3. New autonomous steering controller

Contract: `calculate(context) -> ControlCommand`, called once per cycle in `AUTOMATED_DRIVING` and `RE_ENGAGING`.

- Follow `context.sim.effective_target_angle`, not `target_angle`. Target mode, re-engage ramp and fault injection act on the effective target.
- Only `ffb` is yours. The orchestrator and the pedal router overwrite `sim_steering_cmd`, `sim_accel_override`, `sim_accel_cmd` and `sim_brake_cmd` in every cycle, without a message.
- `calculate()` runs only while `context.sim.is_active` is true. Otherwise the orchestrator sends zero force.
- `reset_state()` is called when the state changes directly from a manual to an automated state. It is not called on a way through `IDLE` or `FAULT`, so the controller has to cope with old integrator or filter values there.
- `TorqueBlender` ramps `constant_force` after each state change (`blending.torque_blend_time_s`). Do not add a second ramp for state changes.
- Put debug values into `context.strategy_debug`. Each key becomes a `dbg_<key>` column in `telemetry.csv`.

Steps: controller class, config dataclass and `RunProfile` field (section 2), enum member, branch in `build_steering_control()`, export in the package `__init__.py`, tests. Section 4 shows all of them.

## 4. Worked example: a proportional controller

The example adds `P_CONTROLLER`, the smallest useful controller for automated driving. It is not part of the repository; follow it on a branch to learn the wiring.

**1. Parameters.** Append to `config/run_profile/algorithm_configs.py`:

```python
@dataclass
class PAngleConfig:
    """Parameters for :class:`PAngleController`."""
    kp: float = 3000.0                  # force-feedback units per deg
    max_output_torque: float = 12000.0  # force-feedback units
```

**2. Controller.** Create `domain/algorithms/steering_control/p_angle_controller.py`:

```python
"""Proportional steering-angle controller."""

from dataclasses import dataclass

from config.run_profile.algorithm_configs import PAngleConfig
from core.context import ControlLoopContext
from core.results import ControlCommand, FFBCommand
from domain.algorithms.base import BaseControlStrategy


@dataclass
class PAngleController(BaseControlStrategy):
    """Turn the steering-angle error (deg) into a clamped wheel force."""

    cfg: PAngleConfig

    def calculate(self, context: ControlLoopContext) -> ControlCommand:
        """Run one cycle and return the force command."""
        error_deg = context.sim.effective_target_angle - context.wheel.angle
        limit = self.cfg.max_output_torque
        force = max(-limit, min(limit, self.cfg.kp * error_deg))
        context.strategy_debug.update({"error_angle": error_deg, "p_term": force})
        return ControlCommand(ffb=FFBCommand(constant_force=force))
```

The controller stores nothing between cycles, so it needs no `reset_state()`.

**3. Exports.** Change `domain/algorithms/steering_control/__init__.py` to:

```python
"""Autonomous steering control: angle tracking."""
from domain.algorithms.steering_control.p_angle_controller import PAngleController
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController

__all__ = ["PAngleController", "PidAngleController"]
```

In `config/run_profile/__init__.py`, add `PAngleConfig` to the import from `algorithm_configs` and to `__all__`.

**4. Selector.** Add a member in `config/run_profile/backends.py`:

```python
class AutoControlStrategy(Enum):
    """Steering-angle control algorithm."""
    PID_CONTROLLER = "PID_CONTROLLER"
    P_CONTROLLER = "P_CONTROLLER"
```

**5. Profile field.** In `config/run_profile/run_profile.py`, import `PAngleConfig` and add below `pid`:

```python
    p_angle: PAngleConfig = field(default_factory=PAngleConfig)
```

**6. JSON layout.** Extend one line of `_LAYOUT` in `config/run_profile/profile_io.py`:

```python
        "auto_control": {"strategy": "auto_control_strategy", "pid": "pid", "p_angle": "p_angle"},
```

**7. Factory.** In `build_steering_control()` in `application/component_factories.py`, add above the final `raise`:

```python
    if profile.auto_control_strategy == AutoControlStrategy.P_CONTROLLER:
        from domain.algorithms.steering_control.p_angle_controller import PAngleController

        return PAngleController(cfg=profile.p_angle)
```

**8. Tests.** Add `"p_angle"` to the set in `test_grouped_layout_covers_all_run_profile_fields`. Create `tests/domain/test_p_angle_controller.py`:

```python
from config.run_profile import PAngleConfig
from core.context import ControlLoopContext
from domain.algorithms.steering_control import PAngleController


def test_force_follows_error_sign_and_is_clamped() -> None:
    controller = PAngleController(cfg=PAngleConfig(kp=100.0, max_output_torque=500.0))
    context = ControlLoopContext()

    context.sim.effective_target_angle = 2.0
    assert controller.calculate(context).ffb.constant_force == 200.0

    context.sim.effective_target_angle = -90.0
    assert controller.calculate(context).ffb.constant_force == -500.0
```

Create `tests/application/test_p_angle_wiring.py`. This one test covers the enum, the layout and the factory:

```python
from application.app_builder import build
from config.run_profile import profile_from_mapping
from domain.algorithms.steering_control import PAngleController


def test_profile_selects_and_configures_p_controller() -> None:
    profile = profile_from_mapping(
        {"algorithms": {"auto_control": {"strategy": "P_CONTROLLER", "p_angle": {"kp": 321.0}}}}
    )
    controller = build(profile).orchestrator.auto_control

    assert isinstance(controller, PAngleController)
    assert controller.cfg.kp == 321.0
```

**9. Run it on the mocks.** Save this as `p_controller.json` in the repository root, where git ignores JSON files:

```json
{"algorithms": {"auto_control": {"strategy": "P_CONTROLLER"}}}
```

Start it and stop with Ctrl+C after about ten seconds:

```bash
python main.py --profile p_controller.json
```

The state stays `AUTOMATED_DRIVING` while the mock simulator performs a lane change. Then add `"p_angle": {"kp": 300.0}` next to `"strategy"` and run it again. The wheel lags more than 10 deg behind the target, the takeover detector reads this as a driver intervention (`ABS_ANGLE`), and the state changes to `DRIVER_OVERRIDE` and then `MANUAL_DRIVING`. Controller and detector have to be tuned together.

**10. Document** the parameters (section 2, step 8).

These gains were tried on the mock wheel only. Before you run a new controller on a real wheel, read [`infrastructure/hardware/README.md`](../infrastructure/hardware/README.md) and [`safety.md`](safety.md).

## 5. New steering-feel model

Contract: the same base class as in section 3, called once per cycle in `MANUAL_DRIVING` and `DRIVER_OVERRIDE`.

- Only `ffb` is yours. The orchestrator sets `sim_steering_cmd` to the wheel angle, or to `None` when `manual_writes.manual_write_steering` is false. The pedal router sets the pedal commands.
- `reset_state()` is called when the state changes directly from an automated to a manual state.
- `TorqueBlender` does not forward `ffb.spring_deadband`, so setting it has no effect on the wheel.
- `calculate()` also runs while the simulator data is stale. Handle old values in `context.sim` safely.

Steps: model class, config dataclass and `RunProfile` field (section 2), `_LAYOUT` entry under `steering_feel`, enum member, branch in `build_steering_feel()`, export, tests.

## 6. New takeover detector

Contract: `evaluate(context) -> None`, called in every cycle and in every state, before the state machine.

| Write to `context.flags` | Effect |
|---|---|
| `takeover_detected` | `True` moves `AUTOMATED_DRIVING` to `DRIVER_OVERRIDE` |
| `takeover_level` | `TakeoverLevel.HARD` together with `takeover_detected`. `TakeoverLevel.SOFT_ACCEL` without it: automation continues and the driver adds throttle |
| `soft_accel_intensity` | 0.0 to 1.0, used with `SOFT_ACCEL` only |
| `takeover_reason` | Value string of a `TakeoverReason` member, for telemetry and events. Add new reasons to this enum in `core/enums.py` |

- The flags are cleared at the start of every cycle, so write them in every cycle.
- Report a takeover only in `AUTOMATED_DRIVING` and `RE_ENGAGING`. The state machine moves from `DRIVER_OVERRIDE` to `MANUAL_DRIVING` only when `takeover_detected` is false; a detector that keeps it true holds the system in `DRIVER_OVERRIDE`.
- The orchestrator never calls `reset_state()` on a detector. Reset counters and filters inside `evaluate()` in all other states, as `ThresholdTakeoverModel` does.
- Compare the wheel with `effective_target_angle`. The raw target would trigger during the re-engage ramp.
- The detector has to react before the watchdog reports a driver intervention as a fault. `_validate_takeover_vs_watchdog()` in `application/profile_validation.py` checks this for `ThresholdDetectorConfig` only. Add the same check for your parameters; the background is in [`safety.md`](safety.md).
- Put debug values into `context.takeover_debug`. Here the key itself must start with `to_`.

Steps: detector class, config dataclass and `RunProfile` field (section 2), `_LAYOUT` entry under `takeover`, enum member, branch in `build_takeover_model()`, export, tests for detection and for release back to `MANUAL_DRIVING`.

## 7. New wheel backend

First check whether you need one. `SDL2Wheel` is a generic SDL2 adapter. For a rig with other device or pedal indices, add an entry to `_PEDAL_SETUPS` in `config/hardware_config.py` and a matching member to `HardwareSetupConfig` in `config/run_profile/hardware_setup_config.py`.

| Method | What it has to do |
|---|---|
| `wake_up_sensors()` | Runs once before the loop. `SDL2Wheel` moves the wheel here with short force pulses. An exception aborts the start |
| `update_context(context)` | Write `wheel.angle`, `velocity`, `acceleration`, `jerk`, and fill `pedals` and `buttons` |
| `apply_command(command)` | Send `command.ffb` to the motor |
| `shutdown()` | Switch off **all** forces and release the device |
| `ffb_snapshot()` | Optional counters. Each key becomes an `ffbq_<key>` telemetry column |

- Limit the force to `HardwareConfig.MAX_SAFE_TORQUE_COMMAND` and apply `INVERT_FFB_AXIS` yourself. `FFBManager` does both for the SDL2 wheel only, and the watchdog sees the command, not the output of your driver.
- Check the sign first, with a small force: positive `constant_force` has to increase `wheel.angle`. With the wrong sign the controller pushes away from the target.
- Derive the velocity from a filtered signal (`DirtyDerivativeFilter` in `infrastructure/hardware/input/signal_processing.py`). Detector, controller and watchdog use it.
- `buttons.states` maps a button index to `True` or `False`. The indices have to match `HardwareConfig.BUTTON_MAP`, which defines the autopilot button, the emergency-stop button and the gear buttons. With other indices **the emergency-stop button does nothing**.
- Both methods that run in the loop must not block: one cycle has 10 ms at 100 Hz. Read slow devices in a separate thread.

Steps: backend class, enum member, branch in `build_wheel()`, tests with a fake driver (example: `tests/infrastructure/test_hardware_setup.py`), then the bring-up in [`infrastructure/hardware/README.md`](../infrastructure/hardware/README.md).

## 8. New simulator backend

| Method | What it has to do |
|---|---|
| `update_context(context)` | Copy the latest sample into `context.sim`. Called before the wheel is read |
| `apply_command(command)` | Send the commands. `None` in a field means that the platform does not control this channel; release it |
| `shutdown()` | Release all channels and disconnect |
| `start_simulation(delay_s)` | Optional. Called once after wheel, seat relay, audio and display are ready |
| `get_debug_info()` | Optional. The returned dictionary is printed after shutdown |

The platform needs at least these fields of `context.sim`:

| Field | Meaning |
|---|---|
| `target_angle`, `target_velocity` | Steering angle and velocity requested by the simulator, in deg and deg/s. The orchestrator derives the `effective_target_*` fields from them |
| `status` | A value of `CarMakerSimStatus` in `core/enums.py`; map the states of your simulator to it. 0 and above allows driving, -6 causes `FAULT`, and with every other negative value the system does not start driving or returns to `IDLE` |
| `is_active` | `True` only while the sample is fresh. While it is false, automated driving sends zero force and a re-engage request is rejected (`SIM_NOT_READY`) |
| `update_seq` | Has to change only when a new sample has arrived. A counter that runs with the control loop **hides a frozen simulator from the watchdog** |
| `sample_age_s` | Age of the sample in s |
| `vehicle_speed` | km/h |
| `distance_from_start_m` | m; triggers the steering-fault injection |

Optional channels (lanes, speed limit, indicators, objects) stay `None` when the simulator does not provide them. The cluster display then uses fallback values.

If reading or writing can block, use a worker thread and hand over complete snapshots. `infrastructure/simulator/carmaker/` is the reference: `carmaker_worker.py` owns the lock and the sequence counter, and `carmaker_simulator_adapter.py` copies the snapshot into the context.

Steps: adapter class, config dataclass and `RunProfile` field (section 2), `_LAYOUT` entry under `simulators`, enum member, branch in `build_simulator()`, tests for fresh, stale and missing samples.

## 9. New display mode or cluster output change

**New display mode.** Write a class with `update(context, command)` and `shutdown()`, add a `DisplayMode` member and a branch in `_build_display()`, and test it in `tests/application/test_build_display.py`. `update()` runs inside every control cycle, so limit the rate as `ClusterDisplay` does, and never block.

**New field in the cluster payload.** Three places belong together:

1. Add the field with a default to `ClusterSnapshot` in `application/cluster_snapshot.py`.
2. Fill it in `ClusterSnapshotBuilder.build()`. Without this step the browser always receives the default.
3. Render it in `cluster_ui/index.html`, and give it a value in `DEFAULT_SNAPSHOT` there.

Tests: `tests/application/test_cluster_snapshot.py`, `tests/application/test_cluster_display.py`, `tests/application/test_cluster_server.py` and `tests/cluster_ui/`. The payload is described in [`cluster_ui/README.md`](../cluster_ui/README.md).

## 10. Adding a new system state

A new state affects almost every component. First check whether an existing state with another algorithm solves the problem. The states and transitions are described in [`state_machine.md`](state_machine.md).

1. Add the member to `SystemState` in `core/enums.py`.
2. Decide whether it belongs to `AUTO_STATES`, `MANUAL_STATES` or neither. The group selects the strategy, triggers its reset, and decides which transitions blend the steering angle. A state in neither group sends zero force.
3. Add the transitions to `StateMachine` in `domain/orchestration/state_machine.py`. `_update_impl()` calls the handlers in priority order, and the first one that acts ends the evaluation for this cycle.
4. Go through the table below. These places name single states instead of using the two groups, so a new state is left out without a message.
5. Add tests to `tests/domain/test_state_machine.py` and `tests/domain/test_steering_orchestrator.py`, and update [`state_machine.md`](state_machine.md).

| File | Depends on the state name | Effect if you do not add the new state |
|---|---|---|
| `domain/algorithms/takeover_detection/threshold_takeover_model.py` | `evaluate()`: `AUTOMATED_DRIVING`, `RE_ENGAGING` | **No takeover detection** |
| `infrastructure/safety/watchdog.py` | `is_auto` in `monitor()`: `AUTOMATED_DRIVING`, `RE_ENGAGING` | **No check** for a stale simulator, a stalled wheel, the torque direction and a runaway wheel |
| `domain/orchestration/pedal_router.py` | Pedals: `MANUAL_DRIVING`, `DRIVER_OVERRIDE`; soft throttle: `AUTOMATED_DRIVING` | Pedals do not reach the simulator |
| `domain/orchestration/steering_orchestrator.py` | `_get_raw_strategy_command()`: special case for `RE_ENGAGING` | Default behavior of the state group |
| `domain/orchestration/gear_shift_controller.py` | Accepts a shift only in `MANUAL_DRIVING` | Gear buttons do nothing |
| `domain/orchestration/re_engage_setpoint_trajectory.py` | Ramp from a manual state to `RE_ENGAGING` | No ramp |
| `domain/orchestration/takeover_vibration_cue.py` | `AUTOMATED_DRIVING` to `DRIVER_OVERRIDE` | No vibration |
| `domain/orchestration/steering_fault_injector.py` | Faults only in `AUTOMATED_DRIVING`; reset in `INIT`, `IDLE` | An active fault ends |
| `application/control_loop.py` | `_is_active_system_state()`: all except `INIT`, `IDLE` | The state is logged; exclude it here if it is an idle state |
| `application/run_segmenter.py` | `_RECORDED_STATES` | A change from this state to `INIT` or `IDLE` does not close the run directory |
| `infrastructure/hardware/seat_relay_controller.py` | `INIT`, `IDLE` re-arm the seat pulse, `FAULT` aborts it | A running pulse continues |
| `infrastructure/telemetry/event_logger.py`, `infrastructure/telemetry/data_logger.py` | Start of `RE_ENGAGING`; rejections in `MANUAL_DRIVING` | Only the general `state_change` event |
| `application/console_display.py` | Text for `RE_ENGAGING`, `FAULT` | Default text |
| `application/cluster_snapshot.py`, `cluster_ui/index.html` | Lanes, lead vehicle, gear, pedal gauge, autopilot status, warning triangle | The display shows the state as not automated |
| `tools/plots/_state_colors.py`, `tools/_data_helpers.py` | Colors; inactive states | Grey fallback color, no legend entry |
| `tools/analysis/compute_kpis.py`, `tools/plots/plot_run.py` and other plotters | State names as plain strings | Samples are missing in KPIs and plots |

Search for further places before you finish:

```bash
git grep -nE "AUTOMATED_DRIVING|MANUAL_DRIVING|DRIVER_OVERRIDE|RE_ENGAGING" -- "*.py" "*.html"
```

## 11. Adding a context field or telemetry column

**Debug value of an algorithm.** It becomes a column without registration:

| Write to | Column |
|---|---|
| `context.strategy_debug["x"]` | `dbg_x` |
| `context.takeover_debug["to_x"]` | `to_x` (the prefix is part of the key) |
| return value of `SafetyWatchdog.snapshot()` | `wd_x` |
| return value of `SteeringBlender.snapshot()` | `blend_x` |
| return value of `BaseWheel.ffb_snapshot()` | `ffbq_x` |

Use `update()` on the dictionaries, because several components write to them. A cell stays empty in cycles in which nobody writes the key.

**New field in the shared context:**

1. Add it to the matching dataclass in `core/context.py`, with its unit in the name or the docstring.
2. Let exactly one component write it, and enter this component in [`context_ownership.md`](context_ownership.md).
3. If it is valid for one cycle only, clear it in `SystemFlags.reset()` and extend `tests/domain/test_context_reset.py`. Otherwise it keeps its last value.

**New fixed telemetry column.** Context fields are not logged automatically:

1. Add the column name to `infrastructure/telemetry/columns.py`.
2. Write it in the matching `_row_*()` method in `infrastructure/telemetry/data_logger.py`.
3. Raise `TELEMETRY_SCHEMA_VERSION` in `infrastructure/telemetry/run_schema.py`.
4. Describe it in [`telemetry_columns.md`](telemetry_columns.md) and add a test (example: `tests/infrastructure/test_latency_metrics.py`).

### Add a CarMaker signal

Every CarMaker quantity is one line in `infrastructure/simulator/carmaker/carmaker_channels.py`. Connection, worker thread and adapter loop over this table, so they need no change for a value that is only read.

**Read a quantity and log it** (example: the brake that the car uses, `VC.Brake`):

1. Add the field to `SimulatorState` in `core/context.py`: `vehicle_brake: float = 0.0`.
2. Add the line to `READ_CHANNELS`: `ReadChannel("vehicle_brake", "VC.Brake")`. Give `factor` if CarMaker uses another unit, `int` as the third argument for whole numbers, and `default=None` if the value can be missing. Use the same default as in step 1.
3. Add the telemetry column as described above: column name, row entry, schema version and description.
4. Add the quantity to `READ_QUANTITIES` in `tests/infrastructure/test_carmaker_channels.py`. The test states name, unit factor and default a second time; it fails while the line is missing.

A quantity that needs a rule of its own, for example "keep the last valid value", does not fit into the table. Follow `VC.SelectorCtrl` in `carmaker_connection.py`, `carmaker_worker.py` and `carmaker_simulator_adapter.py`.

**Overwrite a quantity** through DVA. Use `sim_selector_cmd` as a template:

| # | Step | If you skip it |
|---|---|---|
| 1 | Add a field to `ControlCommand` in `core/results.py`, with the default `None`. `None` means that CarMaker keeps control of the quantity. | - |
| 2 | Set the field in the domain code in every cycle in which the platform controls the quantity. | Nothing is written |
| 3 | Check `TorqueBlender.blend()` in `domain/orchestration/torque_blender.py`. It returns a new `ControlCommand` in every cycle; if it lists the fields one by one, add yours. | **Silent:** the value is lost |
| 4 | Add the line to `WRITE_CHANNELS`, with the conversion to the unit and the permitted range of CarMaker. | Step 5 has no effect |
| 5 | Pass the value on in `apply_command()` in `carmaker_simulator_adapter.py`, and add it to `send_command()` in `carmaker_worker.py`. | `TestTables` fails |
| 6 | Add the field to `ALL_CHANNELS` and the expected DVA call to `TestWritePath` in `tests/infrastructure/test_carmaker_channels.py`. | `TestTables` fails |
| 7 | Log the command as a telemetry column. | Nobody can check the written value after a run |

- `DVA_release()` releases **all** channels. When one value becomes `None`, the worker releases everything and writes the remaining channels again. A value that changes between a number and `None` in every cycle disturbs the steering as well.
- A new signal appears only in a run with CarMaker. The mock simulator does not use these tables.

## 12. Logging and observability changes

- Use `logger = logging.getLogger(__name__)`. Do not add handlers: `infrastructure/logging_setup.py` configures them and writes `app.log` into the run directory.
- Do not log in every cycle. Log when something changes, as `StateMachine` does for an unknown simulator status.
- Use `print()` only for messages to the operator, for example at startup and shutdown.

## 13. Final check

- [ ] The setting appears in `python main.py --dump-default-profile`, and a test shows that it reaches the component
- [ ] A run on the mocks with the new option works, and `telemetry.csv` shows the expected states
- [ ] Cycle counts are scaled, and units are stated
- [ ] `application/profile_validation.py` rejects unsafe values or warns about them
- [ ] Tests exist in the folder of the changed layer ([`test_organization.md`](test_organization.md))
- [ ] The documents that describe the changed behavior are updated
- [ ] Changes that reach the motor are tested on the rig, and the test is described in the pull request ([`CONTRIBUTING.md`](../CONTRIBUTING.md))
