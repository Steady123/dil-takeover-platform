# Examples

Ready-to-use sample files for `dil-takeover-platform`. They are reference
inputs for the command-line entry point and are safe to copy into your own
working files.

## 1. How to use these examples

The profiles are JSON overlays for the run profile. Omitted fields keep their
default values. Pass one to the simulator with `--profile`:

```bash
python main.py --profile examples/profiles/default_mock_profile.json
```

To start from the complete, current default template instead of an example,
dump it first and edit the copy:

```bash
python main.py --dump-default-profile > my_profile.json
python main.py --profile my_profile.json
```

Enum fields use their string values, for example `"wheel": "SDL2"` or
`"orchestrator": {"target_mode": "MINOR_MOVEMENT"}`. The full field reference is
in [`config/run_profile/README.md`](../config/run_profile/README.md).

## 2. Profile examples

| File | Wheel | Simulator | Hardware setup | Use it for |
|---|---|---|---|---|
| [`profiles/default_mock_profile.json`](profiles/default_mock_profile.json) | `MOCK` | `CARMAKER` | `CSL_DD_SETUP` | Driving a CarMaker session with the software mock wheel (no force-feedback hardware required on the wheel side). |
| [`profiles/csl_dd_carmaker_profile.json`](profiles/csl_dd_carmaker_profile.json) | `SDL2` | `CARMAKER` | `CSL_DD_SETUP` | A physical Fanatec CSL DD wheel with pedals read through the wheel device, connected to CarMaker. Expects a simulation to already be running in CarMaker. |
| [`profiles/driving_simulator_hm_carmaker_profile.json`](profiles/driving_simulator_hm_carmaker_profile.json) | `SDL2` | `CARMAKER` | `DRIVING_SIMULATOR_HM` | The HM lab driving simulator: wheel on SDL2 device 2, ClubSport pedals on device 0, connected to CarMaker. Expects a simulation to already be running in CarMaker. |
| [`profiles/carmaker_with_testrun_example.json`](profiles/carmaker_with_testrun_example.json) | `SDL2` | `CARMAKER` | `DRIVING_SIMULATOR_HM` | **Example: Automatic TestRun loading**. Demonstrates `testrun_name`, `auto_start`, and `auto_start_delay_s` fields in `carmaker_adapter`. Loads `"Maneuvers/LaneChange_100kmh"` during connection setup, then starts it after Python-side readiness. |

For a fully hardware-free smoke run, set both backends to `MOCK`:

```json
{
  "wheel": "MOCK",
  "simulator": "MOCK"
}
```

## 3. Fault-injection examples

| File | Wheel | Simulator | Use it for |
|---|---|---|---|
| [`fault_injection/steering_fault_relay_quick_test.json`](fault_injection/steering_fault_relay_quick_test.json) | `MOCK` | `MOCK` | A hardware-free lane-change run that arms a controlled steering fault and a seat-relay vibration cue. Useful to exercise the fault path and warning-triangle overlay without CarMaker or a real wheel. |

The seat-relay block in that file targets `COM3`; change `port` to match your
own relay hardware, or disable the cue with `"enabled": false`. See
[`docs/safety.md`](../docs/safety.md) for the fault-injection contract.

## 4. Copy before you edit

Treat these files as read-only references. For an experiment, copy the closest
example to your own file first, then edit the copy:

```bash
cp examples/profiles/csl_dd_carmaker_profile.json my_session.json
# edit my_session.json, then:
python main.py --profile my_session.json
```

This keeps the checked-in examples stable for everyone else and protected by
the profile drift tests in `tests/config/test_run_profile_io.py`.
