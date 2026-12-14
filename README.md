# dil-takeover-platform

A Python steer-by-wire research platform that connects a Fanatec or any
SDL2-compatible steering wheel to a real or simulated driving environment.

## 1. Project overview

`dil-takeover-platform` runs a deterministic **100 Hz** control loop and
keeps control algorithms, state orchestration, hardware access, simulator
adapters, safety checks, and telemetry tooling in separate layers. Experiments
can run with physical hardware and IPG CarMaker, or with fully mocked backends
for development and CI.

- **Backends:** SDL2 wheel/pedal adapter for Fanatec and other DirectInput
  devices, mock wheel and mock simulator backends, and CarMaker integration over
  TCP/DVA via `pycarmaker`.
- **Control:** automated steering via a PID angle controller with eight
  stability extensions, manual steering feel via a scheduled steering-feel
  model, and a 7-state machine for takeover, manual driving, and re-engage.
- **Safety and telemetry:** a watchdog covering nine fault categories with
  automatic shutdown, and per-run artefact directories under
  `runs/<YYYYmmdd_HHMMSS>__<wheel>_<sim>/`.
- **Analysis:** KPI computation and a catalogue of focused and overview
  plotters, with headless export for CI or remote review.

## 2. Who this repository is for

This platform is used mainly by students running and extending driving-simulator
experiments, and by researchers or reviewers evaluating the project. The
documentation is organized for those readers:

- the root README (this file) is the onboarding map,
- [`docs/`](docs/README.md) holds the detailed reference library and a
  single-file [handbook](docs/handbook.md),
- [`examples/`](examples/README.md) holds copyable sample inputs.
- [`studies/`](studies/README.md) holds the run profiles and CarMaker TestRuns
  of the participant study run on the platform.

### New to the project? Start here

1. Install and run the hardware-free smoke run (section 3).
2. Run `pytest` and `ruff check .` once, so you know the baseline is green.
3. Read [`docs/handbook.md`](docs/handbook.md), then
   [`docs/system_tour.md`](docs/system_tour.md) for one control-loop cycle.
4. Look up where your change belongs in section 7 and follow
   [`docs/extending.md`](docs/extending.md).
5. Before a lab session, read [`docs/quick_reference.md`](docs/quick_reference.md)
   and the lab-PC notes in [`studies/README.md`](studies/README.md).

## 3. Quick start

Requirements: Python 3.11 and `pip`. A physical wheel and CarMaker are optional;
the mock backends need neither.

Install (editable, with development, hardware, audio, and plotting extras):

```bash
git clone https://github.com/Steady123/dil-takeover-platform.git
cd dil-takeover-platform
python3.11 -m pip install -e ".[dev,hardware,audio,plotting]"
```

On Windows, use the launcher so the editable install targets Python 3.11:

```bat
py -3.11 -m pip install -e ".[dev,hardware,audio,plotting]"
```

The `setup.bat` helper installs audio
support by default, create a dedicated `.venv`, fetch and patch `pycarmaker`,
and run an import check.

> **pycarmaker note:** the CarMaker bridge depends on
> [`pycarmaker`](https://github.com/gmnvh/pycarmaker), which is not on PyPI and
> needs two small patches. Both setup scripts install and patch it
> automatically. The `MOCK` backends do not need it; it is imported lazily only
> on the CarMaker path.

> **SDL2 note:** real hardware runs require the SDL2 runtime DLL on Windows. The
> `pysdl2-dll` package is part of the optional `hardware` extras. If SDL2 cannot
> be loaded, place `SDL2.dll` next to `main.py` or add it to `PATH`.

Run a hardware-free smoke run (mock wheel + mock simulator):

```bash
python main.py
```

## 4. Common student workflows

Routine runtime decisions use profile JSON overlays rather than edits to
`main.py`:

```bash
# Print a full profile template, edit only what you need, then run it.
python main.py --dump-default-profile > my_profile.json
python main.py --profile my_profile.json

# Or start from a ready-made example.
python main.py --profile examples/profiles/default_mock_profile.json
```

JSON files at the repository root are git-ignored, so personal profiles such
as `my_profile.json` stay local. Profiles meant for others belong in
`examples/` or `studies/<StudyName>/`. In Windows PowerShell, `>` writes UTF-16;
the loader accepts it, but prefer
`python main.py --dump-default-profile | Out-File -Encoding utf8 my_profile.json`.

Before the first hardware run, list connected SDL2 devices and confirm the wheel
and pedal indices:

```bash
python tools/hardware/discover_hardware.py
python tools/hardware/discover_hardware.py --device 2 --duration 15
```

After a run, compute KPIs and plot the result:

```bash
python -m tools.analysis.compute_kpis runs/<run-dir>/
python tools/plots/plot_general_view.py runs/<run-dir>/ --out general_view.png
```

Run the tests and the lint/documentation gate:

```bash
pytest
ruff check .
interrogate -c pyproject.toml .
codespell --toml pyproject.toml
```

The one-page [`docs/quick_reference.md`](docs/quick_reference.md) collects these
commands in one place.

## 5. Documentation map

Detailed reference documentation lives in [`docs/`](docs/README.md). Start with
the single-file [handbook](docs/handbook.md) for a complete overview, or use the
[documentation index](docs/README.md) to navigate.

| Document | Contents |
|---|---|
| [`docs/handbook.md`](docs/handbook.md) | Single-file handbook combining every area of the project; renderable to HTML with `tools/build_docs_handbook.py`. |
| [`docs/quick_reference.md`](docs/quick_reference.md) | One-page operational cheat sheet. |
| [`docs/system_tour.md`](docs/system_tour.md) | Guided walkthrough of one control-loop cycle. |
| [`docs/algorithms.md`](docs/algorithms.md) | Full parameter reference for all algorithms. |
| [`docs/state_machine.md`](docs/state_machine.md) | The 7 system states, transitions, and re-engage flow. |
| [`docs/orchestration_flow.md`](docs/orchestration_flow.md) | The three-pass `SteeringOrchestrator.step()` choreography. |
| [`docs/context_ownership.md`](docs/context_ownership.md) | Field-ownership table for the shared `ControlLoopContext`. |
| [`docs/safety.md`](docs/safety.md) | Cross-cutting safety reference and fault injection. |
| [`docs/carmaker_testrun_selection.md`](docs/carmaker_testrun_selection.md) | CarMaker TestRun selection and deferred auto-start profile workflow. |
| [`docs/kpis.md`](docs/kpis.md) | KPI definitions. |
| [`docs/telemetry_columns.md`](docs/telemetry_columns.md) | `telemetry.csv` column reference. |
| [`docs/extending.md`](docs/extending.md) | Step-by-step extension guides. |
| [`docs/test_organization.md`](docs/test_organization.md) | Test-suite organization and markers. |
| [`docs/style_guide.md`](docs/style_guide.md) | Code and documentation conventions. |
| [`studies/README.md`](studies/README.md) | Study folder layout, the study profiles, lab-PC notes, adding a new study. |

Package-local READMEs sit next to the most complex packages:
[`domain/algorithms`](domain/algorithms/README.md),
[`domain/orchestration`](domain/orchestration/README.md),
[`config/run_profile`](config/run_profile/README.md),
[`infrastructure/hardware`](infrastructure/hardware/README.md) (including the
Fanatec driver settings), [`cluster_ui`](cluster_ui/README.md),
[`tools`](tools/README.md), and [`tools/dev_scripts`](tools/dev_scripts/README.md).

## 6. Example configurations

Copyable sample inputs live in [`examples/`](examples/README.md):

| File | Wheel | Simulator | Use it for |
|---|---|---|---|
| [`examples/profiles/default_mock_profile.json`](examples/profiles/default_mock_profile.json) | `MOCK` | `CARMAKER` | CarMaker with the software mock wheel. |
| [`examples/profiles/csl_dd_carmaker_profile.json`](examples/profiles/csl_dd_carmaker_profile.json) | `SDL2` | `CARMAKER` | A physical Fanatec CSL DD wheel with CarMaker. |
| [`examples/profiles/driving_simulator_hm_carmaker_profile.json`](examples/profiles/driving_simulator_hm_carmaker_profile.json) | `SDL2` | `CARMAKER` | The HM lab driving simulator with CarMaker. |
| [`examples/fault_injection/steering_fault_relay_quick_test.json`](examples/fault_injection/steering_fault_relay_quick_test.json) | `MOCK` | `MOCK` | A hardware-free steering-fault and seat-relay demonstration. |

Copy the closest example before editing it. The complete `RunProfile` field
reference is in [`config/run_profile/README.md`](config/run_profile/README.md).

## 7. Repository layout

The Python code follows a strict layered structure. Dependencies point inward
only: `infrastructure` depends on `domain`; `domain` has no hardware
dependencies.

```text
main.py              Entry point (CLI: --profile, --dump-default-profile, ...)
config/              Hardware constants, CarMaker quantities, run-time profile (RunProfile)
core/                Shared blackboard (ControlLoopContext), result DTOs, enums
domain/
  algorithms/        Interchangeable strategies (PID, steering feel, takeover)
  orchestration/     State machine, router, blenders, button/pedal handling
  primitives/        Small reusable building blocks (debounce, smoothstep, ...)
infrastructure/
  hardware/          SDL2 wheel adapter, FFB manager, mock wheel, seat relay
  simulator/         CarMaker adapter (TCP worker thread), mock simulator
  safety/            Safety watchdog
  telemetry/         Run directories, RAM-buffered CSV logging
  audio/             Audio cues and bundled MP3 files
application/         Control loop, app builder (composition root), displays, cluster server
cluster_ui/          Browser instrument cluster (WebSocket client) and Raspberry Pi setup
tools/               Offline analysis, plotters, hardware diagnostics, SURT task
tests/               pytest suite (hardware-free), mirrors the folders above
docs/                Reference documentation and the single-file handbook
examples/            Copyable run-profile examples
studies/             Study run profiles and CarMaker TestRuns
setup.bat            Environment setup incl. patched pycarmaker
```

### Where does a change go?

| You want to ... | Put it in | Guide |
|---|---|---|
| add or tune a control algorithm | `domain/algorithms/<kind>/` + `config/run_profile/algorithm_configs.py` | [`docs/extending.md`](docs/extending.md) |
| change state or takeover behaviour | `domain/orchestration/` | [`docs/state_machine.md`](docs/state_machine.md) |
| support new hardware or a simulator | `infrastructure/hardware/` or `infrastructure/simulator/` | [`docs/extending.md`](docs/extending.md) |
| add a run-time setting | `config/run_profile/` (+ README and profile tests) | [`config/run_profile/README.md`](config/run_profile/README.md) |
| prepare a participant study | `studies/<StudyName>/` | [`studies/README.md`](studies/README.md) |
| share an example profile | `examples/profiles/` | [`examples/README.md`](examples/README.md) |
| add a reusable analysis or plot | `tools/analysis/` or `tools/plots/` + `tests/tools/` | [`tools/README.md`](tools/README.md) |
| keep a one-off bench script | `tools/dev_scripts/` | [`tools/dev_scripts/README.md`](tools/dev_scripts/README.md) |
| try a profile locally | a JSON file at the repository root (git-ignored) | section 4 |

`main.py` builds all components from a `RunProfile` dataclass via
`application.app_builder.build()` and hands them to `ControlLoop.run()`. Each
100 Hz cycle follows the fixed order: reset flags, read, orchestrate, watchdog,
fault override, actuate, log. See [`docs/system_tour.md`](docs/system_tour.md)
for a walkthrough.

## Releases

Each release is tagged `vMAJOR.MINOR.PATCH` and described in
[`CHANGELOG.md`](CHANGELOG.md) and on the GitHub releases page.

- `v1.0.0` is the state of the platform described in the author's master's
  thesis (HM Hochschule München, 2026).
- Later `v1.x` releases add fixes and features on top of it without changing
  the documented study configuration in `studies/`.

## Contributing

Issues and pull requests are welcome. Keep changes consistent with the layered
structure, follow [`docs/style_guide.md`](docs/style_guide.md), and include
tests where behavior changes. Accepted changes are published with the next
release.

CI (`.github/workflows/lint.yml`) fails when `ruff check .` or `pytest` fails;
`interrogate` and `codespell` only warn. Run both locally before opening a
pull request:

```bash
ruff check .
pytest
```

## License

Released under the [MIT License](LICENSE). Third-party components keep their own
licenses, for example the SURT task in [`tools/surt_task/`](tools/surt_task/LICENSE)
and [`pycarmaker`](https://github.com/gmnvh/pycarmaker), which `setup.bat`
downloads and is not part of this repository.
