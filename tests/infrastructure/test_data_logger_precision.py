"""Tests for the rounding of the debug columns in the telemetry logger."""
from __future__ import annotations

import math

import pytest

from core.context import ControlLoopContext
from core.results import ControlCommand, FFBCommand
from infrastructure.telemetry.data_logger import DataLogger


def _logged_row(context: ControlLoopContext) -> dict:
    """Return the buffered telemetry row for ``context``."""
    logger = DataLogger()
    logger.log_frame(context, ControlCommand(ffb=FFBCommand()))
    return logger.data_buffer[0]


def _logged_debug_value(value):
    """Return what the logger stores for one ``strategy_debug`` value."""
    context = ControlLoopContext()
    context.strategy_debug["x"] = value
    return _logged_row(context)["dbg_x"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.04, 0.04), (0.449, 0.449), (0.96, 0.96), (-0.0312, -0.0312), (1234.56789, 1234.5679)],
)
def test_debug_floats_keep_four_decimals(value, expected):
    assert _logged_debug_value(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(True, 1), (False, 0), (3, 3.0), ("RAMPING", "RAMPING"), (math.inf, math.inf), (-math.inf, -math.inf)],
)
def test_other_debug_values_are_not_rounded(value, expected):
    logged = _logged_debug_value(value)

    assert logged == expected
    assert type(logged) is type(expected)


def test_debug_nan_stays_nan():
    assert math.isnan(_logged_debug_value(math.nan))


def test_takeover_debug_torque_keeps_one_decimal():
    context = ControlLoopContext()
    context.takeover_debug["to_torque_est"] = 12.3456

    assert _logged_row(context)["to_torque_est"] == 12.3
