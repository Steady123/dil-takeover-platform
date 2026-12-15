# Code and Documentation Style Guide

Conventions for code and documentation in this repository. When a rule does not fit, follow the surrounding code.

`ruff check .` enforces docstrings (`D`, Google convention), unused imports and variables (`F`), import order (`I`) and current Python syntax (`UP`). The settings are in `pyproject.toml`. Everything else on this page is checked in review.

## 1. Language

Code, comments, docstrings, log messages and documentation are written in English. Some test files and scripts in `tools/` contain German text; translate the lines that you change.

## 2. Docstrings and units

- Modules, public classes, public functions and public methods need a docstring. Files in `tests/` and `tools/` are exempt.
- One line in the imperative mood is enough when the name and the type hints say the rest: `"""Return the wheel implementation selected by profile."""`
- Add Google-style sections (`Args:`, `Returns:`, `Raises:`) when a caller needs more than that, for example value ranges or exceptions.
- Explain *why* in comments: a reason, a constraint, an order that has to stay.

```python
def scale_per_cycle_value(reference_value: float, loop_hz: float) -> float:
    """Scale a per-cycle limit so that its value per second stays the same.

    Args:
        reference_value: Limit per cycle at 100 Hz.
        loop_hz: Loop frequency in Hz. Must be > 0.

    Returns:
        Limit per cycle at ``loop_hz``.
    """
```

**State the unit of every physical quantity.** Put it into the name if possible, otherwise into the docstring or a comment.

| Quantity | Unit | Name suffix |
|---|---|---|
| Steering angle | deg | `_deg` |
| Angular velocity, acceleration | deg/s, deg/s^2 | `_deg_s`, `_deg_s2` |
| Time, latency | s (ms only where the name says so) | `_s`, `_ms` |
| Duration as a number of control cycles at 100 Hz | cycles | `_cycles` |
| Frequency | Hz | `_hz` |
| Vehicle speed | km/h in the context, in profiles and in telemetry; CarMaker itself delivers m/s | `_kmh`, `_m_s` |
| Distance | m | `_m` |
| Physical torque | Nm | `_nm` |
| Motor command (`constant_force`, names with `torque` in configs) | raw force-feedback units, not Nm | none; say it in a comment |
| Pedals, progress, intensity | 0.0 to 1.0 | none |

The fields of `context.wheel` and `context.sim` have partly no suffix. Their units are listed in section 1 of [`extending.md`](extending.md).

## 3. Naming and formatting

- Python 3.11. Use type hints on all public functions and the `X | None` syntax.
- Keep lines within 110 characters. `ruff` sorts imports by this length but does not report longer lines.
- Base classes start with `Base`, parameter dataclasses end with `Config`, internal functions and attributes start with `_`.
- Inside a section of the profile JSON, the keys equal the field names of the dataclass.
- Record open work as a GitHub issue instead of a `TODO` comment.
- Do not add a `# -*- coding: utf-8 -*-` header.

## 4. Architecture rules

| Package | Contains | Must not import |
|---|---|---|
| `core/` | Shared context, enums, command structures | any other package of this project |
| `config/` | Constants and parameter dataclasses; `profile_io.py` reads and writes profile files | `domain`, `infrastructure`, `application` |
| `domain/` | Control logic without hardware access; algorithm interfaces in `domain/algorithms/base.py` | `infrastructure`, `application` |
| `infrastructure/` | Hardware, simulator, safety, audio, telemetry; adapter interfaces in `base_wheel.py` and `base_sim.py` | `application` |
| `application/` | Builds the components and runs the loop | - |

Which component may write which field of the shared context is defined in [`context_ownership.md`](context_ownership.md).

## 5. Package `__init__.py` policy

- Every package `__init__.py` has a module docstring and no side effects: no file access, no logging setup, no hardware access.
- A package with a public interface re-exports its main classes and lists them in `__all__`, for example `config.run_profile` or `domain.orchestration`.
- A package that only groups modules contains nothing but the docstring, for example `domain`, `infrastructure.hardware` or `tools.plots`.
- `tools/dev_scripts/` and `tools/surt_task/` hold stand-alone scripts. They are not packages and must not contain an `__init__.py`.

## 6. Imports

- Order: standard library, third-party, project modules, separated by one blank line. `ruff check . --fix` sorts them.
- Mock runs must work without `pycarmaker`, `sdl2`, `pygame` and `serial`. Import modules that need them inside the factory or method that uses them, as `build_wheel()` does.
- Wildcard imports are allowed only for `_<topic>_shared.py` helper modules in `tests/`.

## 7. Terminology

Use these spellings in text. Identifiers in the code stay as they are.

| Use | Not |
|---|---|
| takeover | take-over |
| re-engage | reengage, re-engagement |
| endstop | end stop, hard stop, limit stop |

Some texts use other spellings. Correct them when you edit the paragraph. Terms are explained in the [glossary](handbook.md#glossary).

## 8. Documentation

- Write for a reader who knows Python but not this project. Use the present tense, and explain a term at its first use.
- Describe the present behavior, not its history. History belongs in the commit message and in [`CHANGELOG.md`](../CHANGELOG.md).
- Every topic has one document that owns it; other documents link there. [`README.md`](README.md) in this folder lists the documents. README files of single packages stay next to the code.
- Files in `docs/` and `examples/` use ASCII characters only, in names and content: `->`, `>=`, `deg`, `+/-`. Draw diagrams with Mermaid.
- Text files are UTF-8 without byte-order mark, with LF line endings.
- `python tools/build_docs_handbook.py` renders the documents in `docs/` into one `docs/handbook.html`. The script does not join wrapped list items, so write each list item on one line.
- Example profiles in `examples/` must load without errors. Add a test for a new one, as in `tests/config/test_run_profile_io.py`.
