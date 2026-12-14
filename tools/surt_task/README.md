# SURT Single Task Web App (Redesign Fork)

This repository is a **fork of the original SURT branch/project**, adapted with a **new visual design** and simplified to a single-task workflow.

## What changed in this fork

- Consolidated to one maintained task page: `surt_single_task.html`
- Removed legacy dual-task files and related assets
- Updated stimulus design for stronger visual accessibility
- Removed dependency on the old logo from the UI
- Added stronger distractor variability with guaranteed mixed shapes per trial

## Features

- Single-task SURT with four selectable quadrants
- Configurable trial count, distractors, stimulus timeout, and total trial time
- Color-blind-friendly target/distractor palette
- Mixed distractor shapes per trial (square, circle, diamond, target-like)
- CSV export of trial-by-trial responses and timeouts
- `surt_single_task_8_rect.html` additionally exports `TrialStart_epoch_ms` (absolute trial start, Unix epoch in ms, device clock) to align trials with simulator logs via wall-clock time
- Works fully client-side (no backend)

## Parameters

| Setting | Description |
|---|---|
| `Participant ID` | Identifier used in the exported CSV filename |
| `Number of Trials` | Number of trial cycles to run |
| `Distractors per Trial` | Number of distractor shapes shown each trial |
| `Stimulus Timeout (ms)` | Stimulus response window in milliseconds |
| `Total Trial Time (ms)` | Full trial duration in milliseconds |

## Usage

1. Open `surt_single_task.html` in a modern browser.
2. Configure task parameters.
3. Press **Start Task**.
4. At stop/completion, save the generated CSV.

## Notes

- This fork intentionally removes prior dual-task pages to reduce maintenance complexity.
- Distractor rendering is configured to avoid single-shape dominance by forcing early per-trial shape diversity.

## License

MIT License — see `LICENSE`.

## Maintainer

Developed and maintained by Roberta Presta - HumaDes @ Scienza Nuova - Università degli Studi Suor Orsola Benincasa.
Contact: roberta.presta@unisob.na.it
