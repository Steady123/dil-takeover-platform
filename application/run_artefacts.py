"""Per-run artefact writer for telemetry, events and run metadata."""

from __future__ import annotations

import logging
import stat
from pathlib import Path

from config.run_profile import RunProfile
from infrastructure.logging_setup import setup_logging
from infrastructure.telemetry.data_logger import DataLogger
from infrastructure.telemetry.event_logger import EventLogger
from infrastructure.telemetry.run_manager import RunManager

logger = logging.getLogger(__name__)


class RunArtefactWriter:
    """Manage on-disk telemetry / event artefacts for a single run."""

    def __init__(
        self,
        profile: RunProfile,
        *,
        participant_id: str = "",
        condition: str = "",
    ) -> None:
        """Bind to the profile that selects the output path."""
        self._profile = profile
        self._participant_id = participant_id
        self._condition = condition
        self._run_dir: Path | None = None
        self._final_path: Path | None = None

    @property
    def run_dir(self) -> Path | None:
        """Resolved per-run directory (``None`` before first flush)."""
        return self._run_dir

    @property
    def final_path(self) -> Path | None:
        """Path to the final telemetry CSV (``None`` before first flush)."""
        return self._final_path

    def finalize(
        self,
        data_logger: DataLogger,
        event_logger: EventLogger,
    ) -> bool:
        """Flush buffered artefacts and make the final files read-only.

        Returns:
            ``False`` if a file could not be written. The buffers are kept, so that a
            later call can save the complete run.
        """
        if data_logger.frame_count == 0:
            return True
        try:
            run_dir = self._ensure_run_dir()
            events_path = run_dir / "events.csv"
            try:
                data_logger.save_to_csv(str(self._final_path))
            finally:
                # The small events file often still fits when telemetry does not.
                event_logger.save_to_csv(events_path)

            # Lock artefacts read-only to protect experiment records. Only after both
            # files are complete: a retry has to be able to overwrite the first attempt.
            for artefact in (self._final_path, events_path):
                self._make_read_only(Path(artefact))
            return True
        except Exception as e:  # noqa: BLE001 -- teardown and control loop must go on
            logger.error(
                "Could not save the run to %s: %s. %d frames and %d events are only in memory: "
                "the next successful attempt saves them, otherwise they are lost at program end.",
                self._run_dir or "a new run directory", e,
                data_logger.frame_count, len(event_logger.events),
            )
            return False

    def rotate(
        self,
        data_logger: DataLogger,
        event_logger: EventLogger,
    ) -> Path | None:
        """Finalize the current run and reset buffers for the next segment."""
        if data_logger.frame_count > 0:
            if not self.finalize(data_logger, event_logger):
                # Keep buffers and cached run directory intact when finalize fails.
                return None
            finalised: Path | None = self._run_dir
        else:
            finalised = None

        # Clear cached state so next _ensure_run_dir allocates a fresh dir.
        self._run_dir = None
        self._final_path = None

        data_logger.reset()
        event_logger.reset()
        event_logger.sync_clock(data_logger.start_time)

        return finalised

    # ------------------------------------------------------------------

    def _ensure_run_dir(self) -> Path:
        if self._run_dir is None:
            manager = RunManager(
                participant_id=self._participant_id,
                condition=self._condition,
            )
            telemetry_path = manager.resolve_telemetry_path(self._profile)
            self._run_dir = Path(telemetry_path).parent
            self._final_path = telemetry_path
            try:
                setup_logging(self._run_dir)
            except OSError as e:
                # Logging setup is convenience, never a hard requirement.
                logger.warning("logging setup failed for %s: %s", self._run_dir, e)
        return self._run_dir

    @staticmethod
    def _make_read_only(path: Path) -> None:
        try:
            current = path.stat().st_mode
            path.chmod(current & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
        except OSError as e:
            logger.warning("Could not mark artefact read-only (%s): %s", path, e)
