"""Tests for deferred simulator start in the control loop."""

from __future__ import annotations

from types import SimpleNamespace

from application.app_builder import SessionComponents
from application.control_loop import ControlLoop
from config.run_profile import RunProfile
from core.context import ControlLoopContext
from core.results import ControlCommand
from infrastructure.simulator.base_sim import BaseSimulator
from infrastructure.telemetry.data_logger import DataLogger


class _FakeWheel:
    """Wheel stub that records startup ordering."""

    def __init__(self, events: list[str]) -> None:
        self._events = events

    def wake_up_sensors(self) -> None:
        self._events.append("wheel")

    def update_context(self, context: ControlLoopContext) -> None:
        del context

    def apply_command(self, command: ControlCommand) -> None:
        del command

    def ffb_snapshot(self) -> dict:
        return {}

    def shutdown(self) -> None:
        self._events.append("wheel_shutdown")


class _DeferredStartSimulator(BaseSimulator):
    """Simulator stub that records delayed starts."""

    def __init__(self, events: list[str]) -> None:
        self._events = events
        self.start_delay_s: float | None = None

    def update_context(self, context: ControlLoopContext) -> None:
        del context

    def apply_command(self, command: ControlCommand) -> None:
        del command

    def start_simulation(self, delay_s: float = 0.0) -> None:
        self.start_delay_s = delay_s
        self._events.append("start_simulation")

    def shutdown(self) -> None:
        self._events.append("sim_shutdown")


class _NoOverrideSimulator(BaseSimulator):
    """Concrete BaseSimulator implementation without a deferred-start override."""

    def update_context(self, context: ControlLoopContext) -> None:
        del context

    def apply_command(self, command: ControlCommand) -> None:
        del command

    def shutdown(self) -> None:
        return None


class _FakeDisplay:
    """Display stub that records initial snapshot publication."""

    def __init__(self, events: list[str]) -> None:
        self._events = events

    def update(self, context: ControlLoopContext, command: ControlCommand) -> None:
        del context, command
        self._events.append("display")

    def shutdown(self) -> None:
        self._events.append("display_shutdown")


class _FakeTimer:
    """Timer stub for a one-iteration ControlLoop.run()."""

    target_dt = 0.01
    measured_dt = 0.01
    total_ticks = 0
    deadline_misses = 0
    miss_rate_pct = 0.0

    def tick_start(self) -> None:
        self.total_ticks += 1

    def tick_end(self) -> None:
        return None


class _FakeArtefacts:
    """Artefact writer stub."""

    run_dir = None

    def finalize(self, logger, event_logger) -> None:
        del logger, event_logger


def _build_loop(events: list[str]) -> tuple[ControlLoop, _DeferredStartSimulator]:
    profile = RunProfile()
    profile.carmaker_adapter.auto_start_delay_s = 1.25
    simulator = _DeferredStartSimulator(events)
    display = _FakeDisplay(events)
    runtime = SimpleNamespace(
        display=display,
        timer=_FakeTimer(),
        event_logger=SimpleNamespace(
            detect_and_log=lambda *_args, **_kwargs: None,
            sync_clock=lambda _start_time: None,
        ),
        artefacts=_FakeArtefacts(),
    )
    components = SessionComponents(
        wheel=_FakeWheel(events),
        simulator=simulator,
        orchestrator=SimpleNamespace(),
        context=ControlLoopContext(),
        logger=DataLogger(),
        profile=profile,
        watchdog=None,
        display=display,
    )
    loop = ControlLoop(components, runtime=runtime)
    return loop, simulator


def test_control_loop_starts_simulator_after_initial_display(monkeypatch) -> None:
    """The delayed simulator start happens after Python-side readiness."""
    events: list[str] = []
    loop, simulator = _build_loop(events)

    def one_step(self):
        self._context.flags.safety_request_shutdown = True
        return ControlCommand()

    monkeypatch.setattr(ControlLoop, "step", one_step)

    loop.run()

    assert simulator.start_delay_s == 1.25
    assert events[:3] == ["wheel", "display", "start_simulation"]


def test_simulator_without_deferred_start_override_is_noop() -> None:
    """Mock-style simulators that do not override start_simulation are unaffected."""
    simulator = _NoOverrideSimulator()

    assert simulator.start_simulation(delay_s=5.0) is None
