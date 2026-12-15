# SURT secondary task

SURT (Surrogate Reference Task) is a visual search task: the participant looks for a
target among similar shapes and selects the part of the screen that contains it.
Driving studies use it as a standardised secondary task that keeps eyes and hands
busy.

This folder contains two browser pages with the task and a script that evaluates
their results. The pages run without installation and without a server. They are
independent of the control loop.

| File | Purpose |
|---|---|
| `surt_single_task.html` | Task with 4 fields (2 columns, 2 rows) |
| `surt_single_task_8_rect.html` | Task with 8 fields (4 columns, 2 rows). Also records the absolute start time of each trial. |
| `analyze_surt.py` | Statistics and plot of one result file |

## Run the task

1. Open one of the HTML files in a browser.
2. Set the parameters and press **Start Task**.
3. Click any field. This starts the first trial.
4. Click the field that contains the target. A trial without a click ends after the
   stimulus timeout.
5. Save the CSV file when the task ends or after you press **Stop**. If you cancel the
   save dialog, the page offers no second chance and the data is lost.

| Parameter | 4 fields | 8 fields | Meaning |
|---|---|---|---|
| Participant ID | `P01` | `P01` | Start of the file name |
| Number of Trials | 100 | 300 | Number of trials |
| Distractors per Trial | 60 | 600 | Number of other shapes |
| Stimulus Timeout (ms) | 1500 | 1000 | Time to answer |
| Total Trial Time (ms) | 2000 | 1250 | Time from one trial to the next |
| Random Seed | `12345` | `12345` | The same seed gives the same sequence of random numbers. Change it if a participant does the task more than once. |

The numbers are the default values of the pages.

## Result file

The file name is `<Participant ID>_<yymmdd>_<HHMM>.csv`. One row per trial:

| Column | Meaning |
|---|---|
| `Trial` | Trial number, starting at 1 |
| `TargetQuadrant` | Field with the target |
| `ClickedQuadrant` | Clicked field, `null` after a timeout |
| `Correct` | `true` or `false` |
| `ResponseTime_ms`, `ResponseTime_s` | Time from the display to the click, `null` after a timeout |
| `Timeout` | `true` if there was no click in time |
| `TrialStart_epoch_ms` | Only with 8 fields: start of the trial in ms since 1970-01-01 UTC, clock of the device that shows the page |

**Combination with a recorded run.** `telemetry.csv` contains no absolute time, so
the trials cannot be assigned to its rows directly. `created_at` in
`run_metadata.json` gives the end of the recording with a resolution of one second.
If you need an exact assignment, plan a common marker before the experiment.

## Evaluate a result file

Needs matplotlib (extra `plotting`):

```bash
python tools/surt_task/analyze_surt.py P01_260101_1030.csv --no-show
```

| Option | Default | Meaning |
|---|---|---|
| `--window N` | 5 | Number of trials in the rolling score |
| `--max-rt MS` | 3000 | Response time that counts as speed 0 |
| `--no-show` | off | Save the plot without opening a window |

Without a file name the script takes any CSV file in the current directory. It prints
hits, timeouts, wrong clicks and response times, and saves
`<file name>_analysis.png` next to the CSV file.

The script also prints a "Distraction Score" from 0 to 100:

```text
speed = max(0, 1 - mean response time / max-rt)
score = 100 * (hit rate + speed) / 2
```

It assumes that a participant who is good at the secondary task pays less attention
to driving. This score and its limits (50 and 75) are not a standard measure. Report
hit rate and response time instead.

## License

MIT License, see [`LICENSE`](LICENSE).

## Attribution

The task is a redesigned fork of the original SURT project, reduced to a single task.

Developed and maintained by Roberta Presta - HumaDes @ Scienza Nuova - Università degli Studi Suor Orsola Benincasa.
Contact: roberta.presta@unisob.na.it
