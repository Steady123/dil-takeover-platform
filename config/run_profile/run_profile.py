"""Full runtime profile for one steer-by-wire session."""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from config.run_profile.algorithm_configs import (
    PIDConfig,
    ScheduledSteeringFeelConfig,
    ThresholdDetectorConfig,
)
from config.run_profile.audio_cues_config import AudioCuesConfig
from config.run_profile.backends import (
    AutoControlStrategy,
    DisplayMode,
    SimulatorBackend,
    SteeringModel,
    TakeoverStrategy,
    WheelBackend,
)
from config.run_profile.carmaker_adapter_config import CarMakerAdapterConfig
from config.run_profile.fault_injection_config import FaultInjectionConfig
from config.run_profile.hardware_setup_config import HardwareSetupConfig
from config.run_profile.mock_sim_config import MockSimConfig
from config.run_profile.orchestration_configs import (
    BlendingConfig,
    ManualWriteConfig,
    OrchestratorConfig,
    ReEngageConfig,
    StartupCenteringConfig,
    StateDwellConfig,
    TakeoverVibrationConfig,
)
from config.run_profile.safety_configs import WatchdogConfig
from config.system_config import SystemConfig


@dataclass
class RunProfile:
    """Runtime backend, algorithm and telemetry choices for one session."""
    # Backend selection
    wheel: WheelBackend = WheelBackend.MOCK
    simulator: SimulatorBackend = SimulatorBackend.MOCK
    hardware: HardwareSetupConfig = HardwareSetupConfig.DRIVING_SIMULATOR_HM
    startup_centering: StartupCenteringConfig = field(default_factory=StartupCenteringConfig)

    # Algorithm selection
    auto_control_strategy: AutoControlStrategy = AutoControlStrategy.PID_CONTROLLER
    steering_model: SteeringModel = SteeringModel.SCHEDULED_STEERING_FEEL
    takeover_strategy: TakeoverStrategy = TakeoverStrategy.THRESHOLD

    # Algorithm parameters
    pid:                    PIDConfig = field(default_factory=PIDConfig)
    takeover:               ThresholdDetectorConfig = field(default_factory=ThresholdDetectorConfig)
    scheduled_steering_feel:  ScheduledSteeringFeelConfig = field(default_factory=ScheduledSteeringFeelConfig)

    # Orchestration
    blending:        BlendingConfig = field(default_factory=BlendingConfig)
    re_engage:       ReEngageConfig = field(default_factory=ReEngageConfig)
    dwell:           StateDwellConfig = field(default_factory=StateDwellConfig)
    takeover_vibration: TakeoverVibrationConfig = field(default_factory=TakeoverVibrationConfig)
    manual_writes:   ManualWriteConfig = field(default_factory=ManualWriteConfig)
    orchestrator:    OrchestratorConfig = field(default_factory=OrchestratorConfig)

    # Simulator parameters
    carmaker_adapter: CarMakerAdapterConfig = field(default_factory=CarMakerAdapterConfig)
    mock_sim: MockSimConfig = field(default_factory=MockSimConfig)

    # Controlled study faults
    fault_injection: FaultInjectionConfig = field(default_factory=FaultInjectionConfig)
    audio_cues: AudioCuesConfig = field(default_factory=AudioCuesConfig)

    # Safety
    watchdog: WatchdogConfig = field(default_factory=WatchdogConfig)

    # Telemetry
    telemetry_file: str = "default.csv"

    # Live display
    # Use "0.0.0.0" for cluster_host to expose on LAN (no auth — trusted network only).
    display_mode: DisplayMode = DisplayMode.CONSOLE
    cluster_host: str = "127.0.0.1"
    cluster_port: int = 8765

    def scaled_for_loop_hz(self, loop_hz: int | float | None = None) -> RunProfile:
        """Return runtime thresholds scaled from the profile's 100 Hz baseline."""
        rate = SystemConfig.resolve_loop_hz(loop_hz)
        cycle_count = lambda value: SystemConfig.scale_cycle_count(value, rate)
        per_cycle_value = lambda value: SystemConfig.scale_per_cycle_value(value, rate)

        return replace(
            self,
            takeover=replace(
                self.takeover,
                startup_grace_cycles=cycle_count(self.takeover.startup_grace_cycles),
                hard_enter_cycles=cycle_count(self.takeover.hard_enter_cycles),
                hard_exit_cycles=cycle_count(self.takeover.hard_exit_cycles),
                soft_enter_cycles=cycle_count(self.takeover.soft_enter_cycles),
                soft_exit_cycles=cycle_count(self.takeover.soft_exit_cycles),
            ),
            re_engage=replace(
                self.re_engage,
                validation_cycles=cycle_count(self.re_engage.validation_cycles),
                grace_cycles=cycle_count(self.re_engage.grace_cycles),
                release_check_cycles=cycle_count(self.re_engage.release_check_cycles),
            ),
            dwell=replace(
                self.dwell,
                min_override_dwell_cycles=cycle_count(
                    self.dwell.min_override_dwell_cycles
                ),
                min_manual_dwell_cycles=cycle_count(
                    self.dwell.min_manual_dwell_cycles
                ),
            ),
            watchdog=replace(
                self.watchdog,
                max_loop_dt_s=per_cycle_value(self.watchdog.max_loop_dt_s),
                loop_overrun_max_cycles=cycle_count(
                    self.watchdog.loop_overrun_max_cycles
                ),
                stale_sim_max_cycles=cycle_count(
                    self.watchdog.stale_sim_max_cycles
                ),
                endstop_max_cycles=cycle_count(self.watchdog.endstop_max_cycles),
                stall_max_cycles=cycle_count(self.watchdog.stall_max_cycles),
                mismatch_max_cycles=cycle_count(self.watchdog.mismatch_max_cycles),
                runaway_angle_rate_deg=per_cycle_value(
                    self.watchdog.runaway_angle_rate_deg
                ),
                runaway_max_cycles=cycle_count(self.watchdog.runaway_max_cycles),
                stuck_fault_max_cycles=cycle_count(
                    self.watchdog.stuck_fault_max_cycles
                ),
            ),
        )

    def summary(self) -> str:
        """One-line summary suitable for terminal output."""
        fault_injection_enabled = self.fault_injection.steering.enabled
        fault_summary = (
            f"{'ON' if fault_injection_enabled else 'OFF'}@{self.fault_injection.steering.trigger_distance_m:.1f}m"
        )  

        return (
            f"Wheel={self.wheel.value} | "
            f"Sim={self.simulator.value} | "
            f"Steering={self.steering_model.value} | "
            f"Takeover={self.takeover_strategy.value} | "
            f"AutoCtrl={self.auto_control_strategy.value} | "
            f"TrgtMode={self.orchestrator.target_mode.value} | "
            f"FaultInj={fault_summary} | "
            f"Warning={'ON' if self.fault_injection.steering.warning_triangle_enabled else 'OFF'}"
        )
