"""FFBManager: maps an :class:`FFBCommand` onto the individual SDL2 haptic effects."""
import math

from config import HardwareConfig
from core.results import FFBCommand
from infrastructure.hardware.sdl2_wrapper import SDL2Wrapper


class FFBManager:
    """Manage every SDL2 haptic effect for a single device."""

    def __init__(self, wrapper: SDL2Wrapper):
        """Initialise the FFBManager with the underlying :class:`SDL2Wrapper`."""
        self._wrapper = wrapper

        # Last known state (used by the dirty-flag optimisation).
        self._last = FFBCommand()

        # Per-cycle telemetry: how many of the five effect dispatchers
        # actually pushed to the hardware on the most recent ``apply()``
        # call. Plotters use this to spot pipeline regressions (e.g. the
        # dirty-flag optimisation accidentally getting bypassed).
        self._last_updates: int = 0

        # Most recent constant-force value actually written to the
        # wrapper (post inversion, post safety clamp, post int quantization).
        # ``0`` until the first dispatch.
        self._last_dispatched_constant_force: int = 0

    def snapshot(self) -> dict[str, int]:
        """Return per-cycle FFB pipeline counters as ``{name: value}``."""
        return {
            "updates": self._last_updates,
            "last_constant_force": int(self._last_dispatched_constant_force),
        }

    def apply(self, ffb: FFBCommand) -> None:
        """Apply every FFB effect to the hardware."""
        # Reset per-cycle counter; each ``_apply_*`` helper increments it
        # exactly when it pushes a value to the wrapper.
        self._last_updates = 0

        self._apply_constant_force(ffb)
        self._apply_damper(ffb)
        self._apply_spring(ffb)
        self._apply_friction(ffb)
        self._apply_sine(ffb)

        # Remember the state for the next cycle.
        self._last = FFBCommand(
            constant_force=ffb.constant_force,
            damper_coeff=ffb.damper_coeff,
            spring_coeff=ffb.spring_coeff,
            spring_center=ffb.spring_center,
            spring_deadband=ffb.spring_deadband,
            friction_coeff=ffb.friction_coeff,
            sine_amplitude=ffb.sine_amplitude,
            sine_frequency=ffb.sine_frequency,
            sine_duration_ms=ffb.sine_duration_ms,
        )

    def stop_all(self) -> None:
        """Stop every effect immediately. Used for shutdown and emergencies."""
        self._wrapper.stop_all_effects()
        self._last = FFBCommand()
        self._last_dispatched_constant_force = 0
        self._last_updates = 0

    # =================================================================
    # Per-effect dispatchers
    # =================================================================

    def _apply_constant_force(self, ffb: FFBCommand) -> None:
        """Constant force: controller output (PID torque)."""
        safe = self._quantize_constant_force(ffb.constant_force)
        if safe == self._last_dispatched_constant_force:
            return

        self._wrapper.set_constant_force(safe)
        self._last_updates += 1
        self._last_dispatched_constant_force = safe

    @staticmethod
    def _quantize_constant_force(constant_force: float) -> int:
        """Map float torque command to the final hardware integer.

        Args:
            constant_force: Float torque command from the control pipeline.

        Returns:
            Integer torque value after inversion and safety clamping. A value
            that is not finite gives 0: min/max would turn NaN into full force.
        """
        if not math.isfinite(constant_force):
            return 0
        raw = constant_force * HardwareConfig.INVERT_FFB_AXIS
        limit = HardwareConfig.MAX_SAFE_TORQUE_COMMAND
        safe = max(-limit, min(limit, raw))
        return int(safe)

    def _apply_damper(self, ffb: FFBCommand) -> None:
        """Damper: velocity-dependent resistance."""
        if ffb.damper_coeff == self._last.damper_coeff:
            return

        self._wrapper.set_damper(ffb.damper_coeff)
        self._last_updates += 1

    def _apply_spring(self, ffb: FFBCommand) -> None:
        """Spring: position-dependent restoring force."""
        if (ffb.spring_coeff == self._last.spring_coeff
                and ffb.spring_center == self._last.spring_center
                and ffb.spring_deadband == self._last.spring_deadband):
            return

        self._wrapper.set_spring(
            coeff=ffb.spring_coeff,
            center=ffb.spring_center,
            deadband=ffb.spring_deadband,
        )
        self._last_updates += 1

    def _apply_friction(self, ffb: FFBCommand) -> None:
        """Friction: constant motion resistance."""
        if ffb.friction_coeff == self._last.friction_coeff:
            return

        self._wrapper.set_friction(ffb.friction_coeff)
        self._last_updates += 1

    def _apply_sine(self, ffb: FFBCommand) -> None:
        """Sine: periodic vibration (warning signal, texture)."""
        if (ffb.sine_amplitude == self._last.sine_amplitude
                and ffb.sine_frequency == self._last.sine_frequency
                and ffb.sine_duration_ms == self._last.sine_duration_ms):
            return

        self._wrapper.set_sine(
            amplitude=ffb.sine_amplitude,
            frequency_hz_100=ffb.sine_frequency,
            duration_ms=ffb.sine_duration_ms,
        )
        self._last_updates += 1
