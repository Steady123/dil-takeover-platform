"""Unit tests for :func:`application.run_segmenter.is_session_end_transition`."""
from __future__ import annotations

import pytest

from application.run_segmenter import is_session_end_transition
from core.enums import SystemState


@pytest.mark.parametrize(
    "prev_state",
    [
        SystemState.AUTOMATED_DRIVING,
        SystemState.MANUAL_DRIVING,
        SystemState.DRIVER_OVERRIDE,
        SystemState.RE_ENGAGING,
    ],
)
@pytest.mark.parametrize(
    "current_state",
    [
        SystemState.INIT,
        SystemState.IDLE,
    ],
)
def test_recorded_state_to_inactive_triggers_rotation(
    prev_state: SystemState,
    current_state: SystemState,
) -> None:
    """A recorded driving state followed by INIT/IDLE ends the run segment."""
    assert is_session_end_transition(prev_state, current_state) is True


def test_first_observation_never_rotates() -> None:
    """``prev_state is None`` is the very first cycle and must not rotate."""
    assert (
        is_session_end_transition(
            None,
            SystemState.IDLE,
        )
        is False
    )


def test_current_state_none_does_not_rotate() -> None:
    """A missing current system state keeps the existing run dir."""
    assert (
        is_session_end_transition(
            SystemState.AUTOMATED_DRIVING,
            None,
        )
        is False
    )


@pytest.mark.parametrize(
    "prev_state",
    [
        SystemState.INIT,
        SystemState.IDLE,
        SystemState.FAULT,
    ],
)
def test_non_recorded_previous_state_never_rotates(
    prev_state: SystemState,
) -> None:
    """Only recorded driving states can end a run segment."""
    assert is_session_end_transition(prev_state, SystemState.IDLE) is False


@pytest.mark.parametrize(
    "current_state",
    [
        SystemState.AUTOMATED_DRIVING,
        SystemState.MANUAL_DRIVING,
        SystemState.DRIVER_OVERRIDE,
        SystemState.RE_ENGAGING,
        SystemState.FAULT,
    ],
)
def test_transition_to_non_inactive_state_never_rotates(
    current_state: SystemState,
) -> None:
    """Only transitions into INIT/IDLE finalize the run segment."""
    assert (
        is_session_end_transition(
            SystemState.AUTOMATED_DRIVING,
            current_state,
        )
        is False
    )


@pytest.mark.parametrize(
    "current_state",
    [
        SystemState.AUTOMATED_DRIVING,
        SystemState.MANUAL_DRIVING,
    ],
)
def test_inactive_to_driving_start_does_not_rotate(
    current_state: SystemState,
) -> None:
    """Starting a new active segment must not flush the previous buffer."""
    assert is_session_end_transition(SystemState.IDLE, current_state) is False
