"""State colour palette and contiguous-block helpers for the plotters."""
from __future__ import annotations

from collections.abc import Iterable

from core.enums import SystemState

# =================================================================
# State Colors
# =================================================================
#
# Single source of truth for the colour palette used by every plotter.
# Keys derive from ``core.enums.SystemState`` so a state rename in the
# production code cannot silently break the offline tooling.
STATE_COLORS: dict[str, str] = {
    SystemState.INIT.value:              "#e0e0e0",
    SystemState.IDLE.value:              "#bdbdbd",
    SystemState.MANUAL_DRIVING.value:    "#f4a261",
    SystemState.AUTOMATED_DRIVING.value: "#2a9d8f",
    SystemState.DRIVER_OVERRIDE.value:   "#e63946",
    SystemState.RE_ENGAGING.value:       "#6a5acd",
    SystemState.FAULT.value:             "#1a1a2e",
}


# =================================================================
# Block helpers
# =================================================================

def compute_state_blocks(
    times: list, states: list,
) -> list[tuple[str, float, float]]:
    """Return contiguous ``(state_name, t_start, t_end)`` blocks.

    Empty inputs yield an empty list.
    """
    blocks: list[tuple[str, float, float]] = []
    if not states:
        return blocks
    current = states[0]
    start = times[0]
    for i in range(1, len(states)):
        if states[i] != current:
            blocks.append((current, start, times[i]))
            current = states[i]
            start = times[i]
    blocks.append((current, start, times[-1]))
    return blocks


def compute_bool_blocks(
    times: list, flags: Iterable,
) -> list[tuple[float, float]]:
    """Return ``(t_start, t_end)`` windows where ``flags`` is truthy.

    Trailing open windows are closed at ``times[-1]``.
    """
    blocks: list[tuple[float, float]] = []
    flags = list(flags)
    in_block = False
    block_start = 0.0
    for i, flag in enumerate(flags):
        if flag and not in_block:
            in_block = True
            block_start = times[i]
        elif not flag and in_block:
            in_block = False
            blocks.append((block_start, times[i]))
    if in_block and times:
        blocks.append((block_start, times[-1]))
    return blocks
