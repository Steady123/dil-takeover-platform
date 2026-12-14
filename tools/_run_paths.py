"""Shared run-directory / telemetry-CSV path resolver for ``tools/`` plotters."""
from __future__ import annotations

from pathlib import Path

# Directory (relative to the process working directory) under which
# ``RunManager`` creates per-run folders. Kept in lock-step with
# ``infrastructure.telemetry.run_manager.DEFAULT_RUNS_ROOT`` but duplicated
# here so the ``tools/`` scripts have no infrastructure-layer import.
DEFAULT_RUNS_ROOT = Path("runs")

# Filename written inside each run directory by ``DataLogger.save_to_csv``.
TELEMETRY_FILENAME = "telemetry.csv"


class TelemetryNotFoundError(FileNotFoundError):
    """Raised when no telemetry CSV could be located."""


def resolve_telemetry_csv(
    arg: str | None,
    runs_root: Path | str = DEFAULT_RUNS_ROOT,
) -> Path:
    """Return the telemetry CSV path the caller should read."""
    runs_root = Path(runs_root)

    if arg is not None:
        candidate = Path(arg)
        if candidate.is_dir():
            csv_path = candidate / TELEMETRY_FILENAME
            if csv_path.is_file():
                return csv_path.resolve()
            raise TelemetryNotFoundError(
                _format_error([str(candidate), str(csv_path)])
            )
        if candidate.is_file():
            return candidate.resolve()
        raise TelemetryNotFoundError(_format_error([str(candidate)]))

    latest = _find_latest_run_csv(runs_root)
    if latest is not None:
        return latest

    raise TelemetryNotFoundError(
        _format_error([str(runs_root / "*" / TELEMETRY_FILENAME)])
    )


def _find_latest_run_csv(runs_root: Path) -> Path | None:
    """Return the most recently modified ``<runs_root>/*/telemetry.csv``."""
    if not runs_root.is_dir():
        return None
    candidates = [p for p in runs_root.glob(f"*/{TELEMETRY_FILENAME}") if p.is_file()]
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0].resolve()


def _format_error(searched: list[str]) -> str:
    """Compose the standard not-found message for the plotters."""
    bullets = "\n".join(f"  - {p}" for p in searched)
    return (
        "No telemetry CSV found. Searched:\n"
        f"{bullets}\n"
        "Run main.py first or pass a run directory / CSV file explicitly.\n"
        "Per-run artefacts live under runs/<YYYYmmdd_HHMMSS>__<wheel>_<sim>/"
        " (see config/run_profile/README.md)."
    )
