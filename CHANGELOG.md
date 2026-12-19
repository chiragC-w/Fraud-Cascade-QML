# Changelog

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
