"""Tests for writing the telemetry buffer to disk."""
from __future__ import annotations

import errno

import pytest

from core.context import ControlLoopContext
from core.results import ControlCommand
from infrastructure.telemetry import data_logger
from infrastructure.telemetry.data_logger import DataLogger


def test_save_to_csv_raises_when_the_disk_is_full_and_keeps_the_buffer(
    tmp_path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The caller clears the buffer after a save, so it has to learn about the error."""
    logger = DataLogger()
    logger.log_frame(ControlLoopContext(), ControlCommand())

    def _full_disk(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(data_logger, "open", _full_disk, raising=False)

    with pytest.raises(OSError, match="No space left on device"):
        logger.save_to_csv(str(tmp_path / "telemetry.csv"))
    assert logger.frame_count == len(logger.data_buffer) == 1
