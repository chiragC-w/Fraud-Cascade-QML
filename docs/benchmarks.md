# Benchmark reproduction and verification

[Quick start](../README.md#quick-start) · [Portal setup](setup.md) · [Legacy console](legacy-streamlit.md) · [Troubleshooting](troubleshooting.md)

> **Choose your path**
> - **A - Just run tests and the synthetic demo:** no downloaded data. "About 10 minutes" is not verified; timing depends on installation and hardware.
> - **B - Reproduce the real-data benchmark:** needs `creditcard.csv`. Plan for hours; total runtime is not measured here.
> - **C - Use your own data:** other feature sets need retraining; read [the CSV requirements](legacy-streamlit.md#using-your-own-data) first.

## Manual research workflow

**Prerequisites first:** install Git and Python **3.11+** (3.13 recommended). Installer instructions are not verified here. Minimum free disk space and RAM are **not verified**; do not interpret the bounded benchmark as a hardware guarantee. Check free disk with `Get-PSDrive -PSProvider FileSystem`; check RAM with `Get-CimInstance Win32_ComputerSystem | Select-Object TotalPhysicalMemory` (bytes). The RAM query was denied in the verification sandbox; use Windows Settings -> System -> About if access is denied.

Use **Windows PowerShell**. Start in a writable parent folder where `Fraud-Cascade-QML` does not exist. Steps 1-3 run there; step 4 enters the clone. All later commands in this guide run from that clone's root unless stated otherwise. Each numbered step is one command:

1. `python --version` - check for Python 3.11 or newer.
2. `git --version` - check Git; verified version was `git version 2.56.0.windows.2` (an exact Git version requirement is not verified).
3. `git clone https://github.com/chiragC-w/Fraud-Cascade-QML.git` - download the repository; expect `Cloning into 'Fraud-Cascade-QML'...`.
4. `Set-Location .\Fraud-Cascade-QML` - enter the repository; normally no output.
5. `python -m venv .venv` - create an isolated Python environment; expect `.venv` to exist, normally no output.
6. `.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.txt` - install pinned dependencies; expect successful installation, exit code 0.
7. `.\.venv\Scripts\python.exe -m pytest tests -q` - run tests; expect all tests to pass (dependency warnings may appear).
8. `.\.venv\Scripts\python.exe -m src.run fresh --run-id synthetic-check --synthetic --smoke` - create and evaluate a small synthetic experiment; expect eight `Running ...` stages and `Completed ...\runs\synthetic-check`.
9. `.\.venv\Scripts\python.exe -m src.verify_run --run-id synthetic-check` - verify saved synthetic evidence and HTTP scoring; expect `PASS: 16 saved metric sets; repeat evaluation refused; HTTP score matches offline; SYNTHETIC - not ULB data`.
10. `.\.venv\Scripts\python.exe -c "from pathlib import Path; from src.data.prepare import synthetic_data; Path('service-data').mkdir(exist_ok=True); synthetic_data(20,0.1,42).to_csv(Path('service-data/demo.csv'),index=False)"` - create a tiny upload example; expect `service-data/demo.csv`, normally no output.

Continue with [the legacy console guide](legacy-streamlit.md) to open the app and upload `service-data/demo.csv` as **synthetic**. These generated scores are not real fraud-performance evidence. Use a new run ID each time you repeat step 8. See [run IDs and recovery](#run-the-benchmark).

## Reading the results

Fraud-Cascade-QML is a hybrid quantum-classical fraud-detection research prototype using the ULB credit-card dataset. It is **not validated for operational use**. A **QSVM** is a quantum-kernel support vector machine, simulated here; a **cascade** first scores classically and sends selected uncertain transactions to a second scorer. **PR-AUC** describes precision-recall ranking performance; this project reports average precision (AP). The quantum cascade **did NOT beat the classical baselines on PR-AUC**: stratified AP was **0.820572** versus classical-only **0.856142** and RBF cascade **0.821819**; time-ordered AP was **0.776509** versus **0.792987** and **0.792646**, respectively. RBF means radial basis function, a classical kernel. See the [completed benchmark report](ulb_benchmark_report.md) for intervals and caveats; not every difference is statistically significant.

## Result plots

The first two rows use the completed `ulb-20261212-resumable` benchmark. The last row uses generated transactions from `runs/demo` and demonstrates the workflow only.

| Test set | Precision–recall | ROC | AP and 95% CI | Confusion matrices |
| --- | --- | --- | --- | --- |
| ULB stratified | [PR curves](figures/ulb-stratified-pr.png) | [ROC curves](figures/ulb-stratified-roc.png) | [AP bars](figures/ulb-stratified-ap.png) | [Counts](figures/ulb-stratified-confusion.png) |
| ULB time-ordered | [PR curves](figures/ulb-time_ordered-pr.png) | [ROC curves](figures/ulb-time_ordered-roc.png) | [AP bars](figures/ulb-time_ordered-ap.png) | [Counts](figures/ulb-time_ordered-confusion.png) |
| Synthetic stratified | [PR curves](figures/synthetic-stratified-pr.png) | [ROC curves](figures/synthetic-stratified-roc.png) | [AP bars](figures/synthetic-stratified-ap.png) | [Counts](figures/synthetic-stratified-confusion.png) |

Each panel compares classical only, the RBF control and the simulated quantum cascade. Matrix rows are actual classes and columns are predictions. Shading uses a logarithmic scale to keep rare errors visible. AP bars show saved per-model bootstrap intervals. Use the [paired differences](ulb_benchmark_report.md) for comparisons.

From the repository root with dependencies installed, regenerate available panels with

```sh
python docs/plot_evidence.py runs/ulb-20261212-resumable/stratified runs/ulb-20261212-resumable/time_ordered runs/demo
```

The script skips missing archives, leaving existing images untouched. It checks the SHA-256 of `reports/test_score_evidence.npz` against `reports/results.json`, verifies AP, ROC AUC and confusion counts at the saved thresholds, then draws curves from the saved test labels and scores. No training or threshold selection runs. Use `--output scratch/plots` for another experiment to avoid replacing the published figures.

## Requirements

Windows and Python 3.13.17 are the inspected environment. Git, network access to GitHub and the package index, and a writable clone are needed. Python dependencies are in `requirements.txt`; direct and transitive dependencies are pinned with SHA-256 hashes. Minimum disk/RAM and peak benchmark memory are **not verified**. The real-data benchmark copies the CSV into both split directories and writes models/checkpoints/evidence, so allow space beyond the CSV itself. Full benchmark runtime: **not measured**. The synthetic smoke run measured **48.94 seconds**, excluding dependency installation, on this Windows verification machine; this is not a ULB runtime estimate. Native Linux and macOS setup has not been exercised on this Windows machine. See [platform verification](platform-verification.md).

## Setup

Follow manual research workflow steps 1-7. Activate the environment before launching the app as shown in [the legacy console guide](legacy-streamlit.md). The explicit `.\.venv\Scripts\python.exe` path in the other commands selects the isolated interpreter. `python -m pytest tests -q` is the test command when `python` refers to that environment; the full path above avoids ambiguity. Installing packages does not provide real data or trained models. For the synthetic demo, finish steps 8-10. The smoke profile uses 1,000 synthetic rows, two folds/trials, one seed, two autoencoder epochs and 20 bootstrap resamples; it is not the ULB benchmark.

## What Git excludes

| Missing item | Why it is absent / how to create it |
|---|---|
| `data/raw/creditcard.csv` | Git ignores raw data. [Download and verify the CSV](#get-the-data) locally. |
| `runs/` | Generated experiment state is gitignored; manual research workflow step 8 or [the benchmark procedure](#run-the-benchmark) creates it. |
| Trained models | Generated binary artifacts are excluded; training creates them inside the selected run. Only load models from a trusted operator: joblib can execute code. |
| Row-level test scores | New score evidence lives under ignored `runs/`; one-time evaluation creates each split's `reports/test_score_evidence.npz`. The tracked historical `reports/` contains synthetic aggregates and validation arrays, not the ULB test-score evidence. |
| API keys | Secrets are not bundled; generate a session-only key in [the legacy console guide](legacy-streamlit.md). |
| SQLite databases | Private runtime state is ignored; starting the backend creates `service-data/backend.sqlite3`, then uploads/jobs/reviews populate it. |

## Get the data

Download and extract `creditcard.csv` from [Kaggle's ULB Credit Card Fraud Detection dataset](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud). Kaggle account/download steps are not verified here. From the clone root, create the destination:

```powershell
New-Item -ItemType Directory -Force data/raw
```

This creates `data/raw`; place the extracted file there using File Explorer, giving `data/raw/creditcard.csv`. Then compute its SHA-256 (a fingerprint of the exact file bytes):

```powershell
Get-FileHash -Algorithm SHA256 data/raw/creditcard.csv
```

Expected hash, case-insensitive: `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89`. This was read from the existing run's `preregistration.json` (`raw_sha256`) and agrees with the [benchmark report](ulb_benchmark_report.md). A different hash means different bytes: stop and check the download/extraction; do not claim exact reproduction.

## Run the benchmark

A **frozen run** is an experiment whose selected models, configuration and thresholds are sealed with hashes before test evaluation. Never overwrite it or tune from its test results. The benchmark freezes both splits before either one-time test evaluation. Evaluation access is locked after it starts; a fresh run ID is not permission to retune against the same test set.

After you [verify the CSV](#get-the-data) in a fresh clone, run the following command.

```powershell
.\.venv\Scripts\python.exe -m src.benchmark --run-id ulb-20261212-resumable --csv data/raw/creditcard.csv --trials 15 --bounded
```

This creates both stratified and time-ordered 60/20/20 experiments, prints `Preregistered ...`, and ultimately `Completed .../benchmark.md`. Command/options verified by reading `src/benchmark.py`; the full benchmark was **not rerun** for this guide. It uses 15 trials, 3 folds, 3 quantum seeds (42, 43, 44), a 15,000-row stratified fit cap for full-feature RBF-SVM, 128 MB RBF cache, four estimator workers and two BLAS/Torch threads. Compared with the blueprint: 50 trials, five folds and five seeds are reduced; other full-strength estimators retain full fit folds. Quantum held-fold scoring is chunked at 256 rows. No new circuit/scaling sweep or hardware/HQNN/QAOA experiment is performed. See [budget deviations](ulb_benchmark_report.md).

Run IDs start with a letter/digit, contain only letters/digits/underscores/hyphens, and are at most 80 characters. The example ID is literal and also required by the frontend verifier. **If it already exists, do not start it again or delete it.** For a genuinely new experiment choose an unused ID, for example `ulb-20261213-bounded`, and substitute that ID in subsequent model mappings and resume commands. This will not work with the hardcoded frontend verifier ([integration verifiers](#tests-and-verification)).

After an interrupted benchmark, resume the same registered run:

```powershell
.\.venv\Scripts\python.exe -m src.benchmark --run-id ulb-20261212-resumable --resume
```

This checks source/config/package identities and skips completed checkpoints. It cannot resume cancelled runs. If evaluation failed before hashed score evidence was saved, it stops rather than reopening the test labels. Inspect that run's logs; do not delete lock/evaluation markers to bypass protection. Do not resume completed runs.

Unlike the historical command in [the resume record](ulb_benchmark_status.md), the fresh-clone command omits `--split-reference`: the cancelled historical run is not in Git. This removes the historical split-array comparison, not the configured split methods/seeds. Synthetic `src.run fresh` does not support resume; inspect its logs and use an unused ID after a failure.

## Reproducibility

Configuration fixes base/split seed 42; the blueprint lists quantum seeds 42-46, bounded ULB uses 42-44, and smoke uses 42. New runs record source hashes, resolved packages and configuration. Frozen folders under `runs/` must never be overwritten. Preserve each run together with its environment and provenance; exact cross-platform numerical identity is not verified.

To check the synthetic run's manifest and every listed artifact **without loading model binaries**, run this at the clone root after manual research workflow step 8:

```powershell
.\.venv\Scripts\python.exe -c "import json,hashlib; from pathlib import Path; r=Path('runs/synthetic-check'); h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest(); m=r/'reports/model_manifest.json'; assert h(m)==json.loads((r/'reports/freeze_marker.json').read_text())['manifest_sha256']; a=json.loads(m.read_text())['artifacts']; assert all(h(r/p)==v for p,v in a.items()); print('PASS: manifest and',len(a),'artifact hashes')"
```

This prints a PASS line only if the hashes match. To check a ULB split instead, replace the literal `runs/synthetic-check` with `runs/ulb-20261212-resumable/stratified` or `runs/ulb-20261212-resumable/time_ordered` after [the benchmark procedure](#run-the-benchmark). Serving also validates manifest coverage and artifact hashes before loading. The manual workflow’s `src.verify_run` additionally checks saved score evidence/metrics and HTTP parity; it does not reopen sealed test labels. Do not rerun benchmark evaluation to verify hashes.

## Tests and verification

**Tests alone work from GitHub:** manual research workflow step 7 requires no downloaded data or models. The following two integration verifiers require frozen artifacts, use fixed synthetic inputs, and do not retrain or evaluate ULB test data:

```powershell
.\.venv\Scripts\python.exe -m src.serve.verify_backend --run ulb-20261212-resumable/stratified
.\.venv\Scripts\python.exe -m app.verify_flow
```

The backend verifier checks quantum cascade/offline parity, authentication, rejected uploads, 1,000-row restart recovery and persisted reviews/audit; success prints `PASS: ...`. The frontend-flow verifier checks default classical/offline parity, 300-row recovery and review/export persistence; success prints evidence JSON and an `Evidence:` path. It hardcodes `ulb-20261212-resumable/stratified`, so [the benchmark procedure](#run-the-benchmark) must use that ID on a fresh clone. Neither verifier downloads missing models. Historical passing evidence and limitations are in [frontend verification](frontend.md) and [backend verification](backend.md); they are distinct from this guide's fresh-clone checks.
