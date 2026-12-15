# Studies

Run profiles and CarMaker TestRuns of participant studies, one folder per
study. A run profile is the JSON file that configures a session
([reference](../config/run_profile/README.md)). A TestRun is a CarMaker
scenario.

```text
studies/
  Kubacki/
    warn/<scenario>.json       profiles with takeover warning
    no_warn/<scenario>.json    profiles without takeover warning
    testrun/<scenario>         CarMaker TestRuns
```

General example profiles are in [`examples/`](../examples/README.md). Recorded
runs are saved in `runs/` and are not part of the repository.

## The Kubacki study

A study with 12 participants in 2026 on takeovers with and without a warning.
The vehicle drives automatically until a critical situation occurs, and the
driver has to take over.

**Warn/no_warn pairs.** Each scenario has two profiles with the same name, one
in `warn/` and one in `no_warn/`. They are identical except for the warning, so
differences in driver behaviour can be related to it:

| Field | `warn` | `no_warn` |
|---|---|---|
| `fault_injection.steering.warning_triangle_enabled` | `true` | `false` |
| `fault_injection.steering.warning_triangle_max_duration_s` | `2.5` | `0.0` |
| `audio_cues.fault_warning.enabled` | `true` | `false` |

[`tests/config/test_study_profile_pairs.py`](../tests/config/test_study_profile_pairs.py)
checks that nothing else differs.

**Scenarios.** "Trigger" is the position on the road at which the event below
happens. `GoLeft` and `GoRight` in the name give the side to which the driver
is expected to steer.

| Scenario | Situation | Trigger | `mode` | Event at the trigger |
|---|---|---|---|---|
| `City_QuadOnRoad_GoLeft` | City; a construction site appears after a turn | 1120 m | `ALERT_ONLY` | Steering is not changed |
| `CountryRoad_QuadOnRoad_GoRight` | Country road; a standing quad behind a hill crest | 1679 m | `ALERT_ONLY` | Steering is not changed |
| `Expressway_QuadAppears_GoRight` | Expressway; vehicles ahead change lanes and reveal a quad | 1902 m | `ANGLE_OFFSET` | Steering target moves by -5 deg (right) within 1 s |
| `Expressway_TruckSwerve_Quad_GoLeft` | Expressway; a truck changes lanes late and reveals two quads | 2939 m | `ANGLE_OFFSET` | Steering target moves by -1 deg (right) within 1 s |

- **With warning:** 0.5 s after the trigger, the instrument cluster shows a
  warning triangle for up to 2.5 s and a warning sound plays for up to 2 s.
- **Without warning:** no triangle and no sound. In the two `ALERT_ONLY`
  scenarios nothing happens at the trigger; the situation itself comes from the
  TestRun.
- **In both:** the indicator sound, and a short steering-wheel vibration when
  the driver takes over.

`CountryRoad_QuadOnRoad_GoRight` contains `target_delta_deg: 7.0`. This has no
effect in `ALERT_ONLY` mode.

## Run a pair

### 1. Check what you need

- The driving-simulator rig: the profiles use the real wheel and the setup
  `DRIVING_SIMULATOR_HM`. Read
  [`infrastructure/hardware/README.md`](../infrastructure/hardware/README.md)
  first.
- A running CarMaker with the command port open. See
  [`docs/carmaker_testrun_selection.md`](../docs/carmaker_testrun_selection.md).
- The CarMaker files used by the TestRuns. **They are not all in this
  repository.** Ask the lab supervisor for the CarMaker project of the study.

| Needed by | File | In this repository |
|---|---|---|
| all four | TestRun, written with CarMaker Office 15.1 | yes |
| `Expressway_QuadAppears_GoRight` | Road `Expressway_QuadOnRoad.rd5` | no |
| `Expressway_TruckSwerve_Quad_GoLeft` | Road `Expressway_Construction.rd5` | no |
| all four | Script `HUD_KUBACKI.py` for the CarMaker visualisation | no |
| all four | Vehicle `Examples/Demo_IPG_CompanyCar_VR`, traffic objects and driver models; for city and country road also the road `Examples/Synthetic/Scenario/UrbanRoad_RuralRoad_Expressway.rd5` | no |

### 2. Create profiles for your PC

The study profiles contain absolute paths of the original PC for the TestRun
and the two sound files. With wrong sound paths the session does not start,
because `audio_cues.continue_on_init_failure` is `false`.

Leave the files in `Kubacki/` unchanged; they document the study. Save this
script as `local_profiles.py` in the repository root. It writes copies with the
paths of your checkout:

```python
from pathlib import Path

from config.run_profile import dump_profile, load_profile

name = "City_QuadOnRoad_GoLeft"
repo = Path.cwd().as_posix()

for condition in ("warn", "no_warn"):
    profile = load_profile(f"studies/Kubacki/{condition}/{name}.json")
    profile.carmaker_adapter.testrun_name = f"{repo}/studies/Kubacki/testrun/{name}"
    profile.audio_cues.indicator.file_path = f"{repo}/infrastructure/audio/indicator_tick_cut.mp3"
    profile.audio_cues.fault_warning.file_path = f"{repo}/infrastructure/audio/fault_warning.mp3"
    dump_profile(profile, f"{condition}_{name}.json")
```

```bash
python local_profiles.py
```

Git ignores JSON files in the repository root, so the copies stay local. Do not
commit the script.

### 3. Run both conditions

```bash
python main.py --profile warn_City_QuadOnRoad_GoLeft.json --participant P01 --condition with_warning
python main.py --profile no_warn_City_QuadOnRoad_GoLeft.json --participant P01 --condition no_warning
```

- Open the instrument cluster before you start; the triangle is shown only
  there. See [`cluster_ui/README.md`](../cluster_ui/README.md). The profiles
  make the cluster reachable for every device in the network
  (`cluster_host: "0.0.0.0"`), so use a trusted network.
- The program turns the wheel slowly to the centre before it starts the TestRun. Keep
  your hands off the wheel.
- The program loads the TestRun and starts it after 5 s. End it with Ctrl+C;
  closing the window can lose the data.
- `--participant` and `--condition` are free text and are stored in
  `run_metadata.json`. Use a participant code, never a name, and always the same
  condition labels.
- Each run is saved in its own directory under `runs/`. How to evaluate it:
  [`tools/README.md`](../tools/README.md).

**Expected warning.** All study profiles print this `UserWarning` at startup:

```text
WatchdogConfig.runaway_max_cycles=20 is not greater than ceil(max_angle_error_abs_deg / runaway_angle_rate_deg) + hard_enter_cycles = ceil(15.0 / 1.5) + 15 = 25. ...
```

It means that the watchdog could report a driver takeover as a fault. Leave the
values unchanged if you want to repeat the study. For a new study, choose values
that do not cause the warning; see [`docs/safety.md`](../docs/safety.md).

If the driver takes over before the trigger position, the event and the warning
do not occur in that run.

The profiles in this repository differ in a few details from the files used in
the sessions. [`CHANGELOG.md`](../CHANGELOG.md) lists the changes.

**Newer functions are on by default.** The study profiles do not contain the fields
below, so the program uses the defaults. For the transitions as in the sessions, set
these values in your copies:

| Field | Value | Turns off |
|---|---|---|
| `hardware.startup_centering.enabled` | `false` | Centring of the wheel before the start |
| `transitions.blending.auto_entry_setpoint_max_rate_deg_s` | `0.0` | Ramp at the start of automated driving |
| `transitions.blending.re_engage_setpoint_max_slew_deg_s` | `0.0` | Rate limit of the wheel target after a re-engage |
| `transitions.re_engage.release_check_cycles` | `0` | Release check at the end of a re-engage |

## Add a new study

1. Create `studies/<StudyName>/` with an ASCII name without spaces. Use one
   folder per condition and one for the TestRuns, as in `Kubacki/`.
2. Start from the closest profile in [`examples/profiles/`](../examples/profiles)
   and set the fields you need
   ([reference](../config/run_profile/README.md)).
3. Save profiles as UTF-8 without BOM. `dump_profile()` from the script above
   does this. Several Kubacki profiles are UTF-16; they load, but many editors
   and diff tools handle them badly.
4. If the conditions form pairs, add a test like
   [`tests/config/test_study_profile_pairs.py`](../tests/config/test_study_profile_pairs.py).
5. List the CarMaker version and every road or script that is not in the
   repository.
6. Never commit personal data of participants. `*.csv` and `*.xlsx` are ignored
   by Git in the whole repository.
