"""Scripted driver input: from the ``mock_wheel`` profile section to the state machine."""

from __future__ import annotations

import time
import warnings
from pathlib import Path

import pytest

from application.app_builder import build
from application.control_loop import ControlLoop
from application.profile_validation import validate_profile
from config.run_profile import MockPedal, MockWheelConfig, RunProfile, WheelBackend, load_profile

_EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "profiles" / "mock_takeover_example.json"


def _run(profile: RunProfile, monkeypatch, duration_s: float) -> list[tuple[float, str, str]]:
    """Run the control loop on a fake 100 Hz clock and return (time in s, kind, details) per event."""
    now_s = [0.0]
    monkeypatch.setattr(time, "perf_counter", lambda: now_s[0])
    loop = ControlLoop(build(profile))
    for cycle in range(round(duration_s * 100)):
        now_s[0] = cycle / 100.0
        loop.step()
    return [(event["time"], event["kind"], event["details"]) for event in loop._event_logger.events]


def test_example_profile_takes_over_and_hands_back(monkeypatch) -> None:
    events = _run(load_profile(_EXAMPLE), monkeypatch, duration_s=12.0)

    takeover_s, *_ = next(event for event in events if event[1:] == ("takeover_start", "BRAKE_PEDAL"))
    assert takeover_s == pytest.approx(4.1, abs=0.02)  # pedal_start_s plus hard_enter_cycles
    assert [details for _, kind, details in events if kind == "state_change"] == [
        "AUTOMATED_DRIVING->DRIVER_OVERRIDE",
        "DRIVER_OVERRIDE->MANUAL_DRIVING",
        "MANUAL_DRIVING->RE_ENGAGING",
        "RE_ENGAGING->AUTOMATED_DRIVING",
    ]


def test_default_profile_presses_nothing(monkeypatch) -> None:
    assert _run(RunProfile(), monkeypatch, duration_s=12.0) == []


def test_accelerator_with_default_times_causes_a_takeover(monkeypatch) -> None:
    profile = RunProfile(mock_wheel=MockWheelConfig(pedal=MockPedal.ACCELERATOR, pedal_value=1.0))

    events = _run(profile, monkeypatch, duration_s=4.0)

    assert [details for _, kind, details in events if kind == "takeover_start"] == ["FULL_THROTTLE"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("pedal_value", -0.1),
        ("pedal_value", 1.1),
        ("pedal_value", float("nan")),
        ("pedal_start_s", -1.0),
        ("pedal_duration_s", -1.0),
        ("autopilot_button_time_s", -1.0),
        ("autopilot_button_time_s", float("inf")),
    ],
)
def test_out_of_range_values_are_rejected(field, value) -> None:
    with pytest.raises(ValueError, match=f"mock_wheel.{field}"):
        validate_profile(RunProfile(mock_wheel=MockWheelConfig(**{field: value})))


def test_warns_only_if_input_is_set_for_another_wheel() -> None:
    with pytest.warns(UserWarning, match="mock_wheel is set, but wheel=SDL2"):
        validate_profile(
            RunProfile(wheel=WheelBackend.SDL2, mock_wheel=MockWheelConfig(pedal_value=0.5))
        )
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        validate_profile(RunProfile(wheel=WheelBackend.SDL2))
        validate_profile(RunProfile(mock_wheel=MockWheelConfig(pedal_value=0.5)))
