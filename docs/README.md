# Documentation index

New here? Start with the [root README](../README.md): it covers the
installation, the first run and the reading order. This page only lists what
exists.

## Documents in this folder

| Document | Contents |
|---|---|
| [`handbook.md`](handbook.md) | Concepts on a few pages, with a glossary |
| [`system_tour.md`](system_tour.md) | Startup sequence and one control cycle, step by step |
| [`quick_reference.md`](quick_reference.md) | Commands, profile fields and common problems for lookup |
| [`state_machine.md`](state_machine.md) | The seven system states, their transitions and the re-engage flow |
| [`safety.md`](safety.md) | Watchdog, takeover safety, fault injection and limits |
| [`algorithms.md`](algorithms.md) | Parameters and formulas of the PID controller, steering feel and takeover detection |
| [`orchestration_flow.md`](orchestration_flow.md) | Order of the steps inside `SteeringOrchestrator.step()` |
| [`context_ownership.md`](context_ownership.md) | Which component writes which field of `ControlLoopContext` |
| [`carmaker_testrun_selection.md`](carmaker_testrun_selection.md) | Load and start a CarMaker TestRun from the profile |
| [`telemetry_columns.md`](telemetry_columns.md) | Columns of `telemetry.csv` |
| [`kpis.md`](kpis.md) | Definitions of the key figures in `kpis.json` |
| [`extending.md`](extending.md) | Guides for new algorithms, wheels, simulators and displays |
| [`test_organization.md`](test_organization.md) | Structure of the test suite |
| [`style_guide.md`](style_guide.md) | Code and documentation conventions |

## Documents next to the code

| Document | Contents |
|---|---|
| [`examples/README.md`](../examples/README.md) | Run profiles to copy |
| [`studies/README.md`](../studies/README.md) | Profiles and TestRuns of participant studies |
| [`config/run_profile/README.md`](../config/run_profile/README.md) | All profile fields and their rules |
| [`infrastructure/hardware/README.md`](../infrastructure/hardware/README.md) | Wheel and pedal setup, driver settings |
| [`cluster_ui/README.md`](../cluster_ui/README.md) | Instrument cluster on the same PC or a Raspberry Pi |
| [`domain/algorithms/README.md`](../domain/algorithms/README.md) | Algorithm package |
| [`domain/orchestration/README.md`](../domain/orchestration/README.md) | Orchestration package |
| [`tools/README.md`](../tools/README.md) | Analysis, plots and hardware diagnostics |
| [`tools/plots/README.md`](../tools/plots/README.md) | What each plot shows |
| [`tools/dev_scripts/README.md`](../tools/dev_scripts/README.md) | One-off test scripts |
| [`tools/surt_task/README.md`](../tools/surt_task/README.md) | SURT secondary task |
| [`CONTRIBUTING.md`](../CONTRIBUTING.md) | Workflow for changes |

## One HTML file

To read the documents of this folder in one page, run:

```bash
python tools/build_docs_handbook.py
```

The script joins the files listed in its `_ORDER` constant into
`docs/handbook.html`. Git ignores the result; the Markdown files are the source.
