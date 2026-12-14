"""SDL2Wrapper: facade that combines input reading and force feedback for one device."""
from infrastructure.hardware.sdl2_context import SDL2Context
from infrastructure.hardware.sdl2_wrapper.sdl2_effects import SDL2Effects
from infrastructure.hardware.sdl2_wrapper.sdl2_input import SDL2Input


class SDL2Wrapper:
    """Facade for SDL2 input and optional haptic effects on one device."""

    def __init__(self, device_index: int, require_haptic: bool = True):
        """Build :class:`SDL2Context`, :class:`SDL2Input` and (optionally) :class:`SDL2Effects`."""
        self._context = SDL2Context(device_index, require_haptic=require_haptic)
        self._input = SDL2Input(self._context)
        self._effects = SDL2Effects(self._context) if require_haptic else None

    # =================================================================
    # Device Info (delegated to SDL2Input)
    # =================================================================

    @property
    def num_axes(self) -> int:
        """Number of joystick axes (delegated to :class:`SDL2Input`)."""
        return self._input.num_axes

    @property
    def num_buttons(self) -> int:
        """Number of joystick buttons (delegated to :class:`SDL2Input`)."""
        return self._input.num_buttons

    @property
    def num_hats(self) -> int:
        """Number of joystick hat switches (delegated to :class:`SDL2Input`)."""
        return self._input.num_hats

    @property
    def has_haptic(self) -> bool:
        """True if this wrapper was built with FFB/haptic support."""
        return self._effects is not None

    # =================================================================
    # Input Reading (delegated to SDL2Input)
    # =================================================================

    def poll(self) -> None:
        """Pump the OS event queue once. Call before reading any inputs."""
        self._input.poll()

    def read_axis(self, axis_index: int) -> int:
        """Returns the raw axis integer (-32768 to 32767). Call poll() first."""
        return self._input.read_axis(axis_index)

    def read_button(self, button_index: int) -> bool:
        """Returns True if the button is currently pressed. Call poll() first."""
        return self._input.read_button(button_index)

    def read_hat(self, hat_index: int = 0) -> tuple[int, int]:
        """Returns the hat/D-pad state as (x, y) tuple. Call poll() first."""
        return self._input.read_hat(hat_index)

    def read_all_buttons(self, num_buttons: int) -> dict[int, bool]:
        """Read N buttons in a single call. Call ``poll()`` first."""
        return self._input.read_all_buttons(num_buttons)

    # =================================================================
    # Force Feedback (delegated to SDL2Effects)
    # =================================================================

    def set_constant_force(self, level: int) -> None:
        """Update the constant-force effect (controller output)."""
        if self._effects is None:
            return
        self._effects.set_constant_force(level)

    def set_damper(self, coeff: int) -> None:
        """Update the damper effect (velocity-dependent resistance)."""
        if self._effects is None:
            return
        self._effects.set_damper(coeff)

    def set_spring(self, coeff: int, center: int = 0, deadband: int = 0) -> None:
        """Update the spring effect (position-dependent restoring force)."""
        if self._effects is None:
            return
        self._effects.set_spring(coeff, center, deadband)

    def set_friction(self, coeff: int) -> None:
        """Update the friction effect (constant motion resistance)."""
        if self._effects is None:
            return
        self._effects.set_friction(coeff)

    def set_sine(self, amplitude: int, frequency_hz_100: int, duration_ms: int = 0) -> None:
        """Update the sine effect (periodic vibration)."""
        if self._effects is None:
            return
        self._effects.set_sine(amplitude, frequency_hz_100, duration_ms)

    def stop_all_effects(self) -> None:
        """Stop every running effect and reset their parameters to 0."""
        if self._effects is None:
            return
        self._effects.stop_all_effects()

    # =================================================================
    # Cleanup
    # =================================================================

    def cleanup(self) -> None:
        """Safely stops all effects and releases all SDL2 resources."""
        if self._effects is not None and self._context.haptic:
            self.stop_all_effects()
        self._context.shutdown()