# Reproducibility repair verification

Scope: reproducibility only, following the [archived audit](archive/audit-2026-12-11.md). No frontend changes or new model methods. Historical reports, data, and models were preserved. Scientific and deployment acceptance gaps in the original audit remain unless explicitly addressed here.

## Reviewed existing changes

Commit `dbddb52` retains the existing freeze guards, serializable mutual-information reducer, corrected Isolation Forest preprocessing, input/probability validation, observed bootstrap difference, and saved future score evidence, with regression tests. The initial working tree passed 50 tests; the committed subset passed 48 after excluding two exploratory audit tests and their untracked stress-audit module. Those exploratory reports/module were not committed. The original test file was backed up outside the repository before selecting the subset. The existing decision-log edit and unrelated project edits remain uncommitted.

## Implementation

- `d4fc9f7`: portable setup/runner, unique `runs/<run_id>/` output root, per-run config/logs/source hashes/resolved package versions, selected-run serving, saved-result/HTTP verification, and Windows/Ubuntu CI at repository root.
- `1da9bdf`: exclusive evaluation-start marker prevents concurrent holdout access; data metadata joins the frozen manifest checks.
- Existing run IDs, even failed/incomplete runs, cannot be reused. The historical re-freeze/force-evaluation options cannot reopen evaluated experiments. Preparation, training and diagnostics refuse frozen output roots; existing performance reports cannot be overwritten.
- Diagnostics execute before freeze. The first evaluation and report complete a newly created run. Serving requires its completion marker and verifies manifest artifacts before loading models.
- Fresh runs explicitly use generated synthetic data, never a repository raw CSV. A smoke profile reduces compute for reproducibility verification and is recorded in each run's config/completion marker. It is not a scientific benchmark.

## Commands

From `fraud-cascade-qml`, with Python 3.13:

```text
python run.py --run-id my-synthetic-check --synthetic --smoke
.venv\Scripts\python.exe -m src.run serve --run-id my-synthetic-check
.venv\Scripts\python.exe -m src.verify_run --run-id my-synthetic-check
.venv\Scripts\python.exe -m pytest tests -q
```

The first command creates the environment and installs dependencies, then runs the entire smoke pipeline without Make. Omit `--smoke` to run the full configured experiment in a new run ID. On POSIX use `.venv/bin/python`. The already-installed-environment equivalent is `python -m src.run fresh --run-id my-synthetic-check --synthetic --smoke`.

## Final-source clean-clone evidence

Clean source clone: `<temp>\fraud-cascade-qml-repro-final`, made with `git clone --no-hardlinks` at `1da9bdf`. No source patches or local frozen artifacts were copied into it. Commands below used the isolated Python 3.13 environment previously installed from `requirements.lock` in `fraud-cascade-qml-audit-clean`; no dependency or source overrides were used.

| Command | Observed result |
|---|---|
| `<isolated-python> -m src.run fresh --run-id final-synthetic --synthetic --smoke` | Exit 0; all eight stages completed: prepare, QSVM, baselines, circuit diagnostics, scaling, freeze, evaluate, report |
| `<isolated-python> -m pytest tests -q` | 58 passed in 19.96s |
| `<isolated-python> -m pip check` | No broken requirements found |
| `<isolated-python> -m src.verify_run --run-id final-synthetic` | PASS: 16 saved metric sets; repeat evaluation refused; HTTP score matches offline; SYNTHETIC - not ULB data |
| Repeat fresh command with `final-synthetic` | Refused with WinError 183 / existing directory; no reuse |
| `git diff --exit-code -- reports docs/data_card.md configs/experiment.yaml` | No changes, exit 0 |
| `git status --porcelain` | Empty after execution; generated run directory is ignored |
| Original workspace manifest SHA-256 comparison | Historical artifact mismatches: [] |

The actual HTTP check starts the selected-run server on a temporary localhost port, compares `/score` with offline inference, and stops it. Metric verification uses the saved `test_score_evidence.npz`; it never reloads sealed holdout labels. Generated results and stage logs remain in `fraud-cascade-qml-repro-final/fraud-cascade-qml/runs/final-synthetic/` outside the original workspace. No new predictive-performance claims are made.

## Remaining limits

- Verification covers the documented synthetic smoke profile, not the full 50-trial/five-seed experiment or ULB data. Smoke settings use 1,000 rows, 5% simulated fraud, two folds/trials, one quantum seed, two AE epochs and 20 bootstrap resamples.
- The root CI workflow is committed but has not been run on hosted GitHub Windows/Ubuntu runners in this session. Local verification was Windows/Python 3.13.
- Installation requires network/package availability. Current installs use the hash-pinned `requirements.txt`. Each run still records `requirements.resolved.txt`. Exact timing and cross-platform floating-point identity are not promised.
- The legacy Dockerfile still expects separately supplied models/data; the verified reproduction/serving path is the Python command above.
- Historical missing row-score evidence cannot be repaired retroactively. The original audit's temporal validation, diagnostics/ablation completeness, API contract, monitoring/security and real-data accuracy findings remain outside this change.

## One-command setup evidence

A separate clone, `<temp>\fraud-cascade-qml-repro-clean`, was created at `d4fc9f7` with no virtual environment or local artifacts. Executed:

```text
python run.py --run-id clean-synthetic --synthetic --smoke
```

Exit 0. It created its own `.venv`, installed all dependencies, executed all eight stages, and printed `Completed ...\runs\clean-synthetic`. Full setup/stage output is retained in that clone's `clean-run.log` and run logs. PowerShell captured pip's update notice as a NativeCommandError display record, but the native command exited 0 and the pipeline completed. The subsequent atomic-reservation change at `1da9bdf` was independently verified by the final-source clean-clone run above. No Make command was used in either successful run.
