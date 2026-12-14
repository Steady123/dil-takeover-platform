# Test organization

The pytest suite under `tests/` is hardware-free and runs in CI on every pull
request (`.github/workflows/lint.yml`).

## Directory layout

The test tree mirrors the source tree. Put a new test next to the tests of
the layer it exercises; do not add test modules directly under `tests/`.

| Folder | Covers |
|---|---|
| `tests/domain/` | `domain/`: algorithms, state machine, orchestrator, blenders, steering fault injection |
| `tests/application/` | `application/` and `main.py`: app builder, control loop, CLI, displays, cluster snapshot/display/server |
| `tests/infrastructure/` | `infrastructure/`: FFB manager, input readers, seat relay, audio, watchdog, telemetry, CarMaker adapter |
| `tests/config/` | `config/`: profile load/dump, validation, loop-frequency scaling, study profile consistency |
| `tests/cluster_ui/` | `cluster_ui/`: static checks of the shared entry points, warning text and WebSocket reconnect logic, and the Raspberry Pi setup helper |
| `tests/tools/` | `tools/`: KPI computation, plotters, study-log checks and exports |

Shared fixtures live in `tests/conftest.py`. Scenario helpers shared by
several modules of one folder live in `_<topic>_shared.py` files inside that
folder (for example `tests/domain/_takeover_shared.py`).

## Unit test cleanup scope and outcomes

This repository keeps unit-test cleanup focused on four outcomes:

1. **Readability**: tests are grouped by scenario and each module has a clear intent.
2. **Consistency**: shared setup lives in shared helper modules or `conftest.py`, with uniform naming.
3. **Runtime stability**: default test runs stay hardware-free and deterministic.
4. **Maintainability**: large files are split into smaller, focused modules with clear ownership.

Behavior expectations are frozen during cleanup: refactors should not change tested behavior, only structure and clarity.

## Test organization conventions

- Keep test modules focused on a single feature or scenario group.
- Prefer extracting duplicated setup into shared helpers before adding new ad-hoc fixtures.
- Keep module names explicit (for example, `test_<feature>_<scenario>.py`).
- Keep files reasonably sized; split modules once they become difficult to navigate.
- Use pytest markers to separate environment-sensitive coverage:
  - `@pytest.mark.hardware_adapter` for hardware-adapter seam tests.
  - `@pytest.mark.environment` for environment-specific behavior tests.

## Running tests

- Default unit coverage: `python3 -m pytest`
- One layer only: `python3 -m pytest tests/domain`
- Excluding environment-sensitive groups when needed:
  - `python3 -m pytest -m "not hardware_adapter and not environment"`
