from __future__ import annotations

from pathlib import Path

from config.run_profile.audio_cues_config import AudioCuesConfig, AudioCueSignalConfig
from infrastructure.audio.audio_cue_controller import AudioCueController


class _FakeBackend:
    def __init__(self) -> None:
        self.files: dict[str, str] = {}
        self.played: list[str] = []
        self.max_durations_s: list[float] = []

    def preload(self, key: str, file_path: str) -> None:
        self.files[key] = file_path

    def play(self, key: str, volume: float, *, max_duration_s: float = 0.0) -> None:
        self.played.append(key)
        self.max_durations_s.append(max_duration_s)

    def shutdown(self) -> None:
        return None


def _make_config() -> AudioCuesConfig:
    return AudioCuesConfig(
        enabled=True,
        indicator_period_s=0.5,
        indicator=AudioCueSignalConfig(
            enabled=True,
            cooldown_s=0.0,
        ),
        fault_warning=AudioCueSignalConfig(
            enabled=True,
            cooldown_s=0.5,
        ),
    )


def test_indicator_is_cadence_gated(monkeypatch) -> None:
    fake = _FakeBackend()
    monkeypatch.setattr(
        "infrastructure.audio.audio_cue_controller.PygameMixerBackend",
        lambda sample_rate_hz: fake,
    )
    ctrl = AudioCueController(_make_config())
    ctrl.connect()

    for _ in range(10):
        ctrl.update(indicator_left=1, indicator_right=0, fault_active=False, dt=0.01)
    assert fake.played == ["indicator"]

    for _ in range(50):
        ctrl.update(indicator_left=1, indicator_right=0, fault_active=False, dt=0.01)
    assert fake.played == ["indicator", "indicator"]


def test_fault_warning_triggers_once_on_rising_edge(monkeypatch) -> None:
    fake = _FakeBackend()
    monkeypatch.setattr(
        "infrastructure.audio.audio_cue_controller.PygameMixerBackend",
        lambda sample_rate_hz: fake,
    )
    cfg = _make_config()
    cfg.indicator.enabled = False
    ctrl = AudioCueController(cfg)
    ctrl.connect()

    ctrl.update(indicator_left=0, indicator_right=0, fault_active=False, dt=0.01)
    ctrl.update(indicator_left=0, indicator_right=0, fault_active=True, dt=0.01)
    ctrl.update(indicator_left=0, indicator_right=0, fault_active=True, dt=0.01)
    assert fake.played == ["fault_warning"]


def test_default_bundled_mp3_files_are_preloaded(monkeypatch) -> None:
    fake = _FakeBackend()
    monkeypatch.setattr(
        "infrastructure.audio.audio_cue_controller.PygameMixerBackend",
        lambda sample_rate_hz: fake,
    )
    ctrl = AudioCueController(_make_config())
    ctrl.connect()

    assert sorted(fake.files) == ["fault_warning", "indicator"]
    assert Path(fake.files["indicator"]).name == "indicator_tick.mp3"
    assert Path(fake.files["fault_warning"]).name == "fault_warning.mp3"
    assert all(Path(file_path).is_file() for file_path in fake.files.values())


def test_fault_warning_cooldown_blocks_fast_retrigger(monkeypatch) -> None:
    fake = _FakeBackend()
    monkeypatch.setattr(
        "infrastructure.audio.audio_cue_controller.PygameMixerBackend",
        lambda sample_rate_hz: fake,
    )
    cfg = _make_config()
    cfg.indicator.enabled = False
    cfg.fault_warning.cooldown_s = 1.0
    ctrl = AudioCueController(cfg)
    ctrl.connect()

    ctrl.update(indicator_left=0, indicator_right=0, fault_active=True, dt=0.1)
    ctrl.update(indicator_left=0, indicator_right=0, fault_active=False, dt=0.1)
    ctrl.update(indicator_left=0, indicator_right=0, fault_active=True, dt=0.1)
    assert fake.played == ["fault_warning"]

    for _ in range(10):
        ctrl.update(indicator_left=0, indicator_right=0, fault_active=False, dt=0.1)
    ctrl.update(indicator_left=0, indicator_right=0, fault_active=True, dt=0.1)
    assert fake.played == ["fault_warning", "fault_warning"]


def test_fault_warning_forwards_max_duration(monkeypatch) -> None:
    fake = _FakeBackend()
    monkeypatch.setattr(
        "infrastructure.audio.audio_cue_controller.PygameMixerBackend",
        lambda sample_rate_hz: fake,
    )
    cfg = _make_config()
    cfg.indicator.enabled = False
    cfg.fault_warning.max_duration_s = 2.5
    ctrl = AudioCueController(cfg)
    ctrl.connect()

    ctrl.update(indicator_left=0, indicator_right=0, fault_active=True, dt=0.01)

    assert fake.played == ["fault_warning"]
    assert fake.max_durations_s == [2.5]
