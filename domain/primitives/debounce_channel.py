"""Generic enter/exit debounce channel for threshold-based signal gating."""

from __future__ import annotations


class DebounceChannel:
    """Debounce a boolean signal with configurable enter and exit cycle counts.

    Latches after *enter_cycles* consecutive active cycles; unlatches after
    *exit_cycles* consecutive inactive cycles.
    """

    def __init__(self, enter_cycles: int = 3, exit_cycles: int = 10) -> None:
        """Initialise the channel with cycle thresholds."""
        self._enter_cycles = max(1, enter_cycles)
        self._exit_cycles = max(1, exit_cycles)
        self._enter_count: int = 0
        self._exit_count: int = 0
        self._latched: bool = False

    @property
    def enter_cycles(self) -> int:
        """Return the configured enter threshold."""
        return self._enter_cycles

    @property
    def exit_cycles(self) -> int:
        """Return the configured exit threshold."""
        return self._exit_cycles

    @property
    def latched(self) -> bool:
        """Return ``True`` when the debounced output is active."""
        return self._latched

    @property
    def enter_count(self) -> int:
        """Return the current enter counter value."""
        return self._enter_count

    @property
    def exit_count(self) -> int:
        """Return the current exit counter value."""
        return self._exit_count

    def update(self, raw_active: bool) -> bool:
        """Advance by one cycle and return the debounced (latched) output.

        Args:
            raw_active: Whether the raw signal is active this cycle.

        Returns:
            The updated latched output for this cycle.  ``True`` once
            *enter_cycles* consecutive active cycles have been seen;
            ``False`` again after *exit_cycles* consecutive inactive cycles.
        """
        if raw_active:
            self._enter_count = min(self._enter_count + 1, self._enter_cycles + 1)
            self._exit_count = 0
        else:
            self._enter_count = 0
            if self._latched:
                self._exit_count = min(self._exit_count + 1, self._exit_cycles + 1)

        if not self._latched and self._enter_count >= self._enter_cycles:
            self._latched = True

        if self._latched and self._exit_count >= self._exit_cycles:
            self._latched = False
            self._enter_count = 0
            self._exit_count = 0

        return self._latched

    def clear(self) -> None:
        """Reset all counters and unlatch."""
        self._enter_count = 0
        self._exit_count = 0
        self._latched = False

    def force_unlatch(self) -> None:
        """Immediately unlatch without waiting for exit cycles."""
        self._latched = False
        self._enter_count = 0
        self._exit_count = 0
