# Code & Documentation Style Guide

This guide defines the documentation and packaging conventions for the
`dil-takeover-platform` repository. It is authoritative for all new code
and applies retroactively to files touched by ongoing refactoring PRs.

The guide is intentionally short. When in doubt, prefer consistency with the
surrounding code over rigid adherence to the rules.

---

## 1. Language

- **Code, comments, docstrings, identifiers, and log messages are written
  in English.** This applies to every `*.py` file in `application/`,
  `config/`, `domain/`, `infrastructure/`, `tests/`, `tools/`, and to
  `main.py`.
- **Markdown documentation (`*.md`) is written in English.** New or
  rewritten documentation must be English. Pre-existing German Markdown is
  migrated when a document is rewritten; do not mix languages within a
  single document.
- Existing German content in code is migrated layer by layer in dedicated
  PRs. Until its layer-PR lands, surrounding German content stays
  untouched.
- **Newly written or rewritten hunks must be English regardless of the
  surrounding text.** When you touch a function, class, or comment block
  for any reason, the lines you change end up in English even if the rest
  of the file is still German. Do not, however, expand the diff just to
  translate adjacent code; that is the job of the layer-PR.

---

## 2. Docstring Format

We use **PEP 257** for structure and **Google style** for sections.

Required sections (when applicable):

- `Args:` — parameters, one per line, with type and meaning.
- `Returns:` — return value, including type and semantics.
- `Raises:` — exceptions that callers must handle.
- `Note:` — non-obvious behavior, units, sign conventions, threading rules.

### Units for physical quantities

Every parameter, return value, and attribute that represents a physical
quantity (force, torque, angle, angular velocity, time, frequency,
position, voltage, current, …) **must** state its unit explicitly in the
docstring. Prefer SI base units (`N`, `N·m`, `rad`, `rad/s`, `s`, `Hz`,
`m`, `V`, `A`); use the middle-dot form (`N·m`) for torque to avoid
confusion with nanometers (`nm`). Deviate from SI only when a hardware
API mandates a different unit, and then call out the deviation
explicitly.

Examples:

- `force: Commanded constant-force magnitude in N.`
- `angle: Steering-wheel angle in rad, positive = clockwise (driver view).`
- `period: Update period in s. Must be > 0.`
- `Returns: Pedal position as a unit-less fraction in [0.0, 1.0].`

For dimensionless or normalized quantities, document the value range and
sign convention instead of a unit (`"unit-less, in [-1.0, 1.0]"`).

### Module template

```python
"""One-line summary of the module.

Longer description (optional). Explain the responsibility of the module
and its place in the architecture (which layer, which collaborators).
"""
```

### Class template

```python
class Foo:
    """One-line summary of the class.

    Longer description (optional). Document invariants, threading model,
    and lifecycle expectations.

    Attributes:
        bar: Short description of the attribute.
    """
```

### Function / method template

```python
def compute(x: float, y: float) -> float:
    """One-line summary in the imperative mood.

    Args:
        x: Description, including unit if applicable.
        y: Description.

    Returns:
        Description of the result, including unit and sign convention.

    Raises:
        ValueError: When ``x`` is negative.

    Note:
        Document non-obvious behavior here (e.g. "non-blocking",
        "thread-safe", "mutates the input").
    """
```

---

## 3. Markers

Use the following marker conventions in comments and docstrings:

- `TODO(name): short description` — known follow-up, owned by *name*.
- `FIXME(name): short description` — known defect to be addressed.
- `NOTE:` — additional context for the reader; not actionable.

Always include the owner in parentheses for `TODO` / `FIXME`.

---

## 4. Encoding Header

- **Do not add `# -*- coding: utf-8 -*-` to new files.** UTF-8 is the
  default source encoding in Python 3 (PEP 3120) and the header is noise.
- When touching an existing file for any other reason, remove the encoding
  header if present and the file does not actually require a non-UTF-8
  declaration.

---

## 5. Package `__init__.py` Policy

### General rules

- Every package `__init__.py` has a **module docstring** (one line minimum).
- `__init__.py` files have **no side effects**: no I/O, no logging setup,
  no hardware access, no environment mutation, no expensive imports.
- Re-exports, when present, are accompanied by an explicit `__all__`.

### Facade vs. namespace packages

We distinguish two roles:

- **Facade packages** define a stable public API for a sub-package. They
  re-export the main class(es) and declare `__all__`.
  Examples: `config`, `config.run_profile`, `domain.algorithms`,
  `domain.algorithms.steering_control`, `domain.algorithms.steering_feel`,
  `domain.algorithms.takeover_detection`, `domain.orchestration`,
  `infrastructure.hardware.mock`, `infrastructure.hardware.sdl2_wrapper`,
  `infrastructure.safety`, `infrastructure.simulator`,
  `infrastructure.simulator.carmaker`, `infrastructure.simulator.carmaker.mock`,
  `infrastructure.telemetry`.

- **Namespace packages** are pure groupings without their own public API.
  Their `__init__.py` contains only a module docstring; consumers import
  from concrete sub-modules. Examples: `domain`, `core`,
  `infrastructure`, `infrastructure.hardware`,
  `infrastructure.hardware.input`, `tests`.

### Script directories are not packages

Directories that contain only stand-alone scripts (`tools/dev_scripts/`,
`tools/surt_task/`) are **not** Python packages and **must not** contain
an `__init__.py`.

`tools/`, `tools/analysis/`, `tools/hardware/`, and `tools/plots/` are the
exception: their modules are imported by the test suite and by each other
(`python -m tools.analysis.<module>`), so they keep a docstring-only
`__init__.py` like any namespace package.

---

## 6. Imports

- Order: standard library, third-party, first-party. One blank line between
  groups. Tools (`ruff` / `isort`) enforce this.
- Avoid wildcard imports (`from x import *`) outside of facade `__init__.py`
  files where they are explicitly opted into via `__all__`.
- Avoid circular imports by depending on abstractions defined in
  `domain/` from `infrastructure/`, never the other way around.

---

## 7. Architectural Boundaries (Reminder)

- `domain/` is hardware-independent business logic. It must not import from
  `infrastructure/`.
- `infrastructure/` implements the abstract interfaces declared in
  `domain/` for concrete hardware, simulators and telemetry sinks.
- `application/` wires `domain/` and `infrastructure/` together for a
  concrete run.
- `config/` contains pure data classes (no behavior, no I/O).

---

## 8. Glossary (DE → EN)

This glossary fixes the canonical English spelling for the few
**safety-critical** German domain terms that show up across the codebase.
Its purpose is consistency in code, log messages, and reviews — not
exhaustive coverage of the domain.

Scope rules:

- **Authoritative within scope:** when one of the German terms below
  appears in a German source file, the migrated English form **must**
  be the one in the right-hand column. Do not introduce synonyms
  (`endstop` vs. `hard stop` vs. `limit stop` for the same concept).
- **Out of scope by design:** general automotive vocabulary (already
  covered by the per-PR glossary in the D4 layer-PR descriptions) and
  anything outside the Watchdog / Force-Feedback / Take-over domain.
- **Grow on demand only:** add a row only when a new term causes an
  actual review disagreement. An out-of-date glossary is worse than a
  short one.

| German | English (canonical) | Notes |
|---|---|---|
| Watchdog / Hardware-Watchdog | watchdog | Lower-case; do not hyphenate. |
| (Fahrer-)Übergabe | take-over | Hyphenated noun; verb form is "take over". |
| Übergabe-Erkennung | take-over detection | Matches `domain/algorithms/takeover_detection/`. |
| Lenkmoment | steering torque | Unit `N·m`; never "steering moment". |
| Kraftrückmeldung / Force Feedback | force feedback (FFB) | Spell out on first use, then `FFB`. |
| Endanschlag | endstop | One word, lower-case. |
| Quetschschutz | pinch protection | Two words, lower-case. |
| Stillstandsüberwachung | stall guard | Two words; reserved for the FFB stall detector. |
| Drehmomentbegrenzung | torque limit | Verb form: "to limit torque". |
| Notabschaltung / Sicherheitsabschaltung | safety shutdown | Use for both panic stops and watchdog-triggered cut-offs. |

Maintenance:

- Anyone may add a row in the same PR that introduces the term in
  English code. Removing or renaming a row requires a dedicated PR
  that also updates every affected occurrence.
- When a German source word disappears from the codebase entirely,
  drop the corresponding entry from
  `[tool.codespell].ignore-words-list` in `pyproject.toml` in the same
  PR (mirroring the D4 ratchet rule).

---

## 9. Drift Protection Tooling Status

Current status (source of truth: `pyproject.toml` and `.github/workflows/lint.yml`):

- `ruff` with `D`, `F`, `I`, and `UP` is configured and **enforced** in CI;
  a finding fails the build.
- The hardware-free `pytest` suite is **enforced** in CI.
- `interrogate` is configured (`fail-under = 95`) and runs in CI as warn-only.
- `codespell` is configured and runs in CI as warn-only.
- A pull-request template that references this guide is still pending
  (`.github/pull_request_template.md` does not exist yet).

---

## 10. Documentation Layout and Naming

### Placement

Documentation is split across three locations with distinct roles:

- **Root `README.md`** is the onboarding map. It gives the overview, quick
  start, and pointers; it is not the place for exhaustive reference detail.
- **`docs/`** holds the reference library and the single-file
  [`docs/handbook.md`](handbook.md). The handbook stitches the set together for
  end-to-end review and renders to `docs/handbook.html` via
  `tools/build_docs_handbook.py` (the generated HTML is git-ignored).
- **`examples/`** holds copyable sample inputs (for example run-profile
  overlays). Example files are reference inputs, kept stable for everyone and
  guarded by the drift tests in `tests/config/test_run_profile_io.py`.

Package-local `README.md` files stay next to the code they describe and are
linked from `docs/README.md` and `docs/handbook.md`; they are not moved into
`docs/`.

### ASCII-only file names and content

- File names and the content of files under `docs/` and `examples/` use
  **ASCII characters only**. Use descriptive, lower-case names with
  underscores (for example `driving_simulator_hm_carmaker_profile.json`),
  never spaces or non-ASCII characters.
- Save example JSON and Markdown as UTF-8 without a byte-order mark and with
  Unix (`\n`) line endings.
