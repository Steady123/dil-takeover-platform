"""Central orchestration of the steer-by-wire control strategies."""

from __future__ import annotations

from config.run_profile.fault_injection_config import SteeringFaultInjectionConfig
from config.run_profile.orchestration_configs import (
    BlendingConfig,
    ManualWriteConfig,
    OrchestratorConfig,
    ReEngageConfig,
    StateDwellConfig,
    TakeoverVibrationConfig,
)
from core.context import ControlLoopContext
from core.enums import AUTO_STATES, MANUAL_STATES, ButtonAction, SystemState
from core.results import ControlCommand, FFBCommand
from domain.algorithms.base import BaseControlStrategy, BaseTakeoverDetector
from domain.orchestration.button_handler import ButtonHandler
from domain.orchestration.gear_shift_controller import GearShiftController
from domain.orchestration.pedal_router import PedalRouter
from domain.orchestration.re_engage_setpoint_trajectory import ReEngageSetpointTrajectory
from domain.orchestration.state_machine import StateMachine, StateMachineConfig
from domain.orchestration.steering_blender import SteeringBlender
from domain.orchestration.steering_fault_injector import SteeringFaultInjector
from domain.orchestration.steering_target_mapper import SteeringTargetMapper
from domain.orchestration.takeover_vibration_cue import TakeoverVibrationCue
from domain.orchestration.torque_blender import TorqueBlender


class SteeringOrchestrator:
    """Coordinate state, strategies and final command blending."""

    def __init__(
        self,
        takeover_strategy: BaseTakeoverDetector | None,
        auto_control_strategy: BaseControlStrategy | None,
        steering_feel_strategy: BaseControlStrategy | None,
        blending: BlendingConfig | None = None,
        re_engage: ReEngageConfig | None = None,
        dwell: StateDwellConfig | None = None,
        takeover_vibration: TakeoverVibrationConfig | None = None,
        manual_writes: ManualWriteConfig | None = None,
        orchestrator: OrchestratorConfig | None = None,
        steering_fault_injection: SteeringFaultInjectionConfig | None = None,
        button_action_map: dict[int, ButtonAction] | None = None,
    ) -> None:
        """Initialise the orchestrator and its sub-components."""
        blending = blending or BlendingConfig()
        re_engage = re_engage or ReEngageConfig()
        dwell = dwell or StateDwellConfig()
        takeover_vibration = takeover_vibration or TakeoverVibrationConfig()
        manual_writes = manual_writes or ManualWriteConfig()
        orchestrator = orchestrator or OrchestratorConfig()

        self.takeover_detector: BaseTakeoverDetector | None = takeover_strategy
        self.auto_control: BaseControlStrategy | None = auto_control_strategy
        self.steering_feel: BaseControlStrategy | None = steering_feel_strategy

        self._manual_write_steering = manual_writes.manual_write_steering
        self._prev_state: SystemState = SystemState.INIT
        self._target_mapper = SteeringTargetMapper(
            target_mode=orchestrator.target_mode,
            target_angle_limit_deg=orchestrator.target_angle_limit_deg,
        )

        self.state_machine = StateMachine(
            StateMachineConfig(
                re_engage=re_engage,
                dwell=dwell,
                target_mode=orchestrator.target_mode,
                post_init_state=orchestrator.post_init_state,
            )
        )
        self._button_handler = ButtonHandler(action_map=button_action_map)
        self._gear_shift_controller = GearShiftController()
        self._pedal_router = PedalRouter(
            manual_write_accel=manual_writes.manual_write_accel,
            manual_write_brake=manual_writes.manual_write_brake,
        )
        self._torque_blender = TorqueBlender(blend_time_s=blending.torque_blend_time_s)
        self._steering_blender = SteeringBlender(
            blend_time_s=blending.steering_blend_time_s,
            auto_to_manual_blend_time_s=blending.steering_auto_to_manual_blend_time_s,
            manual_to_re_engage_blend_time_s=blending.steering_manual_to_re_engage_blend_time_s,
            auto_to_manual_max_slew_deg_s=blending.auto_to_manual_max_slew_deg_s,
        )

        self._re_engage_trajectory = ReEngageSetpointTrajectory(
            ramp_time_s=blending.re_engage_setpoint_ramp_time_s,
            max_slew_deg_s=blending.re_engage_setpoint_max_slew_deg_s,
            auto_entry_max_rate_deg_s=blending.auto_entry_setpoint_max_rate_deg_s,
            auto_entry_min_ramp_time_s=blending.auto_entry_setpoint_min_ramp_time_s,
        )
        self._steering_fault_injector = SteeringFaultInjector(steering_fault_injection)
        self._takeover_vibration_cue = TakeoverVibrationCue(takeover_vibration)

    # =================================================================
    # Public introspection
    # =================================================================

    @property
    def steering_blender(self) -> SteeringBlender:
        """Read-only handle to the steering blender (used by telemetry)."""
        return self._steering_blender

    @property
    def torque_blender(self) -> TorqueBlender:
        """Read-only handle to the torque blender (used by telemetry)."""
        return self._torque_blender

    @property
    def target_mapper(self) -> SteeringTargetMapper:
        """Read-only handle to the steering target mapper."""
        return self._target_mapper

    @property
    def re_engage_trajectory(self) -> ReEngageSetpointTrajectory:
        """Read-only handle to the re-engage setpoint trajectory."""
        return self._re_engage_trajectory

    @property
    def steering_fault_injector(self) -> SteeringFaultInjector:
        """Read-only handle to the steering fault injector."""
        return self._steering_fault_injector

    def step(self, context: ControlLoopContext) -> ControlCommand:
        """Run one orchestration cycle.

        The step is a three-pass choreography around the re-engage setpoint
        trajectory. Ordering is load-bearing — see ``docs/orchestration_flow.md``::

            Pass 1  PREVIEW   target_mapper.apply()
                              stash effective target angle/velocity
                              re_engage_trajectory.apply(preview_only=True)
                                -> takeover detector sees the *shaped* setpoint
                                   the driver is actually being driven towards
            Pass 2  PERCEIVE  takeover detector -> button handler
                              -> fault injector pre-hook (DRIVER_OVERRIDE mode)
                              -> state machine update (may change system_state)
                    RESTORE   un-stash the live effective target
            Pass 3  REAPPLY   re_engage_trajectory.apply() for the *new* state
                                -> the command pipeline uses a setpoint that
                                   reflects this cycle's transition, not last
                                   cycle's (no one-cycle setpoint lag)

        After the three passes, the fault injector post-hook (ANGLE_OFFSET
        mode) mutates control targets, the state-selected strategy produces a
        raw command, and ``_finalise_command`` runs the fixed pipeline
        pedal_router -> gear_shift_controller -> torque_blender ->
        steering_blender -> takeover_vibration_cue.

        The preview pass must be side-effect free apart from the effective
        target fields (asserted by
        ``tests/domain/test_orchestration_flow.py``); the stash/restore pair
        below guarantees the live values survive perception.
        """
        self._target_mapper.apply(context)
        # Stash the live effective target: the preview pass below overwrites
        # it so perception sees the shaped re-engage setpoint, and the
        # restore before pass 3 must put the un-shaped value back.
        _stashed_angle = context.sim.effective_target_angle
        _stashed_velocity = context.sim.effective_target_velocity
        self._re_engage_trajectory.apply(
            current_state=context.flags.system_state,
            context=context,
            preview_only=True,
        )

        self._run_perception(context)
        current_state = context.flags.system_state

        # Restore the live target stashed before the preview pass, then
        # reapply the trajectory for the (possibly changed) state so the
        # command pipeline never lags one cycle behind a transition.
        context.sim.effective_target_angle = _stashed_angle
        context.sim.effective_target_velocity = _stashed_velocity
        self._re_engage_trajectory.apply(current_state, context)

        self._steering_fault_injector.apply_after_state_machine(
            current_state, context, hold_trigger=self._re_engage_trajectory.active,
        )
        raw_command = self._select_command(current_state, context)
        context.strategy_debug.update(self._steering_fault_injector.debug)
        return self._finalise_command(current_state, raw_command, context)

    def _run_perception(self, context: ControlLoopContext) -> None:
        if self.takeover_detector:
            self.takeover_detector.evaluate(context)
        self._button_handler.evaluate(context)
        self._steering_fault_injector.apply_before_state_machine(context)
        self.state_machine.update(context)

    def _select_command(
        self, current_state: SystemState, context: ControlLoopContext
    ) -> ControlCommand:
        self._reset_strategies_on_transition(current_state)
        self._prev_state = current_state
        return self._get_raw_strategy_command(current_state, context)

    def _finalise_command(
        self,
        current_state: SystemState,
        raw_command: ControlCommand,
        context: ControlLoopContext,
    ) -> ControlCommand:
        routed = self._pedal_router.apply(current_state, raw_command, context)
        shifted = self._gear_shift_controller.apply(current_state, routed, context)
        blended = self._torque_blender.blend(current_state, shifted, dt=context.dt)
        steering_blended = self._steering_blender.blend(current_state, blended, context)
        return self._takeover_vibration_cue.apply(current_state, steering_blended, dt=context.dt)

    def _reset_strategies_on_transition(self, new_state: SystemState) -> None:
        """Reset the strategy that becomes active when its state group is entered.

        ``auto_control`` is reset on every transition from a non-AUTO state
        into ``AUTO_STATES`` (MANUAL, INIT or IDLE, e.g. after a CarMaker
        pause), ``steering_feel`` on every transition from a non-MANUAL state
        into ``MANUAL_STATES``. Transitions inside a group
        (``RE_ENGAGING -> AUTOMATED_DRIVING``,
        ``DRIVER_OVERRIDE -> MANUAL_DRIVING``) keep the strategy state.
        """
        prev_is_auto = self._prev_state in AUTO_STATES
        prev_is_manual = self._prev_state in MANUAL_STATES
        new_is_auto = new_state in AUTO_STATES
        new_is_manual = new_state in MANUAL_STATES

        if new_is_auto and not prev_is_auto:
            if self.auto_control:
                self.auto_control.reset_state()

        elif new_is_manual and not prev_is_manual:
            if self.steering_feel:
                self.steering_feel.reset_state()

    def _get_raw_strategy_command(self, state: SystemState, context: ControlLoopContext) -> ControlCommand:
        default_cmd = ControlCommand(ffb=FFBCommand(constant_force=0), sim_steering_cmd=None)

        if state in AUTO_STATES:
            if self.auto_control and context.sim.is_active:
                cmd = self.auto_control.calculate(context)
                if (state == SystemState.RE_ENGAGING
                        and not self.state_machine.re_engage_steering_released):
                    # Use effective target so the blender moves to a reachable angle.
                    # Released during the release check so the simulator target
                    # shows the real driver-model demand instead of our echo.
                    cmd.sim_steering_cmd = context.sim.effective_target_angle
                elif self._steering_fault_injector.commands_steering:
                    cmd.sim_steering_cmd = context.sim.effective_target_angle
                else:
                    cmd.sim_steering_cmd = None
                return cmd
            return default_cmd

        elif state in MANUAL_STATES:
            if self.steering_feel:
                cmd = self.steering_feel.calculate(context)
                cmd.sim_steering_cmd = context.wheel.angle if self._manual_write_steering else None
                return cmd
            return default_cmd

        return default_cmd
