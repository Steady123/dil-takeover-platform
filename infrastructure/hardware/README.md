# infrastructure/hardware

Hardware abstraction layer for the steering wheel and pedals.  
Extension guide (new hardware backend): [`docs/extending.md`](../../docs/extending.md) – Section C

## Adapter pattern

All wheel implementations follow the abstract interface `BaseWheel` (`base_wheel.py`):

| Method | When called | Description |
|---|---|---|
| `wake_up_sensors()` | Once before the loop starts | Sensor calibration and FFB burst to read initial absolute axis values |
| `update_context(context)` | Every configured control cycle | Read sensor data → `context.wheel`, `context.pedals`, `context.buttons` |
| `apply_command(command)` | Every configured control cycle | Execute the FFB command |
| `shutdown()` | Once on shutdown | Set torque to zero and release hardware resources |

## Modules

| Directory / File | Class | Description |
|---|---|---|
| `base_wheel.py` | `BaseWheel` | Abstract base class for all wheel implementations |
| `sdl2_wheel.py` | `SDL2Wheel` | Physical steering wheel via SDL2/DirectInput (Fanatec, Logitech, Thrustmaster) |
| `sdl2_context.py` | `SDL2Context` | SDL2 initialisation and device handle management |
| `ffb_manager.py` | `FFBManager` | Translates `FFBCommand` into SDL2 haptic effects (constant, spring, damper, friction, sine) |
| `sdl2_wrapper/` | – | Low-level SDL2 C-API wrapper (input, effects, main loop) |
| `input/` | – | Axis scaling (`axis_reader.py`), button reading (`button_reader.py`), signal processing (`signal_processing.py`), steering angle filter (`steering_processor.py`) |
| `mock/` | `MockWheel`, `MockPedals`, `MockButtons` | Physics simulation of the steering wheel for hardware-free tests and CI |

## Hardware setup selection

The physical SDL2 mapping is selected in `config/hardware_config.py` with
`HardwareConfig.HARDWARE_SETUP`.

- `DRIVING_SIMULATOR_HM` is the default: wheel/FFB on SDL2
  device `2`, ClubSport pedals as a separate input-only USB device on SDL2
  device `0`, accelerator axis `0`, brake axis `1`, non-inverted pedal axes.
- `CSL_DD_SETUP` uses the wheel on SDL2 device `1` and reads
  pedals through the wheel device (`PEDALS_DEVICE_INDEX = -1`) with
  accelerator axis `1`, brake axis `4`, inverted pedal axes.

Use `python tools/hardware/discover_hardware.py` to confirm device indices and
`python tools/hardware/discover_hardware.py --device <index> --duration 15` to inspect
live axes/buttons. The wheel device must support FFB/haptics; a dedicated
pedal device can be input-only. Re-run discovery after replugging USB devices
because SDL2 device indices can change.

## Fanatec driver settings

Every FFB command passes through the wheel-base settings of the Fanatec
driver, so they influence tuning results and must stay constant across a
study. The settings captured on the lab PC are:

| Setting | Value | Setting | Value |
|---|---|---|---|
| `SEN` Sensitivity | 1080° | `INT` FFB Interpolation Filter | 20 |
| `FFB` Force Feedback Strength | 100 % | `FEI` Force Effect Intensity | 90 |
| `FFS` Force Feedback Scale | Linear | `FOR` Force Effect Strength | 90 % |
| `NDP` Natural Damper | 43 % | `SPR` Spring Effect Strength | 100 % |
| `NFR` Natural Friction | 9 % | `DPR` Damper Effect Strength | 100 % |
| `NIN` Natural Inertia | 23 % | Max. torque (display) | 3.6 N·m |

Screenshot: [`docs/images/fanatec_wheel_settings.png`](../../docs/images/fanatec_wheel_settings.png).
Check these values in the Fanatec app before a study session and update this
table and the screenshot when they are deliberately changed.

## Adding a new hardware backend

Create a new class in a subdirectory, derive from `BaseWheel` and implement all 4 methods.  
Register a `WheelBackend.XXX` enum value in `config/run_profile/backends.py` and add a factory branch in `application/component_factories.py`.

See the full guide: [`docs/extending.md`](../../docs/extending.md) – Section C.
