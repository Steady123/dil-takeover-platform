# Documentation

Reference documentation for `dil-takeover-platform`, a Python steer-by-wire
research platform.

## 1. Purpose and audience

This folder is the reference library for the project. It is written for the
people who work with the simulator day to day:

- students running and extending experiments,
- researchers evaluating the platform,
- reviewers (for example a supervising professor) who want a complete picture
  without reading the source tree.

The root [`README.md`](../README.md) is the onboarding map. This folder holds
the detailed reference material, and [`examples/`](../examples/README.md) holds
copyable sample inputs.

## 2. Recommended reading order

1. [`../README.md`](../README.md) - project overview and quick start.
2. [`quick_reference.md`](quick_reference.md) - one-page operational cheat sheet.
3. [`system_tour.md`](system_tour.md) - a guided walk through one control-loop cycle.
4. [`state_machine.md`](state_machine.md) and [`safety.md`](safety.md) - the
   behaviour and safety contracts.
5. [`algorithms.md`](algorithms.md) - parameter-level detail for tuning.
6. [`extending.md`](extending.md) - how to add new capabilities.

## 3. Documentation map

| Document | Contents |
|---|---|
| [`handbook.md`](handbook.md) | Single-file handbook that stitches the whole documentation set into one readable document. |
| [`quick_reference.md`](quick_reference.md) | Compact operational reference: install, commands, profiles, artefacts, troubleshooting. |
| [`system_tour.md`](system_tour.md) | Guided walkthrough of startup and one control-loop cycle. |
| [`algorithms.md`](algorithms.md) | Full parameter reference for PID extensions, the steering-feel model, and takeover thresholds. |
| [`state_machine.md`](state_machine.md) | The 7 system states, transition table, re-engage flow, and debugging fields. |
| [`orchestration_flow.md`](orchestration_flow.md) | The three-pass `SteeringOrchestrator.step()` choreography and the `_finalise_command` pipeline. |
| [`context_ownership.md`](context_ownership.md) | Field-ownership table for the shared `ControlLoopContext` blackboard. |
| [`safety.md`](safety.md) | Cross-cutting safety reference: watchdog categories, takeover invariant, fault injection, `validate_profile()`. |
| [`carmaker_testrun_selection.md`](carmaker_testrun_selection.md) | CarMaker TestRun selection and deferred auto-start (`LoadTestRun`/`StartSim`) profile workflow. |
| [`kpis.md`](kpis.md) | KPI definitions produced by `tools/analysis/compute_kpis.py`. |
| [`telemetry_columns.md`](telemetry_columns.md) | Column reference for `telemetry.csv`. |
| [`extending.md`](extending.md) | Step-by-step guides for new algorithms, hardware backends, and simulator adapters. |
| [`test_organization.md`](test_organization.md) | Test-suite organization rules and pytest marker usage. |
| [`style_guide.md`](style_guide.md) | Code and documentation conventions, including documentation layout rules. |

Package-local READMEs stay next to their code and are linked from the handbook:

- [`../domain/algorithms/README.md`](../domain/algorithms/README.md)
- [`../domain/orchestration/README.md`](../domain/orchestration/README.md)
- [`../config/run_profile/README.md`](../config/run_profile/README.md)
- [`../infrastructure/hardware/README.md`](../infrastructure/hardware/README.md)
- [`../cluster_ui/README.md`](../cluster_ui/README.md)
- [`../tools/README.md`](../tools/README.md)
- [`../tools/dev_scripts/README.md`](../tools/dev_scripts/README.md)
- [`../studies/README.md`](../studies/README.md)

## 4. Single-file handbook

[`handbook.md`](handbook.md) is a self-contained document that combines an
overview of every area of the project with links into the detailed references.
It is the recommended artefact when the whole project needs to be reviewed in
one place after a checkout.

An optional HTML rendering can be produced from the handbook with the standard
library only (no extra dependencies):

```bash
python tools/build_docs_handbook.py
```

This writes `handbook.html` next to this file, a single self-contained HTML file
that opens directly in any browser. The committed Markdown handbook stays the
source of truth; the HTML is a convenience rendering and is git-ignored.

## 5. Example files

Copyable sample inputs live in [`examples/`](../examples/README.md):

- [`examples/profiles/`](../examples/profiles) - run-profile overlays for the
  mock and physical wheel setups.
- [`examples/fault_injection/`](../examples/fault_injection) - a hardware-free
  steering-fault and seat-relay demonstration profile.

## 6. Runtime feature coverage snapshot

The following runtime features are documented as first-class topics:

- **Audio cues** (indicator cadence + fault-warning edge/cooldown):
  [`safety.md`](safety.md)
- **CarMaker TestRun selection and deferred auto-start**:
  [`carmaker_testrun_selection.md`](carmaker_testrun_selection.md)
- **CLI study metadata flags (`--participant`, `--condition`)**:
  [`quick_reference.md`](quick_reference.md)
