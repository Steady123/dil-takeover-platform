"""CarMaker DVA channel names and connection / filter constants."""

from core.enums import SoftAccelStrategy


class CarMakerConfig:
    """CarMaker TCP / DVA bridge constants."""
    # --- Connection ---
    IP_ADDRESS = "localhost"
    PORT = 16660

    # --- Filter Tuning ---
    # EMA low-pass: tau=0.02s -> fc~8 Hz, suppresses sensor spikes below
    # configured loop rate while preserving human-driver bandwidth (< 4 Hz).
    DIRTY_DERIVATIVE_TAU = 0.025      # 25 ms time constant for velocity-from-angle
    ANG_LOWPASS_TAU = 0.02            # 20 ms tau (~7.96 Hz)
    ANGVEL_LOWPASS_TAU = 0.02         # 20 ms tau (~7.96 Hz)

    # --- Adapter timing ---
    # Max age (s) before sample is flagged stale (watchdog STALE_SIMULATOR).
    STALE_TIMEOUT_S = 0.1

    # --- DVA Read Quantities (CarMaker -> Python) ---
    READ_SIM_TIME = "Time"
    READ_STEER_ANGLE = "DM.Steer.Ang"           # rad
    READ_STEER_VEL = "Driver.Steer.AngVel"          # rad/s
    READ_VEHICLE_SPEED = "Car.v"                # m/s
    READ_DISTANCE = "Car.Road.sRoad"              # m from sim start
    READ_SIM_STATUS = "SimStatus"
    READ_VC_GAS = "VC.Gas"                      # 0.0–1.0 throttle readback
    READ_DM_GAS = "DM.Gas"                      # 0.0–1.0 IPGDriver shadow
    READ_DM_BRAKE = "DM.Brake"                  # 0.0–1.0
    READ_YAW_RATE = "Car.YawRate"               # rad/s
    READ_LATERAL_ACCEL = "Car.ay"               # m/s²
    READ_LONGITUDINAL_ACCEL = "Car.ax"          # m/s²
    READ_LATERAL_DEVIATION = "Car.Road.Path.DevDist"  # m, +left
    READ_STEERING_TORQUE = "VC.Steer.Trq"      # Nm
    READ_SELECTOR_CTRL = "VC.SelectorCtrl"       # -9=P, -1=R, 0=N, 1=D
    READ_INDICATOR_LEFT = "VC.Lights.IndL"
    READ_INDICATOR_RIGHT = "VC.Lights.IndR"
    READ_SPEED_LIMIT = "DM.SpeedLimit"           # m/s
    READ_LANE_RIGHT_TYPE = "Car.Road.Lane.OnRight.Type"
    READ_LANE_RIGHT_WIDTH = "Car.Road.Lane.OnRight.Width"
    READ_LANE_LEFT_TYPE = "Car.Road.Lane.OnLeft.Type"
    READ_LANE_LEFT_WIDTH = "Car.Road.Lane.OnLeft.Width"
    READ_HEADING_ERROR = "Car.Road.Path.DevAng"       # Heading error to road path (rad)
    READ_LATERAL_SLOPE = "Car.Road.Path.LatSlope"     # Lateral road slope (rad)
    # ObjByLane: longitudinal distance (m) to nearest object [0, 100].
    READ_OBJ_LEFT_DIST = "Sensor.ObjByLane.Vhcl.VehSensor_1.LanesL.0.ObjF.0.sMax"
    READ_OBJ_CENTER_DIST = "Sensor.ObjByLane.Vhcl.VehSensor_1.LanesC.0.ObjF.0.sMax"
    READ_OBJ_RIGHT_DIST = "Sensor.ObjByLane.Vhcl.VehSensor_1.LanesR.0.ObjF.0.sMax"
    OBJ_DETECTION_RANGE_M = 100.0

    # --- DVA Write Quantities (Python -> CarMaker) ---
    DVA_STEERING_ANGLE = "DM.Steer.Ang"         # rad
    DVA_GAS_PEDAL = "VC.Gas"                    # 0.0–1.0
    DVA_BRAKE_PEDAL = "VC.Brake"                # 0.0–1.0
    DVA_SELECTOR_CTRL = "VC.SelectorCtrl"       # D=1, N=0, R=-1, P=-9

    # --- Soft-accel mixing ---
    # REPLACE: driver replaces IPGDriver. ADDITIVE: shadow + driver*factor. MAX: max().
    SOFT_ACCEL_STRATEGY = SoftAccelStrategy.REPLACE
    SOFT_ACCEL_ADDITIVE_FACTOR = 0.5
