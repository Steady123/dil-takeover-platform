"""MockWheel: virtual steering wheel for tests without physical hardware."""
import math
import time

from config.run_profile.mock_wheel_config import MockWheelConfig
from core.context import ControlLoopContext
from core.results import ControlCommand
from infrastructure.hardware.base_wheel import BaseWheel
from infrastructure.hardware.mock.mock_buttons import MockButtonConfig, MockButtons
from infrastructure.hardware.mock.mock_pedals import MockPedals


class MockWheel(BaseWheel):
    """Virtual steering wheel with physics engine and delegated input simulators."""

    def __init__(
        self,
        sine_test_mode: bool = False,
        driver_input: MockWheelConfig | None = None,
        button_config: MockButtonConfig | None = None,
    ):
        """Initialise MockWheel with physics defaults and delegated input simulators."""
        self.angle = 0.0
        self.velocity = 0.0
        self.acceleration = 0.0

        # --- TEST MODE FOR CARMAKER ---
        self.sine_test_mode = sine_test_mode
        self.start_time = time.perf_counter()

        # --- TUNED FOR REALISTIC FANATEC BEHAVIOUR ---
        self.inertia = 2.5
        self.damping = 50.0
        self.static_friction = 500.0

        self.current_torque = 0.0

        # --- CONDITION EFFECTS (software simulation) ---
        self._spring_coeff = 0
        self._spring_center = 0
        self._damper_coeff = 0
        self._friction_coeff = 0

        # --- DELEGATED INPUT SIMULATORS ---
        driver_input = driver_input or MockWheelConfig()
        self._pedals = MockPedals(driver_input)
        self._buttons = MockButtons(driver_input, button_config)

    def update_context(self, context: ControlLoopContext) -> None:
        """Advance the mock steering-wheel physics by one step and write inputs into the context."""
        current_time = time.perf_counter()

        # ``dt`` for the physics engine: read ``context.dt`` (set by the LoopTimer).
        # Fall back to a local value if no LoopTimer is active (e.g. unit tests).
        dt = context.dt
        if dt <= 0:
            dt = 0.01

        if self.sine_test_mode:
            # --- SMOKE TEST: SINE WAVE OVERRIDE ---
            elapsed = current_time - self.start_time
            freq = 0.5

            self.angle = 45.0 * math.sin(2.0 * math.pi * freq * elapsed)
            self.velocity = 45.0 * 2.0 * math.pi * freq * math.cos(2.0 * math.pi * freq * elapsed)
            self.acceleration = 0.0

        else:
            # --- EXTENDED PHYSICS ENGINE ---
            total_force = self.current_torque
            total_force += self._compute_spring_force()
            total_force += self._compute_damper_force()

            is_stopped = abs(self.velocity) < 1.0
            friction = self._compute_friction_force()

            if is_stopped and abs(total_force) < (self.static_friction + friction):
                net_torque = 0.0
                self.velocity = 0.0
            else:
                net_torque = total_force - (self.damping * self.velocity)

                if self.velocity > 0:
                    net_torque -= (self.static_friction * 0.4 + friction)
                elif self.velocity < 0:
                    net_torque += (self.static_friction * 0.4 + friction)

            self.acceleration = net_torque / self.inertia
            self.velocity += self.acceleration * dt
            self.angle += self.velocity * dt

            # Physical end-stop (bump stops).
            if self.angle > 540.0:
                self.angle = 540.0
                self.velocity = 0.0
                self.acceleration = 0.0
            elif self.angle < -540.0:
                self.angle = -540.0
                self.velocity = 0.0
                self.acceleration = 0.0

        # --- Wheel state (``dt`` is NOT set here; it comes from the LoopTimer) ---
        context.wheel.angle = self.angle
        context.wheel.velocity = self.velocity
        context.wheel.acceleration = self.acceleration

        # --- Delegated inputs ---
        elapsed = current_time - self.start_time
        self._pedals.update(context, elapsed)
        self._buttons.update(context, elapsed)

    # =================================================================
    # Condition Effect Simulation
    # =================================================================

    def _compute_spring_force(self) -> float:
        """Simulate the SDL2 spring effect in software."""
        if self._spring_coeff == 0:
            return 0.0

        # SDL2 ``center`` is -32768..32767, our angle is -540..540 deg.
        # Normalisation: ``center=0`` corresponds to a 0 deg centre position.
        center_deg = (self._spring_center / 32767.0) * 540.0
        error_deg = center_deg - self.angle

        # Scale max displacement near MAX_SAFE_TORQUE.
        force_scale = 30000.0 / (32767.0 * 540.0)
        return self._spring_coeff * error_deg * force_scale

    def _compute_damper_force(self) -> float:
        """Simulate the SDL2 damper effect in software.

        Brakes proportionally to the steering velocity.
        """
        if self._damper_coeff == 0:
            return 0.0

        # Scaling: coeff=32767 at velocity=500 deg/s -> ~15000 force.
        force_scale = 15000.0 / (32767.0 * 500.0)
        return -self._damper_coeff * self.velocity * force_scale

    def _compute_friction_force(self) -> float:
        """Simulate the SDL2 friction effect in software.

        Produces a constant motion resistance (direction independent).
        """
        if self._friction_coeff == 0:
            return 0.0

        # Scaling: coeff=32767 -> ~3000 friction force.
        return self._friction_coeff * (3000.0 / 32767.0)

    # =================================================================
    # Command Application
    # =================================================================

    def apply_command(self, command: ControlCommand) -> None:
        """Apply the :class:`ControlCommand` to the mock physics."""
        self.current_torque = command.ffb.constant_force

        # Store condition effects for the next physics cycle.
        self._spring_coeff = command.ffb.spring_coeff
        self._spring_center = command.ffb.spring_center
        self._damper_coeff = command.ffb.damper_coeff
        self._friction_coeff = command.ffb.friction_coeff

    def wake_up_sensors(self) -> None:
        """No-op: the mock wheel needs no sensor calibration."""
        pass

    def shutdown(self) -> None:
        """No-op: the mock wheel needs no hardware cleanup."""
        pass