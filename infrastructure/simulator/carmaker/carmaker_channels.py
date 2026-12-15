"""Tables of the CarMaker quantities: one line per value that is read or overwritten.

``carmaker_connection.py`` subscribes the quantities, ``carmaker_worker.py`` converts and transfers the
values, and ``carmaker_simulator_adapter.py`` copies what was read into ``context.sim``. All three loop over
the tables. ``docs/extending.md`` describes how to add a line.

Three quantities need own rules and are therefore handled in the code, with their names in ``CarMakerConfig``:
``Time``, ``SimStatus``, and ``VC.SelectorCtrl`` in the read direction.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from config import CarMakerConfig

RAD_TO_DEG = 180.0 / math.pi
M_S_TO_KMH = 3.6


@dataclass(frozen=True, slots=True)
class ReadChannel:
    """One quantity that CarMaker sends in every cycle.

    Attributes:
        field: Field of ``SimulatorState`` that receives the value. Set by name, so search for this table
            when you look for the place that writes ``context.sim.<field>``.
        name: CarMaker quantity.
        kind: ``float`` or ``int``.
        factor: Multiplier from the CarMaker unit to the unit of ``field``.
        default: Value while CarMaker does not deliver a number; also used before the first read.
            Use 0.0 or ``None`` if the channel has a ``factor``.
        log_invalid: ``False`` for quantities that are often missing, so that the log stays readable.
    """

    field: str
    name: str
    kind: type[float] | type[int] = float
    factor: float = 1.0
    default: float | int | None = 0.0
    log_invalid: bool = True


@dataclass(frozen=True, slots=True)
class WriteChannel:
    """One quantity that the platform overwrites through DVA.

    Attributes:
        command: Name of the channel in ``CarMakerWorker``.
        name: CarMaker quantity.
        convert: Conversion from the command to the unit and range of the quantity.
        kind: ``float`` or ``int``.
    """

    command: str
    name: str
    convert: Callable[[float], float]
    kind: type[float] | type[int] = float


def _limit_pedal(value: float) -> float:
    """Limit a pedal position to 0.0 to 1.0."""
    return max(0.0, min(1.0, value))


# The code also uses some of these fields by name: both target values, the gas and brake values, and the three
# object distances. Do not remove or rename them here alone.
READ_CHANNELS = (
    ReadChannel("target_angle_raw", "DM.Steer.Ang", factor=RAD_TO_DEG),
    ReadChannel("target_velocity_raw", "Driver.Steer.AngVel", factor=RAD_TO_DEG),
    ReadChannel("vehicle_speed", "Car.v", factor=M_S_TO_KMH),
    ReadChannel("distance_from_start_m", "Car.Road.sRoad"),
    ReadChannel("vehicle_gas", "VC.Gas"),                           # 0.0 to 1.0, throttle that the car uses
    ReadChannel("autopilot_gas", "DM.Gas"),                         # 0.0 to 1.0, request of the IPGDriver
    ReadChannel("autopilot_brake", "DM.Brake"),                     # 0.0 to 1.0, request of the IPGDriver
    ReadChannel("vehicle_yaw_rate", "Car.YawRate", factor=RAD_TO_DEG),
    ReadChannel("vehicle_ay", "Car.ay"),                            # m/s^2
    ReadChannel("vehicle_ax", "Car.ax"),                            # m/s^2
    ReadChannel("lateral_deviation_m", "Car.Road.Path.DevDist"),    # positive to the left
    ReadChannel("steering_torque_nm", "VC.Steer.Trq"),
    ReadChannel("indicator_left", "VC.Lights.IndL", int, default=None),
    ReadChannel("indicator_right", "VC.Lights.IndR", int, default=None),
    ReadChannel("speed_limit_m_s", "DM.SpeedLimit", default=None),
    ReadChannel("lane_right_type", "Car.Road.Lane.OnRight.Type", int, default=None),
    ReadChannel("lane_right_width_m", "Car.Road.Lane.OnRight.Width", default=None),
    ReadChannel("lane_left_type", "Car.Road.Lane.OnLeft.Type", int, default=None),
    ReadChannel("lane_left_width_m", "Car.Road.Lane.OnLeft.Width", default=None),
    ReadChannel("heading_error_rad", "Car.Road.Path.DevAng"),
    ReadChannel("road_lat_slope_rad", "Car.Road.Path.LatSlope"),
    # ObjByLane: distance to the nearest object, 0 to 100 m. The worker logs once when all three are missing.
    ReadChannel("obj_left_dist_m", "Sensor.ObjByLane.Vhcl.VehSensor_1.LanesL.0.ObjF.0.sMax",
                default=None, log_invalid=False),
    ReadChannel("obj_center_dist_m", "Sensor.ObjByLane.Vhcl.VehSensor_1.LanesC.0.ObjF.0.sMax",
                default=None, log_invalid=False),
    ReadChannel("obj_right_dist_m", "Sensor.ObjByLane.Vhcl.VehSensor_1.LanesR.0.ObjF.0.sMax",
                default=None, log_invalid=False),
)

# The worker writes the channels in this order.
WRITE_CHANNELS = (
    WriteChannel("steer", "DM.Steer.Ang", math.radians),    # deg -> rad
    WriteChannel("gas", "VC.Gas", _limit_pedal),
    WriteChannel("brake", "VC.Brake", _limit_pedal),
    WriteChannel("selector", CarMakerConfig.DVA_SELECTOR_CTRL, int, int),
)
