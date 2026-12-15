"""Run-directory allocation and metadata/profile snapshot writing."""
from __future__ import annotations

import json
import logging
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from config.run_profile import RunProfile, dump_profile
from infrastructure.telemetry.run_schema import (
    PROFILE_FILE,
    RUN_METADATA_FILE,
    RUN_PROFILE_FILE,
    TELEMETRY_FILE,
    build_run_metadata,
)

logger = logging.getLogger(__name__)

# Default run-name marker emitted by ``RunProfile.telemetry_file``.
# Derived from a fresh ``RunProfile`` so the two stay in lock-step if the
# default ever changes. Any value other than this marker is treated as an
# explicit user override and left untouched (no auto-rename, no implicit
# run directory).
_DEFAULT_TELEMETRY_FILE = RunProfile().telemetry_file

# Directory (relative to the process working directory) under which run
# folders are created. Kept as a module constant so tests and tooling can
# import it. Resolution is CWD-based, so the caller is responsible for
# launching the application from a stable working directory if a fixed
# on-disk location is required.
DEFAULT_RUNS_ROOT = Path("runs")

class RunManager:
    """Allocate and populate per-run telemetry directories."""

    def __init__(
        self,
        runs_root: Path | str = DEFAULT_RUNS_ROOT,
        *,
        participant_id: str = "",
        condition: str = "",
    ) -> None:
        """Initialise the manager."""
        self.runs_root: Path = Path(runs_root)
        self.participant_id: str = participant_id
        self.condition: str = condition

    def create_run_dir(
        self,
        profile: RunProfile,
        now: datetime | None = None,
    ) -> Path:
        """Create a timestamped run directory and snapshot the profile."""
        created_at = now or datetime.now()
        ts = created_at.strftime("%Y%m%d_%H%M%S")
        wheel = profile.wheel.value
        sim = profile.simulator.value
        base_name = f"{ts}__{wheel}_{sim}"

        self.runs_root.mkdir(parents=True, exist_ok=True)

        run_dir = self.runs_root / base_name
        suffix = 1
        while run_dir.exists():
            suffix += 1
            run_dir = self.runs_root / f"{base_name}_{suffix:02d}"
        run_dir.mkdir()

        self._write_run_metadata(
            run_dir / RUN_METADATA_FILE, profile, created_at,
            participant_id=self.participant_id,
            condition=self.condition,
        )
        self._write_profile_snapshot(run_dir / PROFILE_FILE, profile)
        try:
            dump_profile(profile, run_dir / RUN_PROFILE_FILE)
        except (OSError, TypeError, ValueError) as e:
            # The telemetry is saved after this step and must not be lost for a convenience file.
            logger.warning("Could not save %s in %s: %s", RUN_PROFILE_FILE, run_dir, e)
        return run_dir.resolve()

    def resolve_telemetry_path(
        self,
        profile: RunProfile,
        now: datetime | None = None,
    ) -> Path:
        """Return the telemetry CSV path that the logger should write to."""
        if profile.telemetry_file == _DEFAULT_TELEMETRY_FILE:
            run_dir = self.create_run_dir(profile, now=now)
            return run_dir / TELEMETRY_FILE

        explicit = Path(profile.telemetry_file)
        explicit.parent.mkdir(parents=True, exist_ok=True)
        return explicit

    @staticmethod
    def _write_run_metadata(
        path: Path,
        profile: RunProfile,
        created_at: datetime,
        *,
        participant_id: str = "",
        condition: str = "",
    ) -> None:
        """Write schema and persistence metadata for a run directory."""
        with path.open("w", encoding="utf-8") as fh:
            json.dump(
                build_run_metadata(
                    profile, created_at,
                    participant_id=participant_id,
                    condition=condition,
                ),
                fh,
                indent=2,
                sort_keys=True,
            )

    @staticmethod
    def _write_profile_snapshot(path: Path, profile: RunProfile) -> None:
        """Serialise ``profile`` to ``path`` as pretty-printed JSON."""
        with path.open("w", encoding="utf-8") as fh:
            json.dump(_to_jsonable(profile), fh, indent=2, sort_keys=True)


def _to_jsonable(obj: Any) -> Any:
    """Convert dataclasses, enums and containers to JSON-safe values."""
    if isinstance(obj, Enum):
        return obj.value
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _to_jsonable(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, dict):
        return {str(k): _to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_to_jsonable(item) for item in obj]
    if isinstance(obj, str | int | float | bool) or obj is None:
        return obj
    return str(obj)
