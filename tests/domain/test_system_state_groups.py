"""Every system state belongs to exactly one state group or is deliberately outside."""

from core.enums import AUTO_STATES, MANUAL_STATES, SystemState

# No strategy is active here: zero force and no pedal commands.
STATES_OUTSIDE_THE_GROUPS = {SystemState.INIT, SystemState.IDLE, SystemState.FAULT}


def test_every_system_state_is_grouped_or_deliberately_outside():
    """A new state has to be added to a group or to the list above."""
    assert AUTO_STATES | MANUAL_STATES | STATES_OUTSIDE_THE_GROUPS == set(SystemState)


def test_a_system_state_belongs_to_one_place_only():
    """A state cannot be automated and manual at the same time."""
    sizes = len(AUTO_STATES) + len(MANUAL_STATES) + len(STATES_OUTSIDE_THE_GROUPS)
    assert sizes == len(SystemState)
