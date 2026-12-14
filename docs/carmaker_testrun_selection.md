# CarMaker TestRun Selection Feature

## Overview

The platform supports automatic loading and deferred starting
of CarMaker TestRuns through run-profile configuration. This eliminates the
manual CarMaker GUI startup sequence before running the Python script.

## How It Works

The system uses CarMaker's Tcl command interface to:
1. Load a specific TestRun file (e.g., "Maneuvers/LaneChange_100kmh")
2. Optionally start the simulation automatically
3. Subscribe to DVA channels during connection setup.
4. Keep startup deterministic by delaying `StartSim` until Python-side
   readiness (wheel, optional relay/audio, initial display snapshot), then enter
   the control loop.

## Configuration

Add the following fields to your run profile's `carmaker_adapter` section:

```json
{
  "simulators": {
    "carmaker_adapter": {
      "worker_sleep_s": 0.001,
      "warmup_reads": 3,
      "stale_timeout_s": 0.1,
      "testrun_name": "Maneuvers/LaneChange_100kmh",
      "auto_start": true,
      "auto_start_delay_s": 5.0
    }
  }
}
```

### Fields

- **`testrun_name`** (string | null, default: `null`):
  - Path to the TestRun file in CarMaker
  - Format: `"Category/TestRunName"` (e.g., `"Maneuvers/LaneChange_100kmh"`)
  - When `null`, expects a simulation to already be running in CarMaker (legacy behavior)
  - TestRun files are typically `.xml` files in your CarMaker project's TestRun directory

- **`auto_start`** (boolean, default: `true`):
  - Controls whether the simulation starts automatically after Python-side startup is ready
  - When `true`: Loads the TestRun during connection setup, then starts the simulation later
  - When `false`: Only loads the TestRun; you must start it manually in CarMaker
  - Only used when `testrun_name` is not `null`

- **`auto_start_delay_s`** (number, default: `5.0`):
  - Wait time after Python-side readiness before sending `StartSim`
  - The countdown starts after wheel startup, optional seat-relay startup, and an initial display snapshot
  - Gives the cluster WebSocket/UI and steering hardware time to be ready before the TestRun begins
  - Only used when `testrun_name` is not `null` and `auto_start` is `true`

## Usage Examples

### Example 1: Automatic TestRun Loading and Start (Recommended)

```json
{
  "simulator": "CARMAKER",
  "simulators": {
    "carmaker_adapter": {
      "testrun_name": "Maneuvers/LaneChange_100kmh",
      "auto_start": true,
      "auto_start_delay_s": 5.0
    }
  }
}
```

This will:
1. Connect to CarMaker
2. Load the TestRun "Maneuvers/LaneChange_100kmh"
3. Subscribe to DVA channels
4. Finish Python-side startup
5. Publish an initial display snapshot
6. Wait 5 seconds
7. Start the simulation
8. Begin the control loop

### Example 2: Load TestRun Without Auto-Start

```json
{
  "simulator": "CARMAKER",
  "simulators": {
    "carmaker_adapter": {
      "testrun_name": "Maneuvers/Highway_Study",
      "auto_start": false
    }
  }
}
```

This will load the TestRun but wait for manual start in CarMaker.

### Example 3: Legacy Behavior (Manual Setup)

```json
{
  "simulator": "CARMAKER",
  "simulators": {
    "carmaker_adapter": {
      "testrun_name": null
    }
  }
}
```

Or simply omit the `testrun_name` field entirely. The system will connect to CarMaker and expect a simulation to already be running.

## Error Handling

If the TestRun cannot be loaded or started, the system will:
1. Log an error message with the failure reason
2. Raise a `RuntimeError` with details
3. Abort startup before entering the cyclic control loop

Common errors:
- **TestRun not found**: The path doesn't exist in your CarMaker project
- **Failed to load**: CarMaker rejected the LoadTestRun command
- **Failed to start**: CarMaker rejected the StartSim command

Check the console logs for the exact CarMaker response.

## Implementation Details

### Tcl Commands Used

The implementation uses CarMaker's Tcl command interface:

```tcl
LoadTestRun Maneuvers/LaneChange_100kmh
StartSim
```

These commands are sent via the existing `CarMaker.send()` method from the pycarmaker library.

### Execution Order

1. `CarMakerConnection.__init__()` is called
2. TCP connection established to CarMaker
3. If `testrun_name` is provided:
   - `_load_testrun()` sends LoadTestRun command
4. DVA quantity subscription
5. Wait for SimStatus (existing behavior)
6. Warmup reads
7. Worker thread starts
8. Control loop startup:
   - wheel sensors wake
   - optional seat relay connects
   - optional audio cue backend connects
   - initial display snapshot is published
   - startup centering of the wheel (only when `auto_start` is `True` and
     `testrun_name` is set, because only then can the simulation not run yet)
9. If `auto_start` is `True`: wait `auto_start_delay_s`, then send `StartSim`
10. Enter the configured control loop

## Complete Example Profile

See `examples/profiles/carmaker_with_testrun_example.json` for a complete working example.

## Migration Guide

### Before (Manual CarMaker Setup)

1. Open CarMaker GUI
2. Load desired TestRun manually
3. Start simulation manually
4. Run: `python main.py --profile my_profile.json`

### After (Automatic Setup)

1. Edit profile to include `testrun_name`
2. Run: `python main.py --profile my_profile.json`
3. Done! CarMaker loads and starts automatically

## Testing Your Configuration

To verify your TestRun path is correct:

```bash
# Dump your profile to see the testrun_name value
python main.py --profile my_profile.json --dump-default-profile

# Look for the carmaker_adapter section
```

## Troubleshooting

### Problem: "Failed to load TestRun"

**Solution**: Verify the TestRun path:
- Check your CarMaker project's TestRun directory
- TestRun names are case-sensitive
- Use forward slashes: `"Maneuvers/Test"` not `"Maneuvers\Test"`

### Problem: Simulation starts but immediately stops

**Solution**: Check CarMaker's configuration:
- Ensure the TestRun is valid and complete
- Check simulation duration settings
- Verify vehicle and environment are properly configured

### Problem: Connection timeout

**Solution**: 
- Ensure CarMaker is running and listening on port 16660
- Check `carmaker_config.py` for correct IP and port
- Verify no firewall is blocking the connection

## See Also

- `config/run_profile/README.md` - Complete profile field reference
- `examples/profiles/carmaker_with_testrun_example.json` - Working example
- `infrastructure/simulator/carmaker/carmaker_connection.py` - Implementation
- `config/run_profile/carmaker_adapter_config.py` - Configuration dataclass
