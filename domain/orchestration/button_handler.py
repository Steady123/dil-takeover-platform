"""Map physical button inputs to semantic actions."""

from core.context import ControlLoopContext
from core.enums import ButtonAction


class ButtonHandler:
    """Translate physical button indices into semantic ButtonAction values."""

    def __init__(self, action_map: dict[int, ButtonAction] | None = None) -> None:
        """Initialise the handler."""
        self._action_map = action_map or {}
        self._prev_states: dict[int, bool] = {}

    def evaluate(self, context: ControlLoopContext) -> None:
        """Detect rising edges and publish the resulting action."""
        current_states = context.buttons.states
        action = ButtonAction.NONE

        for btn_index, btn_action in self._action_map.items():
            is_pressed = current_states.get(btn_index, False)
            was_pressed = self._prev_states.get(btn_index, False)

            if is_pressed and not was_pressed:
                action = btn_action
                break

        self._prev_states = {
            btn_index: current_states.get(btn_index, False)
            for btn_index in self._action_map
        }

        context.flags.requested_action = action
