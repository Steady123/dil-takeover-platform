"""Composition root that builds a runtime session bundle from a RunProfile."""

from __future__ import annotations

from dataclasses import dataclass

from application.component_factories import (
    build_simulator,
    build_steering_control,
    build_steering_feel,
    build_takeover_model,
    build_wheel,
)
from application.profile_validation import validate_profile
from config.hardware_config import HardwareConfig
from config.run_profile import DisplayMode, RunProfile
from config.system_config import SystemConfig
from core.context import ControlLoopContext
from domain.orchestration.steering_orchestrator import SteeringOrchestrator
from infrastructure.audio.audio_cue_controller import AudioCueController
from infrastructure.hardware.base_wheel import BaseWheel
from infrastructure.hardware.seat_relay_controller import SeatRelayController
from infrastructure.safety.watchdog import SafetyWatchdog
from infrastructure.simulator.base_sim import BaseSimulator
from infrastructure.telemetry.data_logger import DataLogger


@dataclass
class SessionComponents:
    """Bundle of every instance needed for one steer-by-wire session."""

    wheel: BaseWheel
    simulator: BaseSimulator
    orchestrator: SteeringOrchestrator
    context: ControlLoopContext
    logger: DataLogger
    profile: RunProfile
    watchdog: SafetyWatchdog
    seat_relay: SeatRelayController | None = None
    audio_cues: AudioCueController | None = None
    display: object | None = None
    participant_id: str = ""
    condition: str = ""
    profile_name: str = "DEFAULT"


def build(
    profile: RunProfile,
    *,
    participant_id: str = "",
    condition: str = "",
    profile_name: str = "DEFAULT",
) -> SessionComponents:
    """Assemble a complete session from the given profile."""
    # validate_profile() expects the profile as written and scales it itself. Passing
    # runtime_profile would scale the cycle counts twice.
    validate_profile(profile)
    runtime_profile = profile.scaled_for_loop_hz(SystemConfig.LOOP_HZ)
    HardwareConfig.configure_setup(runtime_profile.hardware.value)

    wheel = build_wheel(runtime_profile)
    simulator = build_simulator(runtime_profile)
    takeover_model = build_takeover_model(runtime_profile)
    steering_control = build_steering_control(runtime_profile)
    steering_feel = build_steering_feel(runtime_profile)

    orchestrator = SteeringOrchestrator(
        takeover_strategy=takeover_model,
        auto_control_strategy=steering_control,
        steering_feel_strategy=steering_feel,
        blending=runtime_profile.blending,
        re_engage=runtime_profile.re_engage,
        dwell=runtime_profile.dwell,
        takeover_vibration=runtime_profile.takeover_vibration,
        manual_writes=runtime_profile.manual_writes,
        orchestrator=runtime_profile.orchestrator,
        steering_fault_injection=runtime_profile.fault_injection.steering,
        button_action_map=HardwareConfig.ACTION_MAP,
    )

    seat_relay = _build_seat_relay(runtime_profile)
    audio_cues = _build_audio_cues(runtime_profile)

    context = ControlLoopContext()
    logger = DataLogger()
    watchdog = SafetyWatchdog(config=runtime_profile.watchdog)
    display = _build_display(runtime_profile)

    return SessionComponents(
        wheel=wheel,
        simulator=simulator,
        orchestrator=orchestrator,
        context=context,
        logger=logger,
        profile=profile,
        watchdog=watchdog,
        seat_relay=seat_relay,
        audio_cues=audio_cues,
        display=display,
        participant_id=participant_id,
        condition=condition,
        profile_name=profile_name,
    )


def _build_seat_relay(profile: RunProfile) -> SeatRelayController | None:
    cfg = profile.fault_injection.steering.seat_relay_vibration
    if not cfg.enabled:
        return None
    return SeatRelayController(cfg)


def _build_audio_cues(profile: RunProfile) -> AudioCueController | None:
    cfg = profile.audio_cues
    if not cfg.enabled:
        return None
    return AudioCueController(cfg)


def _build_display(profile: RunProfile) -> object:
    from application.cluster_display import ClusterDisplay, CompositeDisplay, NullDisplay
    from application.cluster_server import ClusterServer
    from application.console_display import ConsoleDisplay

    mode = profile.display_mode
    if mode == DisplayMode.NONE:
        return NullDisplay()
    if mode == DisplayMode.CONSOLE:
        return ConsoleDisplay()
    if mode not in (DisplayMode.CLUSTER, DisplayMode.BOTH):
        raise ValueError(f"Unknown display mode: {mode}")

    server = ClusterServer(host=profile.cluster_host, port=profile.cluster_port)
    from application.cluster_snapshot import ClusterSnapshotBuilder

    builder = ClusterSnapshotBuilder(
        warning_triangle_enabled=profile.fault_injection.steering.warning_triangle_enabled,
        warning_triangle_max_duration_s=profile.fault_injection.steering.warning_triangle_max_duration_s,
    )
    cluster = ClusterDisplay(server=server, builder=builder)
    if mode == DisplayMode.CLUSTER:
        return cluster
    return CompositeDisplay(ConsoleDisplay(), cluster)
