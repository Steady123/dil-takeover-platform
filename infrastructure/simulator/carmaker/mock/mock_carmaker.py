"""MockCarMakerParametric: thin simulator shell for tests."""
import time

from core.context import ControlLoopContext
from core.results import ControlCommand
from infrastructure.simulator.base_sim import BaseSimulator
from infrastructure.simulator.carmaker.mock.maneuvers import (
    ManeuverType,
    create_maneuver,
)


class MockCarMakerParametric(BaseSimulator):
    """Parametrised simulator mock for systematic validation of the steer-by-wire control.

    Delegates manoeuvre computation to a :class:`BaseManeuver` instance.
    """

    def __init__(
        self,
        maneuver: ManeuverType = ManeuverType.SINE,
        amplitude_deg: float = 90.0,
        vehicle_speed_kmh: float = 50.0,
        maneuver_delay_s: float = 2.0,
        maneuver_duration_s: float = 4.0,
    ):
        """Build the chosen manoeuvre object and store the vehicle speed."""
        self.start_time = time.perf_counter()
        self.vehicle_speed = vehicle_speed_kmh
        self.selector_ctrl = 0

        # Build the manoeuvre object (Strategy pattern).
        self._maneuver = create_maneuver(
            maneuver_type=maneuver,
            amplitude_deg=amplitude_deg,
            delay_s=maneuver_delay_s,
            duration_s=maneuver_duration_s,
        )

    def update_context(self, context: ControlLoopContext) -> None:
        """Write the current manoeuvre sample into the context."""
        elapsed = time.perf_counter() - self.start_time

        target_angle, target_vel = self._maneuver.calculate(elapsed)

        context.sim.target_angle = target_angle
        context.sim.target_velocity = target_vel

        # Pre-fill effective targets with the current raw values so that any
        # consumer that runs before _apply_target_mode() has a valid baseline.
        # The orchestrator overwrites these at the start of each step().
        context.sim.effective_target_angle = target_angle
        context.sim.effective_target_velocity = target_vel

        context.sim.vehicle_speed = self.vehicle_speed
        context.sim.distance_from_start_m = (self.vehicle_speed / 3.6) * elapsed
        context.sim.selector_ctrl = self.selector_ctrl
        context.sim.status = 1
        context.sim.is_active = True
        context.sim.update_seq += 1
        # In-process mock has no wire age — every cycle is fresh.
        context.sim.sample_age_s = 0.0

    def apply_command(self, command: ControlCommand) -> None:
        """Apply discrete simulator commands accepted by the mock."""
        if command.sim_selector_cmd is not None:
            self.selector_ctrl = int(command.sim_selector_cmd)

    def shutdown(self) -> None:
        """Mock needs no teardown — only fulfils the :class:`BaseSimulator` contract."""
        pass
