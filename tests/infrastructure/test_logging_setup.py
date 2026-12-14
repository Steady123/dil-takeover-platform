"""Unit tests for :func:`infrastructure.logging_setup.setup_logging`."""
from __future__ import annotations

import logging
from pathlib import Path

from infrastructure.logging_setup import setup_logging


def _our_handlers() -> list[logging.Handler]:
    """Return the handlers ``setup_logging`` attached to the root logger."""
    return [h for h in logging.getLogger().handlers
            if getattr(h, "_simulator_setup_handler", False)]


def test_setup_logging_creates_run_dir_and_file(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    log_path = setup_logging(run_dir)

    assert run_dir.is_dir()
    assert log_path == run_dir / "app.log"
    assert log_path.exists()


def test_setup_logging_is_idempotent(tmp_path: Path) -> None:
    setup_logging(tmp_path / "first")
    handlers_after_first = list(_our_handlers())
    setup_logging(tmp_path / "second")
    handlers_after_second = list(_our_handlers())

    # Both calls install exactly the same number of handlers (1 stream + 1 file).
    assert len(handlers_after_first) == 2
    assert len(handlers_after_second) == 2


def test_logged_message_reaches_file(tmp_path: Path) -> None:
    log_path = setup_logging(tmp_path / "run")
    logging.getLogger("test_logging_setup").error("boom %s", 42)

    # Force the file handler to flush its buffer.
    for handler in _our_handlers():
        handler.flush()

    contents = log_path.read_text(encoding="utf-8")
    assert "boom 42" in contents
    assert "ERROR" in contents
