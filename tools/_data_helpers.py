"""Pure-data helpers shared across ``tools/plots/`` and ``tools/analysis/``.

No matplotlib dependency; safe to import in headless / CI contexts that do
not have a display or the ``plotting`` extra installed.
"""
from __future__ import annotations

import csv
from pathlib import Path

from core.enums import MANUAL_STATES, SystemState

# =================================================================
# CSV loading
# =================================================================

def read_csv_rows(path: Path) -> list[dict[str, str]]:
    """Return all CSV rows as dicts, or ``[]`` when the file is missing.

    Shared loader for telemetry/events CSV files: tolerant of a missing
    file or an OS-level read error so offline tooling degrades gracefully
    instead of raising.
    """
    path = Path(path)
    if not path.is_file():
        return []
    try:
        with path.open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    except OSError:
        return []

# =================================================================
# Events
# =================================================================

# States in which the driver steers.
DRIVER_STATES: frozenset[str] = frozenset({state.value for state in MANUAL_STATES})


def align_event_times(
    events: list[dict[str, str]], rows: list[dict[str, str]],
) -> list[dict[str, str]]:
    """Return the events with the ``time`` of the telemetry row of the same frame.

    Recordings with ``events_schema_version`` 1 use a separate clock for
    ``events.csv``, so event times must not be compared with telemetry times.
    Events without a matching row keep their time.
    """
    time_by_frame = {row["frame"]: row["time"] for row in rows if row.get("frame") and row.get("time")}
    return [{**ev, "time": time_by_frame.get(ev.get("frame") or "", ev.get("time", ""))} for ev in events]


def manual_phase_durations(events: list[dict[str, str]]) -> tuple[list[float], int]:
    """Measure how long the driver steered after each takeover.

    A phase starts with a ``takeover_start`` event in a driver state and ends
    with the first ``state_change`` to a state in which the driver does not
    steer, normally ``RE_ENGAGING``. ``takeover_end`` is not used: it only marks
    the end of the detector pulse, one cycle after the start.

    Returns:
        Durations of the finished phases in s, and the number of phases that
        were still running at the end of the recording.
    """
    durations: list[float] = []
    start: float | None = None
    state = ""
    for ev in events:
        kind = ev.get("kind")
        try:
            t = float(ev.get("time") or "")
        except ValueError:
            continue
        if kind == "state_change":
            state = (ev.get("details") or "").split("->")[-1]
            if start is not None and state not in DRIVER_STATES:
                durations.append(t - start)
                start = None
        elif kind == "takeover_start" and start is None and state in DRIVER_STATES:
            start = t
    return durations, int(start is not None)


# =================================================================
# Inactive-state filtering
# =================================================================
#
# Single source of truth for the system states that are considered
# "inactive" for the purposes of plot rendering and KPI aggregation.
# Both states correspond to the simulator not being in a useful run
# condition (waiting for ``INIT_DONE`` or paused), so excluding them
# from analysis avoids polluting metrics with idle bookkeeping frames
# and prevents grey startup bands from dominating the plot timelines.
# State names derive from ``core.enums.SystemState`` so a state rename
# cannot silently desynchronise the offline tooling.
INACTIVE_STATES: frozenset[str] = frozenset(
    {SystemState.INIT.value, SystemState.IDLE.value}
)


def normalize_state_cell(value) -> str:
    """Normalize a telemetry ``state`` cell to its bare state name."""
    return str(value).split(".")[-1]


def filter_active_rows(rows: list[dict]) -> list[dict]:
    """Return only rows whose normalized ``state`` is not inactive."""
    return [
        row for row in rows
        if normalize_state_cell(row.get("state", "")) not in INACTIVE_STATES
    ]


def filter_rows_by_state(
    rows: list[dict], allowed_states,
) -> list[dict]:
    """Return only rows whose normalized ``state`` is in ``allowed_states``."""
    allowed = frozenset(allowed_states)
    return [
        row for row in rows
        if normalize_state_cell(row.get("state", "")) in allowed
    ]


# =================================================================
# Intervention-quality derived signals
# =================================================================

def _to_float(value: str | None) -> float | None:
    """Parse a CSV cell into ``float`` or ``None``."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def compute_ttlc_series(
    rows: list[dict[str, str]],
) -> list[float | None]:
    """Compute Time-To-Lane-Crossing for each row.

    TTLC ≈ remaining_lane_width / |lateral_velocity|

    Lateral velocity is estimated from consecutive lateral deviation samples.
    The sign convention follows CarMaker's ``Car.Road.Path.DevDist`` where
    positive deviation means *left* of the road reference line.  Therefore:
    - positive lateral velocity (drifting left) → use left lane width
    - negative lateral velocity (drifting right) → use right lane width

    Required columns (logged only when lane-width sensors are subscribed):
    ``sim_lane_left_width_m``, ``sim_lane_right_width_m``.  When these
    columns are absent the result will be ``None`` for all rows.

    Returns a list parallel to *rows* with TTLC in seconds or ``None`` when
    the computation is not possible (missing data or zero lateral velocity).
    """
    result: list[float | None] = [None] * len(rows)
    prev_dev: float | None = None
    prev_t: float | None = None

    for i, row in enumerate(rows):
        t = _to_float(row.get("time"))
        dev = _to_float(row.get("sim_lateral_deviation_m"))
        if t is None or dev is None:
            prev_dev = dev
            prev_t = t
            continue

        if prev_dev is not None and prev_t is not None:
            dt = t - prev_t
            if dt > 1e-9:
                lat_vel = (dev - prev_dev) / dt
                if abs(lat_vel) > 1e-6:
                    # Pick the lane boundary the vehicle is approaching.
                    # CarMaker DevDist is +left, so positive lat_vel means
                    # drifting left → approaching left boundary.
                    if lat_vel > 0:
                        lane_w = _to_float(row.get("sim_lane_left_width_m"))
                    else:
                        lane_w = _to_float(row.get("sim_lane_right_width_m"))
                    if lane_w is not None and lane_w > 0:
                        remaining = max(0.0, (lane_w / 2.0) - abs(dev))
                        ttlc = remaining / abs(lat_vel)
                        result[i] = ttlc

        prev_dev = dev
        prev_t = t
    return result


def compute_ttc_series(
    rows: list[dict[str, str]],
) -> list[float | None]:
    """Compute Time-To-Collision for each row.

    TTC = distance_to_lead_object / closing_speed

    Closing speed is estimated from consecutive center-object distance
    samples.  Falls back to left/right object distances when center is
    unavailable.

    Required columns (logged only when object-distance sensors are
    subscribed): ``sim_obj_center_dist_m``, ``sim_obj_left_dist_m``,
    ``sim_obj_right_dist_m``.  When none of these columns are present
    the result will be ``None`` for all rows.

    Returns a list parallel to *rows* with TTC in seconds or ``None``.
    """
    result: list[float | None] = [None] * len(rows)
    prev_dist: float | None = None
    prev_t: float | None = None

    for i, row in enumerate(rows):
        t = _to_float(row.get("time"))
        dist = (
            _to_float(row.get("sim_obj_center_dist_m"))
            or _to_float(row.get("sim_obj_left_dist_m"))
            or _to_float(row.get("sim_obj_right_dist_m"))
        )
        if t is None or dist is None or dist <= 0:
            prev_dist = dist
            prev_t = t
            continue

        if prev_dist is not None and prev_t is not None:
            dt = t - prev_t
            if dt > 1e-9:
                closing_speed = (prev_dist - dist) / dt
                if closing_speed > 1e-3:
                    ttc = dist / closing_speed
                    result[i] = ttc

        prev_dist = dist
        prev_t = t
    return result
