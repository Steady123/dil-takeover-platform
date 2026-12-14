from __future__ import annotations

import sys
from types import SimpleNamespace

from infrastructure.audio.backends import PygameMixerBackend
from infrastructure.audio.cues import AudioCueAsset


class _FakeSound:
    def __init__(self) -> None:
        self.volume: float | None = None
        self.play_maxtimes: list[int] = []

    def set_volume(self, volume: float) -> None:
        self.volume = volume

    def play(self, *, maxtime: int = 0) -> None:
        self.play_maxtimes.append(maxtime)


class _FakeMixer:
    def __init__(self, sound: _FakeSound) -> None:
        self.sound = sound

    def init(self, **kwargs) -> None:  # noqa: ANN003
        return None

    def Sound(self, file_path: str) -> _FakeSound:  # noqa: N802
        return self.sound

    def quit(self) -> None:
        return None


def test_pygame_backend_uses_timed_playback(monkeypatch) -> None:
    sound = _FakeSound()
    fake_pygame = SimpleNamespace(mixer=_FakeMixer(sound))
    monkeypatch.setitem(sys.modules, "pygame", fake_pygame)
    backend = PygameMixerBackend(sample_rate_hz=48_000)

    backend.play("fault_warning", AudioCueAsset(file_path="fault_warning.mp3"), 0.7, max_duration_s=1.25)

    assert sound.volume == 0.7
    assert sound.play_maxtimes == [1250]
