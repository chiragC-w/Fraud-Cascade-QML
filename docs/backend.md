# Historical upload and scoring backend

Scope: historical CSV ingestion and backend APIs only. No frontend, retraining, threshold changes, or benchmark reevaluation. `docs/audit.md` and the completed `docs/ulb_benchmark_report.md` were read before implementation. Benchmark report commit: `ef68553`.

## Existing functionality and gaps addressed

The previous prototype had finite-value feature validation, model-manifest hashing, single inference, and Stage-1 fallback. It lacked authenticated HTTP scoring, the specified response contract, uploads/preview, durable batch jobs, SQLite records, ownership checks, reviews and an audit trail. These are now implemented with the existing pinned FastAPI/Pydantic/NumPy/pandas/joblib stack and Python standard-library SQLite/CSV/HTTP tools. No dependency was added or upgraded.

## Configuration and launch

Use Python 3.13 with `requirements.lock`. Set secrets in the process environment, never in source files or command arguments. `CODERED_API_KEYS` is a JSON object mapping principal names to distinct secrets of at least 32 characters. Missing/invalid configuration prevents startup. The same principal name retains access to its records when its key is rotated.

Example PowerShell session (generates a temporary key without printing it):

```powershell
$env:CODERED_API_KEYS = python -c "import json,secrets; print(json.dumps({'analyst':secrets.token_urlsafe(32)}))"
$env:CODERED_MODEL_RUNS = '{"default":"ulb-20261212-resumable/stratified","temporal":"ulb-20261212-resumable/time_ordered"}'
.venv\Scripts\python.exe -m uvicorn src.serve.api:app --host 127.0.0.1 --port 8000
```

Requests carry `X-API-Key`. `/health` is public and returns only liveness. Data endpoints require authentication and enforce principal ownership. Do not put keys in URLs. Operator-selected `CODERED_MODEL_RUNS` aliases resolve only inside `runs/`; HTTP clients cannot submit arbitrary model paths. The older chosen-run CLI's `CODERED_RUN_ROOT` supplies the `default` model when no registry map is set.

`CODERED_STORAGE` selects a state directory, default `codered/service-data/` (gitignored). Alternate locations must be outside the source tree. Uploaded raw CSVs use generated filenames in `uploads/`; state is `backend.sqlite3`. No request writes to a frozen run. Raw data, runtime database, and local `.env` files are ignored by Git.

## Endpoints

| Method/path | Behavior |
|---|---|
| GET `/models` | List operator-configured model aliases |
| POST `/datasets?data_type=real` (or `synthetic`) | Raw `text/csv` body; validate, hash, persist, return counts and five-row preview |
| GET `/datasets/{id}` | Owner's persisted metadata and preview |
| POST `/score?model=default` | Single transaction; persist transaction, score and audit event |
| POST `/score/batch` | JSON `{"dataset_id":"...","model":"default"}`; enqueue durable job; return job ID/version |
| GET `/jobs/{id}` | Status, committed progress and failure summary |
| GET `/jobs/{id}/scores?offset=0&limit=100` | Owner's paginated results; maximum 1000 per page |
| POST `/transactions/{id}/reviews` | Append `verdict` (`fraud`, `legitimate`, `uncertain`) and optional note |
| GET `/audit?after=0` | Owner's audit events, at most 1000 per page |

Single input: `Time`, `Amount`, `V` (28 finite numbers), optional `transaction_id` (restricted identifier). No `Class`, `label`, unknown fields, NaN, infinity, negative Time or negative Amount are accepted. The response is:

```json
{"transaction_id":"server-generated-id","score":0.0,"decision":"legitimate","stage_used":"classical","model_version":"manifest-sha256","latency_ms":0.0}
```

This is a schema example, not a measured score. Caller IDs are stored separately as `client_id`; server-generated IDs identify persisted transactions and reviews. Decisions are `review` or `legitimate`, not automatic blocking. `stage_used` distinguishes `classical`, `quantum`, and fallback reasons. `latency_ms` measures feature/model inference, excluding model loading, database work and network overhead; it is not an end-to-end SLA.

## Upload rules and label isolation

Required CSV columns: `Time`, `V1` through `V28`, `Amount`. Optional columns: `Class` (0 or 1), `transaction_id`. Reordered columns are accepted; duplicate/unknown/missing headers, malformed rows, invalid UTF-8, nonfinite values, bad labels and duplicate caller IDs are rejected. Limits: 200 MiB per raw CSV, 300000 rows, default CSV parser field-length bound; JSON POSTs require Content-Length and are limited to 64 KiB. Rejected uploads roll back database rows and remove their raw temporary file.

SHA-256 covers uploaded bytes. Duplicate counts use normalized parsed numeric rows (with Class for row duplicates); feature duplicates and conflicts with the first observed label are reported separately. Duplicate feature rows are retained and scored individually. `real`/`synthetic` is an explicit uploader declaration, not proof of origin. Preview and persistence keep labels separate from features. Only the typed scoring features reach the model; the legacy feature transformer receives a constant dummy Class that it drops. Uploading data never fits or tunes a model.

## Registry, fallback and persistence

The registry verifies the freeze marker, manifest SHA-256, every listed artifact and coverage of every loaded config/model before joblib loading. Resolved paths must stay within the selected run. The manifest hash is the model version, pinned to each queued job. Changing an alias to a different version causes the old job to fail rather than silently switch models. Loaded models are immutable in-memory snapshots for the process lifetime; restart to load another operator mapping. Hashes verify integrity, not authenticity: only load trusted operator-provided joblib files.

Single and batch paths use the same scorer. It preserves the frozen cascade's float32 assignment/threshold semantics where applicable. A failed, invalid, timed-out, busy or drift-rejected quantum stage uses the Stage-1 score and Stage-1 threshold, with an audit event. A bounded quantum executor prevents unlimited timed-out tasks; a running thread cannot be forcibly cancelled, so subsequent requests fall back while it remains busy. Stage-1 failure returns an error rather than an invented score.

SQLite stores datasets, jobs, transactions, scores, reviews and audit events, with foreign keys and WAL. Each scored batch row and progress update commit together. A crashed worker's 60-second lease expires; the new worker resumes after the last committed row. Unique `(job_id, transaction_id)` records and lease tokens prevent duplicate committed scores from stale workers. A crash may recompute an uncommitted inference, but not duplicate committed results. Graceful stop requeues unfinished work. Jobs that fail for model/inference errors remain failed; submit a new job after correcting operator configuration. Reviews are append-only observations and never trigger retraining.

## Verification and evidence

Commands use the existing installed Python environment (no new packages):

```text
python -m pytest tests -q
python -m src.serve.verify_backend --run ulb-20261212-resumable/stratified
```

The integration verifier uses three fixed **synthetic test inputs**, compares with the legacy offline scorer using the chosen frozen artifacts, uploads 1000 repetitions with alternating fixture labels, kills the actual server process tree, restarts against the same SQLite database, and checks exactly 1000 batch records plus the three single records. It checks auth rejection, invalid upload rejection, label-independent scores, review/audit persistence, and absence of the environment key in stored data. It does not load sealed holdout labels, recompute benchmark metrics, or modify frozen artifacts. The existing `src.verify_run` tool was adapted for authentication, but was not run against the ULB benchmark during this work.

## Limitations and remaining blockers

- Local backend, not production certification: deploy behind TLS and infrastructure rate limits; filesystem ACLs, encryption, backup/retention, disk quotas and secret provisioning remain operator responsibilities. Default binding is localhost in documented commands.
- SQLite is a single-host queue and audit store; it is not a distributed scheduler or tamper-evident audit ledger. Large upload transactions can temporarily delay writers. Crash-abandoned upload files can require operator cleanup.
- API-key principals provide owner isolation, not a full organization/role system. No automated key distribution or recovery. Failed jobs require explicit resubmission; there is no cancel/retry UI.
- Registry hashes are not model signatures; current frozen manifests are preserved as-is. In-memory models are checked on load, not rehashed per inference.
- Quantum timeout cannot kill an executing thread; bounded fallback protects subsequent requests, but hard isolation would require a separate process service.
- CSV provenance is declared. Uploaded labels are not verified, and uploads do not establish new fraud accuracy. The ULB quantum stage did not outperform the primary classical controls on AP.
- Full diagnostic sweeps, independent modern fraud validation, production load/p99 tests, delayed-label monitoring and deployment/security review from the audit remain outstanding. No frontend was built.

## Recorded verification results

Verified on Windows/Python 3.13 using `C:\Users\chira\AppData\Local\Temp\codered-repro-clean\codered\.venv\Scripts\python.exe`:

| Command/check | Result |
|---|---|
| `python -m pytest tests -q` | 81 passed in 10.58s; two upstream Uvicorn/websockets deprecation warnings |
| `python -m src.serve.verify_backend --run ulb-20261212-resumable/stratified` | Exit 0; three fixed synthetic samples match legacy offline inference to 1e-12; auth and bad CSV rejected |
| Same integration command: forced server process-tree kill | Restarted after three committed batch rows; finished 1000 unique batch scores, plus three single scores; no duplicate committed transaction scores |
| Persistence checks | Job completion, one analyst review, audit events persisted; environment key absent from stored data |
| Frozen-artifact SHA-256 comparison | 112 protected artifacts checked; zero mismatches; both ULB results and row-level test-score files remain present |
| `git diff --check` | No whitespace errors |

The initial parity discrepancy was float32 assignment rounding (~1e-11); the backend now preserves the frozen scorer's rounding, band comparisons and threshold semantics. The integration verifier was corrected to kill the Windows launcher/process tree and close its own SQLite read connection before cleanup. These changes did not alter model artifacts or benchmark results. No test labels were reopened and no benchmark evaluation was rerun.

Changed backend files: `src/serve/backend.py`, `registry.py`, `schemas.py`, `store.py`, `upload.py`, `jobs.py`, `verify_backend.py`; HTTP entrypoint adaptation in `src/serve/api.py`; authenticated compatibility in `src/verify_run.py`; tests in `tests/test_backend.py`; setup/limitations in this document and README; runtime-state exclusions in `.gitignore`. No frontend files changed.

## Phase 5 integration

The Streamlit console in `app/` reuses this backend. New scoring requests default
to `classical`, using the frozen Stage-1 threshold; `mode=quantum` explicitly
selects the cascade. Batch JSON accepts the same `mode` field. Existing database
jobs/scores migrate to quantum mode to preserve prior semantics; new jobs
explicitly default to classical. No model or threshold is changed.

Additional authenticated endpoints provide owned dataset/job lists,
`/jobs/{id}/summary`, `/jobs/{id}/transactions`, `/transactions/{id}` and
`/jobs/{id}/export`. Summaries aggregate committed scores; transaction queries
support ID search, decision/score filters and pagination. Exports include
provenance, mode, model version, scores, timestamped reviewer opinions and audit
events. Reviews remain separate from uploaded labels. `/research/results` and
`/research/diagnostics` read saved aggregates only.

Runtime state may also reside in subdirectories of `service-data/`.
See [frontend.md](frontend.md) for current verification and limitations.
The legacy offline helper remains a cascade scorer; verification against it
must account for the service's new explicit mode selection.
