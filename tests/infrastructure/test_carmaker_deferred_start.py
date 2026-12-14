"""Tests for deferred CarMaker TestRun starts."""

from __future__ import annotations

import importlib
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

from config import CarMakerConfig


class _FakeQuantity:
    """Minimal pycarmaker Quantity replacement."""

    FLOAT = object()
    INT = object()

    def __init__(self, name, kind, *_args):
        del kind
        self.name = name
        self.data = 0 if name == CarMakerConfig.READ_SIM_STATUS else None


class _FakeCarMaker:
    """Record commands sent through the CarMaker Tcl interface."""

    instances: list[_FakeCarMaker] = []

    def __init__(self, host, port):
        self.host = host
        self.port = port
        self.sent: list[str] = []
        _FakeCarMaker.instances.append(self)

    def connect(self):
        return None

    def send(self, command: str):
        self.sent.append(command)
        return b"OK"

    def subscribe(self, quantity):
        del quantity

    def read(self):
        return None

    def DVA_release(self):
        return None


def _load_connection_module(monkeypatch):
    pycarmaker_stub = SimpleNamespace(
        CarMaker=_FakeCarMaker,
        Quantity=_FakeQuantity,
    )
    monkeypatch.setitem(sys.modules, "pycarmaker", MagicMock())
    monkeypatch.setitem(sys.modules, "pycarmaker.pycarmaker", pycarmaker_stub)
    module = importlib.import_module(
        "infrastructure.simulator.carmaker.carmaker_connection"
    )
    return importlib.reload(module)


def test_connection_loads_testrun_without_immediate_start(monkeypatch) -> None:
    """Connection setup loads the TestRun but defers StartSim."""
    _FakeCarMaker.instances.clear()
    module = _load_connection_module(monkeypatch)

    conn = module.CarMakerConnection(
        warmup_reads=0,
        testrun_name="Maneuvers/Test",
        auto_start=True,
    )

    fake_cm = _FakeCarMaker.instances[-1]
    assert fake_cm.sent == ['LoadTestRun "Maneuvers/Test"\r']

    conn.start_simulation(delay_s=0.0)

    assert fake_cm.sent == ['LoadTestRun "Maneuvers/Test"\r', "StartSim\r"]


def test_connection_does_not_start_when_auto_start_disabled(monkeypatch) -> None:
    """Disabled auto-start keeps StartSim suppressed even when requested later."""
    _FakeCarMaker.instances.clear()
    module = _load_connection_module(monkeypatch)

    conn = module.CarMakerConnection(
        warmup_reads=0,
        testrun_name="Maneuvers/Test",
        auto_start=False,
    )

    conn.start_simulation(delay_s=0.0)

    assert _FakeCarMaker.instances[-1].sent == ['LoadTestRun "Maneuvers/Test"\r']
