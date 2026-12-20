# Historical upload and scoring backend

Scope: historical CSV ingestion and backend APIs only. No frontend, retraining, threshold changes, or benchmark reevaluation. the [archived audit](archive/audit-2026-12-11.md) and the completed `docs/ulb_benchmark_report.md` were read before implementation. Benchmark report commit: `ef68553`.

## Existing functionality and gaps addressed

The previous prototype had finite-value feature validation, model-manifest hashing, single inference, and Stage-1 fallback. It lacked authenticated HTTP scoring, the specified response contract, uploads/preview, durable batch jobs, SQLite records, ownership checks, reviews and an audit trail. These are now implemented with the existing pinned FastAPI/Pydantic/NumPy/pandas/joblib stack and Python standard-library SQLite/CSV/HTTP tools. No dependency was added or upgraded.

## Probes, limits and reload

These controls apply to Studio and the historical API. Use the actual API address for the running service. The following shell example assumes the default loopback port and a separately configured admin key.

```sh
curl -i http://127.0.0.1:8000/healthz
curl -i http://127.0.0.1:8000/readyz
# Pass the admin key through stdin. Disable shell tracing first.
set +x
printf 'X-API-Key: %s\n' "$FRAUD_CASCADE_QML_ADMIN_KEY" | curl -i -X POST -H @- -H 'X-Request-ID: refresh-1' http://127.0.0.1:8000/reload
```

* Public `GET /healthz` returns 200 while the server can respond. The original `/health` response remains unchanged. Public `GET /readyz` returns 200 with status `ready` or 503 without internal details. The historical API checks model availability, worker liveness, upload storage and an existing writable SQLite database, including required tables. Studio checks its selected model or runs in explicit simulator mode. Its optional SQLite explanation cache does not gate readiness.
* Every response includes `X-Request-ID`. Supply 1 to 96 ASCII letters, digits or characters from `_.:-`, or let the server generate an ID. Use opaque IDs without secrets. Django forwards the ID to Studio. JSON access events cover successful and failed requests. See the [operator runbook](ops.md) for log collection and rotation. Error events include the ID, method, route template and status or exception class. Background worker failures include the job ID where available. The application omits payloads, keys and raw exception messages from these events.
* `FRAUD_CASCADE_QML_RATE_LIMIT` defaults to `60/minute`. A positive integer means requests per minute. Suffixes `/second`, `/minute` and `/hour` are supported. Each process shares one sliding window across POST requests to `/score`, `/score/batch`, `/explain`, `/datasets` and `/reload` where available. The same quota covers authenticated GET requests to `/audit`, `/jobs/{job_id}/scores`, `/datasets/{dataset_id}` and `/transactions/{transaction_id}/explanation`. Health and readiness probes remain unrestricted. Authenticated keys have independent quotas. Missing or invalid keys share a client-address bucket. HTTP 429 includes `Retry-After` in seconds. Portal batches wait and retry the affected row up to three times. Historical batch rows run internally. Multiple workers or replicas need a shared external limit for a deployment-wide quota.
* Historical API authentication failures write at most `FRAUD_CASCADE_QML_AUTH_AUDIT_LIMIT` events per client per rate-limit window (default 3, range 1 through 999). Further failures return 401 without writing, or 429 on throttled POST routes. Each in-memory client map keeps up to 1,024 addresses and evicts the least recently used.
* Anonymous buckets use the socket peer. To use `FRAUD_CASCADE_QML_TRUSTED_PROXIES`, list exact proxy IPs separated by commas, start Uvicorn with `--no-proxy-headers` to preserve the socket peer and have the gateway append to or overwrite incoming `X-Forwarded-For`. Only trusted peers can supply a chain. The rightmost untrusted IP wins, so a client-supplied prefix cannot select its own bucket; malformed entries, scoped addresses and chains over 1,024 characters fall back to the socket peer.
* The historical worker prunes only audit events at startup and about hourly. `FRAUD_CASCADE_QML_AUDIT_RETENTION_DAYS` defaults to 30. Invalid or non-positive values disable pruning. Archive events separately if longer retention is required.
* Set a dedicated `FRAUD_CASCADE_QML_ADMIN_KEY` of at least 32 characters on the API process. Send it as `X-API-Key` to `POST /reload` with no body. Without this setting, Studio accepts its existing Studio key and the historical backend accepts its sole configured key. With multiple historical principals, reload stays disabled until a separate admin key is set. Compose generates its private Studio key in the credentials volume. Keep secrets outside images and URLs.
* Configured runs must resolve below `runs/` and contain `complete.json`. An explicit run root selects the default. Studio serves one selected run. The historical service preloads all aliases and reports unready for an empty registry. Startup and reload verify model hashes. Probes check file identity, size and modification time to avoid rehashing large models on every poll.
* Reload refreshes the running process's configured models. It never accepts paths from the request. Apply changed environment or volume settings by restarting or recreating the service. A successful swap returns 200. Concurrent reload returns 409. A failed load returns 503 and keeps the previous registry. Existing requests and active jobs finish against their original registry. Allow enough memory for both generations during reload. For multiple server processes, refresh each one.

## Configuration and launch

Use Python 3.13 with `requirements.txt`. Set secrets in the process environment, never in source files or command arguments. `FRAUD_CASCADE_QML_API_KEYS` is a JSON object mapping principal names to distinct secrets of at least 32 characters. Missing/invalid configuration prevents startup. The same principal name retains access to its records when its key is rotated.

Example PowerShell session (generates a temporary key without printing it):

```powershell
$env:FRAUD_CASCADE_QML_API_KEYS = python -c "import json,secrets; print(json.dumps({'analyst':secrets.token_urlsafe(32)}))"
$env:FRAUD_CASCADE_QML_MODEL_RUNS = '{"default":"ulb-20261212-resumable/stratified","temporal":"ulb-20261212-resumable/time_ordered"}'
.venv\Scripts\python.exe -m uvicorn src.serve.api:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
```

Requests carry `X-API-Key`. `/health` is public and returns only liveness. Data endpoints require authentication and enforce principal ownership. Do not put keys in URLs. Operator-selected `FRAUD_CASCADE_QML_MODEL_RUNS` aliases resolve only inside `runs/`; HTTP clients cannot submit arbitrary model paths. The older chosen-run CLI's `FRAUD_CASCADE_QML_RUN_ROOT` supplies the `default` model when no registry map is set.

`FRAUD_CASCADE_QML_STORAGE` selects a state directory, default `fraud-cascade-qml/service-data/` (gitignored). Alternate locations must be outside the source tree. Raw CSVs are staged in `uploads/` and removed after successful ingestion or rejection. Normalized state is `backend.sqlite3`. No request writes to a frozen run. Raw data, runtime database, and local `.env` files are ignored by Git.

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
| DELETE `/datasets/{dataset_id}` | Owner only. Atomically removes transactions, scores, reviews, jobs and retry keys, records `dataset_deleted` and returns `{"deleted": true}`. Queued or running jobs return 409. Missing or other-owner datasets return 404. |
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

The registry verifies the freeze marker, manifest SHA-256, every listed artifact and coverage of every loaded config/model before joblib loading. Resolved paths must stay within the selected run. The manifest hash is the model version, pinned to each queued job. Changing an alias to a different version causes the old job to fail rather than silently switch models. Active jobs retain their loaded model through a reload. Restart to apply changed environment variables. Hashes verify integrity, not authenticity: only load trusted operator-provided joblib files.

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
- API-key principals provide owner isolation, not a full organization/role system. No automated key distribution or recovery. Failed jobs require a fresh submission key. In Streamlit, select **Start a separate scoring run** before submitting again.
- Registry hashes are not model signatures; current frozen manifests are preserved as-is. In-memory models are checked on load, not rehashed per inference.
- Quantum timeout cannot kill an executing thread; bounded fallback protects subsequent requests, but hard isolation would require a separate process service.
- CSV provenance is declared. Uploaded labels are not verified, and uploads do not establish new fraud accuracy. The ULB quantum stage did not outperform the primary classical controls on AP.
- Full diagnostic sweeps, independent modern fraud validation, production load/p99 tests, delayed-label monitoring and deployment/security review from the audit remain outstanding. No frontend was built.

## Recorded verification results

Verified on Windows/Python 3.13 using `.venv\Scripts\python.exe`:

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

### Local score explanations

Authenticated analysts can request `GET /transactions/{transaction_id}/explanation`.
The default is the most recently stored score. Supply `?job_id=...` to select a batch.
The service uses the saved manifest version and returns `stage1`, all 30 `effects`
and up to five nonzero `top_features` ordered by absolute change. Each top feature
includes its name, direction, magnitude, signed delta and whether zeroing it
changes routing band membership. A delta of +0.02 means the original Stage 1
probability was two percentage points higher than with that input set to zero.
Effects can overlap and exclude the quantum combiner. Zero may be an unusual input.

Check `available` before rendering. A missing model or unverifiable explanation
returns `available: false` with a message. Missing or inaccessible scores return
404. Concurrent explanation requests beyond the two available slots return 429.

### Batch retries and review operations

Send an optional `Idempotency-Key` header with `POST /score/batch` (1 to 128 visible ASCII characters, no spaces). Use a random request identifier without sensitive information. The mapping persists in SQLite per authenticated owner. Repeating the dataset ID, model alias and mode returns the same job ID, original model version and current status, even after completion. Omitted mode means classical. Changing the payload returns 409. Omit the key or use a new key for an independent submission.

Use `GET /jobs/{id}/transactions` to page through the queue. The default order is descending probability. Filters and sort values include the following.

| Parameter | Choices |
| --- | --- |
| band | all, high (review decision), medium (other quantum and fallback scores), low (remaining classical scores) |
| route | all, classical, quantum, fallback (all fallback types) |
| status | all, open, resolved, escalated |
| sort | score, lowest, band, route, status (escalated first) |

Send a JSON body like this to `POST /jobs/{id}/bulk-reviews`.

```json
{"transaction_ids":["id1","id2"],"verdict":"uncertain","status":"escalated","note":"Second review requested"}
```

Select 1 to 500 distinct scored transaction IDs in the same job. Every review and audit entry commits together. The single review endpoint accepts the same fields except transaction IDs. Fraud and legitimate verdicts default to resolved. Use `uncertain` with a note to preserve the current status or supply an explicit status to escalate, resolve or reopen. Status follows the transaction across jobs. Existing decisive reviews imply resolution until a subsequent status change.

`GET /reviews/summary` covers the authenticated owner's jobs and single scores. Workload counts distinct alerted transactions by current status. Today's count includes each alert reviewed since UTC midnight once, including notes. Mean review time measures elapsed seconds from first alert to first subsequent review, including time waiting in the queue. Daily alert rates count review decisions divided by all scores on each of the last seven scoring days, including rescoring.

### Studio inference and explanation reuse

Studio `POST /score` returns the Stage 1 probability from the original cascade call, before any quantum combination. The historical scoring schema is unchanged.

Studio `POST /explain` checks authentication and the shared write quota before looking up `explanation_cache`. Native Studio uses the portal's workspace or practice SQLite file. Compose mounts an API-only volume at the same directory so the inference process has no access to portal cases. The table stores the model version, a SHA-256 digest of the method and validated Time, Amount and V inputs, the Stage 1 probability and the 30 effects. The client transaction ID is excluded. Bump the method identifier when changing the ablation algorithm.

On a hit the service validates the effect vector and rebuilds the summary without taking an inference slot. A miss can require up to 31 model calls. Only successful computations are stored. A busy or unavailable database permits uncached inference, subject to the usual concurrency limits. A different model version always uses a separate cache entry.
