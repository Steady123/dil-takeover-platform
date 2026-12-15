"""Tests for the pure startup wheel-centering logic (scripted angles, no physics)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from config.run_profile import PIDConfig, StartupCenteringConfig
from domain.orchestration.wheel_centering import CenteringStatus, WheelCentering

_DT = 0.01
_START = 60.0
_RAMP_S = 9.0  # 1.5 * 60 deg / 10 deg/s


def _centering(**overrides) -> WheelCentering:
    return WheelCentering(replace(StartupCenteringConfig(), **overrides), PIDConfig())


def _run(centering, angle_for, velocity_for=lambda elapsed: 0.0, *, until=None, max_steps=3000):
    """Step until a terminal status (or ``until(elapsed)``); return all steps."""
    steps = []
    setpoint = None
    for _ in range(max_steps):
        angle = angle_for(setpoint)
        result = centering.step(angle, velocity_for(centering.elapsed_s), _DT, emergency_stop=False)
        steps.append(result)
        setpoint = result.setpoint_deg
        if result.status is not CenteringStatus.RUNNING:
            break
        if until is not None and until(centering.elapsed_s):
            break
    return steps


def _follow(setpoint):
    """Ideal wheel: sits on the previous cycle's setpoint."""
    return _START if setpoint is None else setpoint


def test_start_disabled_skips():
    assert _centering(enabled=False).start(_START) is CenteringStatus.SKIPPED_DISABLED


@pytest.mark.parametrize("angle", [4.0, -5.0])
def test_start_within_tolerance_skips(angle):
    assert _centering().start(angle) is CenteringStatus.SKIPPED_WITHIN_TOLERANCE


def test_ramp_duration_follows_rate():
    centering = _centering()

    assert centering.start(_START) is CenteringStatus.RUNNING
    assert centering.ramp_duration_s == pytest.approx(_RAMP_S)


def test_setpoint_starts_at_wheel_and_ends_at_target():
    centering = _centering()
    centering.start(_START)

    steps = _run(centering, _follow, until=lambda elapsed: elapsed >= _RAMP_S + 0.05)

    assert steps[0].setpoint_deg == pytest.approx(_START, abs=0.1)
    assert steps[-1].setpoint_deg == pytest.approx(0.0, abs=1e-6)


def test_torque_is_clamped():
    centering = _centering()
    centering.start(_START)

    steps = _run(centering, lambda _sp: _START)

    assert max(abs(step.torque) for step in steps) <= 4000.0
    assert max(abs(step.torque) for step in steps) == pytest.approx(4000.0)


def test_blocked_wheel_aborts():
    centering = _centering()
    centering.start(_START)

    steps = _run(centering, lambda _sp: _START)

    assert steps[-1].status is CenteringStatus.ABORTED_BLOCKED
    assert steps[-1].torque == 0.0
    assert centering.elapsed_s < _RAMP_S


def test_timeout_aborts():
    centering = _centering()
    centering.start(_START)

    # Wheel creeps (6 deg/s > settle_velocity_deg_s) but never reaches the band:
    # neither stalled nor settled, so only the timeout can end the routine.
    steps = _run(
        centering,
        lambda sp: _START if sp is None else max(sp, 8.0),
        velocity_for=lambda _elapsed: 6.0,
    )

    assert steps[-1].status is CenteringStatus.ABORTED_TIMEOUT
    assert steps[-1].torque == 0.0
    assert centering.elapsed_s == pytest.approx(_RAMP_S + 5.0, abs=0.02)


def test_settle_requires_low_velocity():
    centering = _centering()
    centering.start(_START)

    steps = _run(
        centering,
        _follow,
        velocity_for=lambda elapsed: 20.0 if elapsed >= _RAMP_S else 0.0,
        until=lambda elapsed: elapsed >= _RAMP_S + 0.5,
    )

    assert steps[-1].status is CenteringStatus.RUNNING


def test_centered_after_settle_time():
    centering = _centering()
    centering.start(_START)

    steps = _run(centering, _follow)

    assert steps[-1].status is CenteringStatus.CENTERED
    assert steps[-1].torque == 0.0
    assert centering.elapsed_s == pytest.approx(_RAMP_S + 0.3, abs=0.02)


def test_emergency_stop_aborts_immediately():
    centering = _centering()
    centering.start(_START)

    result = centering.step(_START, 0.0, _DT, emergency_stop=True)

    assert result.status is CenteringStatus.ABORTED_EMERGENCY_STOP
    assert result.torque == 0.0


def test_terminal_status_is_sticky():
    centering = _centering()
    centering.start(_START)
    centering.step(_START, 0.0, _DT, emergency_stop=True)

    later = centering.step(30.0, 0.0, _DT, emergency_stop=False)

    assert later.status is CenteringStatus.ABORTED_EMERGENCY_STOP
    assert later.torque == 0.0


@pytest.mark.parametrize("start", [10.0, -10.0, 540.0])
def test_held_wheel_aborts_after_max_tracking_error_s_at_the_clamp(start):
    """A hand holding the wheel is pushed at the torque clamp for at most max_tracking_error_s."""
    centering = _centering()
    centering.start(start)

    steps = []
    for _ in range(int(120.0 / _DT)):
        result = centering.step(start, 0.0, _DT, emergency_stop=False)
        steps.append(result)
        if result.status is not CenteringStatus.RUNNING:
            break

    assert steps[-1].status is CenteringStatus.ABORTED_BLOCKED
    saturated_s = _DT * sum(1 for step in steps if abs(step.torque) >= 0.9 * 4000.0)
    assert saturated_s <= 2.0 + 2 * _DT
