# Handbook

A single-file guide to `dil-takeover-platform`. It gives a complete,
readable overview of the project after a checkout and links into the detailed
reference documents for parameter-level depth. Read it top to bottom for a full
picture, or jump to a section.

If you prefer an HTML rendering, run `python tools/build_docs_handbook.py` to
generate `docs/handbook.html` (standard library only).

Contents:

1. Project overview
2. Installation and first run
3. Example profiles
4. Architecture tour
5. State machine and orchestration
6. Safety model
7. Algorithms and tuning
8. Telemetry, KPIs, and plots
9. Cluster UI
10. Extending the project
11. Testing and validation
12. Reference links

---

## 1. Project overview

`dil-takeover-platform` is a Python steer-by-wire research platform. It
connects a Fanatec or any SDL2-compatible steering wheel to a real or simulated
driving environment and runs a deadline-paced control loop at `SystemConfig.LOOP_HZ`.

The platform is built for human-factors research and driving-simulator studies.
It keeps control algorithms, state orchestration, hardware access, simulator
adapters, safety checks, and telemetry tooling in separate layers, so an
experiment can run with physical hardware and IPG CarMaker, or with fully mocked
backends for development and CI.

Key capabilities:

- SDL2 wheel/pedal adapter plus mock wheel and mock simulator backends.
- CarMaker integration over TCP/DVA via `pycarmaker`.
- Automated steering via a PID angle controller with eight stability extensions.
- Manual steering feel via a scheduled steering-feel model.
- Driver takeover detection, manual driving, and re-engage transitions managed
  by a 7-state machine.
- A safety watchdog covering nine fault categories with automatic shutdown.
- Per-run artefact directories with telemetry, events, KPIs, and plots.

## 2. Installation and first run

Requirements: Python 3.11 and `pip`. A physical wheel and CarMaker are optional;
the mock backends need neither.

```bash
git clone https://github.com/Steady123/dil-takeover-platform.git
cd dil-takeover-platform
python3.11 -m pip install -e ".[dev,hardware,audio,plotting]"
```

On Windows, use the launcher so the editable install targets 3.11:

```bat
py -3.11 -m pip install -e ".[dev,hardware,audio,plotting]"
```

The `setup.bat` helper installs audio
support by default, create a `.venv`, fetch and patch `pycarmaker`, and run an
import check.

A hardware-free smoke run uses the mock wheel and mock simulator:

```bash
python main.py
```

Routine runtime decisions are configured with profile JSON overlays rather than
by editing `main.py`:

```bash
python main.py --dump-default-profile > my_profile.json
python main.py --profile my_profile.json
```

See [`quick_reference.md`](quick_reference.md) for the full command list and
[`system_tour.md`](system_tour.md) for a guided walkthrough.

## 3. Example profiles

Copyable sample inputs live in [`../examples/`](../examples/README.md):

| File | Wheel | Simulator | Use it for |
|---|---|---|---|
| `examples/profiles/default_mock_profile.json` | `MOCK` | `CARMAKER` | CarMaker with the software mock wheel. |
| `examples/profiles/csl_dd_carmaker_profile.json` | `SDL2` | `CARMAKER` | A physical Fanatec CSL DD wheel with CarMaker. |
| `examples/profiles/driving_simulator_hm_carmaker_profile.json` | `SDL2` | `CARMAKER` | The HM lab driving simulator with CarMaker. |
| `examples/fault_injection/steering_fault_relay_quick_test.json` | `MOCK` | `MOCK` | A hardware-free steering-fault and seat-relay demonstration. |

Copy the closest example before editing, then run it with `--profile`. The full
field reference is in [`../config/run_profile/README.md`](../config/run_profile/README.md).

## 4. Architecture tour

The repository follows a strict layered structure. Dependencies point inward
only: `infrastructure` depends on `domain`; `domain` has no hardware
dependencies.

```text
config/              Hardware constants, CarMaker quantities, run-time profile
core/                Shared blackboard (ControlLoopContext), result DTOs, enums
domain/
  algorithms/        Interchangeable strategies (PID, steering feel, takeover)
  orchestration/     State machine, router, blenders, button/pedal handling
infrastructure/
  hardware/          SDL2 wheel adapter, FFB manager, mock wheel
  simulator/         CarMaker adapter (TCP worker thread), mock simulator
  safety/            Safety watchdog
  telemetry/         Run directories, RAM-buffered CSV logging
application/         Control loop, app builder (composition root), displays
tools/               Offline analysis scripts, hardware discovery
tests/               pytest suite (hardware-free)
main.py              Entry point
```

`main.py` builds all components from a `RunProfile` dataclass via
`application.app_builder.build()` and hands them to `ControlLoop.run()`. Each
control cycle follows the fixed order: reset flags, read, orchestrate, watchdog,
fault override, actuate, log. See [`system_tour.md`](system_tour.md) and
[`context_ownership.md`](context_ownership.md).

## 5. State machine and orchestration

The system runs as a 7-state machine:

| State | Description |
|---|---|
| `INIT` | Waiting for the simulator to become ready. |
| `IDLE` | Simulator stopped; waiting for a fresh `INIT_DONE`. |
| `AUTOMATED_DRIVING` | PID follows the CarMaker target angle; FFB provides resistance. |
| `DRIVER_OVERRIDE` | Driver has taken over; steering feel active; torque blends out. |
| `MANUAL_DRIVING` | Full manual control; wheel angle written back to the simulator. |
| `RE_ENGAGING` | Validation phase before returning to automated driving. |
| `FAULT` | Safety fault; torque forced to zero; auto-shutdown after timeout. |

`SteeringOrchestrator.step()` runs as three passes per cycle and finishes every
command through a fixed `_finalise_command` pipeline. The full transition table,
re-engage flow, and pass ordering are in [`state_machine.md`](state_machine.md)
and [`orchestration_flow.md`](orchestration_flow.md).

## 6. Safety model

Three safety layers run every cycle:

| Layer | Effect |
|---|---|
| `ThresholdTakeoverModel` | Driver intervention -> `DRIVER_OVERRIDE`. |
| `SafetyWatchdog` | System faults -> `FAULT`. |
| `EMERGENCY_STOP` button | Immediate `FAULT`. |

The watchdog monitors nine fault categories: loop overrun, stale simulator,
sensor invalid, torque exceeded, endstop, stall/entrapment, torque direction
mismatch, runaway angle, and stuck-in-fault. A key invariant is that driver
takeover latches before watchdog plausibility checks escalate normal driver
intervention to `FAULT`.

The platform also supports controlled steering-fault injection with an optional
seat-relay vibration cue and a warning-triangle overlay. The full safety
reference, including the fault-injection contract, is in
[`safety.md`](safety.md).

## 7. Algorithms and tuning

- Autonomous steering uses `PidAngleController` with eight extensions
  (conditional integration, anti-windup, velocity feedforward, friction
  feedforward, derivative-on-measurement, D-fade, rate limiter, zero-cross
  reset).
- Manual steering feel uses `ScheduledSteeringFeelModel`: speed-scheduled
  centering, Stribeck friction, soft saturation, and a slew-rate limiter.
- Takeover detection uses `ThresholdTakeoverModel` with steering-resistance and
  pedal thresholds at soft and hard levels.

Parameter-level detail, formulas, and tuning guidance are in
[`algorithms.md`](algorithms.md). The grouped profile schema that exposes these
parameters is documented in
[`../config/run_profile/README.md`](../config/run_profile/README.md).

## 8. Telemetry, KPIs, and plots

Each completed run writes `runs/<YYYYmmdd_HHMMSS>__<wheel>_<sim>/` containing
`telemetry.csv`, `events.csv`, `kpis.json`, `profile.json`, `run_metadata.json`,
`app.log`, and optional `plots/*.png`.

```bash
python -m tools.analysis.compute_kpis runs/<run-dir>/
python tools/plots/plot_general_view.py runs/<run-dir>/ --out general_view.png
python -m tools.plots.plot_run runs/<run-dir>/ all
```

Column meanings are in [`telemetry_columns.md`](telemetry_columns.md), KPI
definitions in [`kpis.md`](kpis.md), and the full plot catalogue in
[`../tools/README.md`](../tools/README.md).

## 9. Cluster UI

`cluster_ui/` provides an instrument-cluster web display fed over WebSocket. It
can run on the same Windows machine as the simulator or on a separate Raspberry
Pi display client. Setup, network configuration, and the signal status table are
in [`../cluster_ui/README.md`](../cluster_ui/README.md).

The page needs no build step. `index.html` (speed gauge left) and
`index_mirrored.html` (pedal gauge left) are thin entry points that differ
only by their title and a body class. Both load the same stylesheets from
`cluster_ui/css/` and the same classic scripts from `cluster_ui/js/`, one per
concern (configuration, gauges, scene, warning overlay, payload rendering,
connection), so the page also works when opened directly from disk.

The page reconnects on its own after a restart of `main.py`: a connection
attempt that does not open within 3 s is replaced, a silent connection is
dropped after 6 s, and after 30 s without data the page reloads itself. The
server publishes an idle snapshot from the moment it starts, so a browser that
connects during startup receives data and heartbeats at once. Details are in
the "Connection recovery" section of the cluster README.

## 10. Extending the project

Common extension points:

- Autonomous steering controllers: `domain/algorithms/steering_control/`.
- Manual steering-feel models: `domain/algorithms/steering_feel/`.
- Takeover detectors: `domain/algorithms/takeover_detection/`.
- Wheel hardware adapters: `infrastructure/hardware/`.
- Simulator adapters: `infrastructure/simulator/`.

New runtime-selectable types are registered in
`config/run_profile/backends.py` and `application/component_factories.py`. The
step-by-step guides, including the profile-schema workstream and contributor
checklist, are in [`extending.md`](extending.md).

## 11. Testing and validation

The hardware-free test suite and the lint/documentation gate:

```bash
pytest
ruff check .
interrogate -c pyproject.toml .
codespell --toml pyproject.toml
```

Test-suite organization rules and pytest markers are in
[`test_organization.md`](test_organization.md). Code and documentation
conventions are in [`style_guide.md`](style_guide.md).

## 12. Reference links

Detailed references:

- [`quick_reference.md`](quick_reference.md)
- [`system_tour.md`](system_tour.md)
- [`algorithms.md`](algorithms.md)
- [`state_machine.md`](state_machine.md)
- [`orchestration_flow.md`](orchestration_flow.md)
- [`context_ownership.md`](context_ownership.md)
- [`safety.md`](safety.md)
- [`carmaker_testrun_selection.md`](carmaker_testrun_selection.md)
- [`kpis.md`](kpis.md)
- [`telemetry_columns.md`](telemetry_columns.md)
- [`extending.md`](extending.md)
- [`test_organization.md`](test_organization.md)
- [`style_guide.md`](style_guide.md)

Package-local READMEs:

- [`../domain/algorithms/README.md`](../domain/algorithms/README.md)
- [`../domain/orchestration/README.md`](../domain/orchestration/README.md)
- [`../config/run_profile/README.md`](../config/run_profile/README.md)
- [`../infrastructure/hardware/README.md`](../infrastructure/hardware/README.md)
- [`../cluster_ui/README.md`](../cluster_ui/README.md)
- [`../tools/README.md`](../tools/README.md)
- [`../tools/dev_scripts/README.md`](../tools/dev_scripts/README.md)
- [`../studies/README.md`](../studies/README.md)

Project entry points:

- [`../README.md`](../README.md)
- [`../examples/README.md`](../examples/README.md)
