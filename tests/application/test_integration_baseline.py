"""Integrationstests: Loop-Stabilitaet und Timing."""
from config.run_profile import ManeuverType
from config.run_profile.algorithm_configs import (
    PIDConfig,
    ScheduledSteeringFeelConfig,
    ThresholdDetectorConfig,
)
from core.context import ControlLoopContext
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel
from domain.algorithms.takeover_detection.threshold_takeover_model import ThresholdTakeoverModel
from domain.orchestration.steering_orchestrator import SteeringOrchestrator
from infrastructure.hardware.mock import MockWheel
from infrastructure.simulator.carmaker.mock import MockCarMakerParametric

# =================================================================
# Baseline-Tests (Loop-Stabilitaet & Timing)
# =================================================================

class TestBaselineIntegration:
    """Smoke-Tests fuer Baseline-Integration."""

    def test_context_populated_after_loop(self):
        wheel = MockWheel(sine_test_mode=True)
        simulator = MockCarMakerParametric(
            maneuver=ManeuverType.SINE, amplitude_deg=45.0, vehicle_speed_kmh=80.0,
        )
        router = SteeringOrchestrator(
            takeover_strategy=ThresholdTakeoverModel(cfg=ThresholdDetectorConfig()),
            auto_control_strategy=PidAngleController(cfg=PIDConfig()),
            steering_feel_strategy=ScheduledSteeringFeelModel(cfg=ScheduledSteeringFeelConfig()),
        )
        context = ControlLoopContext()

        for _ in range(500):
            context.reset_flags()
            simulator.update_context(context)
            wheel.update_context(context)
            command = router.step(context)
            wheel.apply_command(command)

        assert context.sim.is_active is True
        assert context.wheel.angle != 0.0
        assert context.dt > 0.0
