"""Regression tests for fallbacks that should be visible in logs."""
from __future__ import annotations

import logging
import sys
from importlib import import_module
from unittest.mock import MagicMock

import pytest

from config.run_profile.backends import SteeringTargetMode
from core.context import ControlLoopContext
from core.enums import SystemState
from domain.orchestration.state_machine import StateMachine, StateMachineConfig


def test_invalid_carmaker_status_fallback_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    """Unknown simulator statuses fall back to IDLE but are logged once per value."""
    machine = StateMachine(
        StateMachineConfig(
            target_mode=SteeringTargetMode.FULL_RANGE,
            post_init_state=SystemState.AUTOMATED_DRIVING,
        ),
    )
    context = ControlLoopContext()
    context.sim.status = 99

    with caplog.at_level(logging.WARNING):
        machine.update(context)
        machine.update(context)

    messages = [
        record.message for record in caplog.records
        if record.name == "domain.orchestration.state_machine"
    ]
    assert messages == ["Unknown CarMaker SimStatus 99; treating simulator as IDLE"]
    assert context.flags.system_state == SystemState.INIT


def test_invalid_carmaker_conversion_fallbacks_are_logged(caplog: pytest.LogCaptureFixture) -> None:
    """CarMaker Tcl/error strings still default safely, but no longer silently."""
    pycarmaker_stub = MagicMock()
    with pytest.MonkeyPatch().context() as mp:
        mp.setitem(sys.modules, "pycarmaker", pycarmaker_stub)
        mp.setitem(sys.modules, "pycarmaker.pycarmaker", pycarmaker_stub)
        module = import_module("infrastructure.simulator.carmaker.carmaker_connection")

    module.CarMakerConnection.clear_conversion_warning_counts()
    with caplog.at_level(logging.WARNING):
        assert module.CarMakerConnection.safe_float("TclError", default=1.25) == 1.25
        assert module.CarMakerConnection.safe_int("TclError", default=-3) == -3

    messages = [
        record.message for record in caplog.records
        if record.name == "infrastructure.simulator.carmaker.carmaker_connection"
    ]
    assert len(messages) == 2
    assert messages[0].startswith("Invalid CarMaker float value 'TclError'; using default 1.25:")
    assert messages[1].startswith("Invalid CarMaker int value 'TclError'; using default -3:")


def test_invalid_carmaker_conversion_fallback_logs_are_throttled(caplog: pytest.LogCaptureFixture) -> None:
    """Repeated identical conversion failures are logged once, then periodically."""
    pycarmaker_stub = MagicMock()
    with pytest.MonkeyPatch().context() as mp:
        mp.setitem(sys.modules, "pycarmaker", pycarmaker_stub)
        mp.setitem(sys.modules, "pycarmaker.pycarmaker", pycarmaker_stub)
        module = import_module("infrastructure.simulator.carmaker.carmaker_connection")
        module.CarMakerConnection.clear_conversion_warning_counts()

        with caplog.at_level(logging.WARNING):
            for _ in range(101):
                assert module.CarMakerConnection.safe_float("stuck", default=0.0) == 0.0
                assert module.CarMakerConnection.safe_int("stuck", default=-1) == -1

    messages = [
        record.message for record in caplog.records
        if record.name == "infrastructure.simulator.carmaker.carmaker_connection"
    ]
    assert len(messages) == 4
    assert messages[0].startswith("Invalid CarMaker float value 'stuck'; using default 0.0:")
    assert messages[1].startswith("Invalid CarMaker int value 'stuck'; using default -1:")
    assert messages[2].startswith("Invalid CarMaker float value 'stuck'; using default 0.0 (seen 100 times):")
    assert messages[3].startswith("Invalid CarMaker int value 'stuck'; using default -1 (seen 100 times):")


def test_carmaker_shutdown_disconnects_after_interrupted_worker_stop() -> None:
    """KeyboardInterrupt from worker shutdown propagates after connection cleanup."""
    pycarmaker_stub = MagicMock()
    with pytest.MonkeyPatch().context() as mp:
        mp.setitem(sys.modules, "pycarmaker", pycarmaker_stub)
        mp.setitem(sys.modules, "pycarmaker.pycarmaker", pycarmaker_stub)
        module = import_module("infrastructure.simulator.carmaker.carmaker_simulator_adapter")

    adapter = module.CarMakerSimulatorAdapter.__new__(module.CarMakerSimulatorAdapter)
    adapter._worker = MagicMock()
    adapter._worker.stop.side_effect = KeyboardInterrupt
    adapter._conn = MagicMock()

    with pytest.raises(KeyboardInterrupt):
        adapter.shutdown()

    adapter._worker.stop.assert_called_once_with()
    adapter._conn.disconnect.assert_called_once_with()


def test_objbylane_missing_data_logs_once_per_state_transition(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ObjByLane missing-data warnings should be transition-based, not loop-spammed."""
    pycarmaker_stub = MagicMock()
    with pytest.MonkeyPatch().context() as mp:
        mp.setitem(sys.modules, "pycarmaker", pycarmaker_stub)
        mp.setitem(sys.modules, "pycarmaker.pycarmaker", pycarmaker_stub)
        module = import_module("infrastructure.simulator.carmaker.carmaker_worker")

    worker = module.CarMakerWorker.__new__(module.CarMakerWorker)
    worker._objbylane_missing_active = False

    with caplog.at_level(logging.INFO):
        worker._update_objbylane_availability_logging(None, None, None)
        worker._update_objbylane_availability_logging(None, None, None)
        worker._update_objbylane_availability_logging(42.0, None, None)
        worker._update_objbylane_availability_logging(float("nan"), None, None)
        worker._update_objbylane_availability_logging(float("nan"), None, None)

    messages = [
        record.message for record in caplog.records
        if record.name == "infrastructure.simulator.carmaker.carmaker_worker"
    ]
    assert messages == [
        "CarMaker ObjByLane data unavailable; cluster lead-object lanes will be hidden until data recovers",
        "CarMaker ObjByLane data recovered; cluster lead-object lanes are available again",
        "CarMaker ObjByLane data unavailable; cluster lead-object lanes will be hidden until data recovers",
    ]


def test_objbylane_optional_conversion_swallows_invalid_values_without_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ObjByLane conversion failures are expected and should not emit fallback warnings."""
    pycarmaker_stub = MagicMock()
    with pytest.MonkeyPatch().context() as mp:
        mp.setitem(sys.modules, "pycarmaker", pycarmaker_stub)
        mp.setitem(sys.modules, "pycarmaker.pycarmaker", pycarmaker_stub)
        module = import_module("infrastructure.simulator.carmaker.carmaker_worker")

    worker = module.CarMakerWorker.__new__(module.CarMakerWorker)
    with caplog.at_level(logging.WARNING):
        assert worker._safe_optional_obj_distance("TclError") is None
        assert worker._safe_optional_obj_distance("bad-value") is None

    messages = [
        record.message for record in caplog.records
        if record.name == "infrastructure.simulator.carmaker.carmaker_worker"
    ]
    assert messages == []
