"""Safety configuration: watchdog thresholds and timing."""
from dataclasses import dataclass


@dataclass
class WatchdogConfig:
    """Parameters for :class:`SafetyWatchdog`."""
    # Master switch (default enabled for production safety net).
    enabled: bool = True

    # Cycle-based values are 100 Hz reference values; the builder scales them.
    # A1: Loop Overrun (max_loop_dt_s is a per-cycle reference threshold).
    max_loop_dt_s: float = 0.020
    loop_overrun_max_cycles: int = 5

    # A2: Stale Simulator
    # stale_sim_max_cycles: consecutive cycles where update_seq didn't advance.
    # max_sample_age_s: complementary wall-clock check (0.0 = disabled).
    stale_sim_max_cycles: int = 50
    max_sample_age_s: float = 0.0

    # B2: Torque at Endstop
    endstop_buffer_deg: float = 30.0
    endstop_max_cycles: int = 20

    # B3: Torque vs. Stall (anti-pinch)
    stall_torque_threshold: float = 25000.0
    stall_velocity_threshold: float = 5.0
    stall_max_cycles: int = 50

    # C1: Torque Direction Mismatch
    mismatch_torque_threshold: float = 25000.0
    mismatch_velocity_threshold: float = 50.0
    mismatch_max_cycles: int = 50

    # C2: Per-cycle angle delta at the 100 Hz reference rate. Keep the cycle
    # budget above the takeover latch window.
    runaway_angle_rate_deg: float = 1.5
    runaway_max_cycles: int = 20

    # C3: Stuck in Fault
    stuck_fault_max_cycles: int = 500
    auto_shutdown_enabled: bool = True
