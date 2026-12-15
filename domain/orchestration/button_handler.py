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
        pressed_actions = [
            btn_action
            for btn_index, btn_action in self._action_map.items()
            if current_states.get(btn_index, False) and not self._prev_states.get(btn_index, False)
        ]

        # Only one action is published per cycle. The edge of a dropped button
        # is lost, so the emergency stop must win over every other button.
        if ButtonAction.EMERGENCY_STOP in pressed_actions:
            action = ButtonAction.EMERGENCY_STOP
        else:
            action = pressed_actions[0] if pressed_actions else ButtonAction.NONE

        self._prev_states = {
            btn_index: current_states.get(btn_index, False)
            for btn_index in self._action_map
        }

        context.flags.requested_action = action
