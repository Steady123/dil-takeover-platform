from __future__ import annotations

import warnings

import pytest

from application.profile_validation import validate_profile
from config.run_profile import (
    ReEngageConfig,
    RunProfile,
    StateDwellConfig,
    ThresholdDetectorConfig,
)
from config.run_profile.backends import SteeringTargetMode
from config.run_profile.orchestration_configs import OrchestratorConfig
from config.system_config import SystemConfig


def test_audio_cues_disabled_allows_default_profile() -> None:
    validate_profile(RunProfile())


def test_audio_cues_enabled_with_default_mp3_paths_is_valid() -> None:
    profile = RunProfile()
    profile.audio_cues.enabled = True
    validate_profile(profile)


def test_audio_cues_reject_non_mp3_file_path() -> None:
    profile = RunProfile()
    profile.audio_cues.enabled = True
    profile.audio_cues.indicator.file_path = "indicator.wav"
    with pytest.raises(ValueError, match="audio_cues.indicator.file_path must be an MP3 file"):
        validate_profile(profile)


def test_audio_cues_reject_volume_out_of_range() -> None:
    profile = RunProfile()
    profile.audio_cues.enabled = True
    profile.audio_cues.fault_warning.volume = 1.5
    with pytest.raises(ValueError, match=r"audio_cues.fault_warning.volume must be in \[0.0, 1.0\]"):
        validate_profile(profile)


def test_audio_cues_reject_negative_max_duration() -> None:
    profile = RunProfile()
    profile.audio_cues.enabled = True
    profile.audio_cues.fault_warning.max_duration_s = -0.1
    with pytest.raises(ValueError, match="audio_cues.fault_warning.max_duration_s must be non-negative"):
        validate_profile(profile)


def test_restricted_mode_minimums_scale_with_loop_frequency(monkeypatch) -> None:
    monkeypatch.setattr(SystemConfig, "LOOP_HZ", 200)
    profile = RunProfile(
        orchestrator=OrchestratorConfig(target_mode=SteeringTargetMode.NO_MOVEMENT),
        re_engage=ReEngageConfig(validation_cycles=10, grace_cycles=20),
        takeover=ThresholdDetectorConfig(startup_grace_cycles=50),
        dwell=StateDwellConfig(
            min_override_dwell_cycles=20,
            min_manual_dwell_cycles=20,
        ),
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        validate_profile(profile)

    assert caught == []
    assert profile.re_engage.grace_cycles == 20
