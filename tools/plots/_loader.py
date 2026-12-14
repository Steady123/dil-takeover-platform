"""Declarative telemetry-CSV loader shared by every ``plot_*.py`` plotter.

Replaces the per-plotter ``_read_csv`` implementations with a single,
schema-driven loader. Each plotter declares a :class:`TelemetrySchema`
(which output keys it needs and which CSV columns feed them) and calls
:func:`load_telemetry`; opening, decoding, state filtering, coercion,
fault-injection columns and presence flags are handled here, once.

Column-name constants come from
:class:`infrastructure.telemetry.columns.TelemetryColumns`, the same module
the :class:`~infrastructure.telemetry.data_logger.DataLogger` writes with, so
the producer and all offline consumers share one schema definition.
"""
from __future__ import annotations

import csv
import math
import sys
from dataclasses import dataclass

from infrastructure.telemetry.columns import (
    LEGACY_FFB_CONSTANT_FORCE,
    TelemetryColumns,
)
from tools._data_helpers import INACTIVE_STATES, normalize_state_cell
from tools.plots._common import (
    append_fault_steering_row,
    init_fault_steering_data,
    safe_float,
    safe_int,
    validate_required_columns,
)

# Re-exports so plotters have a single import point for schema vocabulary.
COL = TelemetryColumns
NAN = float("nan")

__all__ = [
    "COL",
    "LEGACY_FFB_CONSTANT_FORCE",
    "NAN",
    "ColumnSpec",
    "TelemetrySchema",
    "load_telemetry",
]


@dataclass(frozen=True)
class ColumnSpec:
    """Describe one output series of a telemetry schema.

    Attributes:
        key: Output key in the returned data dict.
        sources: Candidate CSV columns; the first non-empty cell wins.
            Defaults to ``(key,)``.
        kind: Coercion kind — ``"float"``, ``"int"`` or ``"str"``.
        fallback: Value used when no candidate provides a non-empty cell.
            Defaults to ``0.0`` / ``0`` / ``"NONE"`` per kind.
        absent_fallback: Overrides ``fallback`` for rows of files where
            *none* of the source columns exist in the CSV header (e.g.
            ``NaN`` to make missing columns visible as plot gaps).
    """

    key: str
    sources: tuple[str, ...] = ()
    kind: str = "float"
    fallback: float | int | str | None = None
    absent_fallback: float | int | str | None = None

    def resolved_sources(self) -> tuple[str, ...]:
        """Return the source columns, defaulting to the output key."""
        return self.sources or (self.key,)

    def default_value(self) -> float | int | str:
        """Return the kind-specific fallback when none is configured."""
        if self.fallback is not None:
            return self.fallback
        return {"float": 0.0, "int": 0, "str": "NONE"}[self.kind]

    def coerce(self, value, fallback) -> float | int | str:
        """Coerce a raw CSV cell according to ``kind``."""
        if self.kind == "float":
            return safe_float(value, fallback=fallback)
        if self.kind == "int":
            return safe_int(value, fallback=fallback)
        return str(value) if value not in (None, "") else fallback


@dataclass(frozen=True)
class TelemetrySchema:
    """Declarative description of what a plotter reads from telemetry.csv.

    Attributes:
        columns: Output series to extract (``times`` / ``states`` are
            always included and need not be declared).
        include_states: When set, keep only rows whose normalised state is
            in this set; otherwise rows in ``INACTIVE_STATES`` are skipped.
        required_columns: Columns (or alias tuples) that must exist in the
            header; on a miss, an error is printed and ``None`` returned.
        tool_name: Name used in required-column error messages.
        include_fault_steering: Also collect the ``fault_steering_*``
            overlay columns via the shared helpers.
        collect_present_columns: Store the CSV header set under
            ``data["_present_columns"]``.
        presence_flags: ``(data_key, csv_column)`` pairs stored as booleans
            indicating whether the column exists in the header.
    """

    columns: tuple[ColumnSpec, ...]
    include_states: frozenset[str] | None = None
    required_columns: tuple[str | tuple[str, ...], ...] = ()
    tool_name: str = ""
    include_fault_steering: bool = False
    collect_present_columns: bool = False
    presence_flags: tuple[tuple[str, str], ...] = ()


def load_telemetry(filepath, schema: TelemetrySchema) -> dict | None:
    """Load ``telemetry.csv`` into a column-oriented dict per ``schema``.

    Returns ``None`` (after printing to stderr) when the file is missing or
    a required column is absent — the contract every plotter's old
    ``_read_csv`` implemented individually.
    """
    data: dict = {"times": [], "states": []}
    for spec in schema.columns:
        data[spec.key] = []
    for flag_key, _ in schema.presence_flags:
        data[flag_key] = False
    if schema.collect_present_columns:
        data["_present_columns"] = set()
    if schema.include_fault_steering:
        init_fault_steering_data(data)

    try:
        with open(filepath, encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            present = set(reader.fieldnames or ())
            if schema.collect_present_columns:
                data["_present_columns"] = present
            for flag_key, column in schema.presence_flags:
                data[flag_key] = column in present
            if schema.required_columns and not validate_required_columns(
                present,
                schema.required_columns,
                tool_name=schema.tool_name or "load_telemetry",
                filepath=filepath,
            ):
                return None

            # Precompute the per-spec fallback once: NaN-style absent
            # fallbacks apply when none of the source columns exist.
            fallbacks: dict[str, float | int | str] = {}
            for spec in schema.columns:
                if spec.absent_fallback is not None and not any(
                    source in present for source in spec.resolved_sources()
                ):
                    fallbacks[spec.key] = spec.absent_fallback
                else:
                    fallbacks[spec.key] = spec.default_value()

            for row in reader:
                state = normalize_state_cell(row.get(COL.STATE, ""))
                if schema.include_states is not None:
                    if state not in schema.include_states:
                        continue
                elif state in INACTIVE_STATES:
                    continue
                data["times"].append(safe_float(row.get(COL.TIME)))
                data["states"].append(state)
                for spec in schema.columns:
                    fallback = fallbacks[spec.key]
                    value = _first_present(row, spec.resolved_sources())
                    data[spec.key].append(spec.coerce(value, fallback))
                if schema.include_fault_steering:
                    append_fault_steering_row(data, row)
    except FileNotFoundError:
        print(f"Could not read telemetry CSV: {filepath}", file=sys.stderr)
        return None
    return data


def _first_present(row: dict, sources: tuple[str, ...]):
    """Return the first non-empty cell among ``sources``, else ``None``."""
    for name in sources:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def is_nan(value: float) -> bool:
    """Return whether ``value`` is NaN (helper for NaN-fallback schemas)."""
    return isinstance(value, float) and math.isnan(value)
