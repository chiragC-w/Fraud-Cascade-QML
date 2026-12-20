# Fraud-Cascade-QML platform verification

## Windows verification, 20 December 2026

After adding the audit hardening (bounded failed-auth audit writes, audit retention, dataset deletion, a single-worker guard, rate-limited authenticated reads and trusted-proxy handling), explicit production secret checks and portal hover cards, all three suites passed in the local Windows `.venv`. See [platform checks](setup.md#platform-checks) for setup and smoke commands.

| Command | Result | Time |
| --- | --- | --- |
| `python -m pytest tests -q` | 194 passed | 37.22 s |
| `python frontend/manage.py test` | 42 OK | 9.336 s |
| `python -m django test app.portal.tests --settings=app.portal.settings` | 6 OK | 0.548 s |

Pytest emitted warnings for FastAPI's deprecated OpenTelemetry logs import, Starlette's `httpx` TestClient deprecation and scikit-learn's `C` parameter deprecation in the baseline test. Both Django system checks reported no issues.

Recent regression coverage includes the following checks.

* **Security and isolation.** [Rate limits](../tests/test_hardening.py) cover HTTP 429 on `/explain` and authenticated reads, bounded failed-auth audit writes, audit retention, dataset deletion, the single-worker guard and trusted-proxy client identity. [Credential tests](../tests/test_local_setup.py) check persistent Django signing keys and rejection of invalid private files. [Job tests](../tests/test_analyst.py) reject cross-workspace writes. The separate [Django portal suite](../app/portal/tests.py) checks constant-time preview token comparison and help-card markup. [Studio tests](../frontend/tests.py) check the keyboard-accessible hover cards on key pages.
* **Inference and caching.** [Studio tests](../tests/test_studio_inference.py) verify single-pass quantum scoring, exact Stage 1 recovery, SQLite explanation reuse across restarts, model-version isolation and recovery from cache errors.
* **Analyst workflow.** The [portal integration test](../tests/test_portal_e2e.py) uploads a synthetic CSV, rejects invalid and cross-session preview tokens, polls the batch to completion, escalates two cases and verifies their history and the exported CSV. It uses temporary storage and in-process HTTP clients, then checks the frozen fixture digest. It requires no ULB data.

## Platform checks, 18 December 2026

The following checks predate the workspace changes. The [v0.1.0 tag workflow](https://github.com/chiragC-w/Fraud-Cascade-QML/actions/runs/50496387546) subsequently passed on Windows, Ubuntu and macOS, including Docker and security checks. That workflow covered the tagged release. The workspace changes above were verified locally on Windows.

Commands used the project virtual environment. Windows used Python 3.13.17. The Linux check used Python 3.13 in a disposable Debian container with networking disabled, a source archive without local credentials or runs, and the frozen image's installed packages.

| Command | Windows | Linux container |
| --- | --- | --- |
| `python -m pytest -q --tb=short` | Passed in 19.98 s | Passed in 11.87 s |
| `python -m pip check` | No broken requirements | No broken requirements |
| `python -m launcher.smoke` | Frozen scoring ready, 40 rows | Frozen scoring ready, 40 rows |
| `python -m launcher.smoke --simulator` | Synthetic simulator, 40 rows | Synthetic simulator, 40 rows |

On Linux, `python -m venv --system-site-packages .venv` and `PYTHON=python sh setup.sh --setup-only` built a fresh synthetic smoke run offline and verified its manifest, artifacts and score evidence. This exercised the Linux shell entry point with preinstalled dependencies. Windows reused its existing environment and verified demo.

With `DESK_PRACTICE=1`, each run used `python run_desktop.py start --run demo --no-browser`, `status`, the smoke check and `stop`. The simulator restart used `DESK_DEMO=1` and omitted `--run demo`. Linux allocated an alternate API port on restart. Both services stopped successfully.

The HTTP checks covered readiness, API health, static assets, dataset, benchmarks, diagnostics, bank fallback, single scoring, threshold and 30 feature effects, a persisted escalation, sample CSV preview, batch progress, duplicate suppression, filtered queue and CSV export. Repeated sample submissions can reuse a completed job. Fresh Linux and Compose workspaces exercised initial processing.

## Findings and fixes

* **Cold start.** With the stratified ULB model, the first overview and dataset requests displayed a service warning before later requests succeeded. FastAPI had reported healthy before the first authenticated metadata request loaded the model. Startup now loads and verifies the selected model before accepting requests. Tests cover successful startup and rejection of a broken manifest with registry cleanup.
* **Shell encoding.** Windows PowerShell redirected the hash baseline as UTF-16LE. The verifier now accepts this format along with ASCII and UTF-8 with or without a byte order mark. The original PowerShell file passed the final check.
* **Provenance.** The HTTP test now rejects mixed synthetic and ULB labels before submitting forms and requires verified SHA-256 status for trained inference.
* **Test environment.** The first sandboxed Windows run reported 76 passes, 52 fixture errors and two cache warnings. Windows denied access to the shared pytest temporary directory and cache. With normal access all 128 original tests passed. Five additional regression cases also passed during that check. A PowerShell wrapper also split the simulator flag into characters. Passing `--simulator` directly worked.

## Docker and CI

Docker Desktop initially had a stopped Linux engine. After `docker desktop start`, Engine 29.10.2 and Compose 5.8.1 were available. Both `docker compose config --quiet` and the equivalent with `-f docker-compose.yml -f docker-compose.frozen.yml` succeeded.

* The simulator project used `docker compose -p fraud-cascade-qmlp4 up --build -d --wait --wait-timeout 120` with `FRAUD_CASCADE_QML_PORT=18081`. Both services became healthy. The host and in-container smoke checks passed. Both processes ran as UID/GID 10001. Only the API could write credentials, the portal could write its workspace, and neither could write runs or see the host environment file.
* The frozen project used `docker compose -p fraud-cascade-qmlfrozenp4 -f docker-compose.yml -f docker-compose.frozen.yml up --build -d --wait --wait-timeout 180` with `FRAUD_CASCADE_QML_PORT=18082` and `FRAUD_CASCADE_QML_RUN_PATH=./runs/demo`. Both services became healthy and host scoring passed. The build began before the startup fix. A second run recreated the stack with the revised API and smoke modules mounted read-only. The in-container check passed and the API could not write the mounted completion marker. No application exceptions or warnings appeared in that log check. Pip emitted a build-time root installation warning during image construction.
* Both projects were stopped with `docker compose down`. Named volumes were retained. The workflow now checks frozen Compose scoring on a disposable copy of the Ubuntu runner's synthetic demo alongside the independent simulator job.
* `actionlint .github/workflows/ci.yaml` passed. Ruff lint and format checks passed for the stack, smoke, integrity, studio API and portability tests.

## Frozen data and provenance

The local ULB CSV was present and matched the expected SHA-256 in `desk.datasets`. The demo and both completed splits under `runs/ulb-20261212-resumable` passed `desk.evidence.inspect_run`. After the startup fix, GET requests to `/`, `/dataset/`, `/benchmarks/`, `/diagnostics/` and `/queue/` on each ULB split showed verified real-data provenance without service warnings. No ULB scoring forms were submitted, no ULB training was run and sealed evaluation was left closed.

Before and after the run, `python -m launcher.integrity --all` returned the same digest across 1,592 files in `runs/`, `reports/` and `data/`, including incomplete runs. The combined digest is specific to this checkout.

```text
91733f9956d251a76aa8caa365fd6c6050e1744011e77b2330dd598a655abd88
```

The isolated Linux checkout also passed its own before/after comparison following synthetic setup. Its separately generated demo has its own provenance.
