"""Regression guardrail for the run-profile -> orchestrator wiring."""

from __future__ import annotations

import pytest

from application.app_builder import build
from config.hardware_config import HardwareConfig
from config.run_profile import (
    BlendingConfig,
    DisplayMode,
    HardwareSetupConfig,
    ManualWriteConfig,
    OrchestratorConfig,
    ReEngageConfig,
    RunProfile,
    StateDwellConfig,
    TakeoverVibrationConfig,
)
from config.run_profile.backends import SteeringTargetMode
from config.system_config import SystemConfig
from core.enums import SystemState
from domain.algorithms.steering_control.pid_angle_controller import PidAngleController
from domain.algorithms.steering_feel.scheduled_steering_feel_model import ScheduledSteeringFeelModel
from domain.orchestration.steering_orchestrator import SteeringOrchestrator


def _build_orchestrator_from_profile(profile: RunProfile) -> SteeringOrchestrator:
    """Wire the orchestrator the same way :func:`app_builder.build` does."""
    profile = profile.scaled_for_loop_hz(SystemConfig.LOOP_HZ)
    return SteeringOrchestrator(
        takeover_strategy=None,
        auto_control_strategy=PidAngleController(cfg=profile.pid),
        steering_feel_strategy=ScheduledSteeringFeelModel(cfg=profile.scheduled_steering_feel),
        blending=profile.blending,
        re_engage=profile.re_engage,
        dwell=profile.dwell,
        takeover_vibration=profile.takeover_vibration,
        manual_writes=profile.manual_writes,
        orchestrator=profile.orchestrator,
        button_action_map=HardwareConfig.ACTION_MAP,
    )


class TestRunProfileSurvivesWiring:
    """Each user-facing field on the profile must reach its consumer."""

    def test_orchestrator_target_mode_propagates(self) -> None:
        profile = RunProfile(
            orchestrator=OrchestratorConfig(target_mode=SteeringTargetMode.FULL_RANGE),
        )
        orch = _build_orchestrator_from_profile(profile)
        assert orch.target_mapper.target_mode == SteeringTargetMode.FULL_RANGE
        assert orch.state_machine._target_mode == SteeringTargetMode.FULL_RANGE

    def test_orchestrator_target_angle_limit_propagates(self) -> None:
        profile = RunProfile(
            orchestrator=OrchestratorConfig(target_angle_limit_deg=37.5),
        )
        orch = _build_orchestrator_from_profile(profile)
        assert orch.target_mapper.target_angle_limit_deg == 37.5

    def test_orchestrator_post_init_state_propagates(self) -> None:
        profile = RunProfile(
            orchestrator=OrchestratorConfig(post_init_state=SystemState.MANUAL_DRIVING),
        )
        orch = _build_orchestrator_from_profile(profile)
        assert orch.state_machine._post_init_state == SystemState.MANUAL_DRIVING

    def test_re_engage_validation_cycles_propagates(self) -> None:
        profile = RunProfile(re_engage=ReEngageConfig(validation_cycles=42))
        orch = _build_orchestrator_from_profile(profile)
        assert orch.state_machine._re_engage_cycles == SystemConfig.scale_cycle_count(42)

    def test_re_engage_grace_cycles_propagates(self) -> None:
        profile = RunProfile(re_engage=ReEngageConfig(grace_cycles=17))
        orch = _build_orchestrator_from_profile(profile)
        assert orch.state_machine._re_engage_grace_cycles == SystemConfig.scale_cycle_count(17)

    def test_re_engage_release_check_cycles_propagates(self) -> None:
        profile = RunProfile(re_engage=ReEngageConfig(release_check_cycles=13))
        orch = _build_orchestrator_from_profile(profile)
        assert orch.state_machine._release_check_cycles == SystemConfig.scale_cycle_count(13)

    def test_re_engage_setpoint_max_slew_propagates(self) -> None:
        profile = RunProfile(blending=BlendingConfig(re_engage_setpoint_max_slew_deg_s=42.0))
        orch = _build_orchestrator_from_profile(profile)
        assert orch.re_engage_trajectory.max_slew_deg_s == pytest.approx(42.0)

    def test_dwell_min_override_cycles_propagates(self) -> None:
        profile = RunProfile(dwell=StateDwellConfig(min_override_dwell_cycles=11))
        orch = _build_orchestrator_from_profile(profile)
        assert orch.state_machine._min_override_dwell_cycles == SystemConfig.scale_cycle_count(11)

    def test_dwell_min_manual_cycles_propagates(self) -> None:
        profile = RunProfile(dwell=StateDwellConfig(min_manual_dwell_cycles=23))
        orch = _build_orchestrator_from_profile(profile)
        assert orch.state_machine._min_manual_dwell_cycles == SystemConfig.scale_cycle_count(23)

    def test_build_uses_scaled_runtime_profile_without_mutating_source(self, monkeypatch) -> None:
        monkeypatch.setattr(SystemConfig, "LOOP_HZ", 200)
        profile = RunProfile(
            re_engage=ReEngageConfig(validation_cycles=20, grace_cycles=100),
            dwell=StateDwellConfig(
                min_override_dwell_cycles=10,
                min_manual_dwell_cycles=15,
            ),
        )

        components = build(profile)

        assert components.profile is profile
        assert components.orchestrator.state_machine._re_engage_cycles == 40
        assert components.orchestrator.state_machine._re_engage_grace_cycles == 200
        assert components.orchestrator.state_machine._min_override_dwell_cycles == 20
        assert components.orchestrator.state_machine._min_manual_dwell_cycles == 30
        assert components.watchdog._cfg.loop_overrun_max_cycles == 10
        assert components.watchdog._cfg.max_loop_dt_s == pytest.approx(0.010)
        assert profile.re_engage.validation_cycles == 20
        assert profile.watchdog.loop_overrun_max_cycles == 5

    def test_manual_writes_steering_flag_propagates(self) -> None:
        profile = RunProfile(manual_writes=ManualWriteConfig(manual_write_steering=False))
        orch = _build_orchestrator_from_profile(profile)
        assert orch._manual_write_steering is False

    def test_button_action_map_uses_hardware_config(self) -> None:
        """app_builder always wires ``HardwareConfig.ACTION_MAP``."""
        profile = RunProfile()
        orch = _build_orchestrator_from_profile(profile)
        assert orch._button_handler._action_map == HardwareConfig.ACTION_MAP

    def test_takeover_vibration_amplitude_propagates(self) -> None:
        profile = RunProfile(takeover_vibration=TakeoverVibrationConfig(amplitude=3000))
        orch = _build_orchestrator_from_profile(profile)
        assert orch._takeover_vibration_cue._amplitude == 3000

    def test_profile_hardware_setup_is_applied_before_building_components(self) -> None:
        """The profile hardware selector updates SDL2 device routing constants."""
        profile = RunProfile(hardware=HardwareSetupConfig.CSL_DD_SETUP)

        try:
            build(profile)

            assert HardwareConfig.HARDWARE_SETUP == "CSL_DD_SETUP"
            assert HardwareConfig.WHEEL_DEVICE_INDEX == 1
            assert HardwareConfig.PEDALS_DEVICE_INDEX == -1
            assert HardwareConfig.ACCELERATOR_AXIS == 1
            assert HardwareConfig.BRAKE_AXIS == 4
            assert HardwareConfig.PEDAL_AXIS_INVERTED is True
        finally:
            HardwareConfig.configure_setup("DRIVING_SIMULATOR_HM")

    def test_build_display_cluster_starts_server(self) -> None:
        from application.app_builder import _build_display
        from application.cluster_display import ClusterDisplay

        profile = RunProfile(display_mode=DisplayMode.CLUSTER, cluster_port=0)
        display = _build_display(profile)

        assert isinstance(display, ClusterDisplay)
        assert display._server._started is True
        display.shutdown()

    def test_build_display_both_starts_cluster_server(self) -> None:
        from application.app_builder import _build_display
        from application.cluster_display import ClusterDisplay, CompositeDisplay

        profile = RunProfile(display_mode=DisplayMode.BOTH, cluster_port=0)
        display = _build_display(profile)

        assert isinstance(display, CompositeDisplay)
        cluster = next(d for d in display._displays if isinstance(d, ClusterDisplay))
        assert cluster._server._started is True
        display.shutdown()

    def test_audio_cues_disabled_by_default(self) -> None:
        components = build(RunProfile())
        assert components.audio_cues is None

    def test_audio_cues_component_built_when_enabled(self) -> None:
        profile = RunProfile()
        profile.audio_cues.enabled = True
        profile.audio_cues.continue_on_init_failure = True
        components = build(profile)
        assert components.audio_cues is not None
