"""Profile validation for the auto-entry ramp and the startup centering."""

from __future__ import annotations

import pytest

from application.profile_validation import validate_profile
from config.run_profile import RunProfile


def test_negative_auto_entry_rate_is_rejected() -> None:
    profile = RunProfile()
    profile.blending.auto_entry_setpoint_max_rate_deg_s = -1.0

    with pytest.raises(ValueError, match="auto_entry_setpoint_max_rate_deg_s"):
        validate_profile(profile)


def test_negative_auto_entry_min_ramp_is_rejected() -> None:
    profile = RunProfile()
    profile.blending.auto_entry_setpoint_min_ramp_time_s = -0.1

    with pytest.raises(ValueError, match="auto_entry_setpoint_min_ramp_time_s"):
        validate_profile(profile)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tolerance_deg", 0.0),
        ("max_rate_deg_s", 0.0),
        ("max_torque", 0.0),
        ("max_torque", 32001.0),
        ("max_tracking_error_deg", 5.0),
        ("max_tracking_error_s", 0.0),
        ("settle_velocity_deg_s", 0.0),
        ("settle_time_s", 0.0),
        ("settle_timeout_s", 0.0),
        ("target_deg", float("nan")),
        ("target_deg", 600.0),
        ("target_deg", -536.0),
        ("max_tracking_error_deg", float("nan")),
    ],
)
def test_invalid_centering_values_are_rejected(field: str, value: float) -> None:
    profile = RunProfile()
    setattr(profile.startup_centering, field, value)

    with pytest.raises(ValueError, match=field):
        validate_profile(profile)


def test_invalid_values_ignored_when_disabled() -> None:
    profile = RunProfile()
    profile.startup_centering.enabled = False
    profile.startup_centering.max_rate_deg_s = 0.0

    validate_profile(profile)


def test_high_centering_torque_warns() -> None:
    profile = RunProfile()
    profile.startup_centering.max_torque = 9000.0

    with pytest.warns(UserWarning, match="max_torque"):
        validate_profile(profile)


def test_fast_centering_rate_warns() -> None:
    profile = RunProfile()
    profile.startup_centering.max_rate_deg_s = 40.0

    with pytest.warns(UserWarning, match="max_rate_deg_s"):
        validate_profile(profile)
