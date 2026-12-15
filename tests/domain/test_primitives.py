"""Tests for domain.primitives – TimeBasedInterpolator, DebounceChannel."""

import pytest

from domain.primitives.debounce_channel import DebounceChannel
from domain.primitives.time_based_interpolator import TimeBasedInterpolator

# =====================================================================
# TimeBasedInterpolator
# =====================================================================

class TestTimeBasedInterpolator:

    def test_inactive_returns_target(self):
        """When no interpolation is active, tick returns the target value."""
        interp = TimeBasedInterpolator(blend_time_s=0.2)
        assert interp.tick(42.0, dt=0.01) == 42.0

    def test_start_begins_interpolation(self):
        interp = TimeBasedInterpolator(blend_time_s=0.2)
        interp.start(from_value=0.0)
        assert interp.is_active is True
        assert interp.alpha == 0.0

    def test_halfway_alpha(self):
        interp = TimeBasedInterpolator(blend_time_s=0.2)
        interp.start(from_value=0.0)
        # 10 ticks at 0.01s = 0.1s = half of 0.2
        for _ in range(10):
            val = interp.tick(100.0, dt=0.01)
        assert val == pytest.approx(50.0, abs=0.1)

    def test_completes_after_blend_time(self):
        interp = TimeBasedInterpolator(blend_time_s=0.1)
        interp.start(from_value=10.0)
        for _ in range(11):
            val = interp.tick(20.0, dt=0.01)
        assert val == pytest.approx(20.0)
        assert interp.is_active is False

    def test_blend_time_override_in_start(self):
        interp = TimeBasedInterpolator(blend_time_s=1.0)
        interp.start(from_value=0.0, blend_time_s=0.1)
        assert interp.blend_time_s == 0.1

    def test_reset_cancels(self):
        interp = TimeBasedInterpolator(blend_time_s=0.5)
        interp.start(from_value=0.0)
        interp.tick(100.0, dt=0.01)
        interp.reset()
        assert interp.is_active is False
        assert interp.tick(100.0, dt=0.01) == 100.0

    def test_zero_blend_time_instant(self):
        interp = TimeBasedInterpolator(blend_time_s=0.0)
        interp.start(from_value=0.0)
        # zero blend_time → not active
        assert interp.is_active is False
        assert interp.tick(999.0, dt=0.01) == 999.0


# =====================================================================
# DebounceChannel
# =====================================================================

class TestDebounceChannel:

    def test_not_latched_until_enter_cycles(self):
        ch = DebounceChannel(enter_cycles=3, exit_cycles=5)
        ch.update(True)
        assert ch.latched is False
        ch.update(True)
        assert ch.latched is False
        ch.update(True)
        assert ch.latched is True

    def test_stays_latched_until_exit_cycles(self):
        ch = DebounceChannel(enter_cycles=1, exit_cycles=3)
        ch.update(True)
        assert ch.latched is True
        ch.update(False)
        assert ch.latched is True
        ch.update(False)
        assert ch.latched is True
        ch.update(False)
        assert ch.latched is False

    def test_interrupted_enter_resets_counter(self):
        ch = DebounceChannel(enter_cycles=3, exit_cycles=5)
        ch.update(True)
        ch.update(True)
        ch.update(False)  # interrupt
        ch.update(True)
        assert ch.latched is False  # counter was reset

    def test_clear(self):
        ch = DebounceChannel(enter_cycles=1, exit_cycles=100)
        ch.update(True)
        assert ch.latched is True
        ch.clear()
        assert ch.latched is False
        assert ch.enter_count == 0
        assert ch.exit_count == 0

    def test_force_unlatch(self):
        ch = DebounceChannel(enter_cycles=1, exit_cycles=100)
        ch.update(True)
        assert ch.latched is True
        ch.force_unlatch()
        assert ch.latched is False
