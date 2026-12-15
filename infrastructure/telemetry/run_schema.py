"""Run artefact schema versions and manifest construction."""

from __future__ import annotations

from datetime import datetime

from config.run_profile import RunProfile
from config.system_config import SystemConfig

# Bump these when the metadata contract, run-directory layout, or CSV columns change.
RUN_METADATA_SCHEMA_VERSION = 3
TELEMETRY_SCHEMA_VERSION = 4
EVENTS_SCHEMA_VERSION = 2

# KPI definition version — bump when the set of output keys or their
# computation semantics change so that downstream dashboards can detect
# incompatible kpis.json files.
KPI_SCHEMA_VERSION = 2

RUN_METADATA_FILE = "run_metadata.json"
# Flat attribute layout. Plotters and evaluation scripts read these names, also in archived runs.
PROFILE_FILE = "profile.json"
# The same profile in the grouped layout that ``main.py --profile`` accepts.
RUN_PROFILE_FILE = "run_profile.json"
TELEMETRY_FILE = "telemetry.csv"
EVENTS_FILE = "events.csv"

# The control loop intentionally keeps telemetry/events in RAM and writes
# them once at run rotation or orderly shutdown. Do not reinterpret this
# manifest value as permission to add a periodic or partial flush.
RUN_METADATA_FLUSH_POLICY = "ram_buffer_final_flush"


def build_run_metadata(
    profile: RunProfile,
    created_at: datetime,
    *,
    participant_id: str = "",
    condition: str = "",
) -> dict[str, object]:
    """Return the versioned run metadata manifest for ``profile``.

    ``files`` lists the intended files. The manifest is written first, so it also
    names ``run_profile.json`` if saving that file fails afterwards.
    """
    metadata: dict[str, object] = {
        "run_metadata_schema_version": RUN_METADATA_SCHEMA_VERSION,
        "telemetry_schema_version": TELEMETRY_SCHEMA_VERSION,
        "events_schema_version": EVENTS_SCHEMA_VERSION,
        "created_at": created_at.isoformat(timespec="seconds"),
        "wheel": profile.wheel.value,
        "simulator": profile.simulator.value,
        "target_loop_hz": SystemConfig.LOOP_HZ,
        "flush_policy": RUN_METADATA_FLUSH_POLICY,
        "files": {
            "profile": PROFILE_FILE,
            "run_profile": RUN_PROFILE_FILE,
            "telemetry": TELEMETRY_FILE,
            "events": EVENTS_FILE,
        },
    }
    if participant_id or condition:
        metadata["context"] = {
            "participant_id": participant_id,
            "condition": condition,
        }
    return metadata
