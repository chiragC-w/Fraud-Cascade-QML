# CodeRed: hybrid fraud-detection research

> **Choose your path**
> - **A Ã¢â‚¬â€ Just run tests and the synthetic demo:** no downloaded data. Ã¢â‚¬Å“About 10 minutesÃ¢â‚¬Â is not verified; timing depends on installation and hardware.
> - **B Ã¢â‚¬â€ Reproduce the real-data benchmark:** needs `creditcard.csv`. Plan for hours; total runtime is not measured here.
> - **C Ã¢â‚¬â€ Use your own data:** other feature sets need retraining; read section 9 first.

## Quick start Ã¢â‚¬â€ Works from GitHub alone

**Prerequisites first:** install Git and Python **3.13.17** (the exact Windows version inspected). Installer instructions are not verified here. Minimum free disk space and RAM are **not verified**; do not interpret the bounded benchmark as a hardware guarantee. Check free disk with `Get-PSDrive -PSProvider FileSystem`; check RAM with `Get-CimInstance Win32_ComputerSystem | Select-Object TotalPhysicalMemory` (bytes). The RAM query was denied in the verification sandbox; use Windows Settings Ã¢â€ â€™ System Ã¢â€ â€™ About if access is denied.

Use **Windows PowerShell**. Start in a writable parent folder where `credit-codered` does not exist. Steps 1Ã¢â‚¬â€œ3 run there; step 4 enters the clone. All later commands in this README run from that clone's root unless stated otherwise. Each numbered step is one command:

1. `python --version` Ã¢â‚¬â€ check Python; expected `Python 3.13.17`.
2. `git --version` Ã¢â‚¬â€ check Git; verified version was `git version 2.56.0.windows.2` (an exact Git version requirement is not verified).
3. `git clone https://github.com/chiragC-w/credit-codered.git` Ã¢â‚¬â€ download the repository; expect `Cloning into 'credit-codered'...`.
4. `Set-Location .\credit-codered` Ã¢â‚¬â€ enter the repository; normally no output.
5. `python -m venv .venv` Ã¢â‚¬â€ create an isolated Python environment; expect `.venv` to exist, normally no output.
6. `.\.venv\Scripts\python.exe -m pip install -r requirements.lock` Ã¢â‚¬â€ install pinned dependencies; expect successful installation, exit code 0.
7. `.\.venv\Scripts\python.exe -m pytest tests -q` Ã¢â‚¬â€ run tests; expect **88 passed** (dependency warnings may appear).
8. `.\.venv\Scripts\python.exe -m src.run fresh --run-id synthetic-check --synthetic --smoke` Ã¢â‚¬â€ create and evaluate a small synthetic experiment; expect eight `Running ...` stages and `Completed ...\runs\synthetic-check`.
9. `.\.venv\Scripts\python.exe -m src.verify_run --run-id synthetic-check` Ã¢â‚¬â€ verify saved synthetic evidence and HTTP scoring; expect `PASS: 16 saved metric sets; repeat evaluation refused; HTTP score matches offline; SYNTHETIC - not ULB data`.
10. `.\.venv\Scripts\python.exe -c "from pathlib import Path; from src.data.prepare import synthetic_data; Path('service-data').mkdir(exist_ok=True); synthetic_data(20,0.1,42).to_csv(Path('service-data/demo.csv'),index=False)"` Ã¢â‚¬â€ create a tiny upload example; expect `service-data/demo.csv`, normally no output.

Continue with section 7 to open the app and upload `service-data/demo.csv` as **synthetic**. These generated scores are not real fraud-performance evidence. Do not rerun step 8 with the same ID; see section 6.

## 1. What this is Ã¢â‚¬â€ Works from GitHub alone

CodeRed is a hybrid quantum-classical fraud-detection research prototype using the ULB credit-card dataset. It is **not validated for operational use**. A **QSVM** is a quantum-kernel support vector machine, simulated here; a **cascade** first scores classically and sends selected uncertain transactions to a second scorer. **PR-AUC** describes precisionÃ¢â‚¬â€œrecall ranking performance; this project reports average precision (AP). The quantum cascade **did NOT beat the classical baselines on PR-AUC**: stratified AP was **0.820572** versus classical-only **0.856142** and RBF cascade **0.821819**; time-ordered AP was **0.776509** versus **0.792987** and **0.792646**, respectively. RBF means radial basis function, a classical kernel. See the [completed benchmark report](docs/ulb_benchmark_report.md) for intervals and caveats; not every difference is statistically significant.

## 2. Requirements Ã¢â‚¬â€ Works from GitHub alone

Windows and Python 3.13.17 are the inspected environment. Git, network access to GitHub and the package index, and a writable clone are needed. Python dependencies are in `requirements.lock`; direct dependencies are pinned, but transitive dependencies are not globally hash-locked. Minimum disk/RAM and peak benchmark memory are **not verified**. The real-data benchmark copies the CSV into both split directories and writes models/checkpoints/evidence, so allow space beyond the CSV itself. Full benchmark runtime: **not measured**. The synthetic smoke run measured **48.94 seconds**, excluding dependency installation, on this Windows verification machine; this is not a ULB runtime estimate. Linux/macOS commands and installation are **not verified in this change** and are intentionally omitted. Existing Ubuntu CI configuration is not evidence of a run in this session.

## 3. Setup Ã¢â‚¬â€ Works from GitHub alone

Follow quick-start steps 1Ã¢â‚¬â€œ7. No activation is required: the explicit `.\.venv\Scripts\python.exe` path always selects the isolated interpreter. `python -m pytest tests -q` is the test command when `python` refers to that environment; the full path above avoids ambiguity. Installing packages does not provide real data or trained models. For the synthetic demo, finish steps 8Ã¢â‚¬â€œ10. The smoke profile uses 1,000 synthetic rows, two folds/trials, one seed, two autoencoder epochs and 20 bootstrap resamples; it is not the ULB benchmark.

## 4. What is NOT in Git Ã¢â‚¬â€ Works from GitHub alone

| Missing item | Why it is absent / how to create it |
|---|---|
| `data/raw/creditcard.csv` | Raw data is gitignored; download it yourself in section 5. |
| `runs/` | Generated experiment state is gitignored; quick-start step 8 or section 6 creates it. |
| Trained models | Generated binary artifacts are excluded; training creates them inside the selected run. Only load models from a trusted operator: joblib can execute code. |
| Row-level test scores | New score evidence lives under ignored `runs/`; one-time evaluation creates each split's `reports/test_score_evidence.npz`. The tracked historical `reports/` contains synthetic aggregates and validation arrays, not the ULB test-score evidence. |
| API keys | Secrets are not bundled; generate a session-only key in section 7. |
| SQLite databases | Private runtime state is ignored; starting the backend creates `service-data/backend.sqlite3`, then uploads/jobs/reviews populate it. |

## 5. Get the data Ã¢â‚¬â€ Needs data/benchmark first

Download and extract `creditcard.csv` from [Kaggle's ULB Credit Card Fraud Detection dataset](https://www.kaggle.com/datasets/mlg-ulb/creditcardfraud). Kaggle account/download steps are not verified here. From the clone root, create the destination:

```powershell
New-Item -ItemType Directory -Force data/raw
```

This creates `data/raw`; place the extracted file there using File Explorer, giving `data/raw/creditcard.csv`. Then compute its SHA-256 (a fingerprint of the exact file bytes):

```powershell
Get-FileHash -Algorithm SHA256 data/raw/creditcard.csv
```

Expected hash, case-insensitive: `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89`. This was read from the existing run's `preregistration.json` (`raw_sha256`) and agrees with the [benchmark report](docs/ulb_benchmark_report.md). A different hash means different bytes: stop and check the download/extraction; do not claim exact reproduction.

## 6. Run the benchmark Ã¢â‚¬â€ Needs data/benchmark first

A **frozen run** is an experiment whose selected models, configuration and thresholds are sealed with hashes before test evaluation. Never overwrite it or tune from its test results. The benchmark freezes both splits before either one-time test evaluation. Evaluation access is locked after it starts; a fresh run ID is not permission to retune against the same test set.

On a fresh clone with section 5 complete, run:

```powershell
.\.venv\Scripts\python.exe -m src.benchmark --run-id ulb-20261212-resumable --csv data/raw/creditcard.csv --trials 15 --bounded
```

This creates both stratified and time-ordered 60/20/20 experiments, prints `Preregistered ...`, and ultimately `Completed .../benchmark.md`. Command/options verified by reading `src/benchmark.py`; the full benchmark was **not rerun** for this README. It uses 15 trials, 3 folds, 3 quantum seeds (42, 43, 44), a 15,000-row stratified fit cap for full-feature RBF-SVM, 128 MB RBF cache, four estimator workers and two BLAS/Torch threads. Compared with the blueprint: 50 trials, five folds and five seeds are reduced; other full-strength estimators retain full fit folds. Quantum held-fold scoring is chunked at 256 rows. No new circuit/scaling sweep or hardware/HQNN/QAOA experiment is performed. See [budget deviations](docs/ulb_benchmark_report.md).

Run IDs start with a letter/digit, contain only letters/digits/underscores/hyphens, and are at most 80 characters. The example ID is literal and also required by the frontend verifier. **If it already exists, do not start it again or delete it.** For a genuinely new experiment choose an unused ID, for example `ulb-20261213-bounded`, and substitute that ID in subsequent model mappings and resume commands. This will not work with the hardcoded frontend verifier (section 12).

After an interrupted benchmark, resume the same registered run:

```powershell
.\.venv\Scripts\python.exe -m src.benchmark --run-id ulb-20261212-resumable --resume
```

This checks source/config/package identities and skips completed checkpoints. It cannot resume cancelled runs. If evaluation failed before hashed score evidence was saved, it stops rather than reopening the test labels. Inspect that run's logs; do not delete lock/evaluation markers to bypass protection. Do not resume completed runs.

Unlike the historical command in [the resume record](docs/ulb_benchmark_status.md), the fresh-clone command omits `--split-reference`: the cancelled historical run is not in Git. This removes the historical split-array comparison, not the configured split methods/seeds. Synthetic `src.run fresh` does not support resume; inspect its logs and use an unused ID after a failure.

## 7. Run the app Ã¢â‚¬â€ Needs data/benchmark first

A completed **synthetic** run from the quick start is sufficient; ULB data is optional for opening the app. In PowerShell at the clone root, set these values for the current session only. Never put credentials in files, source control, browser widgets or URLs.

```powershell
$env:CODERED_API_KEYS = & .\.venv\Scripts\python.exe -c "import json,secrets; print(json.dumps({'analyst':secrets.token_urlsafe(32)}))"
$env:CODERED_UI_PRINCIPAL = 'analyst'
$env:CODERED_MODEL_RUNS = '{"default":"synthetic-check"}'
.\.venv\Scripts\python.exe -m app.launch
```

The first command generates a secret without displaying it; the next two select its owner and the completed model run. The last starts the backend and Streamlit UI, prints the local URL and logs directory. Open `http://127.0.0.1:8501`; Ctrl+C stops both. **Classical is the default; quantum research mode requires explicit opt-in.** Starting the app never trains or evaluates a benchmark.

After completing section 6, replace the model mapping before launching:

```powershell
$env:CODERED_MODEL_RUNS = '{"default":"ulb-20261212-resumable/stratified","temporal":"ulb-20261212-resumable/time_ordered"}'
```

This selects the two locally generated ULB models. Saved ULB comparisons remain unavailable without these results; Git alone supplies only historical synthetic circuit diagnostics.

For separately managed services, the exact commands (clone root, environment above inherited by both processes) are:

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.serve.api:app --host 127.0.0.1 --port 8000
.\.venv\Scripts\python.exe -m streamlit run app/streamlit_demo.py --server.address 127.0.0.1 --server.headless true --browser.gatherUsageStats false
```

The first runs the backend until stopped; the second belongs in another terminal inheriting the **same** session environment. Use `app.launch` if you are unsure how to provide matching secrets to both processes.

| Environment variable | Meaning |
|---|---|
| `CODERED_API_KEYS` | Required JSON mapping of principal names to distinct secrets of at least 32 characters. |
| `CODERED_UI_PRINCIPAL` | UI identity; use `analyst` as above. Required to disambiguate multiple keys. |
| `CODERED_MODEL_RUNS` | Operator-selected aliases to trusted completed runs inside `runs/`. |
| `CODERED_API_URL` | UI backend address; default `http://127.0.0.1:8000`. Launcher sets it. HTTP allowed only on loopback; redirects refused. |
| `CODERED_STORAGE` | Optional runtime state directory; leave unset for `service-data/`. Other source/data/report/run directories are rejected. |
| `CODERED_RUN_ROOT` | Legacy chosen-run fallback when no model map is set; the run CLI sets it. Leave unset for the commands above. |

See [frontend](docs/frontend.md) and [backend](docs/backend.md) contracts. Preserve principal names across key rotation to retain access to their stored records.

## 8. User flow Ã¢â‚¬â€ Needs data/benchmark first

- **Upload Ã¢â‚¬â€ Dataset upload:** choose the CSV and declare `synthetic` or `real` (a declaration, not proof).
- **Validate Ã¢â‚¬â€ Dataset upload:** click **Validate and upload**; inspect schema checks, preview, hash, duplicates and label conflicts.
- **Score Ã¢â‚¬â€ Dataset upload:** select the saved dataset and frozen model, leave quantum unchecked for classical scoring, then click **Score dataset**.
- **Inspect alerts Ã¢â‚¬â€ Dashboard / Transactions and review:** refresh job progress, inspect counts, filter decisions to `review`, select a transaction; an alert is not confirmed fraud.
- **Record review Ã¢â‚¬â€ Transactions and review:** confirm, dismiss or add a note; the authenticated reviewer and server timestamp are saved separately from uploaded labels.
- **Export Ã¢â‚¬â€ Export:** prepare and download the JSON snapshot; it includes provenance, scores, reviews and audit events, and identifies partial jobs.

## 9. Using your own data Ã¢â‚¬â€ Needs data/benchmark first

Required UTF-8 CSV headers: `Time`, `V1` through `V28`, `Amount`. `Class` is optional for scoring (0 or 1); `transaction_id` is optional and must be unique when provided. All features must be finite numeric values; Time and Amount must be nonnegative. Header order may vary. `Time` is elapsed seconds, not an actual timestamp. Labels are kept separate and do not enter scoring.

Normal bank/payment exports **will be rejected** because their fields do not match the ULB anonymized V1Ã¢â‚¬â€œV28 features. Renaming unrelated columns to V1Ã¢â‚¬â€œV28 does not make their meaning compatible. Using other fields requires retraining on those fields with confirmed labels and adapting the schema/feature pipeline; there is no ready-made retraining workflow for arbitrary exports here. Any history features must use only information available **before each transaction**, never later transactions or outcomes.

Verified in `src/serve/upload.py`, backend handling and rejection tests: missing, extra or duplicate headers are rejected with HTTP **422**; invalid rows/values/labels are also rejected. Database inserts roll back, the temporary raw upload is deleted, and an `upload_rejected` audit event is recorded. The UI displays a validation message; it does not silently map unknown columns, partially accept the file or retrain. Duplicate feature rows are reported but retained. Upload limits are 200 MiB and 300,000 rows.

## 10. Security and privacy Ã¢â‚¬â€ Needs data/benchmark first

Keep real customer data local. Never commit it, exported private records, models containing sensitive information, databases or secrets; gitignore is not a security boundary. Keep API keys server-side and bind services to localhost. Every browser session on one Streamlit server uses the configured principal: this is not multi-user authentication. Operate in **shadow mode**: observe scores alongside existing decisions, with human review, without automatically blocking or approving transactions. Reviews do not change models or establish verified labels. Hashes check integrity, not authenticity; load only trusted artifacts.

## 11. Reproducibility Ã¢â‚¬â€ Needs data/benchmark first

Configuration fixes base/split seed 42; the blueprint lists quantum seeds 42Ã¢â‚¬â€œ46, bounded ULB uses 42Ã¢â‚¬â€œ44, and smoke uses 42. New runs record source hashes, resolved packages and configuration. Frozen folders under `runs/` must never be overwritten. Preserve each run together with its environment and provenance; exact cross-platform numerical identity is not verified.

To check the synthetic run's manifest and every listed artifact **without loading model binaries**, run this at the clone root after quick-start step 8:

```powershell
.\.venv\Scripts\python.exe -c "import json,hashlib; from pathlib import Path; r=Path('runs/synthetic-check'); h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest(); m=r/'reports/model_manifest.json'; assert h(m)==json.loads((r/'reports/freeze_marker.json').read_text())['manifest_sha256']; a=json.loads(m.read_text())['artifacts']; assert all(h(r/p)==v for p,v in a.items()); print('PASS: manifest and',len(a),'artifact hashes')"
```

This prints a PASS line only if the hashes match. To check a ULB split instead, replace the literal `runs/synthetic-check` with `runs/ulb-20261212-resumable/stratified` or `runs/ulb-20261212-resumable/time_ordered` after section 6. Serving also validates manifest coverage and artifact hashes before loading. The quick-start `src.verify_run` additionally checks saved score evidence/metrics and HTTP parity; it does not reopen sealed test labels. Do not rerun benchmark evaluation to verify hashes.

## 12. Tests and verification Ã¢â‚¬â€ Needs data/benchmark first

**Tests alone work from GitHub:** quick-start step 7 requires no downloaded data or models. The following two integration verifiers require frozen artifacts, use fixed synthetic inputs, and do not retrain or evaluate ULB test data:

```powershell
.\.venv\Scripts\python.exe -m src.serve.verify_backend --run ulb-20261212-resumable/stratified
.\.venv\Scripts\python.exe -m app.verify_flow
```

The backend verifier checks quantum cascade/offline parity, authentication, rejected uploads, 1,000-row restart recovery and persisted reviews/audit; success prints `PASS: ...`. The frontend-flow verifier checks default classical/offline parity, 300-row recovery and review/export persistence; success prints evidence JSON and an `Evidence:` path. It hardcodes `ulb-20261212-resumable/stratified`, so section 6 must use that ID on a fresh clone. Neither verifier downloads missing models. Historical passing evidence and limitations are in [frontend verification](docs/frontend.md) and [backend verification](docs/backend.md); they are distinct from this README's fresh-clone checks.

## Troubleshooting Ã¢â‚¬â€ Works from GitHub alone

Five verified failure cases (negative tests deliberately exercise errors; these are not claims of five accidental installation failures):

| Failure | Fix |
|---|---|
| Missing/wrong API key: HTTP 401; missing key configuration prevents startup | Re-run section 7's session assignments and launch both processes with the same environment. |
| Wrong CSV headers: HTTP 422 | Supply the exact schema in section 9; do not rename unrelated banking fields to anonymized ULB features. |
| Nonfinite feature value: HTTP 422 | Correct/remove the invalid source row before upload; NaN and infinity are rejected. |
| Negative Amount: HTTP 422 | Supply valid nonnegative ULB-compatible values; do not silently reinterpret refunds as ordinary purchases. |
| `Use service-data or an external directory for backend storage` (encountered during clean verification) | Do not point TEMP/TMP or test storage at the clone root; use `service-data/temp` as shown below. |

If you need to confine all temporary files to the clone, run these commands at its root before tests/verifiers (otherwise leave normal Windows TEMP/TMP unchanged):

```powershell
New-Item -ItemType Directory -Force service-data/temp
$env:TEMP = Join-Path (Get-Location) 'service-data/temp'
$env:TMP = $env:TEMP
```

These create the permitted runtime folder and redirect temporary files for this session only. Activation blocked, missing files and wrong working folder were **not encountered in the clean setup**. If activation is blocked, use the explicit interpreter commands above (no policy change needed). If `requirements.lock` or `tests` cannot be found, use `Get-Location` and return to the clone root containing README.md. If `creditcard.csv` is missing, complete section 5; if models are missing, complete quick-start step 8 or section 6 before serving. Never copy arbitrary downloaded joblib files as a shortcut.

## 13. Known limitations Ã¢â‚¬â€ Works from GitHub alone

From [frontend](docs/frontend.md), [backend](docs/backend.md) and [benchmark](docs/ulb_benchmark_report.md): this is a local research console with API-key ownership, not production authentication or security certification. SQLite is a single-host queue, not a distributed scheduler or tamper-evident ledger. Large uploads/exports can consume memory or delay writers; no production throughput/p99/load certification exists. There is no cancel/retry UI, automatic refresh or duplicate submission suppression. Each scoring click creates another job. Quantum timeouts cannot forcibly kill executing threads; bounded fallback uses classical scores. Models stay loaded until restart. Upload provenance and labels are unverified. Retention, encryption, backups, quotas, TLS and deployment controls remain operator work. ULB covers only two days, has few test frauds, and validation-label reuse introduces selection optimism; modern independent validation and full-budget comparisons remain outstanding.

## 14. Repository layout Ã¢â‚¬â€ Works from GitHub alone

| Folder/file | Purpose |
|---|---|
| `app/` | Streamlit console, client, launcher and flow verifier. |
| `src/` | Preparation, classical/quantum models, cascade, benchmark, serving and verification. |
| `configs/experiment.yaml` | Blueprint/default configuration. |
| `tests/` | Unit/regression/integration tests. |
| `docs/` | Benchmark report, architecture and verification records. |
| `reports/` | Tracked historical **synthetic** reports/diagnostics; not the ULB run. |
| `data/raw/` | Local downloaded CSV; created in section 5, ignored. |
| `runs/` | Local experiments and frozen artifacts; generated, ignored. |
| `service-data/` | Local uploads, SQLite, logs and verification state; generated, ignored. |
| `requirements.lock`, `run.py` | Pinned direct dependencies and bootstrap runner. |
| `.github/workflows/ci.yaml` | Ubuntu test workflow. |

## 15. License and data attribution Ã¢â‚¬â€ Works from GitHub alone

The real-data benchmark uses the **ULB Credit Card Fraud Detection** dataset distributed through the Kaggle link in section 5. Dataset license terms and required author/publication attribution are **not verified in the repository**; consult the dataset publisher before redistribution or reuse. No root `LICENSE`, `LICENSE.md` or `LICENSE.txt` is tracked. A software reuse license is therefore **not verified**; do not infer permission from public GitHub availability. Raw data is not redistributed here.
