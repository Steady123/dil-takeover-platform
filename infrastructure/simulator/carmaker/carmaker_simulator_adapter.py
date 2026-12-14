"""CarMakerSimulatorAdapter: thin facade combining connection, worker and soft-accel.

Implements :class:`BaseSimulator` and is instantiated by
:mod:`application.app_builder`.
"""
from __future__ import annotations

import logging
import time

from config import CarMakerConfig
from core.context import ControlLoopContext
from core.results import ControlCommand
from infrastructure.hardware.input.signal_processing import LowPassFilter
from infrastructure.simulator.base_sim import BaseSimulator
from infrastructure.simulator.carmaker.carmaker_connection import CarMakerConnection
from infrastructure.simulator.carmaker.carmaker_worker import CarMakerWorker
from infrastructure.simulator.carmaker.soft_accel_mixer import SoftAccelMixer

logger = logging.getLogger(__name__)


class CarMakerSimulatorAdapter(BaseSimulator):
    """Multithreaded PyCarMaker interface."""

    def __init__(
        self,
        host: str = CarMakerConfig.IP_ADDRESS,
        port: int = CarMakerConfig.PORT,
        worker_sleep_s: float = 0.001,
        warmup_reads: int = 3,
        stale_timeout_s: float = CarMakerConfig.STALE_TIMEOUT_S,
        testrun_name: str | None = None,
        auto_start: bool = True,
        auto_start_delay_s: float = 5.0,
        verbose: bool = False,
    ):
        """Initialise SoftAccelMixer, low-pass filters, connection and worker.
        
        Args:
            host: CarMaker host IP address.
            port: CarMaker TCP port.
            worker_sleep_s: Worker thread sleep duration.
            warmup_reads: Number of initial reads to discard.
            stale_timeout_s: Max age before sample is flagged stale.
            testrun_name: Optional TestRun name to load (e.g., "Maneuvers/MyScenario").
            auto_start: If True and testrun_name is provided, start simulation after readiness.
            auto_start_delay_s: Delay after Python-side readiness before starting simulation.
            verbose: Enable verbose logging in worker.
        """
        self._stale_timeout_s = stale_timeout_s
        self._auto_start_delay_s = auto_start_delay_s

        # Soft-accel mix (standalone class).
        self._mixer = SoftAccelMixer(
            strategy=CarMakerConfig.SOFT_ACCEL_STRATEGY,
            additive_factor=CarMakerConfig.SOFT_ACCEL_ADDITIVE_FACTOR,
        )

        # Low-pass on DM.Steer.AngVel -> spike smoothing, removes
        # quantisation spikes.
        self._vel_lowpass_filter = LowPassFilter(
            tau=CarMakerConfig.ANGVEL_LOWPASS_TAU,
        )

        # Low-pass on DM.Steer.Ang -> spike smoothing.
        # Little lag (~20 ms), removes quantisation spikes.
        self._ang_lowpass_filter = LowPassFilter(
            tau=CarMakerConfig.ANG_LOWPASS_TAU,
        )

        # Establish the connection (blocks until SimStatus is received).
        self._conn = CarMakerConnection(
            host=host,
            port=port,
            warmup_reads=warmup_reads,
            testrun_name=testrun_name,
            auto_start=auto_start,
        )

        # Start the worker thread.
        self._worker = CarMakerWorker(self._conn, worker_sleep_s, verbose)

    # =================================================================
    # BaseSimulator API
    # =================================================================

    def update_context(self, context: ControlLoopContext) -> None:
        """Copy the latest worker snapshot into the context."""
        snapshot = self._worker.get_snapshot()

        if not snapshot.valid:
            context.sim.is_active = False
            return

        sample_age_s = time.perf_counter() - snapshot.wall_time_s
        is_fresh = sample_age_s <= self._stale_timeout_s
        context.sim.target_angle_raw = snapshot.target_angle_deg

        self._ang_lowpass_filter.update(snapshot.target_angle_deg, context.dt)
        context.sim.target_angle = self._ang_lowpass_filter.value

        # Raw CarMaker signal (DM.Steer.AngVel) -> debug.
        context.sim.target_velocity_raw = snapshot.target_velocity_deg_s

        # Low-pass on AngVel -> PRIMARY for the PID (low lag, no spikes).
        self._vel_lowpass_filter.update(snapshot.target_velocity_deg_s, context.dt)
        context.sim.target_velocity = self._vel_lowpass_filter.value

        # Pre-fill effective targets with the current raw values so that any
        # consumer (e.g. ThresholdTakeoverModel) that runs before or without
        # _apply_target_mode() always has a meaningful non-zero baseline.
        # The orchestrator overwrites these at the start of each step().
        context.sim.effective_target_angle = context.sim.target_angle
        context.sim.effective_target_velocity = context.sim.target_velocity

        context.sim.vehicle_speed = snapshot.veh_speed_kmh
        context.sim.distance_from_start_m = snapshot.distance_from_start_m
        context.sim.vehicle_gas = snapshot.veh_gas
        context.sim.autopilot_gas = snapshot.dm_gas
        context.sim.autopilot_brake = snapshot.dm_brake
        context.sim.selector_ctrl = snapshot.selector_ctrl
        context.sim.indicator_left = snapshot.indicator_left
        context.sim.indicator_right = snapshot.indicator_right
        context.sim.speed_limit_m_s = snapshot.speed_limit_m_s
        context.sim.lane_right_type = snapshot.lane_right_type
        context.sim.lane_right_width_m = snapshot.lane_right_width_m
        context.sim.lane_left_type = snapshot.lane_left_type
        context.sim.lane_left_width_m = snapshot.lane_left_width_m
        context.sim.heading_error_rad = snapshot.heading_error_rad
        context.sim.road_lat_slope_rad = snapshot.road_lat_slope_rad
        context.sim.obj_left_dist_m = snapshot.obj_left_dist_m
        context.sim.obj_center_dist_m = snapshot.obj_center_dist_m
        context.sim.obj_right_dist_m = snapshot.obj_right_dist_m
        context.sim.status = snapshot.sim_status
        context.sim.is_active = is_fresh
        context.sim.vehicle_yaw_rate = snapshot.yaw_rate_deg_s
        context.sim.vehicle_ay = snapshot.lateral_accel_m_s2
        context.sim.lateral_deviation_m = snapshot.lateral_deviation_m
        context.sim.steering_torque_nm = snapshot.steering_torque_nm
        context.sim.vehicle_ax = snapshot.longitudinal_accel_m_s2
        # Forward the worker-internal read counter so the watchdog's A2
        # (STALE_SIMULATOR) check can detect missing TCP samples. The worker
        # only increments ``snapshot.seq`` when a fresh CarMaker frame was
        # actually read, so a stalled simulator yields a constant value here
        # even though ``update_context()`` keeps being called every cycle.
        context.sim.update_seq = snapshot.seq
        # Wall-clock age of the snapshot itself (already computed above for
        # the freshness check). Logged as ``sim_age_ms`` so offline tools can
        # plot the true wire age, not just the boolean ``is_active``.
        context.sim.sample_age_s = sample_age_s
        # Latency metrics: read through lightweight worker properties so the
        # control loop avoids allocating the full diagnostics dict.
        context.sim.cmd_queue_age_s = self._worker.last_cmd_queue_age_s
        context.sim.snapshot_age_at_cmd_s = self._worker.last_snapshot_age_at_cmd_s

    def apply_command(self, command: ControlCommand) -> None:
        """Send steering, accelerator and brake values to CarMaker (DVA)."""
        steer_val = None
        if command.sim_steering_cmd is not None:
            steer_val = float(command.sim_steering_cmd)

        # Accelerator: ``sim_accel_cmd`` (direct) takes precedence over
        # ``sim_accel_override``.
        gas_val = None
        if command.sim_accel_cmd is not None:
            gas_val = float(command.sim_accel_cmd)
        elif command.sim_accel_override is not None:
            snapshot = self._worker.get_snapshot()
            # (a) Gate: do not override while the IPGDriver is braking.
            # Keep writing a safe gas value instead of leaving ``gas_val``
            # as ``None``; ``None`` is interpreted downstream as a DVA
            # release request and can unintentionally release other active
            # DVA channels.
            if snapshot.dm_brake <= 0.0:
                gas_val = self._mixer.mix(
                    driver_intensity=float(command.sim_accel_override),
                    dm_gas=snapshot.dm_gas,
                    dva_gas_active=self._worker.dva_gas_active,
                )
            else:
                gas_val = 0.0

        # Brake.
        brake_val = None
        if command.sim_brake_cmd is not None:
            brake_val = float(command.sim_brake_cmd)

        selector_val = None
        if command.sim_selector_cmd is not None:
            selector_val = int(command.sim_selector_cmd)

        self._worker.send_command(steer_val, gas_val, brake_val, selector_val)

    def shutdown(self) -> None:
        """Stop the worker, release DVA and disconnect."""
        logger.info("Shutting simulator interface down...")
        try:
            self._worker.stop()
        finally:
            self._conn.disconnect()
            logger.info("Simulator interface shut down.")

    def start_simulation(self, delay_s: float | None = None) -> None:
        """Start a loaded CarMaker TestRun after the configured readiness delay."""
        if delay_s is None:
            delay_s = self._auto_start_delay_s
        self._conn.start_simulation(delay_s)

    def get_debug_info(self) -> dict:
        """Combined diagnostics from worker and connection."""
        snapshot = self._worker.get_snapshot()
        diag = self._worker.get_diagnostics()
        diag.update({
            "sim_status": snapshot.sim_status,
            "veh_gas": snapshot.veh_gas,
            "selector_ctrl": snapshot.selector_ctrl,
            "dva_steer_active": self._worker.dva_steer_active,
            "dva_gas_active": self._worker.dva_gas_active,
            "dva_brake_active": self._worker.dva_brake_active,
            "dva_selector_active": self._worker.dva_selector_active,
            "soft_accel_strategy": self._mixer.strategy.value,
        })
        return diag
