# Contributing

Changes reach `main` through pull requests (PRs) only. This page describes the way from a clone to a merged PR.

## 1. Set up

Follow the quick start in [`README.md`](README.md). Then check that the starting point works:

```bash
python -m pytest
python -m ruff check .
```

Both have to pass before you change anything. The project needs Python 3.11; on Windows, `py -3.11` selects it outside a virtual environment.

## 2. Create a branch

```bash
git switch main
git pull
git switch -c feature/short-description
```

Use a prefix such as `feature/`, `fix/`, `docs/` or `refactor/`. Without write access to the repository, work in a fork.

Keep one topic per branch. For a larger change, open an issue or talk to the maintainer first.

## 3. Make the change

- New setting, algorithm, backend or state: follow [`docs/extending.md`](docs/extending.md). It lists the steps that fail without an error message.
- Conventions: [`docs/style_guide.md`](docs/style_guide.md).
- Tests: [`docs/test_organization.md`](docs/test_organization.md).
- Update the document that describes the changed behavior in the same PR.
- Do not change the profiles of a finished study in `studies/`. Copy them instead.

Never commit participant data, run logs (`runs/`), passwords or absolute paths of your own PC.

## 4. Check locally

```bash
python -m ruff check .
python -m pytest
python -m interrogate -c pyproject.toml .
python -m codespell --toml pyproject.toml
```

`ruff` and `pytest` have to pass. `interrogate` (missing docstrings) and `codespell` (typing errors) only give hints. `python -m ruff check . --fix` repairs many findings automatically.

## 5. Open the pull request

```bash
git push -u origin feature/short-description
```

Open the PR against `main` and fill in the template. A draft PR is a good way to get early feedback.

A good PR:

- does one thing and is small enough to review in one sitting,
- has a title that works as a commit message, for example "Limit the wheel force during re-engage",
- says why the change is needed, what a user will notice, and how you tested it,
- contains tests for changed behavior.

**Changes that can affect the real wheel** (force feedback, controllers, takeover detection, watchdog, state machine, hardware settings) need a test on the rig before the merge. Describe in the PR the rig, the profile, what you did and what you observed. If you have no access to the rig, say so in the PR, so that somebody else can run the test. Read [`docs/safety.md`](docs/safety.md) first, and agree on the test with the lab supervisor.

## 6. Review and merge

`main` is protected:

| Rule | What it means for you |
|---|---|
| One approving review | Somebody other than the person who pushed last has to approve. A new push removes an existing approval |
| Conversations resolved | Answer every review comment and mark it as resolved |
| Required check `ruff / interrogate / codespell` | This one job also runs `pytest`. If it is red, open the log to see which step failed |
| Branch up to date | If `main` has moved on, use "Update branch" in the PR, or merge `main` into your branch |
| Squash merge only | All commits of the PR become one commit on `main`. The PR title becomes its title. The branch is deleted after the merge |

The maintainer updates [`CHANGELOG.md`](CHANGELOG.md) at release time from the PR descriptions. Do not edit it in your PR, but describe changes that a user will notice.

## Reporting a problem

Open an issue with the commit or version, the profile, the steps and the console output. `app.log`, `run_metadata.json` and `events.csv` from the run directory help. Remove personal data first.
