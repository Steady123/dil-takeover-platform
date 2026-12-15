"""Deadline-based timing for the configured control-loop rate."""

import math
import time

from config.system_config import SystemConfig


class LoopTimer:
    """Deterministic loop timer with precise scheduling."""

    _MAX_DEADLINE_MISS_TOLERANCE_S = 0.0001

    def __init__(
        self,
        target_hz: float | None = None,
        busy_wait_tail_s: float = 0.002,
    ):
        """Initialise the LoopTimer with target frequency and busy-wait tail."""
        target_hz = SystemConfig.LOOP_HZ if target_hz is None else target_hz
        if not math.isfinite(target_hz) or target_hz <= 0.0:
            raise ValueError("target_hz must be positive and finite")
        if not math.isfinite(busy_wait_tail_s) or busy_wait_tail_s < 0.0:
            raise ValueError("busy_wait_tail_s must be non-negative and finite")

        self._target_dt = 1.0 / target_hz
        self._busy_wait_tail = min(
            busy_wait_tail_s,
            self._target_dt * 0.5,
        )
        self._deadline_miss_tolerance = min(
            self._MAX_DEADLINE_MISS_TOLERANCE_S,
            self._target_dt * 0.1,
        )

        self._next_deadline: float = 0.0
        self._prev_start: float = 0.0
        self._measured_dt: float = self._target_dt
        self._started: bool = False

        # Diagnostics
        self._total_ticks: int = 0
        self._deadline_misses: int = 0

    @property
    def target_dt(self) -> float:
        """Target cycle time in seconds."""
        return self._target_dt

    @property
    def busy_wait_tail_s(self) -> float:
        """Effective final busy-wait reserve after adapting it to the target period."""
        return self._busy_wait_tail

    @property
    def measured_dt(self) -> float:
        """Time actually measured since the last ``tick_start()`` in seconds.

        ``target_dt`` is returned for the very first cycle.
        """
        return self._measured_dt

    @property
    def total_ticks(self) -> int:
        """Total number of completed cycles."""
        return self._total_ticks

    @property
    def deadline_misses(self) -> int:
        """Number of cycles that overran their deadline."""
        return self._deadline_misses

    @property
    def miss_rate_pct(self) -> float:
        """Deadline miss rate in percent."""
        if self._total_ticks == 0:
            return 0.0
        return 100.0 * self._deadline_misses / self._total_ticks

    def tick_start(self) -> None:
        """Mark the beginning of a new cycle."""
        now = time.perf_counter()

        if not self._started:
            self._next_deadline = now + self._target_dt
            self._measured_dt = self._target_dt
            self._started = True
        else:
            self._measured_dt = now - self._prev_start

        self._prev_start = now

    def tick_end(self) -> None:
        """Wait until the next deadline and count late wake-ups.

        Note:
            Wake-ups more than the timer tolerance late count as misses.
            Deadlines realign after misses to prevent cascading overruns.
        """
        now = time.perf_counter()

        if now > self._next_deadline:
            self._deadline_misses += 1
            # Realign: give the next cycle a full budget from right now.
            self._next_deadline = now + self._target_dt
        else:
            deadline = self._next_deadline
            wake_time = self._precise_sleep(deadline)
            if wake_time > deadline + self._deadline_miss_tolerance:
                self._deadline_misses += 1
                self._next_deadline = wake_time + self._target_dt
            else:
                self._next_deadline += self._target_dt

        self._total_ticks += 1

    def _precise_sleep(self, target_time: float) -> float:
        """Sleep coarsely until just before the target, then busy-wait."""
        sleep_until = target_time - self._busy_wait_tail
        remaining = sleep_until - time.perf_counter()
        if remaining > 0:
            time.sleep(remaining)

        # time.sleep() wakes up too late on Windows. Without the busy-wait (2 ms by default) the
        # 100 Hz loop ran about 4 % slow and missed 998 of 1,000 deadlines instead of 5 (one PC).
        while time.perf_counter() < target_time:
            pass
        return time.perf_counter()
