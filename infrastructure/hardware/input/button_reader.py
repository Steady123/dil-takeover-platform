"""Button reader for SDL2 joystick devices.

Reads digital button states and hat-switch positions and maps them onto
the ``ButtonState`` structure of the :class:`ControlLoopContext`.
"""
from core.context import ButtonState


class ButtonReader:
    """Process raw SDL2 button and hat data."""

    def __init__(self, num_buttons: int, has_hat: bool = False):
        """Initialise the ButtonReader."""
        self._num_buttons = num_buttons
        self._has_hat = has_hat

    @property
    def num_buttons(self) -> int:
        """Configured number of buttons."""
        return self._num_buttons

    @property
    def has_hat(self) -> bool:
        """True when a hat switch (D-pad) is configured."""
        return self._has_hat

    def update(
        self,
        button_state: ButtonState,
        pressed_buttons: dict[int, bool],
        hat_xy: tuple[int, int] = (0, 0),
    ) -> None:
        """Update a ``ButtonState`` instance with the current raw data."""
        button_state.states = pressed_buttons

        if self._has_hat:
            button_state.hat = hat_xy

    def is_pressed(self, pressed_buttons: dict[int, bool], button_index: int) -> bool:
        """Check whether a specific button is currently pressed."""
        return pressed_buttons.get(button_index, False)

    def get_pressed_names(
        self,
        pressed_buttons: dict[int, bool],
        button_map: dict[str, int],
    ) -> list[str]:
        """Return the names of all currently pressed buttons."""
        return [
            name for name, idx in button_map.items()
            if pressed_buttons.get(idx, False)
        ]