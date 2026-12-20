# Changelog

## Unreleased

### Added

- Added keyboard-accessible hover and focus help cards across the studio and managed portal, covering scores, routing bands, review states, metrics, provenance and export contents.
- Added `DELETE /datasets/{dataset_id}` to remove an owner's dataset, scores, reviews, jobs and retry keys atomically; queued or running jobs block deletion with HTTP 409.
- Added `FRAUD_CASCADE_QML_AUDIT_RETENTION_DAYS` (default 30 days) and hourly audit pruning by the historical worker, plus `FRAUD_CASCADE_QML_AUTH_AUDIT_LIMIT` (default 3 per client and window) for failed key attempts.
- Added `FRAUD_CASCADE_QML_TRUSTED_PROXIES` for anonymous rate-limit identity behind a trusted reverse proxy, and a single-worker guard that rejects `WEB_CONCURRENCY` or `UVICORN_WORKERS` above 1 unless `FRAUD_CASCADE_QML_ALLOW_MULTI_WORKER=1`.
- Added `FRAUD_CASCADE_QML_REQUIRE_SECRETS=1` to require an explicit stable `DJANGO_SECRET_KEY`, and a startup warning when `DJANGO_ALLOWED_HOSTS` includes non-loopback hosts without `FRAUD_CASCADE_QML_ALLOW_REMOTE_PORTAL=1`.
- Added `make lint`, `make security` and `make ci` targets.

### Changed

- Renamed the project to **Fraud-Cascade-QML**. Environment variables now use the `FRAUD_CASCADE_QML_` prefix, the Windows shortcut is **Fraud-Cascade-QML start**, the systemd unit is `fraud-cascade-qml.service`, and the container image path is `ghcr.io/chiragc-w/fraud-cascade-qml`.
- `make serve` now binds `127.0.0.1` instead of all interfaces.
- Historical uploads delete their temporary CSV after ingestion or rejection; `FRAUD_CASCADE_QML_RATE_LIMIT` also covers authenticated reads of `/audit`, `/jobs/{job_id}/scores`, `/datasets/{dataset_id}` and `/transactions/{transaction_id}/explanation`.
- Corrected stale repository links and replaced machine-specific paths in documentation.

### Fixed

- Bound unauthenticated audit-log writes and added retention so failed key attempts can no longer grow the database without limit.
- Historical batch responses return HTTP 404 if a concurrent dataset deletion removes the job.

## v0.1.0

[Release notes and upgrade guide](docs/releases/v0.1.0.md) · [Quick start](README.md#quick-start) · [Operator runbook](docs/ops.md)

### Added

- Added the MIT software license, contribution guidelines, code owners, a bug report template and a pull request checklist.
- Added one-command setup for Windows, Linux and macOS. Native setup verifies or creates a trained synthetic demo. Docker Compose starts a lightweight simulator without a dataset or model download.
- Unified scoring, CSV preview, live batch progress, review, diagnostics and export in one Django portal. A Compose override serves an approved frozen run read-only.
- Added a Python 3.13 CI matrix for Windows, Ubuntu and macOS, plus container smoke tests and frozen-file integrity checks.
- Added **Why this score?** to scoring and case inspection. The historical API exposes ranked Stage 1 effects at `GET /transactions/{id}/explanation`.
- Added a probability-ordered queue, risk and status filters, atomic bulk reviews, case history, assignments and review metrics. The historical batch API accepts owner-scoped `Idempotency-Key` values.
- Added an operator runbook covering hardening, credentials, backup, disaster recovery, log retention and incident response.

### Security and operations

- Added FastAPI liveness and readiness probes, rate limits, sanitized structured errors and authenticated model reload. Django and FastAPI emit JSON request events linked by `X-Request-ID`.
- Consolidated Python installs into a SHA-256-pinned `requirements.txt`. CI checks Bandit, pip-audit and Gitleaks. Dependabot proposes weekly updates with major version upgrades excluded.

### Upgrade considerations

- Python 3.11 is the new minimum. Python 3.13 is recommended. Replace old install commands and back up existing SQLite stores before startup.
- Scoring and workflow changes leave the [saved ULB benchmark](docs/ulb_benchmark_report.md) unchanged. The quantum cascade did not outperform either classical comparator on average precision in either split.
