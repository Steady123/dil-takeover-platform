"""JSON loading and dumping helpers for :class:`RunProfile`."""

from __future__ import annotations

import json
from dataclasses import fields, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from config.run_profile.run_profile import RunProfile

# Version of the grouped profile-JSON layout produced by
# :func:`profile_to_dict`. Bump when the layout changes incompatibly
# (mirrors the versioned ``run_metadata.json`` schema). Loaders accept
# files without the field (pre-versioning profiles) and reject files
# written by a newer schema.
PROFILE_SCHEMA_VERSION = 1

# Grouped JSON layout for profile files: maps each JSON path onto a
# ``RunProfile`` attribute (dotted paths reach nested config objects).
# This single spec drives both serialisation (:func:`profile_to_dict`) and
# loading (:func:`_apply_profile_mapping`); adding a config section is a
# one-line change here plus the dataclass field itself. Key order defines
# the JSON output order.
_LAYOUT: dict[str, Any] = {
    "wheel": "wheel",
    "simulator": "simulator",
    "hardware": {"setup": "hardware", "startup_centering": "startup_centering"},
    "orchestrator": "orchestrator",
    "algorithms": {
        "auto_control": {"strategy": "auto_control_strategy", "pid": "pid"},
        "takeover": {"strategy": "takeover_strategy", "threshold": "takeover"},
        "steering_feel": {
            "model": "steering_model",
            "scheduled": "scheduled_steering_feel",
        },
    },
    "transitions": {
        "blending": "blending",
        "re_engage": "re_engage",
        "dwell": "dwell",
        "takeover_vibration": "takeover_vibration",
    },
    "manual_writes": "manual_writes",
    "simulators": {"mock": "mock_sim", "carmaker_adapter": "carmaker_adapter"},
    "fault_injection": {"steering": "fault_injection.steering"},
    "audio_cues": "audio_cues",
    "safety": {"watchdog": "watchdog"},
    "telemetry": {"file": "telemetry_file"},
    "display": {
        "mode": "display_mode",
        "cluster_host": "cluster_host",
        "cluster_port": "cluster_port",
    },
}


def load_profile(path: Path | str) -> RunProfile:
    """Load a JSON profile overlay on top of RunProfile defaults."""
    profile_path = Path(path)

    # "utf-8-sig" reads plain UTF-8 and UTF-8 with a byte-order mark, which
    # Windows PowerShell 5.1 writes for "Out-File -Encoding utf8".
    encodings = ["utf-8-sig", "utf-16"]
    last_error = None

    for encoding in encodings:
        try:
            with profile_path.open(encoding=encoding) as fh:
                data = json.load(fh)
            break
        except (UnicodeDecodeError, UnicodeError) as e:
            last_error = e
            continue
    else:
        raise ValueError(f"{profile_path}: could not decode file with any supported encoding") from last_error

    if not isinstance(data, dict):
        raise ValueError(f"{profile_path}: profile root must be a JSON object")
    return profile_from_mapping(data, source=str(profile_path))


def profile_from_mapping(data: dict[str, Any], source: str = "<profile>") -> RunProfile:
    """Build a :class:`RunProfile` by applying ``data`` to default values."""
    profile = RunProfile()
    _apply_profile_mapping(profile, data, source)
    return profile


def profile_to_dict(profile: RunProfile) -> dict[str, Any]:
    """Return ``profile`` as a JSON-serialisable dictionary."""
    document: dict[str, Any] = {"schema_version": PROFILE_SCHEMA_VERSION}
    document.update(_dump_node(profile, _LAYOUT))
    return document


def _dump_node(profile: RunProfile, layout: dict[str, Any]) -> dict[str, Any]:
    """Render one layer of the grouped layout from ``profile``."""
    node: dict[str, Any] = {}
    for key, spec in layout.items():
        if isinstance(spec, dict):
            node[key] = _dump_node(profile, spec)
        else:
            node[key] = _to_jsonable(_get_attr_path(profile, spec))
    return node


def dump_profile(profile: RunProfile, path: Path | str) -> None:
    """Write ``profile`` as pretty-printed JSON to ``path``."""
    profile_path = Path(path)
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    with profile_path.open("w", encoding="utf-8") as fh:
        json.dump(profile_to_dict(profile), fh, indent=2)
        fh.write("\n")


def dumps_profile(profile: RunProfile) -> str:
    """Return ``profile`` as pretty-printed JSON text."""
    return json.dumps(profile_to_dict(profile), indent=2) + "\n"


def _apply_profile_mapping(profile: RunProfile, data: dict[str, Any], source: str) -> None:
    """Apply grouped profile JSON to ``profile`` in place."""
    data = dict(data)
    if "schema_version" in data:
        version = data.pop("schema_version")
        if not isinstance(version, int) or isinstance(version, bool):
            raise ValueError(f"{source}.schema_version: expected int")
        if version > PROFILE_SCHEMA_VERSION:
            raise ValueError(
                f"{source}.schema_version: profile schema {version} is newer than "
                f"the supported version {PROFILE_SCHEMA_VERSION}"
            )
    _apply_node(profile, data, _LAYOUT, source)


def _apply_node(
    profile: RunProfile,
    data: dict[str, Any],
    layout: dict[str, Any],
    source: str,
) -> None:
    """Apply one layer of grouped JSON against the layout spec."""
    _reject_unknown_keys(data, set(layout), source)
    for key, value in data.items():
        spec = layout[key]
        node_source = f"{source}.{key}"
        if isinstance(spec, dict):
            _apply_node(profile, _expect_object(value, node_source), spec, node_source)
            continue
        parent, attr = _resolve_attr_parent(profile, spec)
        current = getattr(parent, attr)
        if is_dataclass(current) and not isinstance(current, type):
            _apply_mapping(current, _expect_object(value, node_source), node_source)
        else:
            setattr(parent, attr, _coerce_value(current, value, node_source))


def _get_attr_path(profile: RunProfile, path: str) -> Any:
    """Resolve a dotted attribute ``path`` on ``profile``."""
    target: Any = profile
    for part in path.split("."):
        target = getattr(target, part)
    return target


def _resolve_attr_parent(profile: RunProfile, path: str) -> tuple[Any, str]:
    """Return ``(parent_object, attribute_name)`` for a dotted ``path``."""
    parts = path.split(".")
    parent: Any = profile
    for part in parts[:-1]:
        parent = getattr(parent, part)
    return parent, parts[-1]


def _expect_object(value: Any, source: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{source}: expected JSON object")
    return value


def _reject_unknown_keys(data: dict[str, Any], valid_keys: set[str], source: str) -> None:
    for key in data:
        if key not in valid_keys:
            raise ValueError(f"{source}: unknown field '{key}'")


def _apply_mapping(target: object, data: dict[str, Any], source: str) -> None:
    """Apply ``data`` to dataclass ``target`` in place."""
    valid_fields = {field.name for field in fields(target)}
    for key, value in data.items():
        if key not in valid_fields:
            raise ValueError(f"{source}: unknown {type(target).__name__} field '{key}'")
        current = getattr(target, key)
        if is_dataclass(current) and not isinstance(current, type):
            if not isinstance(value, dict):
                raise ValueError(f"{source}.{key}: expected JSON object")
            _apply_mapping(current, value, f"{source}.{key}")
        else:
            setattr(target, key, _coerce_value(current, value, f"{source}.{key}"))


def _coerce_value(current: Any, value: Any, source: str) -> Any:
    """Coerce ``value`` to the runtime type represented by ``current``."""
    if isinstance(current, Enum):
        enum_type = type(current)
        if not isinstance(value, str):
            raise ValueError(f"{source}: expected string enum value for {enum_type.__name__}")
        try:
            return enum_type(value)
        except ValueError as exc:
            allowed = ", ".join(member.value for member in enum_type)
            raise ValueError(f"{source}: unknown {enum_type.__name__} '{value}' (allowed: {allowed})") from exc

    if isinstance(current, bool):
        if not isinstance(value, bool):
            raise ValueError(f"{source}: expected bool")
        return value

    if isinstance(current, int) and not isinstance(current, bool):
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"{source}: expected int")
        return value

    if isinstance(current, float):
        if not isinstance(value, int | float) or isinstance(value, bool):
            raise ValueError(f"{source}: expected number")
        return float(value)

    if isinstance(current, str):
        if not isinstance(value, str):
            raise ValueError(f"{source}: expected string")
        return value

    return value


def _to_jsonable(obj: Any) -> Any:
    """Convert dataclasses, enums and containers into JSON values."""
    if isinstance(obj, Enum):
        return obj.value
    if is_dataclass(obj) and not isinstance(obj, type):
        return {field.name: _to_jsonable(getattr(obj, field.name)) for field in fields(obj)}
    if isinstance(obj, dict):
        return {str(key): _to_jsonable(value) for key, value in obj.items()}
    if isinstance(obj, list | tuple):
        return [_to_jsonable(value) for value in obj]
    return obj
