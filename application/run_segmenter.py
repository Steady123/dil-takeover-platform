"""Helpers that decide when state-machine transitions should finalize run dirs."""
from __future__ import annotations

from core.enums import AUTO_STATES, MANUAL_STATES, SystemState

_INACTIVE_STATES: frozenset[SystemState] = frozenset({
    SystemState.INIT,
    SystemState.IDLE,
})

# FAULT is deliberately not in here: FAULT -> IDLE must not close the run. The state is still logged.
_RECORDED_STATES: frozenset[SystemState] = AUTO_STATES | MANUAL_STATES


def is_session_end_transition(
    prev_system_state: SystemState | None,
    current_system_state: SystemState | None,
) -> bool:
    """Return whether this state-machine transition ends the current run segment."""
    if prev_system_state is None or current_system_state is None:
        return False
    if prev_system_state not in _RECORDED_STATES:
        return False
    return current_system_state in _INACTIVE_STATES
