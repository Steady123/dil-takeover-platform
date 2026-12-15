"""Tests for the paced startup-centering runner (fake clock, MockWheel physics)."""

from __future__ import annotations

import pytest

from application.startup_centering import run_startup_centering
from config.hardware_config import HardwareConfig
from config.run_profile import PIDConfig, StartupCenteringConfig
from domain.orchestration.wheel_centering import CenteringStatus
from infrastructure.hardware.mock.mock_buttons import MockButtonConfig
from infrastructure.hardware.mock.mock_wheel import MockWheel


class _FakeClock:
    """Clock that only advances when the runner sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps = 0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps += 1
        self.now += seconds


class _RecordingMockWheel(MockWheel):
    """MockWheel that records every command and can fail on demand."""

    def __init__(self, *args, fail_on_read: int = 0, failure: BaseException | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.commands = []
        self.reads = 0
        self._fail_on_read = fail_on_read
        self._failure = failure

    def update_context(self, context):
        self.reads += 1
        if self._fail_on_read and self.reads >= self._fail_on_read:
            raise self._failure
        super().update_context(context)

    def apply_command(self, command):
        self.commands.append(command)
        super().apply_command(command)


class _UnconfirmedWheel(_RecordingMockWheel):
    @property
    def steering_reading_confirmed(self) -> bool:
        return False


def _run(wheel, cfg=None, *, loop_hz=100.0, report=None):
    clock = _FakeClock()
    lines = [] if report is None else report
    status = run_startup_centering(
        wheel,
        cfg or StartupCenteringConfig(),
        PIDConfig(),
        action_map=HardwareConfig.ACTION_MAP,
        loop_hz=loop_hz,
        clock=clock,
        sleep=clock.sleep,
        report=lines.append,
    )
    return status, clock


@pytest.mark.parametrize("start_deg", [90.0, -90.0, 450.0, -450.0])
def test_mock_wheel_converges(start_deg):
    wheel = _RecordingMockWheel()
    wheel.angle = start_deg

    status, clock = _run(wheel)

    assert status is CenteringStatus.CENTERED
    assert abs(wheel.angle) <= 5.0
    assert max(abs(c.ffb.constant_force) for c in wheel.commands) <= 4000.0
    assert wheel.commands[-1].ffb.constant_force == 0.0
    assert clock.sleeps > 0


def test_converges_at_50_hz():
    wheel = _RecordingMockWheel()
    wheel.angle = 90.0

    status, _clock = _run(wheel, loop_hz=50.0)

    assert status is CenteringStatus.CENTERED
    assert abs(wheel.angle) <= 5.0


def test_progress_is_reported():
    wheel = _RecordingMockWheel()
    wheel.angle = 90.0
    lines = []

    _run(wheel, report=lines)

    assert len(lines) >= 10  # ramp of 13.5 s, about one line per second


def test_disabled_does_no_wheel_io():
    wheel = _RecordingMockWheel()
    wheel.angle = 90.0

    status, _clock = _run(wheel, StartupCenteringConfig(enabled=False))

    assert status is CenteringStatus.SKIPPED_DISABLED
    assert wheel.reads == 0
    assert wheel.commands == []


def test_within_tolerance_does_not_move_the_wheel():
    wheel = _RecordingMockWheel()
    wheel.angle = 3.0

    status, _clock = _run(wheel)

    assert status is CenteringStatus.SKIPPED_WITHIN_TOLERANCE
    assert all(c.ffb.constant_force == 0.0 for c in wheel.commands)


def test_unconfirmed_sensor_skips_without_torque():
    wheel = _UnconfirmedWheel()
    wheel.angle = 60.0
    lines = []

    status, _clock = _run(wheel, report=lines)

    assert status is CenteringStatus.SKIPPED_UNCONFIRMED_SENSOR
    assert all(c.ffb.constant_force == 0.0 for c in wheel.commands)
    assert any("steering axis" in line for line in lines)


def test_held_emergency_button_aborts_with_zero_torque():
    wheel = _RecordingMockWheel(
        button_config=MockButtonConfig(held_buttons=[HardwareConfig.BUTTON_MAP["WARN"]])
    )
    wheel.angle = 60.0

    status, _clock = _run(wheel)

    assert status is CenteringStatus.ABORTED_EMERGENCY_STOP
    assert wheel.commands[-1].ffb.constant_force == 0.0
    assert all(c.ffb.constant_force == 0.0 for c in wheel.commands)


@pytest.mark.parametrize("failure", [RuntimeError("usb gone"), KeyboardInterrupt()])
def test_exception_still_zeroes_torque(failure):
    wheel = _RecordingMockWheel(fail_on_read=3, failure=failure)
    wheel.angle = 60.0

    with pytest.raises(type(failure)):
        _run(wheel)

    assert any(c.ffb.constant_force != 0.0 for c in wheel.commands)
    assert wheel.commands[-1].ffb.constant_force == 0.0
