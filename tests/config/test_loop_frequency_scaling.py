from __future__ import annotations

from collections.abc import Iterator
from dataclasses import asdict, dataclass, field, fields, is_dataclass

import pytest

from config.run_profile import (
    ReEngageConfig,
    RunProfile,
    StateDwellConfig,
    ThresholdDetectorConfig,
    WatchdogConfig,
)
from config.system_config import SystemConfig


@pytest.mark.parametrize(
    ("reference_cycles", "loop_hz", "expected"),
    [
        (20, 100, 20),
        (20, 200, 40),
        (20, 500, 100),
        (1, 150, 2),
    ],
)
def test_scale_cycle_count_preserves_reference_duration(
    reference_cycles: int,
    loop_hz: int,
    expected: int,
) -> None:
    assert SystemConfig.scale_cycle_count(reference_cycles, loop_hz) == expected


def test_scaled_profile_converts_cycle_and_per_cycle_values_without_mutation() -> None:
    profile = RunProfile(
        takeover=ThresholdDetectorConfig(
            startup_grace_cycles=100,
            hard_enter_cycles=10,
            hard_exit_cycles=20,
            soft_enter_cycles=5,
            soft_exit_cycles=10,
        ),
        re_engage=ReEngageConfig(validation_cycles=20, grace_cycles=100),
        dwell=StateDwellConfig(
            min_override_dwell_cycles=11,
            min_manual_dwell_cycles=23,
        ),
        watchdog=WatchdogConfig(),
    )

    runtime = profile.scaled_for_loop_hz(200)

    assert runtime.takeover.startup_grace_cycles == 200
    assert runtime.takeover.hard_enter_cycles == 20
    assert runtime.takeover.hard_exit_cycles == 40
    assert runtime.takeover.soft_enter_cycles == 10
    assert runtime.takeover.soft_exit_cycles == 20
    assert runtime.re_engage.validation_cycles == 40
    assert runtime.re_engage.grace_cycles == 200
    assert runtime.dwell.min_override_dwell_cycles == 22
    assert runtime.dwell.min_manual_dwell_cycles == 46

    assert runtime.watchdog.max_loop_dt_s == pytest.approx(0.010)
    assert runtime.watchdog.loop_overrun_max_cycles == 10
    assert runtime.watchdog.stale_sim_max_cycles == 100
    assert runtime.watchdog.endstop_max_cycles == 40
    assert runtime.watchdog.stall_max_cycles == 100
    assert runtime.watchdog.mismatch_max_cycles == 100
    assert runtime.watchdog.runaway_angle_rate_deg == pytest.approx(0.75)
    assert runtime.watchdog.runaway_max_cycles == 40
    assert runtime.watchdog.stuck_fault_max_cycles == 1000
    assert runtime.watchdog.max_sample_age_s == profile.watchdog.max_sample_age_s

    assert profile.takeover.hard_enter_cycles == 10
    assert profile.re_engage.validation_cycles == 20
    assert profile.watchdog.max_loop_dt_s == pytest.approx(0.020)


def _leaves(section: dict, path: str = "") -> Iterator[tuple[str, object]]:
    """Yield the dotted path and the value of every setting in ``asdict(profile)``."""
    for name, value in section.items():
        if isinstance(value, dict):
            yield from _leaves(value, f"{path}{name}.")
        else:
            yield f"{path}{name}", value


def _set_cycle_counts(config: object, value: int) -> None:
    """Set every ``*_cycles`` field of a config dataclass and its nested dataclasses."""
    for item in fields(config):
        if is_dataclass(getattr(config, item.name)):
            _set_cycle_counts(getattr(config, item.name), value)
        elif item.name.endswith("_cycles"):
            setattr(config, item.name, value)


def test_every_cycle_field_of_the_profile_is_scaled_and_nothing_else_changes() -> None:
    profile = RunProfile()
    # Some counts default to 0, which looks the same scaled and unscaled.
    _set_cycle_counts(profile, 7)
    before = dict(_leaves(asdict(profile)))
    after = dict(_leaves(asdict(profile.scaled_for_loop_hz(200))))

    expected = dict(before)
    cycle_fields = [path for path in before if path.endswith("_cycles")]
    assert cycle_fields
    for path in cycle_fields:
        expected[path] = 14
    for path in ("watchdog.max_loop_dt_s", "watchdog.runaway_angle_rate_deg"):
        expected[path] = before[path] / 2

    assert after == expected
    assert dict(_leaves(asdict(profile))) == before


def test_new_cycle_field_needs_no_registration() -> None:
    @dataclass
    class InnerConfig:
        hold_cycles: int = 7

    @dataclass
    class NewFeatureConfig:
        wait_cycles: int = 20
        wait_time_s: float = 0.2
        inner: InnerConfig = field(default_factory=InnerConfig)

    @dataclass
    class ExtendedProfile(RunProfile):
        new_feature: NewFeatureConfig = field(default_factory=NewFeatureConfig)

    runtime = ExtendedProfile().scaled_for_loop_hz(200)

    assert runtime.new_feature == NewFeatureConfig(
        wait_cycles=40, wait_time_s=0.2, inner=InnerConfig(hold_cycles=14)
    )


def test_changing_the_scaled_copy_leaves_the_profile_unchanged() -> None:
    profile = RunProfile()
    runtime = profile.scaled_for_loop_hz(100)
    assert runtime == profile

    runtime.pid.Kp += 1.0
    runtime.watchdog.stall_max_cycles += 1
    runtime.fault_injection.steering.seat_relay_vibration.channels.append(3)

    assert profile == RunProfile()


def test_negative_cycle_count_is_reported_with_its_field_name() -> None:
    profile = RunProfile(re_engage=ReEngageConfig(grace_cycles=-1))
    with pytest.raises(ValueError, match=r"ReEngageConfig\.grace_cycles must be non-negative, got -1"):
        profile.scaled_for_loop_hz(100)


def test_cycle_scaling_rejects_invalid_rate_and_negative_counts() -> None:
    with pytest.raises(ValueError, match="positive finite"):
        SystemConfig.scale_cycle_count(10, 0)
    with pytest.raises(ValueError, match="non-negative"):
        SystemConfig.scale_cycle_count(-1, 200)
