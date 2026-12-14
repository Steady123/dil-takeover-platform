# KPI Reference

KPIs are computed by `tools/analysis/compute_kpis.py` and written to
`<run_dir>/kpis.json`. This document describes each KPI group, its keys,
formulas, units, and interpretation guidelines.

**Current KPI Schema Version:** 1 (see `infrastructure/telemetry/run_schema.py`)

---

## `autonomy` — Tracking Quality

Computed over `AUTOMATED_DRIVING` frames only.

| Key | Unit | Formula | Interpretation |
|---|---|---|---|
| `samples` | — | Count of AUTO frames | More samples → more statistical confidence. |
| `mean_abs_error_deg` | ° | mean(|target − actual|) | < 2° green, < 4° amber, ≥ 4° red. |
| `max_abs_error_deg` | ° | max(|target − actual|) | Worst-case deviation. |
| `rms_error_deg` | ° | √(mean(error²)) | Standard quality metric. |

---

## `takeover` — Takeover Episodes

Derived from `events.csv` takeover_start / takeover_end pairs.

| Key | Unit | Description |
|---|---|---|
| `starts` | — | Number of takeover-start events. |
| `ends` | — | Number of takeover-end events. |
| `reasons` | dict | Histogram of takeover reason strings. |
| `mean_duration_s` | s | Average takeover episode length. |
| `max_duration_s` | s | Longest takeover episode. |

---

## `re_engage` — Re-Engagement Outcomes

| Key | Unit | Description |
|---|---|---|
| `attempts` | — | Count of re_engage_start events. |
| `successes` | — | Transitions RE_ENGAGING → AUTOMATED_DRIVING. |
| `success_rate` | 0-1 | successes / attempts. |
| `rejections` | dict | Histogram of rejection reasons. |

---

## `manual_feel` — Haptic Quality

Computed during `MANUAL_DRIVING` and `DRIVER_OVERRIDE` states.

| Key | Unit | Description |
|---|---|---|
| `samples` | — | Frames in manual/override states. |
| `mean_abs_torque` | — | Mean |FFB constant force|. |
| `max_abs_torque` | — | Peak |FFB constant force|. |
| `mean_abs_angle_deg` | ° | Mean |wheel angle|. |

---

## `system_health` — Loop Timing

| Key | Unit | Description |
|---|---|---|
| `frames` | — | Total telemetry frames (including INIT/IDLE). |
| `active_frames` | — | Frames after INIT/IDLE filtering. |
| `loop_deadline_misses` | — | Total missed deadlines (from last row). |
| `loop_miss_rate_pct` | % | Cumulative miss percentage. |
| `dt_clamped_frames` | — | Frames where dt was clamped. |
| `safety_faults` | — | Count of safety_fault events. |

---

## `fault_response` — Reaction Times & Peak Metrics

Computed when a `fault_injection_start` event is present. Scans the
telemetry window from fault onset to end-of-data.

| Key | Unit | Description |
|---|---|---|
| `fault_detected` | bool | Whether a fault event was found. |
| `fault_mode` | str | Fault injection mode (e.g. `ANGLE_OFFSET`, `DRIVER_OVERRIDE`). |
| `trigger_distance_m` | m | Distance at which fault was triggered. |
| `target_delta_deg` | ° | Configured angle delta. |
| `reaction_time_onset_to_input_s` | s | Fault start → first driver input. |
| `reaction_time_onset_to_takeover_s` | s | Fault start → takeover flag. |
| `reaction_time_warning_to_input_s` | s | Warning → first driver input. |
| `reaction_time_warning_to_takeover_s` | s | Warning → takeover flag. |
| `peak_angle_error_deg` | ° | Max |target − actual| in fault window. |
| `peak_lateral_accel_m_s2` | m/s² | Max |ay| in fault window. |
| `peak_wheel_jerk_deg_s3` | °/s³ | Max |wheel jerk| in fault window. |
| `torque_estimate_peak` | — | Max |wheel torque estimate|. |
| `peak_lateral_deviation_m` | m | Max |lateral deviation|. |
| `peak_steering_torque_nm` | Nm | Max |VC.Steer.Trq|. |
| `peak_longitudinal_accel_m_s2` | m/s² | Max |Car.ax|. |
| `longitudinal_jerk_m_s3` | m/s³ | Max |d(ax)/dt|. |
| `smoothness_score` | 0-1 | Composite penalty (0 = perfect, 1 = worst). |
| `recovery_time_s` | s | Takeover → angle error < 2°. |
| `takeover_reason` | str | Reason from the takeover event. |

### Smoothness Score Formula

```
score = 0.3 × norm_ay + 0.2 × norm_ax + 0.3 × norm_lat + 0.2 × norm_jerk
```

Where each `norm_X = min(peak_X / reference_X, 1.0)`:
- `reference_ay` = 10 m/s² (≈ 1 g)
- `reference_ax` = 10 m/s²
- `reference_lat` = 2 m (half lane width)
- `reference_jerk` = 50 m/s³

---

## `intervention` — Intervention Quality

Dedicated safety-critical KPIs for the fault-to-recovery window.
Only populated when a fault injection is detected.

| Key | Unit | Description |
|---|---|---|
| `fault_detected` | bool | Whether a fault event was found. |
| `window_frames` | — | Frames in the intervention window. |
| `max_lateral_deviation_m` | m | Peak |lateral deviation| during intervention. |
| `min_ttlc_s` | s | Minimum Time-To-Lane-Crossing. |
| `min_ttc_s` | s | Minimum Time-To-Collision. |
| `max_abs_ax_m_s2` | m/s² | Peak |longitudinal accel| during intervention. |
| `peak_driver_torque_nm` | Nm | Peak |steering torque| during intervention. |
| `driver_torque_reaction_time_s` | s | Fault onset → first corrective torque (> 0.5 Nm). |

### TTLC Computation

```
lateral_velocity = Δ(lateral_deviation) / Δt
remaining_lane = (lane_width / 2) − |deviation|
TTLC = remaining_lane / |lateral_velocity|
```

Uses the lane boundary the vehicle is drifting toward (left lane width
if deviation is increasing, right if decreasing).  CarMaker's
``Car.Road.Path.DevDist`` convention is ``+left``.

### TTC Computation

```
closing_speed = Δ(object_distance) / Δt   (positive = approaching)
TTC = object_distance / closing_speed
```

Uses center object sensor (`obj_center_dist_m`), falling back to
left/right sensors when center is unavailable.

### Recommended Thresholds

| Metric | Green | Amber | Red |
|---|---|---|---|
| Max lateral deviation | < 0.75 m | < 1.5 m | ≥ 1.5 m |
| Min TTLC | > 3.0 s | > 1.5 s | ≤ 1.5 s |
| Min TTC | > 4.0 s | > 2.0 s | ≤ 2.0 s |
| Max |ax| | < 3.0 m/s² | < 5.0 m/s² | ≥ 5.0 m/s² |
| Peak driver torque | < 4.0 Nm | < 8.0 Nm | ≥ 8.0 Nm |
