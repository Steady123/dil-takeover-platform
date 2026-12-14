"""SDL2 input reader: read axes, buttons and hat switches of an SDL2 joystick device.

Lifecycle management is owned by :class:`SDL2Context`. This module
performs ONLY read operations.
"""
import sdl2

from infrastructure.hardware.sdl2_context import SDL2Context


class SDL2Input:
    """Read every digital and analog input of an SDL2 joystick device."""

    def __init__(self, context: SDL2Context):
        """Cache the device capabilities (axis, button, hat counts) of the joystick."""
        self._context = context

        # Cache device capabilities (avoids repeated C calls).
        self._num_axes = sdl2.SDL_JoystickNumAxes(context.joystick)
        self._num_buttons = sdl2.SDL_JoystickNumButtons(context.joystick)
        self._num_hats = sdl2.SDL_JoystickNumHats(context.joystick)

    # =================================================================
    # Device Info
    # =================================================================

    @property
    def num_axes(self) -> int:
        """Number of joystick axes."""
        return self._num_axes

    @property
    def num_buttons(self) -> int:
        """Number of joystick buttons."""
        return self._num_buttons

    @property
    def num_hats(self) -> int:
        """Number of joystick hat switches (D-pads)."""
        return self._num_hats

    # =================================================================
    # Event Pump
    # =================================================================

    def poll(self) -> None:
        """Pump the OS event queue once. Call before reading any inputs."""
        sdl2.SDL_JoystickUpdate()

    # =================================================================
    # Axis / Button / Hat Reading
    # =================================================================

    def read_axis(self, axis_index: int) -> int:
        """Returns the raw axis integer (-32768 to 32767). Call poll() first."""
        return sdl2.SDL_JoystickGetAxis(self._context.joystick, axis_index)

    def read_button(self, button_index: int) -> bool:
        """Returns True if the button is currently pressed. Call poll() first."""
        return bool(sdl2.SDL_JoystickGetButton(self._context.joystick, button_index))

    def read_hat(self, hat_index: int = 0) -> tuple[int, int]:
        """Returns the hat/D-pad state as (x, y) tuple."""
        hat_val = sdl2.SDL_JoystickGetHat(self._context.joystick, hat_index)
        x, y = 0, 0
        if hat_val & sdl2.SDL_HAT_UP:
            y = 1
        if hat_val & sdl2.SDL_HAT_DOWN:
            y = -1
        if hat_val & sdl2.SDL_HAT_LEFT:
            x = -1
        if hat_val & sdl2.SDL_HAT_RIGHT:
            x = 1
        return (x, y)

    def read_all_buttons(self, num_buttons: int) -> dict[int, bool]:
        """Read N buttons in a single call."""
        pressed = {}
        for b in range(min(num_buttons, self._num_buttons)):
            if sdl2.SDL_JoystickGetButton(self._context.joystick, b):
                pressed[b] = True
        return pressed