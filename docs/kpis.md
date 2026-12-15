# KPI reference

`tools/analysis/compute_kpis.py` computes key figures (KPIs) of one run from
`telemetry.csv` and `events.csv` and writes them to `kpis.json`:

```bash
python -m tools.analysis.compute_kpis runs/<run-dir>/
```

The input columns and events are described in
[`telemetry_columns.md`](telemetry_columns.md). `null` in `kpis.json` means that
the value could not be computed, for example because no such event occurred.

## 1. Read this before you use the numbers

1. **Signals must exist.** With the mock simulator, lateral deviation, vehicle
   accelerations and steering torque are constant 0. KPIs based on them are 0
   or `null` and say nothing.
2. **Events are matched by `frame`.** The tool gives each event the `time` of the
   telemetry row with the same `frame`. Do the same in your own scripts: in
   recordings with `events_schema_version` 1, the two files have different clocks
   (see [`telemetry_columns.md`](telemetry_columns.md)). A `kpis.json` with
   `kpi_schema_version` 1 was computed without this step. Compute it again.
   Up to version 2, `peak_heading_error_rad` also covered the time after the
   fault. Compute these files again before you compare them with newer ones.
3. **One fault per run.** Only the first injected fault, the first warning and
   the first takeover after the fault are evaluated.
4. **`angle error`** always means
   `abs(sim_effective_target_angle - real_wheel_angle)`. The target includes the
   offset of an injected fault. In the manual states the platform writes the
   wheel angle (default setting) to the CarMaker quantity from which it reads
   the target, so a small error after a takeover does not prove good steering.

## 2. Structure of kpis.json

| Key | Content | Rows or events used |
|---|---|---|
| `kpi_schema_version` | Version of the KPI definitions | - |
| `source` | `run_dir`, `telemetry_rows`, `event_rows` | - |
| `autonomy` | Tracking quality of the controller | Rows in `AUTOMATED_DRIVING` |
| `takeover` | Takeover events | `takeover_start`, `takeover_end`, `state_change` events |
| `re_engage` | Return to automated driving | `re_engage_start` events and all rows |
| `manual_feel` | Force feedback while the driver steers | Rows in `MANUAL_DRIVING` and `DRIVER_OVERRIDE` |
| `system_health` | Loop timing and faults | All rows, `safety_fault` events |
| `fault_response` | Reaction to an injected fault | Fault start to fault end, see section 4 |
| `intervention` | Quality of the intervention | Fault start to recovery, see section 5 |

## 3. General groups

### autonomy

| Key | Unit | Definition |
|---|---|---|
| `samples` | - | Number of rows used |
| `mean_abs_error_deg` | deg | Mean angle error |
| `max_abs_error_deg` | deg | Largest angle error |
| `rms_error_deg` | deg | `sqrt(mean(angle error^2))` |

### takeover

| Key | Unit | Definition |
|---|---|---|
| `starts`, `ends` | - | Number of `takeover_start` and `takeover_end` events |
| `reasons` | - | Number of takeovers per reason |
| `unfinished` | - | Takeovers after which the recording ended before the driver handed back |
| `mean_duration_s`, `max_duration_s` | s | Time from the takeover until the driver hands back, see below |

The duration starts with `takeover_start` and ends when the system leaves
`DRIVER_OVERRIDE` and `MANUAL_DRIVING`, normally with `RE_ENGAGING`. Unfinished
takeovers are not part of the mean and the maximum. If no driver handed back in a
run, both values are `null`. The event `takeover_end` is not used, because it only
marks the end of the detector pulse, one control cycle after the start. Switching
the automation off with the wheel button does not count as a takeover.

### re_engage

| Key | Unit | Definition |
|---|---|---|
| `attempts` | - | Number of `re_engage_start` events |
| `successes` | - | Number of changes from `RE_ENGAGING` to `AUTOMATED_DRIVING` |
| `success_rate` | 0-1 | `successes / attempts` |
| `rejections` | - | Number of rejections per reason |

`rejections` counts changes of the column `re_engage_rejection`. Two rejections
in a row for the same reason count once, while `events.csv` can contain both. A
request that is refused in `MANUAL_DRIVING` is a rejection but not an attempt.

### manual_feel

| Key | Unit | Definition |
|---|---|---|
| `samples` | - | Number of rows used |
| `mean_abs_torque` | counts | Mean of `abs(ffb_constant_force)` |
| `max_abs_torque` | counts | Maximum of `abs(ffb_constant_force)` |
| `mean_abs_angle_deg` | deg | Mean of `abs(real_wheel_angle)` |

These values describe the commanded motor torque in device counts, not the
torque of the driver.

### system_health

| Key | Unit | Definition |
|---|---|---|
| `frames` | - | Rows in `telemetry.csv` |
| `active_frames` | - | Rows outside `INIT` and `IDLE`. Equal to `frames`, because the platform does not record these states. |
| `loop_deadline_misses` | - | `loop_deadline_misses` in the last row |
| `loop_miss_rate_pct` | % | `loop_miss_rate_pct` in the last row |
| `dt_clamped_frames` | - | Rows with `dt_clamped = 1` |
| `safety_faults` | - | Number of `safety_fault` events |

The two loop counters run since the start of `main.py`. They include earlier run
directories of the same session and cycles that are not recorded.

## 4. fault_response: from the fault to the takeover

Only filled if the run contains a `fault_injection_start` event. Otherwise the
group is `{"fault_detected": false}`. All three fault modes (`ANGLE_OFFSET`,
`DRIVER_OVERRIDE`, `ALERT_ONLY`) create this event.

### Window

| Values | Window |
|---|---|
| Peaks, `smoothness_score`, `min_tlc_s` | Fault start to `fault_injection_end` or recovery, whichever comes first. If neither occurs: to end of file |
| First driver input, recovery | Fault start to end of file |
| `baseline_*` | The 5 s before the fault start |

An injected fault ends when the state leaves `AUTOMATED_DRIVING`, that is, at the
takeover. The peaks therefore cover the phase **before** the driver corrects.
The heading error of the evasive manoeuvre after the takeover is not part of
`peak_heading_error_rad`. Use the `intervention` group for the correction; it
has no key for the heading error.

In the mode `DRIVER_OVERRIDE` the fault itself triggers the takeover and lasts
one cycle. The `*_to_takeover_s` keys are `null`, because this takeover is not a
reaction of the driver. The peaks cover one or two rows and are not meaningful.

### Keys

| Key | Unit | Definition |
|---|---|---|
| `fault_detected` | bool | A fault start was found |
| `fault_mode` | - | Mode of the fault |
| `trigger_distance_m` | m | Configured trigger distance |
| `target_delta_deg` | deg | Configured target offset |
| `takeover_reason` | - | Reason of the first takeover after the fault start, or in the same cycle |
| `reaction_time_onset_to_takeover_s` | s | Fault start to `takeover_start` |
| `reaction_time_warning_to_takeover_s` | s | `fault_warning_shown` to `takeover_start` |
| `reaction_time_onset_to_input_s` | s | Fault start to first driver input |
| `reaction_time_warning_to_input_s` | s | `fault_warning_shown` to first driver input |
| `recovery_time_s` | s | `takeover_start` to the first row after the takeover with an angle error below 2 deg |
| `peak_angle_error_deg` | deg | Largest angle error |
| `peak_lateral_accel_m_s2` | m/s^2 | Maximum of `abs(sim_vehicle_ay)` |
| `peak_wheel_jerk_deg_s3` | deg/s^3 | Maximum of `abs(real_wheel_jerk)` |
| `torque_estimate_peak` | not Nm | Maximum of `abs(real_wheel_torque_estimate)` |
| `peak_lateral_deviation_m` | m | Maximum of `abs(sim_lateral_deviation_m)` |
| `peak_steering_torque_nm` | Nm | Maximum of `abs(sim_steering_torque_nm)` |
| `peak_longitudinal_accel_m_s2` | m/s^2 | Maximum of `abs(sim_vehicle_ax)` |
| `longitudinal_jerk_m_s3` | m/s^3 | Largest change of `sim_vehicle_ax` between two rows, divided by the time between them |
| `peak_heading_error_rad` | rad | Maximum of `abs(sim_heading_error_rad)` |
| `min_tlc_s` | s | Minimum of `abs(lateral deviation) / (speed * abs(sin(heading error)))` with the speed in m/s, limited to 30 s. Skipped at very low speed. |
| `smoothness_score` | 0-1 | See below. 0 is best, 1 is worst. |
| `baseline_lateral_deviation_mean_m` | m | Mean lateral deviation (signed) |
| `baseline_lateral_deviation_std_m` | m | Standard deviation of the lateral deviation |
| `baseline_steering_activity_deg_s` | deg/s | Mean of `abs(real_wheel_velocity)` |
| `baseline_vehicle_speed_m_s` | m/s | Mean vehicle speed, converted from the km/h in `telemetry.csv` |

`min_tlc_s` relates the deviation from the path to the lateral speed. It is not
the time to the lane boundary. For that, use `intervention.min_ttlc_s`.

### First driver input

The first driver input is the first row after the fault start in which

- `abs(real_wheel_velocity)` is above 10 deg/s, or
- `pedal_brake` is above 0.05.

The wheel criterion does not distinguish between driver and motor. During an
`ANGLE_OFFSET` fault the motor turns the wheel towards the manipulated target and
can exceed 10 deg/s without any driver. The "reaction time" is then only the
start of the fault movement. An example: 20 deg offset with a ramp of 1 s needs
20 deg/s on average. Check the wheel angle, the target and the brake pedal before
you report this value.

The takeover detector has a similar limit: it also compares the wheel with a
target angle, so a takeover with the reason `ABS_ANGLE` during a fault does not
prove that a driver acted.

### Smoothness score

```text
score = 0.3 * min(peak_lateral_accel / 10 m/s^2, 1)
      + 0.2 * min(peak_longitudinal_accel / 10 m/s^2, 1)
      + 0.3 * min(peak_lateral_deviation / 2 m, 1)
      + 0.2 * min(longitudinal_jerk / 50 m/s^3, 1)
```

The weights and reference values are fixed in `compute_kpis.py`. Use the score
only to compare runs with each other.

## 5. intervention: from the fault to the recovery

Window: fault start to recovery. Recovery is the first row after the takeover in
which the angle error is below 2 deg. Without takeover or recovery the window
ends with the file. The window is not limited by the end of the fault, so
`max_lateral_deviation_m` can be larger than `peak_lateral_deviation_m` in
`fault_response`.

| Key | Unit | Definition |
|---|---|---|
| `fault_detected` | bool | A fault start was found. If `false`, the other keys are missing. |
| `window_frames` | - | Rows in the window |
| `max_lateral_deviation_m` | m | Maximum of `abs(sim_lateral_deviation_m)` |
| `min_ttlc_s` | s | Smallest time to lane crossing, see below |
| `min_ttc_s` | s | Smallest time to collision, see below |
| `max_abs_ax_m_s2` | m/s^2 | Maximum of `abs(sim_vehicle_ax)` |
| `peak_driver_torque_nm` | Nm | Maximum of `abs(sim_steering_torque_nm)` |
| `driver_torque_reaction_time_s` | s | Fault start to the first row with `abs(sim_steering_torque_nm)` above 0.5 Nm |

The two "driver torque" keys use the steering torque that CarMaker reports
(`VC.Steer.Trq`). It is not measured at the physical wheel and its direction is
not checked. Confirm with the lab supervisor what this signal contains in your
vehicle model before you interpret it as driver behaviour.

### Time to lane crossing (TTLC)

```text
lateral_speed = change of lateral_deviation between two rows / time between them
TTLC = max(0, lane_width / 2 - abs(lateral_deviation)) / abs(lateral_speed)
```

`lane_width` is the width of the neighbouring lane on the side to which the car
drifts (`sim_lane_left_width_m` for a positive lateral speed, otherwise
`sim_lane_right_width_m`). The formula therefore assumes that the own lane is as
wide as the neighbouring lane and that the path runs in the middle of the own
lane. Without a lane width on that side there is no value.

### Time to collision (TTC)

```text
closing_speed = decrease of object distance between two rows / time between them
TTC = object_distance / closing_speed
```

The object distance is `sim_obj_center_dist_m`. If it is empty or 0, the left and
then the right object is used. A change between these objects can look like a
very fast approach, so check `min_ttc_s` against the distance columns. There is
no value when the distance grows.

Both formulas use neighbouring rows of rounded values. Single outliers are
expected; look at the curve in `plot_fault_response.py` before you use a minimum.

## 6. Thresholds

### Used in the code

| Value | Threshold | Where |
|---|---|---|
| `rms_error_deg` | up to 2 deg green, up to 4 deg amber, above red | Tracking panels of `plot_kpi_dashboard.py` |
| Loop miss rate | lines at 1 % and 5 % | `plot_loop_health.py`, `plot_kpi_dashboard.py` |
| `max_lateral_deviation_m` | 1.5 m | Text list in `plot_kpi_dashboard.py` |
| `min_ttlc_s` | 1.5 s | Text list in `plot_kpi_dashboard.py`, line in `plot_fault_response.py` |
| `min_ttc_s` | 2.0 s | Text list in `plot_kpi_dashboard.py`, line in `plot_fault_response.py` |
| `max_abs_ax_m_s2` | 5.0 m/s^2 | Text list in `plot_kpi_dashboard.py` |
| `peak_driver_torque_nm` | 8.0 Nm | Text list in `plot_kpi_dashboard.py` |
| `driver_torque_reaction_time_s` | 3.0 s | Text list in `plot_kpi_dashboard.py` |

No tool rates a run as passed or failed with these values.

### Orientation values

The following values are rules of thumb without a source. They are not used in
the code. Do not cite them; take limits for a publication from the literature.

| Value | Good | Critical |
|---|---|---|
| `max_lateral_deviation_m` | below 0.75 m | from 1.5 m |
| `min_ttlc_s` | above 3.0 s | up to 1.5 s |
| `min_ttc_s` | above 4.0 s | up to 2.0 s |
| `max_abs_ax_m_s2` | below 3.0 m/s^2 | from 5.0 m/s^2 |
| `peak_driver_torque_nm` | below 4.0 Nm | from 8.0 Nm |

## 7. Change a KPI

If you change the keys or their meaning, increase `KPI_SCHEMA_VERSION` in
`infrastructure/telemetry/run_schema.py`, update this document and extend
`tests/tools/test_compute_kpis.py` or `tests/tools/test_compute_kpis_fault.py`.
