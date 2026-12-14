# Telemetry CSV Column Reference

This document describes every column written to `telemetry.csv` during a run.

## Preamble

| Column | Type | Unit | Description |
|---|---|---|---|
| `time` | float | s | Simulation wall-clock time since run start. |
| `frame` | int | — | Control-loop frame counter (monotonic). |
| `dt` | float | s | Measured time since previous frame. |
| `dt_raw` | float | s | Raw dt before clamping. |
| `dt_clamped` | bool | — | `1` if dt was clamped to the safety ceiling. |
| `target_loop_hz` | float | Hz | Configured master-loop rate for this telemetry run. |
| `state` | str | — | Current `SystemState` (e.g. `AUTOMATED_DRIVING`). |
| `sim_status` | int | — | CarMaker simulation status code. |
| `loop_deadline_misses` | int | — | Cumulative count of loop overruns. |
| `loop_miss_rate_pct` | float | % | Running percentage of missed deadlines. |

## Simulator Signals

| Column | Type | Unit | CarMaker Source | Description |
|---|---|---|---|---|
| `sim_target_angle` | float | ° | `DM.Steer.Ang` | Filtered target steering angle. |
| `sim_target_angle_raw` | float | ° | `DM.Steer.Ang` | Unfiltered target steering angle. |
| `sim_target_velocity` | float | °/s | `DM.Steer.AngVel` | Filtered target steering velocity. |
| `sim_target_velocity_raw` | float | °/s | `DM.Steer.AngVel` | Unfiltered target steering velocity. |
| `sim_effective_target_angle` | float | ° | — | Target angle after mode/fault clamping. |
| `sim_effective_target_velocity` | float | °/s | — | Target velocity after mode clamping. |
| `sim_vehicle_speed` | float | km/h | `Car.v` | Vehicle speed. |
| `sim_distance_from_start_m` | float | m | `Car.Distance` | Odometer distance. |
| `sim_vehicle_gas` | float | 0-1 | `VC.Gas` | Vehicle throttle command. |
| `sim_selector_ctrl` | int | — | `VC.SelectorCtrl` | Gear selector position. |
| `sim_selector_ctrl_label` | str | — | — | Human label for selector (P/R/N/D). |
| `sim_yaw_rate` | float | °/s | `Car.YawRate` | Vehicle yaw rate. |
| `sim_vehicle_ay` | float | m/s² | `Car.ay` | Lateral acceleration. |
| `sim_lateral_deviation_m` | float | m | `Car.Road.Path.DevDist` | Lateral deviation from road centre (+left). |
| `sim_steering_torque_nm` | float | Nm | `VC.Steer.Trq` | Steering column torque. |
| `sim_vehicle_ax` | float | m/s² | `Car.ax` | Longitudinal acceleration. |
| `sim_heading_error_rad` | float | rad | `Car.Road.Path.DevAng` | Heading error relative to road path. |
| `sim_road_lat_slope_rad` | float | rad | `Car.Road.Path.LatSlope` | Lateral road slope. |
| `sim_indicator_left` | int | — | `VC.Lights.IndL` | Left indicator state (0/1). |
| `sim_indicator_right` | int | — | `VC.Lights.IndR` | Right indicator state (0/1). |
| `sim_speed_limit_m_s` | float | m/s | `DM.SpeedLimit` | Current road speed limit (`None` if unavailable). |
| `sim_lane_right_type` | int | — | `Car.Road.Lane.OnRight.Type` | Type code of right adjacent lane. |
| `sim_lane_right_width_m` | float | m | `Car.Road.Lane.OnRight.Width` | Width of right adjacent lane (`None` if unavailable). |
| `sim_lane_left_type` | int | — | `Car.Road.Lane.OnLeft.Type` | Type code of left adjacent lane. |
| `sim_lane_left_width_m` | float | m | `Car.Road.Lane.OnLeft.Width` | Width of left adjacent lane (`None` if unavailable). |
| `sim_obj_left_dist_m` | float | m | `Sensor.ObjByLane…LanesL…sMax` | Longitudinal distance to nearest object in left lane (`None` if no sensor). |
| `sim_obj_center_dist_m` | float | m | `Sensor.ObjByLane…LanesC…sMax` | Longitudinal distance to nearest object in centre lane (`None` if no sensor). |
| `sim_obj_right_dist_m` | float | m | `Sensor.ObjByLane…LanesR…sMax` | Longitudinal distance to nearest object in right lane (`None` if no sensor). |
| `sim_is_active` | bool | — | — | `1` when last sample is fresh. |
| `sim_update_seq` | int | — | — | Worker read-sequence counter. |
| `sim_age_ms` | float | ms | — | Sample age (time since read). |
| `sim_cmd_queue_age_ms` | float | ms | — | Command queue latency. |
| `sim_snapshot_age_at_cmd_ms` | float | ms | — | Snapshot age at command apply. |

## Wheel

| Column | Type | Unit | Description |
|---|---|---|---|
| `real_wheel_angle` | float | ° | Physical wheel angle from hardware. |
| `real_wheel_velocity` | float | °/s | Wheel angular velocity. |
| `real_wheel_acceleration` | float | °/s² | Wheel angular acceleration. |
| `real_wheel_jerk` | float | °/s³ | Wheel angular jerk. |
| `real_wheel_torque_estimate` | float | — | Estimated driver torque on wheel. |

## Pedals

| Column | Type | Unit | Description |
|---|---|---|---|
| `pedal_accelerator` | float | 0-1 | Accelerator pedal position. |
| `pedal_brake` | float | 0-1 | Brake pedal position. |
| `pedal_clutch` | float | 0-1 | Clutch pedal position. |

## Force Feedback

| Column | Type | Unit | Description |
|---|---|---|---|
| `ffb_constant_force` | float | — | Constant-force FFB component. |
| `ffb_spring_coeff` | float | — | Spring coefficient. |
| `ffb_damper_coeff` | float | — | Damper coefficient. |
| `ffb_friction_coeff` | float | — | Friction coefficient. |
| `ffb_sine_amplitude` | float | — | Sine/vibration amplitude. |
| `sim_accel_cmd` | float | 0-1 | Throttle command sent to CarMaker. |
| `sim_brake_cmd` | float | 0-1 | Brake command sent to CarMaker. |
| `sim_selector_cmd` | int | — | Selector command sent to CarMaker. |
| `sim_selector_cmd_label` | str | — | Human label for selector command. |
| `sim_accel_override` | bool | — | Soft-accel override active flag. |

## Takeover & Safety

| Column | Type | Unit | Description |
|---|---|---|---|
| `takeover_flag` | bool | — | `1` when takeover is active. |
| `takeover_suppressed_by_grace` | bool | — | `1` if suppressed by grace period. |
| `takeover_level` | int | — | Takeover severity level. |
| `takeover_reason` | str | — | Reason string for current takeover. |
| `soft_accel_intensity` | float | — | Soft-acceleration blending intensity. |
| `requested_action` | str | — | State-machine requested action. |
| `re_engage_progress` | float | 0-1 | Re-engage ramp progress. |
| `re_engage_rejection` | str | — | Rejection reason if re-engage blocked. |
| `safety_fault` | int | — | Active safety-fault flags as integer bitmask. |
| `safety_reason` | str | — | Safety-fault description. |

## Event Markers

| Column | Type | Description |
|---|---|---|
| `event_state_change` | str | Non-empty on state transition frames. |
| `event_takeover_start` | str | Non-empty on takeover-start frames. |
| `event_re_engage_start` | str | Non-empty on re-engage-start frames. |

## Debug Columns

Debug columns use sorted prefixes: `dbg_*`, `ffbq_*`, `wd_*`, `blend_*`, `to_*`.
These are implementation-internal and may change without a schema version bump.
