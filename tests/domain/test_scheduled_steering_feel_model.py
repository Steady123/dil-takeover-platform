"""Tests for scheduled steering-feel model float torque output preservation."""

import pytest

from config.run_profile.algorithm_configs import ScheduledSteeringFeelConfig
from core.context import ControlLoopContext
from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel


def test_scheduled_steering_feel_keeps_fractional_torque() -> None:
    """Steering-feel output remains float until centralized FFB quantization."""
    cfg = ScheduledSteeringFeelConfig(
        spring_stiffness_low=1.5,
        spring_stiffness_high=1.5,
        angle_softsat_deg=1000.0,
        damper_low=0.0,
        damper_high=0.0,
        friction_static=0.0,
        friction_coulomb=0.0,
        standstill_speed_kmh=0.0,
        full_force_speed_kmh=10.0,
        standstill_factor=1.0,
        lateral_ff_enabled=False,
        total_max_force=30000.0,
        final_slew_rate=30000.0,
    )
    model = ScheduledSteeringFeelModel(cfg)
    context = ControlLoopContext()
    context.dt = 0.01
    context.wheel.angle = 1.0
    context.sim.vehicle_speed = 10.0

    command = model.calculate(context)

    assert command.ffb.constant_force == pytest.approx(-1.5, abs=0.01)


def test_standstill_debug_keeps_pre_and_post_clamp_values() -> None:
    """Standstill debug terms keep unclamped and clamped totals distinct."""
    cfg = ScheduledSteeringFeelConfig(
        spring_stiffness_low=500.0,
        spring_stiffness_high=500.0,
        angle_softsat_deg=1000.0,
        damper_low=0.0,
        damper_high=0.0,
        friction_static=0.0,
        friction_coulomb=0.0,
        standstill_speed_kmh=5.0,
        full_force_speed_kmh=10.0,
        standstill_factor=1.0,
        lateral_ff_enabled=False,
        total_max_force=100.0,
        final_slew_rate=30000.0,
    )
    model = ScheduledSteeringFeelModel(cfg)
    context = ControlLoopContext()
    context.dt = 0.01
    context.sim.vehicle_speed = 0.0

    # Prime standstill hold reference.
    context.wheel.angle = 0.0
    model.calculate(context)

    # Apply large hold error to force clamping.
    context.wheel.angle = 10.0
    model.calculate(context)

    assert context.strategy_debug["total_before_clamp"] < -100.0
    assert context.strategy_debug["total_after_clamp"] == pytest.approx(-100.0, abs=0.01)


def test_standstill_publishes_the_same_debug_columns_as_driving() -> None:
    """A missing key would leave telemetry cells empty; unused terms are 0.0."""
    model = ScheduledSteeringFeelModel(ScheduledSteeringFeelConfig())
    driving, standstill = ControlLoopContext(), ControlLoopContext()
    driving.sim.vehicle_speed = 50.0
    standstill.sim.vehicle_speed = 0.0

    model.calculate(driving)
    model.calculate(standstill)

    assert list(standstill.strategy_debug) == list(driving.strategy_debug) == [
        "speed_factor", "kp", "kd", "angle_soft", "centering_torque", "damping_torque",
        "velocity_damping", "friction_torque", "lateral_torque", "total_before_clamp",
        "total_after_clamp", "total_after_slew", "fallback_active",
    ]
    unused = ("speed_factor", "kp", "kd", "angle_soft", "velocity_damping", "lateral_torque")
    assert [standstill.strategy_debug[key] for key in unused] == [0.0] * 6
