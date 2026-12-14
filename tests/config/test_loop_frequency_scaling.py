from __future__ import annotations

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
        re_engage=ReEngageConfig(validation_cycles=20, grace_cycles=100, release_check_cycles=15),
        dwell=StateDwellConfig(
            min_override_dwell_cycles=11,
            min_manual_dwell_cycles=23,
        ),
        watchdog=WatchdogConfig(),
    )

    runtime = profile.scaled_for_loop_hz(200)
    assert runtime.re_engage.release_check_cycles == 30
    assert profile.re_engage.release_check_cycles == 15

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


def test_cycle_scaling_rejects_invalid_rate_and_negative_counts() -> None:
    with pytest.raises(ValueError, match="positive finite"):
        SystemConfig.scale_cycle_count(10, 0)
    with pytest.raises(ValueError, match="non-negative"):
        SystemConfig.scale_cycle_count(-1, 200)
