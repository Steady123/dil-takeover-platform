"""The fixed telemetry columns must agree in the code, the logged row and the documentation."""
from __future__ import annotations

import re
from pathlib import Path

from core.context import ControlLoopContext
from core.results import ControlCommand
from infrastructure.telemetry.columns import TelemetryColumns
from infrastructure.telemetry.data_logger import DataLogger
from infrastructure.timing import LoopTimer

_DOC = Path(__file__).resolve().parents[2] / "docs" / "telemetry_columns.md"

# Families built from debug dictionaries at runtime; their members are not fixed columns.
_DYNAMIC_PREFIXES = ("dbg_", "to_", "wd_", "blend_", "ffbq_")


def _fixed(names) -> set[str]:
    return {name for name in names if not name.startswith(_DYNAMIC_PREFIXES)}


def _declared_columns() -> set[str]:
    names = [value for name, value in vars(TelemetryColumns).items() if name.isupper()]
    duplicates = {name for name in names if names.count(name) > 1}
    assert not duplicates, f"infrastructure/telemetry/columns.py declares a name twice: {duplicates}"
    return _fixed(names)


def _logged_columns() -> set[str]:
    logger = DataLogger()
    # Without a timer the loop-timing columns are left out.
    logger.log_frame(ControlLoopContext(), ControlCommand(), timer=LoopTimer())
    return _fixed(logger.data_buffer[0])


def _documented_columns() -> set[str]:
    """Return the first cells of the tables in the section about the fixed columns.

    The other sections also have tables, for example of ``events.csv``.
    """
    text = _DOC.read_text(encoding="utf-8")
    section = re.search(r"^## [^\n]*Columns of telemetry\.csv\n(.*?)(?=^## |\Z)", text, re.DOTALL | re.M)
    assert section, f"{_DOC.name} has no section 'Columns of telemetry.csv'"
    return _fixed(re.findall(r"^\| *`([^`]+)` *\|", section.group(1), re.M))


def test_fixed_columns_agree_in_code_row_and_documentation() -> None:
    """A fixed column needs a constant, a row entry and a documented line."""
    places = {
        "infrastructure/telemetry/columns.py (constant in TelemetryColumns)": _declared_columns(),
        "infrastructure/telemetry/data_logger.py (entry in a _row_*() method)": _logged_columns(),
        "docs/telemetry_columns.md (table line in section 'Columns of telemetry.csv')": _documented_columns(),
    }

    missing = [
        f"column '{column}' is missing in {place}"
        for column in sorted(set().union(*places.values()))
        for place, columns in places.items()
        if column not in columns
    ]

    assert not missing, "\n" + "\n".join(missing)
