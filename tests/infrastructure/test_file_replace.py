"""Tests for replacing a file only after the new content is complete."""
from __future__ import annotations

import errno
import stat
from pathlib import Path

import pytest

from infrastructure.telemetry.file_replace import open_for_replace


def test_replaces_an_existing_file(tmp_path: Path) -> None:
    target = tmp_path / "telemetry.csv"
    target.write_text("old", encoding="utf-8")

    with open_for_replace(target) as fh:
        fh.write("new")
        assert target.read_text(encoding="utf-8") == "old"

    assert target.read_text(encoding="utf-8") == "new"
    assert list(tmp_path.iterdir()) == [target]


def test_failed_write_keeps_the_existing_file_and_the_written_part(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    target = tmp_path / "telemetry.csv"
    target.write_text("old", encoding="utf-8")

    with pytest.raises(OSError, match="No space left"), open_for_replace(target) as fh:
        fh.write("ne")
        raise OSError(errno.ENOSPC, "No space left on device")

    partial = tmp_path / "telemetry.csv.tmp"
    assert target.read_text(encoding="utf-8") == "old"
    assert partial.read_text(encoding="utf-8") == "ne"
    assert str(partial) in caplog.text

    with open_for_replace(target) as fh:
        fh.write("new")
    assert target.read_text(encoding="utf-8") == "new"
    assert list(tmp_path.iterdir()) == [target]


def test_never_replaces_a_read_only_file(tmp_path: Path) -> None:
    """With a fixed telemetry path, the target can be the finished recording of an earlier run."""
    target = tmp_path / "telemetry.csv"
    target.write_text("old", encoding="utf-8")
    target.chmod(stat.S_IREAD)

    with pytest.raises(PermissionError), open_for_replace(target) as fh:
        fh.write("new")

    assert target.read_text(encoding="utf-8") == "old"
    assert list(tmp_path.iterdir()) == [target]
