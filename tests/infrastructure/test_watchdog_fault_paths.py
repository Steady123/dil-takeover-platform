"""SafetyWatchdog fault-path and counter-reset tests."""
from config.system_config import SystemConfig
from tests.infrastructure._watchdog_shared import *  # noqa: F403
from tests.infrastructure._watchdog_shared import _check_wd, _make_cmd, _warm_up


class TestLoopOverrun:

    def test_overrun_triggers_after_n_cycles(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        for _ in range(3):
            ctx.dt = 0.025  # > 20ms
            ctx.dt_raw = 0.025
            _check_wd(wd, ctx, _make_cmd())

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.LOOP_OVERRUN

    def test_overrun_resets_on_good_cycle(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        # 2 Overruns (unter Schwelle)
        for _ in range(2):
            ctx.dt = 0.025
            ctx.dt_raw = 0.025
            _check_wd(wd, ctx, _make_cmd())

        # 1 guter Zyklus -> Reset
        ctx.dt = 0.009
        ctx.dt_raw = 0.009
        _check_wd(wd, ctx, _make_cmd())

        assert ctx.flags.safety_fault is False

    def test_overrun_ignores_first_cycle(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        ctx.dt = 0.100  # Riesiger dt im ersten Zyklus
        ctx.dt_raw = 0.100
        wd.monitor(ctx, None)

        assert ctx.flags.safety_fault is False

    def test_overrun_uses_raw_dt_when_control_dt_is_clamped(self, ctx):
        config = WatchdogConfig(max_loop_dt_s=0.002, loop_overrun_max_cycles=1)
        wd = SafetyWatchdog(config=config)
        _warm_up(wd, ctx)

        ctx.dt = 0.001
        ctx.dt_raw = 0.0021
        _check_wd(wd, ctx, _make_cmd())

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.LOOP_OVERRUN


# =================================================================
# A2: Stale Simulator
# =================================================================

class TestStaleSimulator:

    def test_stale_triggers_after_n_cycles(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        # update_seq bewusst NICHT inkrementieren -> Stale
        for _ in range(3):
            _check_wd(wd, ctx, _make_cmd(), vary_seq=False)

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.STALE_SIMULATOR

    def test_stale_resets_on_seq_change(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        # 2 Stale-Zyklen
        _check_wd(wd, ctx, _make_cmd(), vary_seq=False)
        _check_wd(wd, ctx, _make_cmd(), vary_seq=False)

        # Seq aendert sich -> Reset
        _check_wd(wd, ctx, _make_cmd(), vary_seq=True)

        assert ctx.flags.safety_fault is False

    def test_stale_only_in_automated(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.system_state = SystemState.MANUAL_DRIVING
        for _ in range(5):
            _check_wd(wd, ctx, _make_cmd(), vary_seq=False)

        assert ctx.flags.safety_fault is False

    def test_stale_not_triggered_by_constant_angle(self, ctx, fast_config):
        """Konstanter target_angle bei aktivem Seq ist KEIN Stale."""
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.sim.target_angle = 0.0  # Bleibt konstant (Geradeausfahrt)
        for _ in range(10):
            _check_wd(wd, ctx, _make_cmd(), vary_seq=True)

        assert ctx.flags.safety_fault is False


# =================================================================
# B1: Torque Exceeded (SOFORT)
# =================================================================

class TestTorqueExceeded:

    def test_exceeded_triggers_immediately(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        _check_wd(wd, ctx, _make_cmd(torque=35000.0))

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.TORQUE_EXCEEDED

    def test_negative_exceeded_triggers(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        _check_wd(wd, ctx, _make_cmd(torque=-35000.0))

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.TORQUE_EXCEEDED

    def test_at_limit_does_not_trigger(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        _check_wd(wd, ctx, _make_cmd(torque=30000.0))

        assert ctx.flags.safety_fault is False

    def test_exceeded_in_manual_also_triggers(self, ctx, fast_config):
        """B1 ist IMMER aktiv, auch in MANUAL."""
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.system_state = SystemState.MANUAL_DRIVING
        _check_wd(wd, ctx, _make_cmd(torque=35000.0))

        assert ctx.flags.safety_fault is True


# =================================================================
# B2: Torque at Endstop
# =================================================================

class TestTorqueAtEndstop:

    def test_endstop_triggers(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.angle = 430.0
        cmd = _make_cmd(torque=5000.0)

        for _ in range(3):
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.TORQUE_AT_ENDSTOP

    def test_endstop_opposite_torque_safe(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.angle = 430.0
        cmd = _make_cmd(torque=-5000.0)

        for _ in range(5):
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is False

    def test_endstop_in_manual_also_triggers(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.system_state = SystemState.MANUAL_DRIVING
        ctx.wheel.angle = -430.0
        cmd = _make_cmd(torque=-5000.0)

        for _ in range(3):
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is True


# =================================================================
# B3: Torque vs. Stall (Einklemmschutz)
# =================================================================

class TestTorqueVsStall:

    def test_stall_triggers(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.velocity = 1.0
        cmd = _make_cmd(torque=20000.0)

        for _ in range(3):
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.TORQUE_VS_STALL

    def test_stall_not_in_manual(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.system_state = SystemState.MANUAL_DRIVING
        ctx.wheel.velocity = 1.0
        cmd = _make_cmd(torque=20000.0)

        for _ in range(5):
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is False

    def test_stall_resets_when_wheel_moves(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.velocity = 1.0
        cmd = _make_cmd(torque=20000.0)
        _check_wd(wd, ctx, cmd)
        _check_wd(wd, ctx, cmd)

        ctx.wheel.velocity = 50.0
        _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is False

    def test_stall_triggers_even_during_takeover(self, ctx, fast_config):
        """Einklemmschutz ist IMMER aktiv, auch wenn Fahrer eingreift."""
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.takeover_detected = True
        ctx.flags.takeover_level = TakeoverLevel.HARD
        ctx.wheel.velocity = 1.0
        cmd = _make_cmd(torque=20000.0)

        for _ in range(3):
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.TORQUE_VS_STALL


# =================================================================
# C1: Torque Direction Mismatch
# =================================================================

class TestTorqueDirectionMismatch:

    def test_mismatch_triggers(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.velocity = -50.0
        cmd = _make_cmd(torque=5000.0)

        for _ in range(3):
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.TORQUE_DIRECTION_MISMATCH

    def test_mismatch_not_in_manual(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.system_state = SystemState.MANUAL_DRIVING
        ctx.wheel.velocity = -50.0
        cmd = _make_cmd(torque=5000.0)

        for _ in range(5):
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is False

    def test_mismatch_ignores_low_torque(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.velocity = -50.0
        cmd = _make_cmd(torque=100.0)

        for _ in range(5):
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is False

    def test_mismatch_suppressed_during_hard_takeover(self, ctx, fast_config):
        """Fahrer dreht Rad entgegen Torque -> KEIN Mismatch-Fault."""
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.takeover_detected = True
        ctx.flags.takeover_level = TakeoverLevel.HARD
        ctx.wheel.velocity = -50.0
        cmd = _make_cmd(torque=5000.0)

        for _ in range(5):
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is False

    def test_mismatch_suppressed_during_soft_accel(self, ctx, fast_config):
        """Soft-Accel aktiv -> KEIN Mismatch-Fault."""
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.takeover_detected = False
        ctx.flags.takeover_level = TakeoverLevel.SOFT_ACCEL
        ctx.wheel.velocity = -50.0
        cmd = _make_cmd(torque=5000.0)

        for _ in range(5):
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is False

    def test_mismatch_counter_resets_on_takeover(self, ctx, fast_config):
        """Zaehler baut auf, dann Takeover -> Zaehler wird resettet."""
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.velocity = -50.0
        cmd = _make_cmd(torque=5000.0)

        # 2 Zyklen Mismatch aufbauen
        _check_wd(wd, ctx, cmd)
        _check_wd(wd, ctx, cmd)

        # Takeover erkannt -> Reset
        ctx.flags.takeover_detected = True
        ctx.flags.takeover_level = TakeoverLevel.HARD
        _check_wd(wd, ctx, cmd)

        # Takeover vorbei -> Zaehler muss bei 0 neu starten
        ctx.flags.takeover_detected = False
        ctx.flags.takeover_level = TakeoverLevel.NONE
        _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is False


# =================================================================
# C2: Runaway Angle
# =================================================================

class TestRunawayAngle:

    def test_runaway_triggers(self, ctx, fast_config, monkeypatch):
        monkeypatch.setattr(SystemConfig, "LOOP_HZ", 100)
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        cmd = _make_cmd(torque=-5000.0)

        for i in range(3):
            ctx.wheel.angle = 10.0 + (i + 1) * 3.0
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.RUNAWAY_ANGLE

    def test_runaway_counts_elapsed_time_between_slow_wheel_updates(
        self, ctx, monkeypatch
    ):
        monkeypatch.setattr(SystemConfig, "LOOP_HZ", 500)
        config = WatchdogConfig(
            runaway_angle_rate_deg=0.3,
            runaway_max_cycles=100,
        )
        wd = SafetyWatchdog(config=config)
        _warm_up(wd, ctx)

        ctx.dt = 0.002
        ctx.dt_raw = 0.002
        cmd = _make_cmd(torque=-5000.0)
        for cycle in range(100):
            if (cycle + 1) % 5 == 0:
                ctx.wheel.angle += 2.0
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.RUNAWAY_ANGLE

    def test_runaway_counter_resets_after_wheel_stops_changing(self, ctx, monkeypatch):
        monkeypatch.setattr(SystemConfig, "LOOP_HZ", 500)
        config = WatchdogConfig(
            runaway_angle_rate_deg=0.3,
            runaway_max_cycles=100,
        )
        wd = SafetyWatchdog(config=config)
        _warm_up(wd, ctx)

        ctx.dt = 0.002
        ctx.dt_raw = 0.002
        cmd = _make_cmd(torque=-5000.0)
        for cycle in range(10):
            if cycle == 4:
                ctx.wheel.angle = 2.0
            _check_wd(wd, ctx, cmd)
        assert wd.snapshot()["runaway_count"] == 5

        for _ in range(11):
            _check_wd(wd, ctx, cmd)

        assert wd.snapshot()["runaway_count"] == 0
        assert ctx.flags.safety_fault is False

    def test_runaway_not_in_manual(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.system_state = SystemState.MANUAL_DRIVING
        cmd = _make_cmd(torque=-5000.0)

        for i in range(5):
            ctx.wheel.angle = 10.0 + (i + 1) * 3.0
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is False

    def test_runaway_suppressed_during_takeover(self, ctx, fast_config):
        """Fahrer dreht Rad schnell entgegen Torque -> kein Runaway."""
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.takeover_detected = True
        ctx.flags.takeover_level = TakeoverLevel.HARD
        cmd = _make_cmd(torque=-5000.0)

        for i in range(5):
            ctx.wheel.angle = 10.0 + (i + 1) * 3.0
            _check_wd(wd, ctx, cmd)

        assert ctx.flags.safety_fault is False


# =================================================================
# C3: Stuck in Fault
# =================================================================

class TestStuckInFault:

    def test_stuck_requests_shutdown(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.system_state = SystemState.FAULT

        for _ in range(3):
            _check_wd(wd, ctx, _make_cmd())

        assert ctx.flags.safety_request_shutdown is True
        assert ctx.flags.safety_reason == SafetyFault.STUCK_IN_FAULT

    def test_stuck_disabled_no_shutdown(self, ctx):
        cfg = WatchdogConfig(
            stuck_fault_max_cycles=3,
            auto_shutdown_enabled=False,
        )
        wd = SafetyWatchdog(config=cfg)
        _warm_up(wd, ctx)

        ctx.flags.system_state = SystemState.FAULT

        for _ in range(5):
            _check_wd(wd, ctx, _make_cmd())

        assert ctx.flags.safety_request_shutdown is False

    def test_stuck_resets_when_leaving_fault(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.system_state = SystemState.FAULT
        _check_wd(wd, ctx, _make_cmd())
        _check_wd(wd, ctx, _make_cmd())

        ctx.flags.system_state = SystemState.AUTOMATED_DRIVING
        _check_wd(wd, ctx, _make_cmd())

        assert ctx.flags.safety_request_shutdown is False


# =================================================================
# Counter reset on state transitions (issue #8)
# =================================================================

class TestCounterResetOnTransition:
    """Counters for AUTOMATED-only checks must reset when leaving AUTO."""

    def test_mismatch_counter_resets_on_manual_transition(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.velocity = -50.0
        cmd = _make_cmd(torque=5000.0)
        _check_wd(wd, ctx, cmd)
        _check_wd(wd, ctx, cmd)
        assert wd.snapshot()["mismatch_count"] == 2

        ctx.flags.system_state = SystemState.MANUAL_DRIVING
        _check_wd(wd, ctx, cmd)

        assert wd.snapshot()["mismatch_count"] == 0
        assert ctx.flags.safety_fault is False

    def test_runaway_counter_resets_on_manual_transition(
        self, ctx, fast_config, monkeypatch
    ):
        monkeypatch.setattr(SystemConfig, "LOOP_HZ", 100)
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        cmd = _make_cmd(torque=-5000.0)
        for i in range(2):
            ctx.wheel.angle = 10.0 + (i + 1) * 3.0
            _check_wd(wd, ctx, cmd)
        assert wd.snapshot()["runaway_count"] == 2

        ctx.flags.system_state = SystemState.MANUAL_DRIVING
        ctx.wheel.angle += 3.0
        _check_wd(wd, ctx, cmd)

        assert wd.snapshot()["runaway_count"] == 0
        assert ctx.flags.safety_fault is False

    def test_stall_counter_resets_on_manual_transition(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.velocity = 1.0
        cmd = _make_cmd(torque=20000.0)
        _check_wd(wd, ctx, cmd)
        _check_wd(wd, ctx, cmd)
        assert wd.snapshot()["stall_count"] == 2

        ctx.flags.system_state = SystemState.MANUAL_DRIVING
        _check_wd(wd, ctx, cmd)

        assert wd.snapshot()["stall_count"] == 0
        assert ctx.flags.safety_fault is False


# =================================================================
# D1: Sensor integrity (NaN/Inf) — issue #5
# =================================================================
