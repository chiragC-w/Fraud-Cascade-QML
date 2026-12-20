# Portal setup and analyst workflow

[Quick start](../README.md#quick-start) · [Benchmark reproduction](benchmarks.md) · [Legacy console](legacy-streamlit.md) · [Troubleshooting](troubleshooting.md)

Run commands from the repository root. Start with [native setup](#native-desktop-setup) or [Docker Compose](#docker-deployment), then try the [five-minute demo](#five-minute-demo).

## Native desktop setup

Use Python 3.11 or newer with pip and venv. Python 3.13 is recommended. Setup warns on other versions and selects compatible package pins for 3.11 and 3.12. Availability of binary packages depends on your Python version and platform. First installation needs network access and storage for the ML and quantum dependencies. No Kaggle account, ULB download, pre-trained models, environment activation or manual secrets are required.

| Platform | Install, verify and open | Install and verify only |
| --- | --- | --- |
| Windows PowerShell | `.\setup.ps1` | `.\setup.ps1 -SetupOnly` |
| Linux or macOS | `bash setup.sh` | `bash setup.sh --setup-only` |

Both scripts create or reuse **one environment** at `.venv` for Django, FastAPI, inference and tests. They create `.env` from [.env.example](../.env.example) if absent, generate private local keys once, run `src.run fresh --run-id demo --synthetic --smoke` only when `runs/demo` is absent, and check the completed demo against its manifest and score evidence. If an existing demo is incomplete or invalid, setup stops and preserves the directory. Inspect `runs/demo/logs/` before proceeding. Existing standalone UI environments are ignored. The first install and synthetic training can take several minutes. Future launches only need `python run_desktop.py start` on Windows or `python3 run_desktop.py start` on Unix.

Open **Getting started** and choose **Load a sample transaction**. A trained synthetic run displays **Demo mode — synthetic data. Upload your own CSV for real scoring.** Uploaded rows use that model. A CSV upload does not turn it into a ULB-trained run. The separate lightweight simulator always uses illustrative values.

For services without a window, use `.\setup.ps1 -NoBrowser` or `sh setup.sh --no-browser`. The launcher prints the actual app and API URLs. Django uses a free loopback port. FastAPI prefers port 8000 and falls back to a free port if occupied. Run `python run_desktop.py status` to see both URLs again. Use `python3` on Unix. Select an interpreter for initial setup with `-Python C:\path\to\python.exe` or `PYTHON=python3.13 sh setup.sh`.

### Platform checks

Use a writable checkout and a separate virtual environment on each OS. The native CI matrix targets Python 3.13 on Windows, Linux x86-64 and macOS (the `macos-latest` runner). On Debian or Ubuntu install the matching Python venv package and libgomp1. On macOS use `brew install python@3.13 libomp`. Intel Mac wheel availability is unverified. See the [local verification report](platform-verification.md) for the platforms exercised and remaining checks.

Start with the desktop stopped. The smoke check adds synthetic practice records, escalates one test case, previews the sample CSV and checks the batch export. It refuses normal and real ULB workspaces. Run pytest and both Django suites separately so each Django application loads its own settings and temporary database. The optional SHA-256 comparison reads every file in `runs/`, `reports/` and `data/`, including incomplete experiments. Leave training stopped during this check.

Windows PowerShell

```powershell
./setup.ps1 -SetupOnly
python -m launcher.integrity --all | Set-Content -Encoding ascii .venv/frozen.sha256
./.venv/Scripts/python.exe -m pytest -q
./.venv/Scripts/python.exe frontend/manage.py test
./.venv/Scripts/python.exe -m django test app.portal.tests --settings=app.portal.settings
$env:DESK_PRACTICE = "1"
python run_desktop.py start --run demo --no-browser
python run_desktop.py status
python -m launcher.smoke
python run_desktop.py stop
Remove-Item Env:DESK_PRACTICE
python -m launcher.integrity --all .venv/frozen.sha256
```

Linux and macOS

```sh
PYTHON=python3.13 sh setup.sh --setup-only
.venv/bin/python -m launcher.integrity --all > .venv/frozen.sha256
DESK_PRACTICE=1 .venv/bin/python run_desktop.py start --run demo --no-browser
.venv/bin/python run_desktop.py status
.venv/bin/python -m launcher.smoke
.venv/bin/python run_desktop.py stop
.venv/bin/python -m pytest -q
.venv/bin/python frontend/manage.py test
.venv/bin/python -m django test app.portal.tests --settings=app.portal.settings
.venv/bin/python -m launcher.integrity --all .venv/frozen.sha256
```

## Frontend checks and screenshots

Use Node.js 22 and npm from the repository root after native setup. Start with the desktop stopped.

```sh
npm install --ignore-scripts
npx playwright install chromium
npm run lint
npm run format:check
```

Use `npm run format` to apply Prettier. Both checks skip the vendored Chart.js bundle. On Linux, use `npx playwright install --with-deps chromium` if system libraries are missing.

Start the synthetic practice portal in PowerShell with `$env:DESK_PRACTICE='1'` followed by `python run_desktop.py start --run demo --no-browser`. On Linux or macOS use `DESK_PRACTICE=1 .venv/bin/python run_desktop.py start --run demo --no-browser`.

Run `npm run test:e2e`. Playwright reads the launcher URL from `service-data/desktop/state.json` or uses `PORTAL_URL` for an existing practice server on `http://127.0.0.1:PORT`. The test scores a preset, uploads the 40-row synthetic CSV, escalates a case and verifies the filtered download. It writes practice records and leaves documentation images unchanged.

Run `npm run screenshots` to repeat the journey and overwrite the overview, score, why, review, comparison and diagnostics PNGs in `docs/assets/`. Review the images before committing. The GIF stays unchanged. Stop with `python run_desktop.py stop` (`python3` on Unix). In PowerShell run `Remove-Item Env:DESK_PRACTICE` to restore normal startup.

## Dependency and security checks

The only install lock is `requirements.txt`. Both setup scripts use the same Python bootstrap. For a fresh virtual environment, run `python -m pip install --require-hashes -r requirements.txt` followed by `python -m pip check`. Linux uses the hashed CPU build of PyTorch. Windows pywebview needs the hash-checked proxy-tools source archive. Use the default pip build isolation for it.

The simulator and desktop bootstrap install the portal section of this same file. Keep its dependency closure above the `# Full environment` divider. To check that subset, run `python launcher/dependencies.py portal > portal.txt` in a POSIX shell and install the result with `--require-hashes` in an empty environment.

Dependabot proposes weekly updates. Review release notes, Python markers, platform wheels and hashes before merging. To refresh a dependency, use uv 0.14.0 with `uv pip compile --universal --python-version 3.11 --generate-hashes --no-header --no-annotate` on a temporary input with the proposed pins. Resolve Linux torch from the official CPU index only and preserve the exact non-Linux build selector. Review the resulting hash changes, check both profiles, and run native and container tests. Never regenerate frozen run records during dependency updates.

CI runs Bandit at medium severity and above and audits all locked public releases, including alternative Python and platform versions. In a separate tools environment install `bandit==1.9.4` and `pip-audit==2.10.1`, then run `python -m bandit --ini .bandit -r . -ll` and `python launcher/dependencies.py audit`. The audit reads the lock without installing application packages. It queries the public PyTorch release for the corresponding Linux CPU build.

## Docker deployment

Use Linux containers with Docker Compose on Linux or Docker Desktop on macOS or Windows. Confirm that `docker version` shows a server. Run commands from the repository root.

### Prebuilt GHCR image

Use Compose 2.24.4 or newer. Once published, `ghcr.io/chiragc-w/fraud-cascade-qml:latest` provides the full CPU environment for Linux amd64 and arm64. Docker selects the platform automatically. For a private package, run `docker login ghcr.io` first. To pin a release, set `FRAUD_CASCADE_QML_IMAGE=ghcr.io/chiragc-w/fraud-cascade-qml:v0.1.0` in the project `.env`, substituting an available tag.

```sh
docker compose -f docker-compose.yml -f docker-compose.ghcr.yml pull
docker compose -f docker-compose.yml -f docker-compose.ghcr.yml up --no-build -d --wait --wait-timeout 180
```

Open [the simulator](http://127.0.0.1:8001/). Stop it with `docker compose -f docker-compose.yml -f docker-compose.ghcr.yml down`. Both deployment methods use the same named volumes and runtime settings. Keep credentials out of build arguments and images.

For [frozen inference](#optional-frozen-inference), stop the simulator, set `FRAUD_CASCADE_QML_RUN_PATH` as described below and use the downloaded image for both services. Keep the GHCR override last.

```sh
docker compose -f docker-compose.yml -f docker-compose.frozen.yml -f docker-compose.ghcr.yml up --no-build -d --wait --wait-timeout 180
docker compose -f docker-compose.yml -f docker-compose.frozen.yml -f docker-compose.ghcr.yml down
```

### Local build

```sh
docker compose config --quiet
docker compose up --build -d --wait --wait-timeout 120
docker compose ps
docker compose logs --tail 50 api portal
```

Open [the unified portal](http://127.0.0.1:8001/). Plain `docker compose up` also works in the foreground. The default **synthetic simulator** uses illustrative scores and separate checked-in synthetic reports. It requires no local Python setup, API key, private dataset or trained run. Run the following optional check only in the practice workspace. It creates synthetic cases and a sample batch.

```sh
docker compose exec -T portal python -m launcher.smoke --url http://127.0.0.1:8001 --simulator
docker compose down
```

### Network, settings and storage

* Django and its single batch worker run in `portal`. FastAPI runs in `api`. The containers share a network namespace so the client can use private loopback at port 8000. Compose publishes **only** `127.0.0.1:8001` through the namespace owner, `api`. Keep the research portal local and run one replica per service.
* Set `FRAUD_CASCADE_QML_PORT` in the shell or the project `.env` if port 8001 is busy. Optional positive `DESK_AMOUNT_LIMIT` and `DESK_FEATURE_LIMIT` values configure manual checks. Re-run `docker compose up -d --wait` after changes. Compose passes only selected settings. Desktop API keys, model mappings and the host `.env` file are excluded from the image.
* Both services run as UID/GID 10001 with read-only root filesystems. The named `workspace` volume stores practice records at `/app/service-data/desktop`. Studio stores derived explanation results in its own `explanation-cache` volume. The API initializes a random key in the private `credentials` volume. Django mounts it read-only. Restrict Docker access to trusted operators. The `runs` volume is read-only. `docker compose down` retains these volumes. Adding `-v` deletes them, including saved cases.
* The API health check calls authenticated metadata to verify model availability. Portal health requires Django readiness and FastAPI health. If startup fails, inspect the service logs and check access to the mounted directories for UID 10001. Container logs rotate at 10 MB with three files per service.

### Signed synthetic demo

Skip local training with `demo-run.tar.zst` from [GitHub Releases](https://github.com/chiragC-w/Fraud-Cascade-QML/releases). It contains **synthetic demo data only** and no real ULB data. The Cosign bundle includes the archive signature and signing certificate.

From the matching checkout, use Bash with GitHub CLI, Cosign 3, GNU tar, zstd and sha256sum. Set `tag` to a trusted release offering all three files. The commands create a new directory outside the checkout and leave existing frozen runs intact.

```bash
read -rp 'Release tag (including v): ' tag
repo=chiragC-w/Fraud-Cascade-QML
dest=$(mktemp -d "$HOME/fraud-cascade-qml-demo.XXXXXXXX") && (
  cd "$dest" || exit 1
  gh release download "$tag" --repo "$repo" --pattern 'demo-run.tar.zst*' || exit 1
  cosign verify-blob --bundle demo-run.tar.zst.sigstore.json \
    --certificate-identity "https://github.com/$repo/.github/workflows/release.yml@refs/tags/$tag" \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com demo-run.tar.zst || exit 1
  sha256sum demo-run.tar.zst | cmp - demo-run.tar.zst.sha256 || exit 1
  tar --zstd -xf demo-run.tar.zst || exit 1
  test -f demo/complete.json || exit 1
  chmod -R a+rX demo
) && export FRAUD_CASCADE_QML_RUN_PATH="$dest/demo" FRAUD_CASCADE_QML_IMAGE="ghcr.io/chiragc-w/fraud-cascade-qml:$tag"
```

Stop on any error. After success, use the [prebuilt frozen Compose command](#prebuilt-ghcr-image) in the same shell. Save both exported values in the project `.env` for later sessions if needed.

### Optional frozen inference

Stop the simulator first. Use only trusted completed experiments because model loading deserializes artifacts. Set `FRAUD_CASCADE_QML_RUN_PATH` to the directory containing `complete.json` in your shell or `.env`. It defaults to `./runs/demo`. The override mounts only that directory read-only under the container alias `runs/selected`. Missing directories cause startup to fail. The backend image installs the full CPU dependencies while the portal stays lightweight. No training runs during image build or startup.

```sh
docker compose -f docker-compose.yml -f docker-compose.frozen.yml up --build -d --wait --wait-timeout 180
docker compose -f docker-compose.yml -f docker-compose.frozen.yml down
```

Before stopping the stack, check the report provenance and SHA-256 status in the portal. For the synthetic demo only, run `docker compose -f docker-compose.yml -f docker-compose.frozen.yml exec -T portal python -m launcher.smoke --url http://127.0.0.1:8001`. Both services need read access to the selected files and directory traversal permission for UID 10001. If needed, mount a disposable copy with suitable permissions and leave the original untouched. A ULB assessment that needs the original CSV also requires a separate read-only bind mount to `/app/data/raw/creditcard.csv` on the portal. No dataset is bundled.

### CI verification

GitHub Actions runs native setup, Ruff, pytest, both Django suites and artifact checks on Ubuntu, macOS and Windows. Each runner exercises the trained synthetic demo and then the lightweight simulator. Linux jobs scan Git history with Gitleaks, validate both Compose configurations, build the simulator stack, check container permissions and run the HTTP smoke test from the host and inside the portal. The Ubuntu runner also builds the frozen image, serves a read-only copy of its freshly trained synthetic demo and compares the copy with the original after scoring.

## Backend operations

Both FastAPI services expose public `GET /healthz` and `GET /readyz` alongside the original `/health`. Use the FastAPI URL printed by `run_desktop.py status`. In Compose the API stays private. Readiness returns HTTP 503 for unavailable dependencies. Set `FRAUD_CASCADE_QML_RATE_LIMIT=60/minute` to control write traffic. Authenticated `POST /reload` refreshes models without restarting the server. See [backend controls](backend.md#probes-limits-and-reload) for key selection, error correlation and limits.

## Optional local configuration

The launcher, Django and FastAPI load the repository's `.env` automatically. Setup creates `.env` once. Edit that file for local overrides and restart the app. Fresh installs default to `FRAUD_CASCADE_QML_API_URL=http://127.0.0.1:8000`, `FRAUD_CASCADE_QML_MODEL_RUNS={"default":"demo"}` and `FRAUD_CASCADE_QML_UI_PRINCIPAL=analyst`. Existing single-key accounts retain their original owner. Use one literal assignment per line. Exported values take precedence over the same keys in the file, followed by generated credentials in `service-data/desktop/.credentials.env`. Both secret files are ignored by Git. Protect them from other users and cloud sync. The desktop always binds locally, uses the actual managed port internally, and disables Django debug output.

Setup generates a persistent `DJANGO_SECRET_KEY`. If a valid older credentials file lacks that key, setup or a portal launch without an override adds it while preserving existing API keys. Invalid private files stop startup with recovery instructions. Restore a trusted copy to keep existing credentials. Signed sessions survive restarts with the same signing key, but CSV previews remain in memory and must be reloaded after a restart.

Explicit `--run` selects the model for a desktop launch. Otherwise `FRAUD_CASCADE_QML_RUN_ROOT` takes precedence over the default entry in `FRAUD_CASCADE_QML_MODEL_RUNS`, which defaults to `{"default":"demo"}`. The normal trained demo has a **Demo / Synthetic Data** banner and a verified model version. A completed ULB run displays **Real ULB Data**. Missing or invalid explicitly selected runs raise an error. When the demo has never been created, `python run_desktop.py start` can launch the lightweight simulator using only desktop packages. Set `DESK_DEMO=1` to explicitly use that simulator. Restart after configuration changes.

On Windows, install the Microsoft Edge WebView2 Runtime if it is missing. Run this once from the repository in PowerShell. Running it again updates the start shortcut and removes this installation's old stop shortcut.

```powershell
.\Install-Desktop.ps1
```

Double-click **Fraud-Cascade-QML start** to open the Windows app in its own WebView2 window. The floating **×** stays above other windows near the bottom-right of the app monitor's work area. Click it once, use the title-bar close button or press Alt+F4 in the app to shut down both services and dismiss the overlay. Save any edits first. Minimized windows remain open. Start again to restore the existing window. Other browser tabs are independent and closing one has no effect on the desktop app.

On macOS and Linux the CLI uses the default browser. The native overlay and automatic window shutdown are Windows features. Use `python3 run_desktop.py stop` on these platforms. On Windows, `--no-browser` starts the services without a window or overlay. Use the start shortcut to attach a window later or use the CLI stop command below.

```powershell
python run_desktop.py start
python run_desktop.py status
python run_desktop.py doctor
python run_desktop.py restart --offline
python run_desktop.py stop
```

Use `--no-browser` for scripted startup. The doctor command installs missing desktop dependencies and checks the optional inference environment, local ULB hash, completed runs, artifacts and saved score evidence. If an environment is broken, repeat the [native installation](#native-desktop-setup). Use `restart` to change runs. Without a run argument it returns to the demo. For a separate rehearsal database set `$env:DESK_PRACTICE='1'` before startup. Remove the variable and restart for the normal workspace.

## Five-minute demo

Open **Getting started** on Overview. The three checks use the built-in synthetic samples, the current service and run verification, and saved scores in this workspace. **Load a sample transaction** fills the form without submitting it. Select **Score transaction** and return to Overview to see completion. Manual checks do not count as model scores.

If a CSV fails validation, follow the row and column guidance or download the synthetic CSV from the error panel. For an access error, check that Django and FastAPI use the same `STUDIO_API_KEY`, then restart both. The legacy console uses `FRAUD_CASCADE_QML_API_KEYS` and `FRAUD_CASCADE_QML_UI_PRINCIPAL`. Never paste credentials into a transaction. Use **Recheck service** after recovery. For a model mismatch, run `python run_desktop.py doctor` and select the same verified run in both services.

The desktop shortcut, `python run_desktop.py start` and `python -m app.launch` open the same Django portal. Use the one app URL printed at startup. Overview & demo, single scoring, uploads, live batches, review, model comparison, circuit diagnostics and export share one workspace per model version. Both automated scoring paths use the same server-side client and model version check. No Streamlit server or second browser tab is needed.

Visible pages check the local `/progress/` feed every 800 ms during work and every five seconds when idle. The sidebar shows active progress. The monitor updates without reloading and retries connection failures automatically. Jobs continue when you switch pages. After a scoring failure, restore the service and submit the same input to resume from committed rows. Closing the desktop service interrupts outstanding jobs.

1. Open **Single transaction**. Choose a preset, enter Time, Amount and V1 to V28, or expand **Import JSON** to paste or upload a transaction. Score it to compare the probability with the threshold and inspect the route, inference latency and model version. The setup demo uses a model trained on generated records. In simulator mode a deterministic teaching formula illustrates routing and the benchmark panels show the separate checked-in synthetic experiment. The simulator has no trained model, calibration or quantum computation.
2. Open **Dataset upload**, choose **Load synthetic sample** or preview a CSV, then select **Score batch**. The first five rows and repeat count help check the file before submission. Preview data stays available in server memory for up to 15 minutes or until discarded, replaced, evicted or restarted. You can also score directly in **Live batches**. The sidebar remembers the selected job in this browser session. The monitor shows queued, running, complete or failed status, committed rows, elapsed time and remaining time estimated from the current attempt. Use **Review this batch** to open just those cases. CSV uploads accept the ordered columns `Time,V1,...,V28,Amount` and optional trailing `Class`. Uploaded origins remain unverified. Limit each batch to 5,000 rows and 10 MB.
3. Open **Transactions & review**. Filter by inclusive probability limits from 0 to 1, risk, status, assignment or route. Probability limits exclude manual cases. The initial order is descending probability. Choose Highest risk to prioritize urgent manual cases too. Sort by status to see escalations first. All resolved includes confirmed and dismissed cases. The workspace summary shows distinct alerts reviewed today (UTC), average time to first review, outstanding cases by assignee and daily alert rates. Select cases for a shared action with an identifier and note. Export matching rows with **Export matches**. Use **Export** for the selected batch, a recent batch or all cases in the workspace. Downloads include saved rows at the time of export. Decisions are local review records only.
4. Inspect a case. The explanation measures the original Stage 1 score minus the score with one input zeroed. It highlights the five largest nonzero changes by absolute magnitude, ranks all 30 signed effects and marks changes in band membership. This local sensitivity method is non-additive, can use atypical reference inputs and does not attribute the final quantum combiner. The desktop caches validated effects with the case, on demand for batches. Studio also caches zero-ablation results by model version and input hash in SQLite. A cache hit skips inference but still counts toward the request quota. At most two explanation computations run concurrently. The four-second budget is checked between model calls. Reopen a case to retry a missing explanation.
5. Try **Bank staff desk → No analyst available**. This pauses new automated submissions in the current browser session. Running jobs continue. Try a manual record, document the checks and escalate it. Return to analyst mode to inspect history, complete missing original fields and run automated scoring in the same workspace.

### Real ULB assessment

Use the [registered ULB file](benchmarks.md#get-the-data) at `data/raw/creditcard.csv`. Use **ULB assessment → Validate & analyze file** to check the raw data and see distributions. After setup, select a trusted completed run listed by `doctor`. This example opens the stratified run on this machine.

```powershell
python run_desktop.py restart --run ulb-20261212-resumable/stratified
```

Run the file scan in that workspace. The monitor tracks preflight and checks the selected run against the file. The assessment shows saved held-out metrics. **Model comparison** exposes threshold sensitivity and uncertainty. Score a zero-based slice to inspect live routes, fallbacks and individual cases. Slice results can include training records and must never be treated as holdout performance. Switch to `ulb-20261212-resumable/time_ordered` to inspect the other split if installed. A clean clone needs a separate completed experiment for frozen inference. Desktop commands never train or rerun the locked evaluation.

### Staff checks and operating limits

**Manual / Rule Fallback** works without the scoring process. A failed single request saves a manual check. If a scoring job stops, restore scoring and submit identical input to resume, or choose **Use manual rules only** for a separate manual queue. Amounts at or above `DESK_AMOUNT_LIMIT` (default 1000 in input units), missing amounts, or three or more flags trigger urgent review. Absolute feature values at or above `DESK_FEATURE_LIMIT` (default 4), missing details and staff-reported unusual activity trigger checks. These are configurable demonstration rules with no validated bank policy or probability. Set positive finite limits before launch.

Marking normal requires all four checks and leaves the case open for analyst review. Use hold or supervisor escalation for uncertainty. Staff IDs and notes are mandatory for dispositions. No bank system, payment or customer contact is connected. Rescoring a short staff entry requires original numeric `Time`, `Amount` and the full `V` array. Never guess missing signals. Full model handoff requires using the same frozen workspace, including when starting offline with `--offline --run <run-id>`. Demo cases stay separate.

**Local research tool only.** Staff identifiers are self-declared. This is a shared local queue without enterprise identity, authorization controls or encrypted case storage. Use a trusted workstation and approved non-sensitive data. The checkout may be synchronized by OneDrive. Keep private records out of synced folders and never include card numbers or personal data in notes.

* `service-data/desktop/state.json` records the active service URLs, run and PIDs. `logs/desktop.log` under that directory rotates at startup after 2 MB.
* `service-data/desktop/workspace.sqlite3` holds cases, derived results, jobs, assignments and UTC audit history. Practice sessions use `practice.sqlite3`. Jobs are fingerprinted by workspace, source, scoring mode and normalized scoring inputs. Retry interrupted jobs with the same input. Bulk writes are atomic and deduplicate repeated form tokens.
* `launcher/` manages the API lifetime and checks. `studio_api.py` owns the authenticated score and explanation contract. `desk/` contains the simulator, rule checks, case storage, evidence inspection and job services. Django renders and orchestrates them. The legacy batch service has a separate database and no automatic history migration.
* Run `.\.venv\Scripts\python.exe frontend/manage.py test` for the desktop suite and `.\.venv\Scripts\python.exe -m pytest tests -q` for the existing repository tests. The UI badge covers only the desktop suite.

The managed portal in `app/portal/` extends the reference studio in `frontend/`. Run `python -m django test app.portal.tests --settings=app.portal.settings` for the portal tests. The standalone commands below open the reference studio without the portal extensions. The legacy Streamlit console in [the legacy guide](legacy-streamlit.md) is optional and uses separate storage.

## Optional developer startup · Django risk studio

For separate development processes, run setup once with `-SetupOnly`. With default settings, use these commands in two PowerShell windows from the repository root. Both services read the same generated credentials. Stop the managed desktop first to free port 8000.

```powershell
.\.venv\Scripts\python.exe -m uvicorn studio_api:app --host 127.0.0.1 --port 8000 --no-access-log
```

```powershell
$env:DJANGO_DEBUG = "1"
.\.venv\Scripts\python.exe frontend/manage.py runserver 127.0.0.1:8001
```

Open [the studio](http://127.0.0.1:8001/). Stop each terminal with Ctrl+C. For Unix use `.venv/bin/python` and `DJANGO_DEBUG=1` before the Django command.

* **Overview** compares the reported manifest ID with the verified registry version from authenticated `/metadata`. The registry verifies artifacts at startup and refreshes them on an authorized reload. The Django suite badge reads the last full local run from `.verification/django-tests.json`.
* **Scoring** posts `Time`, `Amount` and a 28-number `V` array through Django to authenticated `/score`. JSON import also accepts V1 through V28. The four constructed demo inputs target the stratified ULB run. Other models can route differently. The adapter requests the intermediate classical probability separately for combined decisions. Latency covers the original cascade call.
* **Benchmarks** reads `results.json` and optional `test_score_evidence.npz`. Charts group tied scores, keep every recall change and sample additional operating points. Cost sums missed fraud amounts and false alarm fees. Absent evidence leaves only saved summary metrics.
* **Kernel & audit** reads run-local circuit and selection reports. For release checks, see the [v0.1.0 release notes](releases/v0.1.0.md) and [platform verification report](platform-verification.md). Optional `pca_variance.json` and `kernel_matrix.json` accept an `explained_variance_ratio` array and a numeric `matrix` respectively. These are optional display formats. The supplied reports lack these arrays. Never edit a frozen run to fill missing panels.

Keep both development servers local. The studio has no end-user authentication and displays run reports to anyone who can reach it. For deployment configure `DJANGO_DEBUG=0`, a stable `DJANGO_SECRET_KEY`, comma-separated `DJANGO_ALLOWED_HOSTS`, authenticated access, HTTPS and static file serving. The existing batch service and Streamlit workflow remain available separately in [the legacy guide](legacy-streamlit.md).

## Known limitations

From [frontend](frontend.md), [backend](backend.md) and [benchmark](ulb_benchmark_report.md): this is a local research console with API-key ownership, not production authentication or security certification. SQLite is a single-host queue, not a distributed scheduler or tamper-evident ledger. Large uploads/exports can consume memory or delay writers; no production throughput/p99/load certification exists. The portal deduplicates batches and polls progress automatically. Submit failed inputs again to resume. There is no cancellation UI. Quantum timeouts cannot forcibly kill executing threads; bounded fallback uses classical scores. Models stay loaded until reload or restart. Upload provenance and labels are unverified. Retention, encryption, backups, quotas, TLS and deployment controls remain operator work. ULB covers only two days, has few test frauds, and validation-label reuse introduces selection optimism; modern independent validation and full-budget comparisons remain outstanding.

## Repository layout

| Folder/file | Purpose |
|---|---|
| `app/` | Managed portal, launcher, legacy Streamlit console, client and flow verifier. |
| `src/` | Preparation, classical/quantum models, cascade, benchmark, serving and verification. |
| `configs/experiment.yaml` | Blueprint/default configuration. |
| `tests/` | Unit/regression/integration tests. |
| `docs/` | Benchmark report, architecture and verification records. |
| `reports/` | Tracked historical **synthetic** reports/diagnostics; not the ULB run. |
| `data/raw/` | Local downloaded CSV; created during [ULB setup](benchmarks.md#get-the-data), ignored. |
| `runs/` | Local experiments and frozen artifacts; generated, ignored. |
| `service-data/` | Local uploads, SQLite, logs and verification state; generated, ignored. |
| `requirements.txt`, `run.py` | Hash-pinned dependencies and bootstrap runner. |
| `.github/workflows/ci.yaml` | Native test matrix and Docker Compose smoke check. |
