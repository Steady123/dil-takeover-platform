"""Consistency of the warn / no-warn study profile pairs."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

import pytest

from config.run_profile import load_profile

STUDY_DIR = Path(__file__).resolve().parents[2] / "studies" / "Kubacki"
WARNING_FIELDS = {
    "audio_cues.fault_warning.enabled",
    "fault_injection.steering.warning_triangle_enabled",
    "fault_injection.steering.warning_triangle_max_duration_s",
}


def _flatten(value: object, prefix: str = "") -> dict[str, object]:
    if not isinstance(value, dict):
        return {prefix: value}
    flat: dict[str, object] = {}
    for key, item in value.items():
        flat.update(_flatten(item, f"{prefix}.{key}" if prefix else key))
    return flat


@pytest.mark.parametrize("name", sorted(path.name for path in (STUDY_DIR / "warn").glob("*.json")))
def test_warn_and_control_profiles_differ_only_in_warning_activation(name: str) -> None:
    warn = _flatten(asdict(load_profile(STUDY_DIR / "warn" / name)))
    control = _flatten(asdict(load_profile(STUDY_DIR / "no_warn" / name)))

    differing = {key for key in warn.keys() | control.keys() if warn.get(key) != control.get(key)}

    assert differing == WARNING_FIELDS
