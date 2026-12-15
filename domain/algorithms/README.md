# domain/algorithms

Interchangeable control and detection algorithms. Formulas and parameters:
[`docs/algorithms.md`](../../docs/algorithms.md).

| File | Class | Base class | Active in |
|---|---|---|---|
| `steering_control/pid_angle_controller.py` | `PidAngleController` | `BaseControlStrategy` | `AUTOMATED_DRIVING`, `RE_ENGAGING` |
| `steering_feel/scheduled_steering_feel_model.py` | `ScheduledSteeringFeelModel` | `BaseControlStrategy` | `MANUAL_DRIVING`, `DRIVER_OVERRIDE` |
| `takeover_detection/threshold_takeover_model.py` | `ThresholdTakeoverModel` | `BaseTakeoverDetector` | `AUTOMATED_DRIVING`, `RE_ENGAGING` |
| `takeover_detection/torque_estimator.py` | `TorqueEstimator` | none | helper of `ThresholdTakeoverModel` |

The two base classes are in `base.py`. A control strategy returns a `ControlCommand`; a
takeover detector writes its result to `context.flags`.

## Adding a new algorithm

Follow the matching section of [`docs/extending.md`](../../docs/extending.md): new
autonomous steering controller, new steering-feel model or new takeover detector.
