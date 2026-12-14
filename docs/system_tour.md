# System tour

This guide is a quick path through the repository for new contributors.

## Startup flow

1. `main.py` creates a `RunProfile`.
2. `application.app_builder.build()` validates the profile and constructs:
   - wheel backend,
   - simulator backend,
   - takeover detector,
   - autonomous steering controller,
   - manual steering-feel model,
   - optional seat-relay controller and optional audio-cue controller,
   - watchdog,
   - telemetry logger,
   - shared `ControlLoopContext`.
3. `ControlLoop.run()` executes startup sequencing before the cyclic loop:
   - wake wheel sensors,
   - connect optional seat relay,
   - connect optional audio cues,
   - publish an initial display snapshot,
   - slow startup centering of the wheel to 0 deg
     (`hardware.startup_centering`, skipped when CarMaker is started outside
     the platform or with `--no-wheel-centering`),
   - call deferred simulator start (`start_simulation(auto_start_delay_s)`) so
     a configured CarMaker TestRun starts only after Python-side readiness.
4. `ControlLoop.run()` then starts the configured-frequency loop and calls `step()` once per
   cycle.

## One control-loop cycle

Each cycle follows the same order:

1. Clear one-shot flags and update loop `dt`.
2. Read simulator state into `context.sim`.
3. Read wheel, pedal and button state into `context.wheel`,
   `context.pedals` and `context.buttons`.
4. Let `SteeringOrchestrator.step()` run target mapping, takeover detection,
    button handling, state-machine transitions, strategy selection, pedal
    routing and blending.
5. Run `SafetyWatchdog.monitor()`.
6. Force zero torque if a safety fault is latched.
7. Apply the final command to wheel and simulator.
8. Log telemetry and discrete events.

The optional steering fault injector sits inside `SteeringOrchestrator.step()`
after target-mode mapping, state-machine update, and re-engage setpoint shaping,
but before the PID command is calculated. When armed and triggered in
`AUTOMATED_DRIVING`, it adds a smooth time-based offset to the current effective
target angle and velocity, so the PID and CarMaker steering DVA command receive
the same faulty target.

## Main extension points

- Add autonomous steering controllers in `domain/algorithms/steering_control/`.
- Add manual steering-feel models in `domain/algorithms/steering_feel/`.
- Add takeover detectors in `domain/algorithms/takeover_detection/`.
- Add wheel hardware adapters under `infrastructure/hardware/`.
- Add simulator adapters under `infrastructure/simulator/`.
- Register new implementations in `config/run_profile/backends.py` and
  `application/component_factories.py`.

## Common tasks

### Run with mocks

Use the default `RunProfile` in `main.py`, which selects mock wheel and mock
simulator backends, then run:

```bash
python main.py
```

### Run tests

Install development dependencies and run the hardware-free suite:

```bash
python3.11 -m pip install -e ".[dev,hardware,audio,plotting]"
pytest
```

### Run lint and documentation checks

```bash
ruff check .
interrogate -c pyproject.toml .
codespell --toml pyproject.toml
```

### Generate plots

Most plotting scripts accept a run directory or a telemetry CSV:

```bash
python -m tools.plots.plot_run runs/<run-dir>/ all
python tools/plots/plot_general_view.py runs/<run-dir>/telemetry.csv --out figure.png
```

### Inspect telemetry

Each completed run writes a `runs/<timestamp>__<wheel>_<sim>/` directory with
`telemetry.csv`, `events.csv`, `run_metadata.json`, `profile.json`, `app.log` and optional plots.
