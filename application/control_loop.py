"""Deadline-paced master loop for the steer-by-wire system."""

from __future__ import annotations

import logging

from application.app_builder import SessionComponents
from application.control_loop_runtime import ControlLoopRuntime, DisplaySink
from application.run_segmenter import is_session_end_transition
from application.startup_centering import run_startup_centering
from config import HardwareConfig, SystemConfig
from config.run_profile import RunProfile, SimulatorBackend
from core.context import ControlLoopContext
from core.enums import SystemState
from core.results import ControlCommand
from domain.orchestration.steering_orchestrator import SteeringOrchestrator
from domain.orchestration.wheel_centering import CenteringStatus
from infrastructure.audio.audio_cue_controller import AudioCueController
from infrastructure.hardware.base_wheel import BaseWheel
from infrastructure.hardware.seat_relay_controller import SeatRelayController
from infrastructure.safety.watchdog import SafetyWatchdog
from infrastructure.simulator.base_sim import BaseSimulator
from infrastructure.telemetry.data_logger import DataLogger
from infrastructure.telemetry.event_logger import EventLogger
from infrastructure.timing import LoopTimer

logger = logging.getLogger(__name__)


class ControlLoop:
    """Deadline-paced master loop for the steer-by-wire system."""

    def __init__(
        self,
        components: SessionComponents,
        display: DisplaySink | None = None,
        runtime: ControlLoopRuntime | None = None,
    ):
        """Initialise from session components and optional runtime overrides."""
        self._wheel: BaseWheel = components.wheel
        self._simulator: BaseSimulator = components.simulator
        self._orchestrator: SteeringOrchestrator = components.orchestrator
        self._context: ControlLoopContext = components.context
        self._logger: DataLogger = components.logger
        self._profile: RunProfile = components.profile
        self._profile_name: str = components.profile_name
        self._participant_id: str = components.participant_id
        self._condition: str = components.condition
        self._watchdog: SafetyWatchdog = components.watchdog
        self._seat_relay: SeatRelayController | None = components.seat_relay
        self._audio_cues: AudioCueController | None = components.audio_cues

        runtime = runtime or ControlLoopRuntime.for_profile(
            self._profile,
            display=display if display is not None else components.display,
            participant_id=components.participant_id,
            condition=components.condition,
        )
        self._display: DisplaySink = runtime.display
        self._timer: LoopTimer = runtime.timer
        self._event_logger: EventLogger = runtime.event_logger
        self._artefacts = runtime.artefacts
        # telemetry.csv and events.csv must share one time axis.
        self._event_logger.sync_clock(self._logger.start_time)

        # Watchdog needs the previous cycle's torque.
        self._last_command: ControlCommand | None = None

        # Run-dir rotation driven by state-machine flank from a recorded
        # driving state into INIT/IDLE.
        self._prev_system_state: SystemState | None = None

        # Track seat relay pulsing state for haptic alert event emission.
        self._prev_seat_relay_pulsing: bool = False

    def step(self) -> ControlCommand:
        """Execute exactly one control-loop cycle."""
        ctx = self._context

        self._reset_cycle(ctx)
        self._read_inputs(ctx)
        command = self._orchestrator.step(ctx)
        self._update_seat_relay(ctx)
        self._update_audio_cues(ctx)
        self._maybe_rotate_run(ctx)
        self._apply_safety_override(ctx, command)
        self._actuate(command)
        self._record_cycle(ctx, command)

        self._last_command = command
        return command

    def _maybe_rotate_run(self, ctx: ControlLoopContext) -> None:
        current_state = ctx.flags.system_state
        if is_session_end_transition(self._prev_system_state, current_state):
            has_prior_segment = (
                self._logger.frame_count > 0
                or self._artefacts.run_dir is not None
            )
            if has_prior_segment:
                finalised = self._artefacts.rotate(self._logger, self._event_logger)
                if finalised is not None:
                    msg = (
                        "[runs] state-machine session end detected -- "
                        f"closed {finalised.name}; next active frame starts a new run dir"
                    )
                else:
                    msg = (
                        "[runs] state-machine session end detected -- "
                        "next active frame starts a new run dir"
                    )
                print(f"\n{msg}")
                logger.info(msg)

        self._prev_system_state = current_state

    # =================================================================
    # Internal helpers
    # =================================================================

    def _reset_cycle(self, ctx: ControlLoopContext) -> None:
        ctx.reset_flags()
        # Controllers consume nominal 1/LOOP_HZ when measured dt leaves
        # the plausible range; raw value kept for telemetry.
        self._update_dt(ctx)

    def _read_inputs(self, ctx: ControlLoopContext) -> None:
        self._simulator.update_context(ctx)
        self._wheel.update_context(ctx)

    def _apply_safety_override(
        self, ctx: ControlLoopContext, command: ControlCommand
    ) -> None:
        if self._watchdog is not None:
            self._watchdog.monitor(ctx, self._last_command)

        if ctx.flags.safety_fault:
            command.ffb.constant_force = 0

    def _actuate(self, command: ControlCommand) -> None:
        self._wheel.apply_command(command)
        self._simulator.apply_command(command)

    def _record_cycle(
        self, ctx: ControlLoopContext, command: ControlCommand
    ) -> None:
        if not self._is_active_system_state(ctx):
            return

        frame_index = self._logger.frame_count
        extra_metrics = {
            "wd": self._watchdog.snapshot() if self._watchdog is not None else {},
            "blend": self._orchestrator.steering_blender.snapshot(),
            "ffbq": self._wheel.ffb_snapshot(),
        }
        self._logger.log_frame(ctx, command, timer=self._timer,
                               extra_metrics=extra_metrics)
        self._event_logger.detect_and_log(ctx, frame=frame_index)

    @staticmethod
    def _is_active_system_state(ctx: ControlLoopContext) -> bool:
        return ctx.flags.system_state not in {
            SystemState.INIT,
            SystemState.IDLE,
        }

    # DT plausibility bounds live on SystemConfig so they stay
    # consistent if LOOP_HZ is retuned.

    def _update_dt(self, ctx: ControlLoopContext) -> None:
        nominal = self._timer.target_dt
        raw = self._timer.measured_dt
        ctx.dt_raw = raw
        if (nominal * SystemConfig.DT_PLAUSIBLE_MIN_FACTOR
                <= raw
                <= nominal * SystemConfig.DT_PLAUSIBLE_MAX_FACTOR):
            ctx.dt = raw
            ctx.dt_clamped = False
        else:
            ctx.dt = nominal
            ctx.dt_clamped = True

    def _update_seat_relay(self, ctx: ControlLoopContext) -> None:
        if self._seat_relay is None:
            return
        fault_active = self._orchestrator.steering_fault_injector.is_faulting
        self._seat_relay.update(fault_active, ctx.dt, ctx.flags.system_state)

        # Emit haptic_alert_fired event on rising edge of relay pulse.
        pulsing = self._seat_relay.is_pulsing
        if pulsing and not self._prev_seat_relay_pulsing:
            self._event_logger.log(
                "haptic_alert_fired",
                "",
                frame=self._logger.frame_count,
            )
        self._prev_seat_relay_pulsing = pulsing

    def _update_audio_cues(self, ctx: ControlLoopContext) -> None:
        if self._audio_cues is None:
            return
        fault_active = self._orchestrator.steering_fault_injector.is_warning_active
        self._audio_cues.update(
            indicator_left=ctx.sim.indicator_left,
            indicator_right=ctx.sim.indicator_right,
            fault_active=fault_active,
            dt=ctx.dt,
        )

    def run(self) -> bool:
        """Run the configured-frequency loop until interrupted.

        Returns:
            ``False`` if the session did not start (a component failed, or the
            startup centering was aborted) or the seat relay failed during the
            session, otherwise ``True``.
        """
        from infrastructure.hardware.seat_relay import SeatRelayError

        print("\n--- Initializing Driving Simulator Control Framework ---")
        print(f"    {self._profile.summary()}")
        print(
            "    "
            f"Profile={self._profile_name} | "
            f"Participant={self._participant_id or '-'} | "
            f"Condition={self._condition or '-'}"
        )

        try:
            self._wheel.wake_up_sensors()
        except Exception as e:  # Broad: hardware init may raise any OS/driver error
            logger.error("Failed to initialize hardware: %s", e)
            self.shutdown()
            return False

        # Connect the seat-relay board (fatal on failure).
        if self._seat_relay is not None:
            try:
                self._seat_relay.connect()
            except SeatRelayError as e:
                logger.error("Seat relay init failed: %s", e)
                self.shutdown()
                return False

        if self._audio_cues is not None:
            try:
                self._audio_cues.connect()
            except Exception as e:  # Broad: backend/plugin init may raise platform errors
                logger.error("Audio cue init failed: %s", e)
                self.shutdown()
                return False

        self._publish_initial_display_snapshot()

        if not self._run_startup_centering():
            return False

        try:
            self._simulator.start_simulation(
                self._profile.carmaker_adapter.auto_start_delay_s
            )
        except Exception as e:  # Broad: simulator startup may raise backend errors
            logger.error("Failed to start simulator: %s", e)
            self.shutdown()
            return False

        try:
            print(f"System Online. Running at {SystemConfig.LOOP_HZ}Hz.")
            while True:
                self._timer.tick_start()

                command = self.step()

                # Auto-shutdown on STUCK_IN_FAULT.
                if self._context.flags.safety_request_shutdown:
                    print("\n\n[WATCHDOG] Auto-shutdown: system stuck in FAULT.")
                    break

                self._display.update(self._context, command)

                self._timer.tick_end()

        except SeatRelayError as e:
            logger.error("FATAL seat relay error: %s — stopping session", e)
            return False

        except KeyboardInterrupt:
            print("\n\nTest interrupted by user. Safely spinning down...")

        finally:
            self.shutdown()

        return True

    def _run_startup_centering(self) -> bool:
        """Center the wheel before the simulation starts.

        Returns:
            ``False`` when startup must stop (emergency stop, Ctrl+C or a
            hardware error during centering); ``shutdown()`` has then run.
        """
        if self._profile.startup_centering.enabled and not self._platform_starts_simulation():
            msg = (
                "[centering] skipped: the CarMaker simulation is started outside the "
                "platform and may already be running; the auto-entry ramp still "
                "softens the first AUTOMATED_DRIVING cycle"
            )
            print(msg)
            logger.info(msg)
            return True

        try:
            status = run_startup_centering(
                self._wheel,
                self._profile.startup_centering,
                self._profile.pid,
                action_map=HardwareConfig.ACTION_MAP,
            )
        except KeyboardInterrupt:
            print("\n\nStartup centering interrupted by user. Safely spinning down...")
            self.shutdown()
            return False
        except Exception as e:  # Broad: hardware I/O may raise any OS/driver error
            logger.error("Startup centering failed: %s", e)
            self.shutdown()
            return False

        if status is CenteringStatus.ABORTED_EMERGENCY_STOP:
            logger.error(
                "Startup centering aborted by the emergency-stop button; "
                "the simulation is not started"
            )
            self.shutdown()
            return False

        if status in (CenteringStatus.ABORTED_BLOCKED, CenteringStatus.ABORTED_TIMEOUT):
            msg = (
                f"[centering] {status.value}: wheel not centred, continuing startup; "
                "the auto-entry ramp still softens the first AUTOMATED_DRIVING cycle"
            )
            print(msg)
            logger.warning(msg)
        return True

    def _platform_starts_simulation(self) -> bool:
        """Return whether ``start_simulation()`` itself starts the TestRun.

        Only then is the simulation guaranteed not to run during the startup
        centering. With CarMaker and ``auto_start`` off or no ``testrun_name``
        the experimenter starts it, possibly before the platform is ready.
        """
        if self._profile.simulator != SimulatorBackend.CARMAKER:
            return True
        adapter = self._profile.carmaker_adapter
        return bool(adapter.auto_start and adapter.testrun_name)

    def shutdown(self) -> None:
        """Tear down every subsystem safely."""
        print("\n=== Teardown: shutting systems down safely ===")

        if self._timer.total_ticks > 0:
            print(f"    Loop ticks: {self._timer.total_ticks}")
            print(f"    Deadline misses: {self._timer.deadline_misses} "
                  f"({self._timer.miss_rate_pct:.1f}%)")

        # Seat relay OFF first (best-effort).
        if self._seat_relay is not None:
            try:
                self._seat_relay.shutdown()
            except Exception as e:  # Broad: teardown must not raise
                logger.error("Error during seat relay shutdown: %s", e)

        if self._audio_cues is not None:
            try:
                self._audio_cues.shutdown()
            except Exception as e:  # Broad: teardown must not raise
                logger.error("Error during audio-cue shutdown: %s", e)

        try:
            self._wheel.shutdown()
        except Exception as e:  # Broad: teardown must not raise
            logger.error("Error during wheel shutdown: %s", e)

        self._artefacts.finalize(self._logger, self._event_logger)

        try:
            self._simulator.shutdown()
        except Exception as e:  # Broad: teardown must not raise
            logger.error("Error during simulator shutdown: %s", e)

        try:
            debug = self._simulator.get_debug_info()
            if debug:
                print("\n=== Simulator debug info ===")
                for key, value in debug.items():
                    print(f"  {key}: {value}")
        except Exception as e:  # Broad: best-effort diagnostics
            logger.warning("Could not retrieve debug info: %s", e)

        # Display sink may own external resources (WebSocket server).
        try:
            self._display.shutdown()
        except Exception as e:  # Broad: teardown must not raise
            logger.warning("Error during display shutdown: %s", e)

        print("\nSystem safely shut down!")

    def _publish_initial_display_snapshot(self) -> None:
        """Publish an idle snapshot before any deferred simulator start."""
        try:
            self._display.update(self._context, ControlCommand())
        except Exception as e:  # Broad: display readiness must not crash startup
            logger.warning("Initial display snapshot failed: %s", e)
