# Phase 5: Streamlit research console

The frontend is under `app/` and reuses `src/serve`. No new packages were added or upgraded. The existing pinned Streamlit, pandas, FastAPI and test stack plus Python standard library provide the implementation. This standalone integration is based on main `5c04ef3`, including Stage 2 `748ecf0`, and carries Phase 5 from fraud-cascade-qml `2318e7f`. Only the two authorized project directories were accessed.

## Original Phase 5 inspection (fraud-cascade-qml history)

At the start of this task, the local rollback left only a single-transaction Streamlit demo and the legacy unauthenticated API. The earlier fraud-cascade-qml backend was available in Git history but absent from this checkout. Frozen ULB artifacts and saved results remained on disk. The historical audit and completed ULB report were restored and read; the audit describes its original snapshot, not current acceptance.

The console needed dataset upload/validation/preview, durable scoring, owner-scoped summaries/search/details, timestamped analyst reviews, model comparison with uncertainty, saved-only diagnostics and auditable exports. The fraud-cascade-qml-only backend from commit `2d8ddf8` was restored and extended for those queries. Training, evaluation and frozen artifacts were not changed.

## Launch on Windows without make

Run all commands from `<repo-root>` with the existing environment installed from `requirements.txt`. Set credentials through your shell/secret manager, never a source file. For a local temporary principal, this PowerShell assignment generates a key without displaying it:

```powershell
$env:FRAUD_CASCADE_QML_API_KEYS = & .venv\Scripts\python.exe -c "import json,secrets; print(json.dumps({'analyst':secrets.token_urlsafe(32)}))"
$env:FRAUD_CASCADE_QML_UI_PRINCIPAL = 'analyst'
$env:FRAUD_CASCADE_QML_MODEL_RUNS = '{"default":"ulb-20261212-resumable/stratified","temporal":"ulb-20261212-resumable/time_ordered"}'
.venv\Scripts\python.exe -m app.launch
```

Open `http://127.0.0.1:8501`. Both child services inherit the environment; keys never enter browser widgets. Ctrl+C stops both processes. Logs go to a new folder inside `service-data/`. Optional `--api-port` and `--ui-port` select distinct local ports. Keep the same principal name to access its persisted records after key rotation. Model artifacts must already exist locally; the launcher never trains or downloads them.

For separately managed services, use `python -m uvicorn src.serve.api:app --host 127.0.0.1 --port 8000` and `python -m streamlit run app/streamlit_demo.py --server.address 127.0.0.1 --server.headless true`, with the same environment in both. `FRAUD_CASCADE_QML_API_URL` configures the frontend API endpoint; HTTP is permitted only for loopback hosts, HTTPS for trusted operator endpoints. Redirects are refused to prevent forwarding keys. Multiple API principals require explicit `FRAUD_CASCADE_QML_UI_PRINCIPAL`. Raw HTTP errors and response bodies are not displayed because they could contain credentials.

## Pages and evidence provenance

- **Dataset upload:** real/synthetic declaration; schema/finite-value validation; SHA-256, duplicate counts, label conflicts and preview. Duplicates are retained. Class is displayed separately and never enters model input. Start a persisted job with a registered frozen model. Classical is the default; quantum research mode requires an explicit checkbox.
- **Dashboard:** counts, alert rate and score histogram come from SQL aggregates over committed scores in the selected job. Empty jobs show unavailable rate. Alerts do not imply confirmed fraud. Refresh updates active jobs.
- **Transactions and review:** server-side ID search, decision/score filters and pagination, details, separate uploaded label, score history, and append-only confirm/dismiss/note reviews. Reviewer derives from authenticated identity; timestamp comes from the server. Reviews do not alter labels or models.
- **Model comparison:** read-only saved ULB aggregates for both splits, including PR-AUC (average precision), saved 95% intervals, recall, false alarms, cost, accuracy and always-legitimate accuracy. Paired differences are shown separately. Source paths and file SHA-256 are displayed. Missing results remain unavailable. The finding that the quantum cascade did not beat classical-only or RBF-cascade PR-AUC is derived from these saved values; not every pairwise difference is significant. Budget deviations and scientific limitations remain in `ulb_benchmark_report.md`.
- **Circuit diagnostics:** saved historical synthetic `reports/circuit_stats.json` and `reports/scaling.json` only, with source/hash and explicit scope. These are not new ULB diagnostics. No circuits run in the UI.
- **Export:** JSON snapshot with dataset hash/provenance, model manifest version, requested mode, scores, per-row latency, reviews with reviewer/timestamp and audit events. JSON preserves notes without spreadsheet formula interpretation. Partial jobs are clearly identified. Preparing again captures newer data; an existing download remains a fixed snapshot.

All screens carry **Research prototype; not validated for operational use**. Data provenance accompanies selected datasets/results. All displayed measurements come from the API or saved JSON, never embedded benchmark numbers. Input bounds, page sizes and labels are UI configuration, not claimed measurements.

## Original Phase 5 verification (2318e7f; historical evidence)

Commands executed inside fraud-cascade-qml:

```powershell
.venv\Scripts\python.exe -m pip check
.venv\Scripts\python.exe -m pytest tests -q --basetemp=service-data/pytest-final
.venv\Scripts\python.exe -m app.verify_flow
```

`pip check`: no broken requirements. Final suite: **46 passed, 2 dependency deprecation warnings in 15.75 seconds**. The one-command launcher also passed actual API and Streamlit health checks on isolated local ports. Tests cover authentication/ownership, rejected uploads, default classical thresholds, opt-in mode propagation, database migration/restart, quantum fallback auditing, saved metric provenance, empty/error states and the full Streamlit workflow.

Streamlit AppTest exercised upload -> validation -> scoring -> dashboard -> alert filter/detail -> confirm/dismiss/note -> export, plus model comparison and diagnostics. AppTest does not implement browser file-upload interaction: only the uploaded file object was injected; actual validation, scoring, queries, reviews and export crossed real HTTP into SQLite. A declared fake scorer generated deterministic alerts for UI assertions. Those fixture counts are not fraud-performance measurements. No browser visual/accessibility certification is claimed.

The separate process verifier loaded the actual stratified frozen model and used fixed synthetic inputs (not held-out ULB rows). All three classical API scores matched independently computed offline inference exactly (maximum absolute difference zero). A 300-row batch was interrupted after five committed rows, resumed after process restart, and completed without duplicate scores. Reviews survived a second restart. Invalid CSV was rejected. Export included provenance and review history, without credentials. Machine-readable evidence is in [frontend_verification.json](frontend_verification.json); detailed local runtime state is gitignored under `service-data/`.

Read-only SHA-256 comparison confirmed 146 pre-existing frozen model/report/config/checkpoint files unchanged. No evaluation was rerun, no test-label arrays were loaded, and no frozen run was reopened for writing. The fingerprint inventory is local `.verification/frozen-before.json`.

Initial test setup attempts failed because the first temporary directory was outside the backend's permitted runtime location and the next parent directory did not yet exist. Tests were rerun under `service-data/` after correcting setup. These failed setup attempts are not claimed as passing verification.

## Limitations and remaining blockers

- Local research console, not production authentication: every browser session on a given Streamlit server acts as the configured environment principal. Separate analyst identities require separate trusted instances or a future authenticated gateway. Bind locally; do not expose this UI as a multi-user production application. Keys are server-side only.
- No new circuit sweeps, hardware validation, population monitoring, load/latency targets, fraud performance validation or production security review. Historical diagnostics are synthetic. The saved quantum cascade does not establish an advantage.
- Real/synthetic upload provenance is a declaration, not independently verified. Uploaded Class is not promoted into a verified outcome by analyst review.
- Frozen model files/data are ignored by Git and must be supplied separately by a trusted operator. Joblib artifacts are trusted code. Hash checks do not replace signatures. Existing loaded models remain process snapshots until restart.
- SQLite supports this local workflow, not a validated high-volume deployment. Dataset/job listings and JSON export materialize records in memory; exports hold a consistent database snapshot and briefly block writes. Maximum-size concurrent uploads/exports have not been load-tested. Use bounded datasets on this machine.
- A timed-out quantum thread cannot be forcibly cancelled; bounded concurrency and classical fallback limit subsequent work. The launcher force-stops its child trees on Windows; durable jobs resume after lease expiry on the next launch.
- No automatic refresh or duplicate job-submission suppression; each explicit Score dataset click creates a distinct auditable job. Human review remains append-only.
- The standalone clone retains its existing reproducibility code, full test suites, checkpointing, freeze guards and root CI. Do not run training commands to start the application.

## Standalone integration verification

Base main: `5c04ef3f291274aefd3ecac70418e0cb06db9e7e`, already containing Stage 2 `748ecf0`. Branch: `phase5-restore-full-tests`. The clone was clean before integration. Phase 5 was applied selectively from `2318e7f`; the standalone clone's complete implementation and CI were retained.

The requested benchmark/regression/run test files, baseline isolation-reducer test and backend verifier already existed and matched `2d8ddf8`. All 14 original test files remain, with all 104 original assertion statements unchanged. No failing test was weakened or removed. The full suite is **88 passed, 2 dependency deprecation warnings in 21.01 seconds**: 81 original cases plus seven frontend cases.

The original backend verifier initially failed because its legacy offline reference used the quantum cascade while the new API defaults to classical. With explicit user approval, exactly three request-mode selections were updated: single and batch quantum requests in `src/serve/verify_backend.py`, and the quantum request in `src/verify_run.py`. All 14 and six respective assertion statements and their tolerances are unchanged. No scoring model, threshold or scientific implementation was changed to make a restored test pass.

Commands executed from the standalone clone using the existing interpreter at `.venv\Scripts\python.exe` (shown as `<python>`):

```text
<python> -m pytest tests -q --basetemp=service-data/pr-tests-approved
<python> -m src.serve.verify_backend --run ulb-20261212-resumable/stratified
<python> -m app.verify_flow
<python> -m pip check
```

For the legacy backend verifier, process-local TEMP/TMP pointed inside `fraud-cascade-qml-work/service-data/pr-verification/temp`, so all temporary runtime data stayed inside the authorized clone.

- **Quantum verifier passed:** three fixed synthetic inputs matched legacy offline cascade inference within the unchanged strict `1e-12` tolerance. A 1000-row job was killed after three committed rows, resumed and completed exactly once. Auth rejection, invalid upload, label separation, review/audit persistence and absence of the API key from SQLite all passed.
- **Classical-default verifier passed:** unqualified POST `/score` remained classical and matched independently calculated offline Stage-1 scores exactly on three fixed synthetic inputs (maximum absolute error 0.0); decisions matched the frozen Stage-1 threshold. A 300-row job was killed after five committed rows and resumed without duplicates. Reviews survived another restart and appeared in export. No new parity check was needed; this was already implemented in `app.verify_flow`.
- **Frozen artifacts:** all 146 pre-existing fingerprinted model/report/config/checkpoint files are unchanged. No benchmark evaluation or retuning occurred. `src.verify_run` was not executed against ULB because it recomputes saved holdout metrics; only its approved request-mode selection changed.
- **Dependencies:** pip check reported no broken requirements. No packages were added or upgraded.

Machine-readable evidence separates historical Phase 5 results from these standalone results in `docs/frontend_verification.json`. Runtime data and process logs remain ignored. Root CI remains the existing Ubuntu test workflow; no Windows/smoke CI expansion is claimed. Raw data, run artifacts, environment files, API keys and databases are excluded from the proposed commit.
