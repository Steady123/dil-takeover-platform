"""Tests that every selectable backend is built explicitly and unknown values fail."""

from __future__ import annotations

from dataclasses import replace

import pytest

from application.app_builder import _build_display
from application.component_factories import (
    build_simulator,
    build_steering_control,
    build_steering_feel,
    build_takeover_model,
    build_wheel,
)
from config.run_profile import RunProfile, ThresholdDetectorConfig
from infrastructure.hardware.mock import MockWheel
from infrastructure.simulator.carmaker.mock import MockCarMakerParametric


def test_mock_backends_are_the_default() -> None:
    profile = RunProfile()

    assert isinstance(build_wheel(profile), MockWheel)
    assert isinstance(build_simulator(profile), MockCarMakerParametric)


def test_takeover_model_uses_the_profile_values() -> None:
    profile = RunProfile(takeover=ThresholdDetectorConfig(max_angle_error_abs_deg=12.5))

    assert build_takeover_model(profile).cfg == profile.takeover


@pytest.mark.parametrize(
    ("factory", "field"),
    [
        (build_wheel, "wheel"),
        (build_simulator, "simulator"),
        (build_takeover_model, "takeover_strategy"),
        (build_steering_control, "auto_control_strategy"),
        (build_steering_feel, "steering_model"),
        (_build_display, "display_mode"),
    ],
)
def test_unhandled_selector_value_raises(factory, field) -> None:
    """A new enum member without a factory branch must not fall back silently."""
    profile = replace(RunProfile(), **{field: "NOT_IMPLEMENTED"})

    with pytest.raises(ValueError, match="NOT_IMPLEMENTED"):
        factory(profile)
