# Extending Guide

This guide explains where new capabilities plug into the current runtime.

The runtime flow is:

1. `main.py` parses `--profile` / `--dump-default-profile`.
2. `config/run_profile/profile_io.py` loads or dumps the grouped `RunProfile` JSON schema.
3. `application.app_builder.build()` validates the profile and constructs the selected runtime components.
4. `application.control_loop.ControlLoop` runs at `SystemConfig.LOOP_HZ` and calls the orchestrator, safety layer, adapters, logging, and optional displays.

The repository is best understood as a set of layered extension points rather than a single adapter pattern:

- **Profile and schema layer** – `config/run_profile/`
- **Factory wiring** – `application/component_factories.py` and `application/app_builder.py`
- **Domain orchestration** – `domain/orchestration/`
- **Infrastructure adapters** – `infrastructure/hardware/` and `infrastructure/simulator/`
- **Optional output/tooling** – live displays in `application/` and offline tools in `tools/`

For a codebase walkthrough, see [`docs/system_tour.md`](./system_tour.md). For parameter details, see [`docs/algorithms.md`](./algorithms.md) and [`config/run_profile/README.md`](../config/run_profile/README.md).

---

## 1. Before wiring a new capability

First decide what kind of extension you are adding.

### Runtime-selectable extensions

These are chosen through `RunProfile`, usually by enum selectors in `config/run_profile/backends.py` and factory branches in `application/component_factories.py`.

- Autonomous steering controllers
- Manual steering-feel models
- Takeover detectors
- Wheel backends
- Simulator backends
- Display modes

### Internal helper layers

These are not usually end-user selectors, but they often need updates when the behavior changes.

- `domain/orchestration/steering_orchestrator.py`
- `domain/orchestration/state_machine.py`
- `application/profile_validation.py`
- `application/cluster_snapshot.py`
- `application/control_loop.py`

If a feature must be configurable by experimenters, treat it as profile/schema work as well, not only as a class-level change.

---

## 2. Profile-schema workstream for user-facing changes

Any new user-configurable feature should be wired through the current grouped profile schema.

Checklist:

1. Add or extend the relevant config dataclass in `config/run_profile/`.
2. If the feature is selectable, add or extend the enum in `config/run_profile/backends.py`.
3. Add the field to `config/run_profile/run_profile.py`.
4. If you added a *new section/field on `RunProfile`* (rather than extending an existing dataclass), add one entry for it to the `_LAYOUT` spec in `config/run_profile/profile_io.py`. Fields inside existing config dataclasses are picked up automatically — load/dump is derived from `dataclasses.fields()`.
5. Update the user-facing schema reference in `config/run_profile/README.md`.
6. Verify the new field appears correctly in `python main.py --dump-default-profile`.
7. Review `application/profile_validation.py` when the feature is safety-sensitive, mode-dependent, or has recommended parameter ranges.

Without these steps, the code may exist but still be unreachable or undocumented from the supported runtime entry points.

---

## 3. New autonomous steering controller

Use this path for a new `auto_control_strategy` implementation.

Primary ownership:

- Contract: `domain/algorithms/base.py` → `BaseControlStrategy`
- Implementation location: `domain/algorithms/steering_control/`
- Selector enum: `config/run_profile/backends.py` → `AutoControlStrategy`
- Factory: `application/component_factories.py` → `build_steering_control()`
- Runtime composition: `application/app_builder.py`

Checklist:

1. Add the new controller under `domain/algorithms/steering_control/`.
2. Implement `calculate(context) -> ControlCommand`.
3. Override `reset_state()` if the controller stores integrators, filters, or previous-cycle state.
4. Add the config dataclass and `RunProfile` field if the controller needs tuning parameters.
5. Register the selector in `AutoControlStrategy`.
6. Extend `build_steering_control()`.
7. Update `profile_io.py` and `config/run_profile/README.md` if the controller is user-selectable.
8. Add focused tests in `tests/domain/` and wiring tests in `tests/application/`.

`SteeringOrchestrator` resets the auto-control strategy when a manual-state group transitions back into an auto-state group, so `reset_state()` must leave the controller safe for re-entry.

---

## 4. New steering-feel model

Use this path for a new manual-driving strategy.

Primary ownership:

- Contract: `domain/algorithms/base.py` → `BaseControlStrategy`
- Implementation location: `domain/algorithms/steering_feel/`
- Selector enum: `config/run_profile/backends.py` → `SteeringModel`
- Factory: `application/component_factories.py` → `build_steering_feel()`

Checklist:

1. Add the model under `domain/algorithms/steering_feel/`.
2. Return a `ControlCommand` that represents manual steering feel.
3. Implement `reset_state()` when the model keeps runtime state.
4. Add config, `RunProfile`, enum, factory, and profile-schema updates as needed.
5. Add domain tests for torque behavior and application wiring tests when the selector changes.

In manual states, `SteeringOrchestrator` may forward `context.wheel.angle` back to the simulator depending on `RunProfile.manual_writes`, so check the interaction with `manual_writes` when changing manual-mode behavior.

---

## 5. New takeover detector

Use this path for a new `takeover_strategy` implementation.

Primary ownership:

- Contract: `domain/algorithms/base.py` → `BaseTakeoverDetector`
- Implementation location: `domain/algorithms/takeover_detection/`
- Selector enum: `config/run_profile/backends.py` → `TakeoverStrategy`
- Factory: `application/component_factories.py` → `build_takeover_model()`

Checklist:

1. Add the detector under `domain/algorithms/takeover_detection/`.
2. Implement `evaluate(context) -> None` and write the result into `context.flags`.
3. Override `reset_state()` if the detector latches or filters internal state.
4. Add config, `RunProfile`, enum, factory, and profile-schema updates as needed.
5. Review `application/profile_validation.py` when detector thresholds interact with watchdog thresholds or restricted target modes.
6. Add tests in `tests/domain/` for detection behavior and `tests/application/test_app_builder_wiring.py` when adding a new selectable detector.

Because takeover signals drive state transitions and safety behavior, detector changes should be reviewed together with `domain/orchestration/state_machine.py` and the watchdog assumptions documented in `application/profile_validation.py`.

---

## 6. New wheel backend

Use this path for a new hardware adapter.

Primary ownership:

- Contract: `infrastructure/hardware/base_wheel.py` → `BaseWheel`
- Implementation location: `infrastructure/hardware/`
- Selector enum: `config/run_profile/backends.py` → `WheelBackend`
- Factory: `application/component_factories.py` → `build_wheel()`

Checklist:

1. Add the backend under `infrastructure/hardware/`.
2. Implement `wake_up_sensors()`, `update_context()`, `apply_command()`, and `shutdown()`.
3. Populate `context.wheel`, `context.pedals`, and button-related state consistently with the current control loop.
4. Add or reuse a mockable test seam when hardware-free tests are needed.
5. Register the selector in `WheelBackend` and extend `build_wheel()`.
6. Update `RunProfile`, `profile_io.py`, and `config/run_profile/README.md` if the selector or parameters are user-facing.
7. Review `config/hardware_config.py` and `application/profile_validation.py` if the backend depends on setup-specific limits or routing.

If the backend exposes extra diagnostics, keep them compatible with the current runtime expectations such as `ffb_snapshot()`.

---

## 7. New simulator backend

Use this path for a new simulator adapter.

Primary ownership:

- Contract: `infrastructure/simulator/base_sim.py` → `BaseSimulator`
- Implementation location: `infrastructure/simulator/`
- Selector enum: `config/run_profile/backends.py` → `SimulatorBackend`
- Factory: `application/component_factories.py` → `build_simulator()`

Checklist:

1. Add the adapter under `infrastructure/simulator/`.
2. Implement `update_context()`, `apply_command()`, and `shutdown()`.
3. Write simulator state into `context.sim` using the existing field conventions from `core/context.py`.
4. Ensure `context.sim.update_seq` changes only when a fresh sample arrives.
5. If the adapter has a worker thread, forward a worker-owned sequence counter instead of incrementing on every loop cycle.
6. Register the selector in `SimulatorBackend` and extend `build_simulator()`.
7. Update profile schema and docs for new user-facing selectors or parameters.
8. Review `application/profile_validation.py` if timing, stale-data, or target-mode assumptions change.

For threaded adapters, use the current CarMaker implementation as the reference shape for locking, snapshot ownership, and stale-sample handling.

---

## 8. New display mode or cluster output change

Display work spans runtime wiring and UI payload mapping.

Primary ownership:

- Selector enum: `config/run_profile/backends.py` → `DisplayMode`
- Profile fields: `config/run_profile/run_profile.py` and `config/run_profile/profile_io.py`
- Runtime display wiring: `application/app_builder.py` → `_build_display()`
- Cluster transport/update loop: `application/cluster_display.py`
- UI payload schema: `application/cluster_snapshot.py`
- Browser consumer: `cluster_ui/js/` (payload rendering in `render.js`, one script per widget, reconnect logic in `connection.js`) and `cluster_ui/css/`, loaded by the entry points `cluster_ui/index.html` and `cluster_ui/index_mirrored.html`

Use this split:

- Change `application/app_builder.py` or `DisplayMode` when the runtime should choose a new sink or combination of sinks.
- Change `application/cluster_display.py` when the publish cadence or server lifecycle changes.
- Change `application/cluster_snapshot.py` when a new field is added to the WebSocket payload or an existing field is remapped.
- Change `cluster_ui/js/render.js` or the widget script that shows the value when the browser needs to render new payload fields. Add a field with a fallback value to `DEFAULT_SNAPSHOT` in `cluster_ui/js/config.js`.
- Both layouts share all scripts and stylesheets. The two entry points differ only by `<title>` and the body class (`layout-standard` or `layout-mirrored`), which `tests/cluster_ui/test_cluster_ui_layouts.py` enforces. A markup change, a new script or a new stylesheet therefore goes into both files.

Checklist:

1. Decide whether the change is a new display selector, a new snapshot field, or both.
2. Update `RunProfile`, `profile_io.py`, and `config/run_profile/README.md` for new display-facing config.
3. Update `_build_display()` when a new sink or composition option is required.
4. Update `ClusterSnapshotBuilder` when the UI needs new or remapped data.
5. Add or update tests in `tests/application/test_build_display.py`, `tests/application/test_cluster_display.py`, and `tests/application/test_cluster_snapshot.py`, and the static checks in `tests/cluster_ui/` for browser changes.

---

## 9. Adding a new system state

Add a new `SystemState` only when existing states cannot express the behavior. Prefer new algorithms or new orchestration helpers inside the current states when possible.

Primary ownership:

- Enum and state groups: `core/enums.py`
- Transition logic: `domain/orchestration/state_machine.py`
- Strategy selection and reset behavior: `domain/orchestration/steering_orchestrator.py`
- Transition blending: `domain/orchestration/steering_blender.py`
- Run segmentation / lifecycle side effects: `application/control_loop.py` and `application/run_segmenter.py`

### Current command flow

`SteeringOrchestrator.step()` currently applies work in this order:

1. Target mapping
2. Preview-only re-engage trajectory pass (using the current effective target)
3. Takeover detection, button handling, pre-state-machine steering fault injection, and state-machine update
4. Restore the live effective target, then apply the committed re-engage trajectory for the new state
5. Post-state-machine steering fault injection that mutates control targets when enabled
6. Strategy selection from `AUTO_STATES` / `MANUAL_STATES`
7. Post-strategy finalisation pipeline:
   - `PedalRouter`
   - `GearShiftController`
   - `TorqueBlender`
   - `SteeringBlender`
   - `TakeoverVibrationCue`

Checklist:

1. Add the enum member in `core/enums.py`.
2. Decide whether the new state belongs in `AUTO_STATES`, `MANUAL_STATES`, or neither.
3. Update `StateMachine.update()` priority handling and any rejection/abort paths.
4. Review `_get_raw_strategy_command()` and `_reset_strategies_on_transition()` in `SteeringOrchestrator`.
5. Review `SteeringBlender` for transitions that should trigger steering-angle blending.
6. Review any downstream helpers whose behavior depends on state groups or explicit state checks.
7. Review run-segmentation and telemetry expectations if the new state should count as an active driving state.

The `AUTO_STATES` / `MANUAL_STATES` grouping does more than routing: it also controls when strategies are reset and which transitions are treated as steering-mode changes.

---

## 10. Logging and observability changes

Primary ownership:

- Logging setup: `infrastructure/logging_setup.py`
- Per-cycle logging: `application/control_loop.py`
- Telemetry/event sinks: `infrastructure/telemetry/`

Guidelines:

1. Use `logging.getLogger(__name__)` in new modules.
2. Reserve `print(...)` for operator-facing console UX during startup or shutdown.
3. Do not attach handlers in feature modules; central setup owns handler configuration.
4. Use `caplog` in tests for log assertions.
5. If a feature introduces new telemetry or debug payloads, update the relevant logger/schema and add matching tests.

For plot and offline-analysis impacts, also review [`tools/README.md`](../tools/README.md).

---

## 11. Testing guidance for extension work

Prefer updating focused tests in the layer you touched.

### Common locations

- `tests/domain/` – algorithms, orchestrator helpers, state machine, blenders, steering fault injection
- `tests/application/` – app-builder wiring, CLI/profile entry points, display wiring, control-loop lifecycle, cluster snapshot/display/server
- `tests/infrastructure/` – hardware adapters (FFB, input readers, seat relay), audio, watchdog, telemetry
- `tests/config/` – profile load/dump, schema validation, and study profile consistency
- `tests/cluster_ui/` – static checks of the cluster UI (shared entry points, warning text, WebSocket reconnect logic) and the Raspberry Pi setup helper
- `tests/tools/` – offline analysis and plotting contracts when telemetry schema changes

### Typical follow-up expectations

- New profile fields: update `tests/config/test_run_profile_io.py`
- New runtime selector: update `tests/application/test_app_builder_wiring.py`
- New display behavior: update `tests/application/test_build_display.py` and cluster tests
- New state transitions: update `tests/domain/test_state_machine.py` and `tests/domain/test_steering_orchestrator.py`
- New orchestration helpers or pipeline changes: update the matching `tests/domain/` modules

When adding a user-facing config field, always cover both serialization (`profile_io.py`) and runtime wiring (`app_builder` / factories).

---

## 12. Contributor checklist

Use this as a final pass before considering an extension complete.

- [ ] New class follows the right base contract (`BaseControlStrategy`, `BaseTakeoverDetector`, `BaseWheel`, or `BaseSimulator`)
- [ ] `reset_state()` is implemented when runtime state exists
- [ ] Selector enums are updated when the feature is runtime-selectable
- [ ] `RunProfile` and grouped JSON schema are updated for user-facing config
- [ ] `application/component_factories.py` and/or `application/app_builder.py` can construct the feature
- [ ] `application/profile_validation.py` was reviewed for safety-sensitive or mode-dependent config
- [ ] `config/run_profile/README.md` and any related docs were updated
- [ ] Focused tests were added or updated in the affected layer
- [ ] Display or tooling consumers were reviewed when payloads or telemetry changed

The goal of an extension is not only to add code, but to wire the new capability cleanly through profile selection, runtime composition, validation, tests, and contributor-facing documentation.
