# Test Organization

The pytest suite in `tests/` needs no wheel, no CarMaker and no display. It runs in about a minute, and CI runs it for every pull request.

## Running the tests

Install the project once with its test dependencies. The extras `hardware` and `plotting` are needed even without hardware, because some tests import `sdl2` and `matplotlib`.

```bat
py -3.11 -m pip install -e ".[dev,hardware,audio,plotting]"
```

On Linux, use `python3.11` instead of `py -3.11`. In an activated virtual environment, `python` is enough.

| Goal | Command |
|---|---|
| Everything | `python -m pytest` |
| One layer | `python -m pytest tests/domain` |
| One file | `python -m pytest tests/domain/test_state_machine.py` |
| Tests whose name contains a word | `python -m pytest -k takeover` |
| Stop at the first failure | `python -m pytest -x` |
| Without the hardware-adapter tests | `python -m pytest -m "not hardware_adapter"` |
| Coverage as in CI | `python -m pytest --cov=application --cov=config --cov=core --cov=domain --cov=infrastructure --cov-report=term` |

## Directory layout

The tests follow the layers of the source code. Put a new test next to the tests of the layer it checks, not directly into `tests/`.

| Folder | Covers |
|---|---|
| `tests/domain/` | Algorithms, state machine, orchestrator, blenders, fault injection, reset of the shared context |
| `tests/application/` | Building a session from a profile, control loop, command line, run directories, displays, validation of audio settings |
| `tests/infrastructure/` | Wheel and pedal input, force feedback, seat relay, audio, watchdog, telemetry, CarMaker adapter |
| `tests/config/` | Loading and dumping profiles, scaling of cycle counts, study profiles |
| `tests/cluster_ui/` | Layouts, warning text and connection logic of the cluster page, Raspberry Pi setup script |
| `tests/tools/` | KPI computation, comparison of fault runs, plots |
| `tests/docs/` | ASCII rule and relative links of the documentation |

- Fixtures for the whole suite are in `tests/conftest.py`.
- Helpers for several files of one folder are in `_<topic>_shared.py`. Import them by their full path: `from tests.domain._takeover_shared import _make_detector`.
- Name a test file `test_<feature>.py` or `test_<feature>_<scenario>.py`.

**New test folder:** create it with an `__init__.py` that contains a one-line docstring. Without this file, two test files with the same name in different folders collide.

## Markers

| Marker | Meaning | Present use |
|---|---|---|
| `hardware_adapter` | Tests the adapter code for wheel and force feedback, with a fake driver. Needs the `hardware` extra but no device | `test_ffb_manager.py`, `test_hardware_setup.py` |
| `environment` | Depends on the operating system or the environment | none |

CI runs all markers. New markers have to be registered in `[tool.pytest.ini_options]` in `pyproject.toml`.

## Writing a test

- Set the values in a `ControlLoopContext`, run one or a few cycles, and check the output. Call `context.reset_flags()` before each simulated cycle, as the control loop does. The fixture `settled_router` returns an orchestrator and a context that are already in `AUTOMATED_DRIVING`.
- Set `context.dt` instead of waiting with `time.sleep()`.
- For a profile setting, build the session with `application.app_builder.build()` and check the component, see `tests/application/test_app_builder_wiring.py`.
- Replace devices with fakes. A test must never open a real device, serial port or CarMaker connection.
- For a bug fix, add a test that fails without the fix.

Tests on the mocks cannot show how a real wheel behaves. Changes that affect force feedback also need a test on the rig, see [`CONTRIBUTING.md`](../CONTRIBUTING.md).
