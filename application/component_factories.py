"""Concrete component factories used by the application composition root."""

from __future__ import annotations

from dataclasses import asdict

from config.run_profile import (
    AutoControlStrategy,
    RunProfile,
    SimulatorBackend,
    SteeringModel,
    TakeoverStrategy,
    WheelBackend,
)
from domain.algorithms.base import BaseControlStrategy, BaseTakeoverDetector
from infrastructure.hardware.base_wheel import BaseWheel
from infrastructure.simulator.base_sim import BaseSimulator


def build_wheel(profile: RunProfile) -> BaseWheel:
    """Return the wheel implementation selected by profile."""
    if profile.wheel == WheelBackend.SDL2:
        from infrastructure.hardware.sdl2_wheel import SDL2Wheel

        return SDL2Wheel()
    if profile.wheel == WheelBackend.MOCK:
        from infrastructure.hardware.mock import MockWheel

        return MockWheel(driver_input=profile.mock_wheel)
    raise ValueError(f"Unknown wheel backend: {profile.wheel}")


def build_simulator(profile: RunProfile) -> BaseSimulator:
    """Return the simulator implementation selected by profile."""
    if profile.simulator == SimulatorBackend.CARMAKER:
        from infrastructure.simulator.carmaker.carmaker_simulator_adapter import CarMakerSimulatorAdapter

        cfg = profile.carmaker_adapter
        return CarMakerSimulatorAdapter(
            worker_sleep_s=cfg.worker_sleep_s,
            warmup_reads=cfg.warmup_reads,
            stale_timeout_s=cfg.stale_timeout_s,
            testrun_name=cfg.testrun_name,
            auto_start=cfg.auto_start,
            auto_start_delay_s=cfg.auto_start_delay_s,
            verbose=False,
        )
    if profile.simulator == SimulatorBackend.MOCK:
        from infrastructure.simulator.carmaker.mock import MockCarMakerParametric

        cfg = profile.mock_sim
        return MockCarMakerParametric(
            maneuver=cfg.maneuver,
            amplitude_deg=cfg.amplitude_deg,
            vehicle_speed_kmh=cfg.vehicle_speed_kmh,
            maneuver_delay_s=cfg.maneuver_delay_s,
            maneuver_duration_s=cfg.maneuver_duration_s,
        )
    raise ValueError(f"Unknown simulator backend: {profile.simulator}")


def build_takeover_model(profile: RunProfile) -> BaseTakeoverDetector:
    """Return the takeover detector selected by profile."""
    if profile.takeover_strategy == TakeoverStrategy.THRESHOLD:
        from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel

        # Field names match one-to-one; splatting avoids drift when new
        # tuning fields are added.
        return ThresholdTakeoverModel(**asdict(profile.takeover))
    raise ValueError(f"Unknown takeover strategy: {profile.takeover_strategy}")


def build_steering_control(profile: RunProfile) -> BaseControlStrategy:
    """Return the auto-steering controller selected by profile."""
    if profile.auto_control_strategy == AutoControlStrategy.PID_CONTROLLER:
        from domain.algorithms.steering_control.pid_angle_controller import PidAngleController

        return PidAngleController(cfg=profile.pid)
    raise ValueError(f"Unknown auto-control strategy: {profile.auto_control_strategy}")


def build_steering_feel(profile: RunProfile) -> BaseControlStrategy:
    """Return the manual steering-feel model selected by profile."""
    if profile.steering_model == SteeringModel.SCHEDULED_STEERING_FEEL:
        from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel

        return ScheduledSteeringFeelModel(cfg=profile.scheduled_steering_feel)

    raise ValueError(f"Unknown steering model: {profile.steering_model}")
