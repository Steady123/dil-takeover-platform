"""Run-profile validation for the application builder."""

from __future__ import annotations

import math
import warnings

from config.hardware_config import HardwareConfig
from config.run_profile import RunProfile, SteeringFaultInjectionMode
from config.run_profile.audio_cues_config import AudioCueSignalConfig
from config.run_profile.backends import SteeringTargetMode
from config.system_config import SystemConfig

# Recommended minima for restricted SteeringTargetMode operation. These are
# warning thresholds, not hard limits.
_RESTRICTED_MODES = (SteeringTargetMode.NO_MOVEMENT, SteeringTargetMode.MINOR_MOVEMENT)
_MIN_GRACE_CYCLES_RESTRICTED = 20
_MIN_VALIDATION_CYCLES_RESTRICTED = 10
_MIN_STARTUP_GRACE_CYCLES_RESTRICTED = 50
_MIN_OVERRIDE_DWELL_RESTRICTED = 20
_MIN_MANUAL_DWELL_RESTRICTED = 20


def validate_profile(profile: RunProfile) -> None:
    """Validate setup selectors and warn for unsafe settings."""
    profile = profile.scaled_for_loop_hz(SystemConfig.LOOP_HZ)
    _validate_hardware_setup(profile)
    _validate_carmaker_adapter(profile)
    _validate_blending(profile)
    _validate_startup_centering(profile)
    _validate_takeover_vs_watchdog(profile)
    _validate_watchdog_self_consistency(profile)
    _validate_restricted_mode(profile)
    _validate_steering_fault_injection(profile)
    _validate_audio_cues(profile)


def _validate_hardware_setup(profile: RunProfile) -> None:
    HardwareConfig.resolve_pedal_setup(profile.hardware.value)


def _validate_carmaker_adapter(profile: RunProfile) -> None:
    cfg = profile.carmaker_adapter
    if cfg.auto_start_delay_s < 0.0:
        raise ValueError("CarMakerAdapterConfig.auto_start_delay_s must be non-negative")


def _validate_blending(profile: RunProfile) -> None:
    """Reject negative auto-entry ramp parameters (deg/s and s)."""
    cfg = profile.blending
    if cfg.auto_entry_setpoint_max_rate_deg_s < 0.0:
        raise ValueError(
            "BlendingConfig.auto_entry_setpoint_max_rate_deg_s must be non-negative (0.0 disables the ramp)"
        )
    if cfg.auto_entry_setpoint_min_ramp_time_s < 0.0:
        raise ValueError("BlendingConfig.auto_entry_setpoint_min_ramp_time_s must be non-negative")


# Warning thresholds for the startup centering (not hard limits).
_CENTERING_TORQUE_WARN_FRACTION = 0.25
_CENTERING_RATE_WARN_DEG_S = 30.0


def _validate_startup_centering(profile: RunProfile) -> None:
    """Reject impossible and warn about aggressive startup-centering values."""
    cfg = profile.startup_centering
    if not cfg.enabled:
        return

    positive_fields = (
        "tolerance_deg",
        "max_rate_deg_s",
        "max_torque",
        "max_tracking_error_s",
        "settle_velocity_deg_s",
        "settle_time_s",
        "settle_timeout_s",
    )
    for name in positive_fields:
        value = getattr(cfg, name)
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError(f"StartupCenteringConfig.{name} must be positive, got {value}")

    for name in ("target_deg", "max_tracking_error_deg"):
        if not math.isfinite(getattr(cfg, name)):
            raise ValueError(f"StartupCenteringConfig.{name} must be finite")
    half_range_deg = HardwareConfig.MAX_WHEEL_ROTATION_DEG / 2.0
    if abs(cfg.target_deg) + cfg.tolerance_deg >= half_range_deg:
        raise ValueError(
            f"StartupCenteringConfig.target_deg={cfg.target_deg} with tolerance_deg="
            f"{cfg.tolerance_deg} reaches the wheel end stop at +-{half_range_deg} deg"
        )

    torque_limit = HardwareConfig.MAX_SAFE_TORQUE_COMMAND
    if cfg.max_torque > torque_limit:
        raise ValueError(
            f"StartupCenteringConfig.max_torque={cfg.max_torque} exceeds "
            f"HardwareConfig.MAX_SAFE_TORQUE_COMMAND={torque_limit}"
        )
    if cfg.max_tracking_error_deg <= cfg.tolerance_deg:
        raise ValueError(
            f"StartupCenteringConfig.max_tracking_error_deg={cfg.max_tracking_error_deg} must be "
            f"larger than tolerance_deg={cfg.tolerance_deg}"
        )

    if cfg.max_torque > _CENTERING_TORQUE_WARN_FRACTION * torque_limit:
        warnings.warn(
            f"StartupCenteringConfig.max_torque={cfg.max_torque} is above "
            f"{_CENTERING_TORQUE_WARN_FRACTION:.0%} of the hardware limit; the driver may not be "
            "able to hold the wheel against the centering routine.",
            stacklevel=2,
        )
    if cfg.max_rate_deg_s > _CENTERING_RATE_WARN_DEG_S:
        warnings.warn(
            f"StartupCenteringConfig.max_rate_deg_s={cfg.max_rate_deg_s} is above "
            f"{_CENTERING_RATE_WARN_DEG_S} deg/s; the centering is meant to be slow.",
            stacklevel=2,
        )


def _validate_takeover_vs_watchdog(profile: RunProfile) -> None:
    """Warn when takeover thresholds are looser than watchdog thresholds."""
    t = profile.takeover
    w = profile.watchdog

    if t.max_vel_error_deg_s > w.mismatch_velocity_threshold and t.torque_hard_threshold == 0.0:
        warnings.warn(
            f"ThresholdDetectorConfig.max_vel_error_deg_s={t.max_vel_error_deg_s} "
            f"is larger than WatchdogConfig.mismatch_velocity_threshold="
            f"{w.mismatch_velocity_threshold} while "
            "ThresholdDetectorConfig.torque_hard_threshold is 0.0 "
            "(TORQUE_OVERRIDE channel disabled). C1 "
            "(TORQUE_DIRECTION_MISMATCH) can then fire before the takeover "
            "detector latches DYN_RESISTANCE, causing driver intervention to "
            "be reported as a safety fault.",
            UserWarning,
            stacklevel=3,
        )

    if w.runaway_angle_rate_deg > 0.0:
        min_c2_cycles = math.ceil(t.max_angle_error_abs_deg / w.runaway_angle_rate_deg) + t.hard_enter_cycles
        if w.runaway_max_cycles <= min_c2_cycles:
            warnings.warn(
                f"WatchdogConfig.runaway_max_cycles={w.runaway_max_cycles} is not "
                f"greater than ceil(max_angle_error_abs_deg / runaway_angle_rate_deg) "
                f"+ hard_enter_cycles = ceil({t.max_angle_error_abs_deg} / "
                f"{w.runaway_angle_rate_deg}) + {t.hard_enter_cycles} = "
                f"{min_c2_cycles}. C2 (RUNAWAY_ANGLE) may fire before ABS_ANGLE "
                "latches takeover_detected, causing driver intervention to be "
                "reported as a safety fault.",
                UserWarning,
                stacklevel=3,
            )


def _validate_watchdog_self_consistency(profile: RunProfile) -> None:
    w = profile.watchdog
    max_safe = HardwareConfig.MAX_SAFE_TORQUE_COMMAND
    half_range = HardwareConfig.MAX_WHEEL_ROTATION_DEG / 2.0

    if w.stall_torque_threshold > max_safe:
        warnings.warn(
            f"WatchdogConfig.stall_torque_threshold={w.stall_torque_threshold} is "
            f"greater than HardwareConfig.MAX_SAFE_TORQUE_COMMAND={max_safe}. "
            "B3 (TORQUE_VS_STALL, anti-pinch) can therefore never fire before B1 "
            "(TORQUE_EXCEEDED) preempts it, defeating the anti-pinch protection.",
            UserWarning,
            stacklevel=3,
        )

    if w.mismatch_torque_threshold > max_safe:
        warnings.warn(
            f"WatchdogConfig.mismatch_torque_threshold={w.mismatch_torque_threshold} "
            f"is greater than HardwareConfig.MAX_SAFE_TORQUE_COMMAND={max_safe}. "
            "C1 (TORQUE_DIRECTION_MISMATCH) can therefore never fire before B1 "
            "(TORQUE_EXCEEDED) preempts it.",
            UserWarning,
            stacklevel=3,
        )

    if w.endstop_buffer_deg >= half_range:
        warnings.warn(
            f"WatchdogConfig.endstop_buffer_deg={w.endstop_buffer_deg} is greater "
            f"than or equal to half the wheel range ({half_range} deg). B2 "
            "(TORQUE_AT_ENDSTOP) would then fire at any non-zero angle including "
            "the centre, producing spurious faults.",
            UserWarning,
            stacklevel=3,
        )

    if w.runaway_angle_rate_deg <= 0.0:
        warnings.warn(
            f"WatchdogConfig.runaway_angle_rate_deg={w.runaway_angle_rate_deg} "
            "is non-positive. C2 (RUNAWAY_ANGLE) would fire on every cycle.",
            UserWarning,
            stacklevel=3,
        )


def _validate_restricted_mode(profile: RunProfile) -> None:
    target_mode = profile.orchestrator.target_mode
    if target_mode not in _RESTRICTED_MODES:
        return

    mode_name = target_mode.value

    min_grace_cycles = SystemConfig.scale_cycle_count(
        _MIN_GRACE_CYCLES_RESTRICTED
    )
    if profile.re_engage.grace_cycles < min_grace_cycles:
        warnings.warn(
            f"SteeringTargetMode={mode_name}: ReEngageConfig.grace_cycles="
            f"{profile.re_engage.grace_cycles} is below the recommended minimum of "
            f"{_format_cycles(min_grace_cycles)}. The PID may not "
            "have converged when the take-over channels become active.",
            UserWarning,
            stacklevel=3,
        )

    min_validation_cycles = SystemConfig.scale_cycle_count(
        _MIN_VALIDATION_CYCLES_RESTRICTED
    )
    if profile.re_engage.validation_cycles < min_validation_cycles:
        warnings.warn(
            f"SteeringTargetMode={mode_name}: ReEngageConfig.validation_cycles="
            f"{profile.re_engage.validation_cycles} is below the recommended minimum "
            f"of {_format_cycles(min_validation_cycles)}.",
            UserWarning,
            stacklevel=3,
        )

    min_startup_grace_cycles = SystemConfig.scale_cycle_count(
        _MIN_STARTUP_GRACE_CYCLES_RESTRICTED
    )
    if profile.takeover.startup_grace_cycles < min_startup_grace_cycles:
        warnings.warn(
            f"SteeringTargetMode={mode_name}: ThresholdDetectorConfig.startup_grace_cycles="
            f"{profile.takeover.startup_grace_cycles} is below the recommended minimum "
            f"of {_format_cycles(min_startup_grace_cycles)}. Spurious HARD "
            "takeovers right after entering AUTOMATED_DRIVING are possible.",
            UserWarning,
            stacklevel=3,
        )

    min_override_dwell_cycles = SystemConfig.scale_cycle_count(
        _MIN_OVERRIDE_DWELL_RESTRICTED
    )
    if profile.dwell.min_override_dwell_cycles < min_override_dwell_cycles:
        warnings.warn(
            f"SteeringTargetMode={mode_name}: StateDwellConfig.min_override_dwell_cycles="
            f"{profile.dwell.min_override_dwell_cycles} is below the recommended minimum "
            f"of {_format_cycles(min_override_dwell_cycles)}. Mode flutter between "
            "DRIVER_OVERRIDE and MANUAL_DRIVING is possible when the driver crosses the "
            "take-over thresholds repeatedly.",
            UserWarning,
            stacklevel=3,
        )

    min_manual_dwell_cycles = SystemConfig.scale_cycle_count(
        _MIN_MANUAL_DWELL_RESTRICTED
    )
    if profile.dwell.min_manual_dwell_cycles < min_manual_dwell_cycles:
        warnings.warn(
            f"SteeringTargetMode={mode_name}: StateDwellConfig.min_manual_dwell_cycles="
            f"{profile.dwell.min_manual_dwell_cycles} is below the recommended minimum "
            f"of {_format_cycles(min_manual_dwell_cycles)}. Rapid TOGGLE_AUTOPILOT "
            "presses can trigger immediate re-engage attempts.",
            UserWarning,
            stacklevel=3,
        )


def _validate_steering_fault_injection(profile: RunProfile) -> None:
    cfg = profile.fault_injection.steering
    try:
        mode = SteeringFaultInjectionMode.coerce(cfg.mode)
    except ValueError as exc:
        raise ValueError(
            "SteeringFaultInjectionConfig.mode must be ANGLE_OFFSET, "
            "DRIVER_OVERRIDE or ALERT_ONLY"
        ) from exc

    if cfg.trigger_distance_m < 0.0:
        raise ValueError("SteeringFaultInjectionConfig.trigger_distance_m must be non-negative")
    if not math.isfinite(cfg.warn_delay_s) or cfg.warn_delay_s < 0.0:
        raise ValueError("SteeringFaultInjectionConfig.warn_delay_s must be finite and non-negative")

    _validate_seat_relay_vibration(cfg)

    if mode != SteeringFaultInjectionMode.ANGLE_OFFSET:
        return

    if cfg.ramp_time_s < 0.0:
        raise ValueError("SteeringFaultInjectionConfig.ramp_time_s must be non-negative")
    if cfg.max_abs_delta_deg <= 0.0:
        raise ValueError("SteeringFaultInjectionConfig.max_abs_delta_deg must be positive")
    if cfg.max_abs_delta_deg > 90.0:
        raise ValueError("SteeringFaultInjectionConfig.max_abs_delta_deg must not exceed 90 deg")
    if cfg.enabled and cfg.ramp_time_s <= 0.0 and cfg.target_delta_deg != 0.0:
        raise ValueError("Enabled steering fault injection requires ramp_time_s > 0 for smooth transitions")

def _validate_seat_relay_vibration(cfg) -> None:  # noqa: ANN001
    srv = cfg.seat_relay_vibration
    if not srv.enabled:
        return

    if not srv.port:
        raise ValueError("seat_relay_vibration.port must be a non-empty string")
    if srv.baudrate <= 0:
        raise ValueError("seat_relay_vibration.baudrate must be positive")
    if srv.timeout_s <= 0.0:
        raise ValueError("seat_relay_vibration.timeout_s must be positive")
    if not srv.channels:
        raise ValueError("seat_relay_vibration.channels must contain at least one channel")
    for ch in srv.channels:
        if ch < 1 or ch > 4:
            raise ValueError(f"seat_relay_vibration.channels: {ch} is not in range 1..4")
    if srv.pulse_duration_s <= 0.0:
        raise ValueError("seat_relay_vibration.pulse_duration_s must be positive")
    if srv.alert_delay_s < 0.0:
        raise ValueError("seat_relay_vibration.alert_delay_s must be non-negative")


def _validate_audio_cues(profile: RunProfile) -> None:
    cfg = profile.audio_cues
    if not cfg.enabled:
        return

    if cfg.sample_rate_hz < 8_000:
        raise ValueError("audio_cues.sample_rate_hz must be >= 8000")
    if not (0.0 <= cfg.master_volume <= 1.0):
        raise ValueError("audio_cues.master_volume must be in [0.0, 1.0]")
    if cfg.indicator_period_s <= 0.0:
        raise ValueError("audio_cues.indicator_period_s must be positive")

    _validate_audio_signal(cfg.indicator, "audio_cues.indicator")
    _validate_audio_signal(cfg.fault_warning, "audio_cues.fault_warning")


def _validate_audio_signal(signal_cfg: AudioCueSignalConfig, path: str) -> None:
    if not signal_cfg.enabled:
        return

    if not (0.0 <= signal_cfg.volume <= 1.0):
        raise ValueError(f"{path}.volume must be in [0.0, 1.0]")
    if signal_cfg.cooldown_s < 0.0:
        raise ValueError(f"{path}.cooldown_s must be non-negative")
    if signal_cfg.max_duration_s < 0.0:
        raise ValueError(f"{path}.max_duration_s must be non-negative")

    if signal_cfg.file_path and not signal_cfg.file_path.lower().endswith(".mp3"):
        raise ValueError(f"{path}.file_path must be an MP3 file")


def _format_cycles(cycles: int) -> str:
    duration_ms = cycles * 1000.0 / SystemConfig.LOOP_HZ
    return f"{cycles} ({duration_ms:g} ms @ {SystemConfig.LOOP_HZ} Hz)"
