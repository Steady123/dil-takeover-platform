"""Tests fuer den SafetyWatchdog: 8 Fehlerkategorien."""
import pytest

from config.run_profile import WatchdogConfig
from core.context import ControlLoopContext
from core.enums import SafetyFault, SystemState, TakeoverLevel
from core.results import ControlCommand, FFBCommand
from infrastructure.safety.watchdog import SafetyWatchdog

# =================================================================
# Fixtures
# =================================================================

@pytest.fixture
def ctx() -> ControlLoopContext:
    """Frischer Context im AUTOMATED_DRIVING."""
    c = ControlLoopContext()
    c.flags.system_state = SystemState.AUTOMATED_DRIVING
    c.sim.status = 1
    c.sim.is_active = True
    return c


@pytest.fixture
def fast_config() -> WatchdogConfig:
    """Config mit niedrigen Schwellen fuer schnelle Tests."""
    return WatchdogConfig(
        enabled=True,
        loop_overrun_max_cycles=3,
        stale_sim_max_cycles=3,
        endstop_buffer_deg=120.0,
        endstop_max_cycles=3,
        stall_max_cycles=3,
        stall_torque_threshold=15000.0,
        mismatch_max_cycles=3,
        mismatch_torque_threshold=3000.0,
        mismatch_velocity_threshold=30.0,
        runaway_max_cycles=3,
        stuck_fault_max_cycles=3,
    )


# =================================================================
# Helpers
# =================================================================

def _make_cmd(torque: float = 0.0) -> ControlCommand:
    """Erzeugt ein ControlCommand mit gegebenem Torque."""
    return ControlCommand(ffb=FFBCommand(constant_force=int(torque)))


def _check_wd(
    wd: SafetyWatchdog,
    ctx: ControlLoopContext,
    cmd: ControlCommand | None,
    vary_seq: bool = True,
) -> None:
    """Fuehrt einen Watchdog-Check aus."""
    if vary_seq:
        ctx.sim.update_seq += 1
    wd.monitor(ctx, cmd)


def _warm_up(wd: SafetyWatchdog, ctx: ControlLoopContext) -> None:
    """Erster Zyklus damit _first_cycle=False wird."""
    ctx.sim.update_seq += 1
    wd.monitor(ctx, None)
    ctx.flags.safety_fault = False
    ctx.flags.safety_reason = SafetyFault.NONE


# =================================================================
# A1: Loop Overrun
# =================================================================
