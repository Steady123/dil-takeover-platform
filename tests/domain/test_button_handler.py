"""Tests fuer den ButtonHandler: Button -> Action Mapping mit Flanken-Erkennung."""
import pytest

from core.context import ControlLoopContext
from core.enums import ButtonAction
from domain.orchestration.button_handler import ButtonHandler

# =================================================================
# Fixtures
# =================================================================

@pytest.fixture
def action_map() -> dict[int, ButtonAction]:
    """Standard Action-Map fuer Tests."""
    return {
        21: ButtonAction.TOGGLE_AUTOPILOT,
        2: ButtonAction.EMERGENCY_STOP,
    }


@pytest.fixture
def handler(action_map) -> ButtonHandler:
    """ButtonHandler mit Standard Action-Map."""
    return ButtonHandler(action_map=action_map)


@pytest.fixture
def context() -> ControlLoopContext:
    """Frischer Context."""
    return ControlLoopContext()


# =================================================================
# Basis-Verhalten
# =================================================================

class TestButtonHandlerBasics:
    """Grundlegende Funktionalitaet des ButtonHandler."""

    def test_no_buttons_pressed_returns_none_action(self, handler, context):
        """Ohne Button-Input: NONE."""
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.NONE

    def test_unmapped_button_returns_none(self, handler, context):
        """Button der nicht in der Map ist: NONE."""
        context.buttons.states = {99: True}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.NONE

    def test_empty_action_map_returns_none(self, context):
        """Leere Action-Map: Immer NONE."""
        handler = ButtonHandler(action_map={})
        context.buttons.states = {21: True}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.NONE

    def test_none_action_map_returns_none(self, context):
        """None als Action-Map: Immer NONE."""
        handler = ButtonHandler(action_map=None)
        context.buttons.states = {21: True}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.NONE


# =================================================================
# Flanken-Erkennung (Rising Edge)
# =================================================================

class TestRisingEdgeDetection:
    """Prueft dass Actions nur bei steigender Flanke ausgeloest werden."""

    def test_button_press_triggers_action(self, handler, context):
        """Erstmaliges Druecken: Action wird ausgeloest."""
        context.buttons.states = {21: True}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.TOGGLE_AUTOPILOT

    def test_button_held_does_not_retrigger(self, handler, context):
        """Gehalten: Keine erneute Action."""
        # Takt 1: Druecken -> Action
        context.buttons.states = {21: True}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.TOGGLE_AUTOPILOT

        # Takt 2: Gehalten -> NONE
        context.flags.requested_action = ButtonAction.NONE
        context.buttons.states = {21: True}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.NONE

    def test_button_release_and_repress_triggers_again(self, handler, context):
        """Loslassen und erneut Druecken: Action wird erneut ausgeloest."""
        # Takt 1: Druecken
        context.buttons.states = {21: True}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.TOGGLE_AUTOPILOT

        # Takt 2: Loslassen
        context.buttons.states = {}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.NONE

        # Takt 3: Erneut druecken
        context.buttons.states = {21: True}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.TOGGLE_AUTOPILOT

    def test_button_released_returns_none(self, handler, context):
        """Nur Loslassen (ohne vorheriges Druecken): NONE."""
        # Takt 1: Nichts gedrueckt
        handler.evaluate(context)

        # Takt 2: Immer noch nichts
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.NONE


# =================================================================
# Verschiedene Actions
# =================================================================

class TestMultipleActions:
    """Prueft verschiedene Button-Action-Zuordnungen."""

    def test_emergency_stop_button(self, handler, context):
        """Emergency Stop Button (Index 2) ausloesen."""
        context.buttons.states = {2: True}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.EMERGENCY_STOP

    def test_first_pressed_wins(self, handler, context):
        """Zwei Buttons gleichzeitig: Erster in der Map gewinnt."""
        context.buttons.states = {21: True, 2: True}
        handler.evaluate(context)

        # Einer der beiden muss gewinnen (dict-Reihenfolge)
        assert context.flags.requested_action in (
            ButtonAction.TOGGLE_AUTOPILOT,
            ButtonAction.EMERGENCY_STOP,
        )

    def test_different_buttons_different_actions(self, handler, context):
        """Verschiedene Buttons in aufeinanderfolgenden Zyklen."""
        # Takt 1: Re-Engage
        context.buttons.states = {21: True}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.TOGGLE_AUTOPILOT

        # Takt 2: Loslassen
        context.buttons.states = {}
        handler.evaluate(context)

        # Takt 3: Emergency Stop
        context.buttons.states = {2: True}
        handler.evaluate(context)
        assert context.flags.requested_action == ButtonAction.EMERGENCY_STOP


# =================================================================
# Reset-Verhalten
# =================================================================


@pytest.mark.parametrize("order", [(21, 2), (2, 21)])
def test_emergency_stop_wins_over_toggle_in_same_cycle(order) -> None:
    """The emergency stop must not be dropped when both buttons go down together."""
    actions = {21: ButtonAction.TOGGLE_AUTOPILOT, 2: ButtonAction.EMERGENCY_STOP}
    handler = ButtonHandler(action_map={index: actions[index] for index in order})
    context = ControlLoopContext()
    context.buttons.states = {21: True, 2: True}

    handler.evaluate(context)

    assert context.flags.requested_action == ButtonAction.EMERGENCY_STOP
