"""SafetyWatchdog observability, stale-age, and nominal-operation tests."""
from tests.infrastructure._watchdog_shared import (
    SafetyFault,
    SafetyWatchdog,
    SystemState,
    TakeoverLevel,
    WatchdogConfig,
    _check_wd,
    _make_cmd,
    _warm_up,
    ctx,  # noqa: F401
    fast_config,  # noqa: F401
)


class TestSensorInvalid:

    def test_nan_angle_triggers(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.angle = float("nan")
        _check_wd(wd, ctx, _make_cmd(torque=1000.0))

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.SENSOR_INVALID

    def test_inf_velocity_triggers(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.velocity = float("inf")
        _check_wd(wd, ctx, _make_cmd(torque=1000.0))

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.SENSOR_INVALID

    def test_nan_sensor_input_does_not_silently_pass(self, ctx, fast_config):
        """A NaN sensor value must trigger SENSOR_INVALID rather than pass silently."""
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        _check_wd(wd, ctx, _make_cmd(torque=0))
        # Exercise the generic NaN/Inf sensor-integrity guard via wheel.angle.
        # This test validates SENSOR_INVALID handling, not the torque path.
        ctx.wheel.angle = float("nan")
        _check_wd(wd, ctx, _make_cmd(torque=1000.0))

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.SENSOR_INVALID


# =================================================================
# A2 wall-clock complement (issue #4)
# =================================================================

class TestStaleSampleAge:

    def test_old_sample_triggers_even_when_seq_advances(self, ctx):
        cfg = WatchdogConfig(
            enabled=True,
            stale_sim_max_cycles=3,
            max_sample_age_s=0.1,
        )
        wd = SafetyWatchdog(config=cfg)
        _warm_up(wd, ctx)

        ctx.sim.sample_age_s = 0.5  # Far above 100 ms threshold.
        for _ in range(3):
            _check_wd(wd, ctx, _make_cmd(), vary_seq=True)

        assert ctx.flags.safety_fault is True
        assert ctx.flags.safety_reason == SafetyFault.STALE_SIMULATOR

    def test_max_sample_age_disabled_when_zero(self, ctx):
        cfg = WatchdogConfig(
            enabled=True,
            stale_sim_max_cycles=3,
            max_sample_age_s=0.0,
        )
        wd = SafetyWatchdog(config=cfg)
        _warm_up(wd, ctx)

        ctx.sim.sample_age_s = 10.0  # Huge but ignored.
        for _ in range(5):
            _check_wd(wd, ctx, _make_cmd(), vary_seq=True)

        assert ctx.flags.safety_fault is False


# =================================================================
# Per-session fault counter + counter snapshot (issues #2, #7)
# =================================================================

class TestObservability:

    def test_fault_count_increments(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        assert wd.snapshot()["fault_count"] == 0
        _check_wd(wd, ctx, _make_cmd(torque=35000.0))
        assert wd.snapshot()["fault_count"] == 1

    def test_stuck_in_fault_uses_trigger_path(self, ctx, fast_config):
        """C3 must increment the fault counter (issue #6 + #7)."""
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.flags.system_state = SystemState.FAULT
        for _ in range(3):
            _check_wd(wd, ctx, _make_cmd())

        assert ctx.flags.safety_request_shutdown is True
        assert wd.snapshot()["fault_count"] >= 1

    def test_snapshot_contains_all_counters(self, ctx, fast_config):
        """Telemetry turns every key into a ``wd_*`` column."""
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        _check_wd(wd, ctx, _make_cmd())

        assert wd.snapshot() == {
            "loop_overrun_count": 0,
            "stale_sim_count": 0,
            "endstop_count": 0,
            "stall_count": 0,
            "mismatch_count": 0,
            "runaway_count": 0,
            "stuck_fault_count": 0,
            "fault_count": 0,
        }

    def test_counter_keeps_rising_and_fires_again_above_limit(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.dt_raw = 1.0
        for _ in range(5):  # limit is 3
            _check_wd(wd, ctx, _make_cmd())

        assert wd.snapshot()["loop_overrun_count"] == 5
        assert wd.snapshot()["fault_count"] == 3

    def test_fault_freezes_counters_of_later_checks(self, ctx, fast_config):
        wd = SafetyWatchdog(config=fast_config)
        _warm_up(wd, ctx)

        ctx.wheel.velocity = 1.0
        for _ in range(2):  # limit is 3
            _check_wd(wd, ctx, _make_cmd(torque=20000.0))
        # B1 fires first; the stall condition of B3 no longer holds.
        ctx.wheel.velocity = 50.0
        _check_wd(wd, ctx, _make_cmd(torque=35000.0))

        assert ctx.flags.safety_reason == SafetyFault.TORQUE_EXCEEDED
        assert wd.snapshot()["stall_count"] == 2


# =================================================================
# Integration: Kein False-Positive bei Normalbetrieb
# =================================================================

class TestNormalOperation:

    def test_no_fault_during_normal_automated(self, ctx):
        """100 Zyklen normaler Betrieb -> kein Fault."""
        wd = SafetyWatchdog()
        cmd = _make_cmd(torque=5000.0)

        for i in range(100):
            ctx.dt = 0.010
            ctx.sim.target_angle = float(i) * 0.1
            ctx.sim.update_seq += 1
            ctx.wheel.angle = float(i) * 0.1
            ctx.wheel.velocity = 10.0
            wd.monitor(ctx, cmd)
            cmd = _make_cmd(torque=5000.0)

        assert ctx.flags.safety_fault is False
        assert ctx.flags.safety_reason == SafetyFault.NONE

    def test_no_fault_during_normal_manual(self, ctx):
        """100 Zyklen MANUAL -> kein Fault."""
        wd = SafetyWatchdog()
        ctx.flags.system_state = SystemState.MANUAL_DRIVING

        for i in range(100):
            ctx.dt = 0.010
            ctx.wheel.angle = float(i) * 0.5
            ctx.wheel.velocity = 50.0
            wd.monitor(ctx, _make_cmd(torque=3000.0))

        assert ctx.flags.safety_fault is False

    def test_no_fault_with_constant_target_angle(self, ctx):
        """Mock-Simulator mit konstantem target_angle=0 (delay Phase) -> kein Stale."""
        wd = SafetyWatchdog()
        ctx.sim.target_angle = 0.0

        for _ in range(200):
            ctx.dt = 0.010
            ctx.sim.update_seq += 1  # Simulator lebt, Winkel bleibt 0
            ctx.wheel.velocity = 0.0
            wd.monitor(ctx, _make_cmd(torque=0.0))

        assert ctx.flags.safety_fault is False

    def test_no_fault_during_driver_override(self, ctx):
        """Fahrer greift im AUTOMATED ein -> C1/C2 duerfen NICHT feuern."""
        wd = SafetyWatchdog()
        _warm_up(wd, ctx)

        ctx.flags.takeover_detected = True
        ctx.flags.takeover_level = TakeoverLevel.HARD
        ctx.wheel.velocity = 100.0  # Fahrer dreht schnell nach links
        cmd = _make_cmd(torque=-15000.0)  # PID drueckt nach rechts

        for _ in range(100):
            ctx.dt = 0.010
            ctx.sim.update_seq += 1
            wd.monitor(ctx, cmd)

        assert ctx.flags.safety_fault is False
