"""CSV cell-coercion helpers shared by the ``tools/plots`` plotters."""
from __future__ import annotations

import math
import sys
from collections.abc import Iterable


def safe_float(value, fallback: float = 0.0) -> float:
    """Coerce a CSV cell to ``float``; empty / invalid -> ``fallback``."""
    if value is None or value == '':
        return fallback
    try:
        return float(value)
    except (ValueError, TypeError):
        return fallback


def safe_int(value, fallback: int = 0) -> int:
    """Coerce a CSV cell to ``int``; NaN / empty / invalid -> ``fallback``."""
    f = safe_float(value, fallback=float("nan"))
    if math.isnan(f) or math.isinf(f):
        return fallback
    return int(f)


def first_present(row: dict, *names: str):
    """Return the first non-empty value among ``names`` in a CSV row."""
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def row_float(row: dict, *names: str, fallback: float = 0.0) -> float:
    """Read the first available CSV cell from ``names`` as ``float``."""
    return safe_float(first_present(row, *names), fallback=fallback)


def row_int(row: dict, *names: str, fallback: int = 0) -> int:
    """Read the first available CSV cell from ``names`` as ``int``."""
    return safe_int(first_present(row, *names), fallback=fallback)


def row_str(row: dict, *names: str, fallback: str = "") -> str:
    """Read the first available CSV cell from ``names`` as ``str``."""
    value = first_present(row, *names)
    return str(value) if value not in (None, "") else fallback


def validate_required_columns(
    fieldnames: Iterable[str] | None,
    required: Iterable[str | tuple[str, ...]],
    *,
    tool_name: str,
    filepath,
) -> bool:
    """Validate that each required column or alias group is present."""
    present = set(fieldnames or ())
    missing: list[str] = []
    for item in required:
        aliases = (item,) if isinstance(item, str) else tuple(item)
        if not any(alias in present for alias in aliases):
            missing.append(" or ".join(f"'{alias}'" for alias in aliases))
    if missing:
        print(
            f"{tool_name}: required column(s) {', '.join(missing)} missing in {filepath}",
            file=sys.stderr,
        )
        return False
    return True
