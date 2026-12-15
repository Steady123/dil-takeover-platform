"""Tests for the accelerator value that the CarMaker adapter hands to its worker."""

from __future__ import annotations

import sys
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.results import ControlCommand


@pytest.fixture
def adapter(monkeypatch):
    """Return an adapter with a fake worker and without a CarMaker connection."""
    monkeypatch.setitem(sys.modules, "pycarmaker", MagicMock())
    monkeypatch.setitem(sys.modules, "pycarmaker.pycarmaker", MagicMock())
    module = import_module("infrastructure.simulator.carmaker.carmaker_simulator_adapter")
    instance = module.CarMakerSimulatorAdapter.__new__(module.CarMakerSimulatorAdapter)
    instance._worker = MagicMock()
    return instance


def _sent_gas(adapter, *, dm_brake: float = 0.0, **command) -> float | None:
    """Apply one command and return the gas argument of ``send_command()``."""
    adapter._worker.get_snapshot.return_value = SimpleNamespace(dm_gas=0.4, dm_brake=dm_brake)
    adapter.apply_command(ControlCommand(**command))
    adapter._worker.send_command.assert_called_once()
    return adapter._worker.send_command.call_args.args[1]


@pytest.mark.parametrize(
    ("override", "expected"),
    [(0.0, 0.0), (0.7, 0.7), (1.0, 1.0), (1.5, 1.0), (-0.1, 0.0)],
)
def test_override_replaces_ipgdriver_gas_and_is_clamped(adapter, override, expected) -> None:
    """The driver's share is sent as it is, limited to 0.0 to 1.0."""
    assert _sent_gas(adapter, sim_accel_override=override) == expected


def test_direct_accel_command_has_priority_over_override(adapter) -> None:
    """``sim_accel_cmd`` wins, also while the IPGDriver brakes."""
    assert _sent_gas(adapter, dm_brake=0.3, sim_accel_cmd=0.2, sim_accel_override=0.9) == 0.2


def test_override_is_zero_while_ipgdriver_brakes(adapter) -> None:
    """The gate sends 0.0, because ``None`` would request a DVA release."""
    assert _sent_gas(adapter, dm_brake=0.3, sim_accel_override=0.9) == 0.0


def test_no_accel_command_sends_none(adapter) -> None:
    """Without an accelerator command the gas channel is left to CarMaker."""
    assert _sent_gas(adapter) is None
