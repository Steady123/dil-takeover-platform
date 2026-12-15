"""Warnings of ``validate_profile()``: which settings raise them and what they name."""

from __future__ import annotations

import warnings

import pytest

from application.profile_validation import validate_profile
from config.hardware_config import HardwareConfig
from config.run_profile import RunProfile, SteeringTargetMode
from config.system_config import SystemConfig

RESTRICTED_MODES = (SteeringTargetMode.NO_MOVEMENT, SteeringTargetMode.MINOR_MOVEMENT)

# (section of RunProfile, field, config class in the message, minimum at 100 Hz, risk in the message)
# in the order in which the warnings are issued. The message for validation_cycles names no risk.
RESTRICTED_MINIMUMS = (
    ("re_engage", "grace_cycles", "ReEngageConfig", 20, "PID may not have converged"),
    ("re_engage", "validation_cycles", "ReEngageConfig", 10, ""),
    ("takeover", "startup_grace_cycles", "ThresholdDetectorConfig", 50, "Spurious HARD takeovers"),
    ("dwell", "min_override_dwell_cycles", "StateDwellConfig", 20, "Mode flutter"),
    ("dwell", "min_manual_dwell_cycles", "StateDwellConfig", 20, "immediate re-engage attempts"),
)


def _warning_texts(profile: RunProfile) -> list[str]:
    """Validate ``profile`` and return its warnings; each must be a UserWarning that points to the caller."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        validate_profile(profile)
    assert all(w.category is UserWarning and w.filename == __file__ for w in caught)
    return [str(w.message) for w in caught]


def _profile_at_restricted_minimums(target_mode: SteeringTargetMode) -> RunProfile:
    profile = RunProfile()
    profile.orchestrator.target_mode = target_mode
    for section, field, _, minimum, _ in RESTRICTED_MINIMUMS:
        setattr(getattr(profile, section), field, minimum)
    return profile


def test_default_profile_gives_no_warning() -> None:
    profile = RunProfile()

    assert profile.orchestrator.target_mode is SteeringTargetMode.FULL_RANGE
    assert _warning_texts(profile) == []


def test_takeover_velocity_threshold_above_c1_threshold_warns() -> None:
    profile = RunProfile()
    profile.takeover.torque_hard_threshold = 0.0
    profile.takeover.max_vel_error_deg_s = 60.0

    (text,) = _warning_texts(profile)

    assert "ThresholdDetectorConfig.max_vel_error_deg_s=60.0" in text
    assert "WatchdogConfig.mismatch_velocity_threshold=50.0" in text
    assert "driver intervention to be reported as a safety fault" in text


@pytest.mark.parametrize(
    ("max_vel_error_deg_s", "torque_hard_threshold"),
    [(50.0, 0.0), (60.0, 20000.0)],
    ids=["equal_thresholds", "torque_channel_enabled"],
)
def test_takeover_versus_c1_does_not_warn(max_vel_error_deg_s: float, torque_hard_threshold: float) -> None:
    profile = RunProfile()
    profile.takeover.max_vel_error_deg_s = max_vel_error_deg_s
    profile.takeover.torque_hard_threshold = torque_hard_threshold

    assert _warning_texts(profile) == []


def test_c2_cycle_budget_within_takeover_latch_window_warns() -> None:
    # ceil(10 deg / 1.5 deg per cycle) + 10 debounce cycles = 17 cycles
    profile = RunProfile()
    profile.watchdog.runaway_max_cycles = 17

    (text,) = _warning_texts(profile)

    assert "WatchdogConfig.runaway_max_cycles=17 is not greater than" in text
    assert "ceil(10.0 / 1.5) + 10 = 17" in text
    assert "driver intervention to be reported as a safety fault" in text

    profile.watchdog.runaway_max_cycles = 18
    assert _warning_texts(profile) == []


@pytest.mark.parametrize(
    ("field", "limit", "warning_value", "risk"),
    [
        (
            "stall_torque_threshold",
            HardwareConfig.MAX_SAFE_TORQUE_COMMAND,
            HardwareConfig.MAX_SAFE_TORQUE_COMMAND + 1,
            "B3 (TORQUE_VS_STALL, anti-pinch) can therefore never fire",
        ),
        (
            "mismatch_torque_threshold",
            HardwareConfig.MAX_SAFE_TORQUE_COMMAND,
            HardwareConfig.MAX_SAFE_TORQUE_COMMAND + 1,
            "C1 (TORQUE_DIRECTION_MISMATCH) can therefore never fire",
        ),
        (
            "endstop_buffer_deg",
            HardwareConfig.MAX_WHEEL_ROTATION_DEG / 2.0 - 0.1,
            HardwareConfig.MAX_WHEEL_ROTATION_DEG / 2.0,
            "spurious faults",
        ),
        ("runaway_angle_rate_deg", 0.01, 0.0, "would fire on every cycle"),
    ],
)
def test_watchdog_self_consistency_warns(field: str, limit: float, warning_value: float, risk: str) -> None:
    profile = RunProfile()
    profile.watchdog.runaway_max_cycles = 10_000  # keeps the separate C2 cycle-budget warning silent
    setattr(profile.watchdog, field, limit)
    assert _warning_texts(profile) == []

    setattr(profile.watchdog, field, warning_value)
    (text,) = _warning_texts(profile)
    assert f"WatchdogConfig.{field}={warning_value} " in text
    assert risk in text


@pytest.mark.parametrize("loop_hz", [100, 200])
@pytest.mark.parametrize("target_mode", RESTRICTED_MODES)
@pytest.mark.parametrize(("section", "field", "config_class", "minimum", "risk"), RESTRICTED_MINIMUMS)
def test_restricted_mode_warns_below_each_minimum(
    monkeypatch: pytest.MonkeyPatch,
    loop_hz: int,
    target_mode: SteeringTargetMode,
    section: str,
    field: str,
    config_class: str,
    minimum: int,
    risk: str,
) -> None:
    monkeypatch.setattr(SystemConfig, "LOOP_HZ", loop_hz)
    profile = _profile_at_restricted_minimums(target_mode)
    assert _warning_texts(profile) == []

    setattr(getattr(profile, section), field, minimum - 1)
    (text,) = _warning_texts(profile)

    factor = loop_hz // 100
    expected_start = (
        f"SteeringTargetMode={target_mode.value}: {config_class}.{field}={(minimum - 1) * factor} is below "
        f"the recommended minimum of {minimum * factor} ({minimum * 10} ms @ {loop_hz} Hz)."
    )
    assert text.startswith(expected_start)
    assert risk in text.removeprefix(expected_start)
    assert (text == expected_start) == (risk == "")


@pytest.mark.parametrize("target_mode", RESTRICTED_MODES)
def test_restricted_mode_reports_every_violation_in_order(target_mode: SteeringTargetMode) -> None:
    profile = _profile_at_restricted_minimums(target_mode)
    for section, field, *_ in RESTRICTED_MINIMUMS:
        setattr(getattr(profile, section), field, 0)

    texts = _warning_texts(profile)

    assert [text.split(": ")[1].split("=")[0] for text in texts] == [
        f"{config_class}.{field}" for _, field, config_class, *_ in RESTRICTED_MINIMUMS
    ]


def test_full_range_ignores_the_restricted_mode_minimums() -> None:
    profile = _profile_at_restricted_minimums(SteeringTargetMode.FULL_RANGE)
    for section, field, *_ in RESTRICTED_MINIMUMS:
        setattr(getattr(profile, section), field, 0)

    assert _warning_texts(profile) == []
