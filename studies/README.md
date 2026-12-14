# Studies

Run profiles and CarMaker TestRuns of participant studies run on the platform.
One sub-folder per study.

Generic, reusable profiles belong in [`examples/`](../examples/README.md), not
here. Recorded run logs are not stored in this folder (`runs/` is git-ignored).

## 1. Layout

```text
studies/
  Kubacki/                     Participant study 2026 (12 participants), see section 2
    warn/<scenario>.json       Run profiles, warning condition
    no_warn/<scenario>.json    Run profiles, control condition (no warning)
    testrun/<scenario>         CarMaker TestRun files loaded by the profiles
```

The `Kubacki/` profiles document the configuration of that study. Leave them
unchanged and copy a profile before adapting it.

## 2. Kubacki study

Four driving scenarios, each available as a warning and a control profile:

| Scenario | TestRun and profile name |
|---|---|
| City construction site | `City_QuadOnRoad_GoLeft` |
| Country road crest | `CountryRoad_QuadOnRoad_GoRight` |
| Expressway lane change | `Expressway_QuadAppears_GoRight` |
| Expressway truck | `Expressway_TruckSwerve_Quad_GoLeft` |

The `warn/` and `no_warn/` profile of a scenario differ only in the warning
activation fields (`audio_cues.fault_warning.enabled`,
`fault_injection.steering.warning_triangle_enabled`,
`fault_injection.steering.warning_triangle_max_duration_s`). This invariant is
enforced by [`tests/config/test_study_profile_pairs.py`](../tests/config/test_study_profile_pairs.py).

Run one session on the lab PC:

```bash
python main.py --profile studies/Kubacki/warn/City_QuadOnRoad_GoLeft.json --participant P01 --condition with_warning
```

### Lab-PC specifics

- The profiles contain **absolute Windows paths** of the lab-PC checkout
  (`C:/Users/<lab-user>/Desktop/<checkout>/...`) for
  `simulators.carmaker_adapter.testrun_name` and the audio cue `file_path`
  fields. On another machine, copy the profile and adjust these paths.
- Several profiles are UTF-16 encoded because they were written with a
  PowerShell `>` redirect. The profile loader accepts UTF-8, UTF-8 with BOM,
  and UTF-16. For new files prefer UTF-8, for example
  `python main.py --dump-default-profile | Out-File -Encoding utf8 my_profile.json`.

## 3. Adding a new study

1. Create `studies/<StudyName>/` (ASCII name, no spaces) with the same
   sub-structure as `Kubacki/` (`warn/`, `no_warn/`, `testrun/`).
2. Start each profile from the closest file in [`examples/profiles/`](../examples/profiles)
   or from `python main.py --dump-default-profile`. Field reference:
   [`config/run_profile/README.md`](../config/run_profile/README.md).
3. If the study has paired conditions, add a consistency test modelled on
   `tests/config/test_study_profile_pairs.py`.
4. `*.xlsx` and `*.csv` are git-ignored repository-wide. Never commit personal
   participant data.
