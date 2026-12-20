# Contributing to Fraud-Cascade-QML

## Report a bug or propose a change

For suspected vulnerabilities, follow the [security disclosure policy](SECURITY.md) before sharing any details.

Search [existing issues](https://github.com/chiragC-w/Fraud-Cascade-QML/issues) first. For a bug, use the bug report template and include a minimal synthetic example. Share only redacted log excerpts. Keep credentials, customer records, raw CSVs and workspace databases private.

For an enhancement, open an issue describing the problem, who encounters it, the proposed behavior and how to verify it. Flag any changes to scoring contracts, data provenance or saved report formats.

## Set up locally

Use Python 3.11 or newer with pip and venv. Python 3.13 is recommended. Run these commands from the repository root in a writable checkout.

| Platform | Install and verify the synthetic demo | Activate the environment |
| --- | --- | --- |
| Windows PowerShell | `.\setup.ps1 -SetupOnly` | `.\.venv\Scripts\Activate.ps1` |
| Linux or macOS | `sh setup.sh --setup-only` | `. .venv/bin/activate` |

Setup creates local credentials and generates `runs/demo` only when absent. See the [setup guide](docs/setup.md) for platform dependencies, Docker, startup and the practice workspace. Report local problems with `python run_desktop.py doctor`.

### Coverage

After setup and activation, run `python -m pip install -e ".[dev]"`. Linux CI requires 80% line coverage across `src/`. To reproduce it in a clean checkout, use a fresh run ID and include the synthetic pipeline and HTTP checks.

```sh
python -m coverage erase
python -m coverage run -m src.run fresh --run-id ci-coverage --synthetic --smoke
python -m coverage run -m src.verify_run --run-id ci-coverage
python -m coverage run -m src.serve.verify_backend --run ci-coverage
python -m coverage combine
python -m pytest -q --cov --cov-append --cov-report=term-missing --cov-report=xml
```

### GNU Make shortcuts

| Goal | Command |
| --- | --- |
| Install and verify without launching | `make setup` |
| Launch and manage the portal | `make portal` or `make start`, then `make status`, `make doctor` or `make stop` |
| Run pytest and both Django suites | `make test-all` |
| Run one suite | `make test`, `make test-frontend` or `make test-portal` |
| Check a running synthetic practice workspace | `make smoke` for trained inference or `make smoke SMOKE_ARGS=--simulator` for the simulator |
| Compare frozen files with a saved digest | `make integrity BASELINE=.venv/frozen.sha256` |

See [platform checks](docs/setup.md#platform-checks) for practice mode and baseline creation. The smoke test writes synthetic practice records.

## Publish a release

Wait for CI to pass on the intended commit before pushing a new `v*` tag. The [release workflow](.github/workflows/release.yml) publishes immediately on tag push. It verifies the remote tag and generates GitHub release notes. To include a custom introduction, commit `docs/releases/<tag>.md` before tagging. The workflow runs independently of tag-triggered CI.

## Check your changes

Run the repository and Django suites in the activated environment. Neither suite requires ULB data.

```sh
pytest tests -q
python frontend/manage.py test
```

For portal changes, follow the [practice smoke test](docs/setup.md#platform-checks). It exercises scoring, explanations, batch progress, reviews and export without writing to the normal review queue.

For the existing backend and frontend integration verifiers, use the trusted frozen split described in the [benchmark procedure](docs/benchmarks.md#run-the-benchmark) and [verification guide](docs/benchmarks.md#tests-and-verification).

```sh
python -m src.serve.verify_backend --run ulb-20261212-resumable/stratified
python -m app.verify_flow
```

The backend accepts a completed run path relative to `runs/`. The frontend verifier expects the exact split above and writes local evidence under `service-data/`. Both use synthetic transactions. If the required artifacts are unavailable, identify the skipped verifier and reason in the pull request.

## Preserve research evidence

- Keep existing runs, frozen models, manifests, metrics and evaluation outputs unchanged. Never rerun evaluation on a sealed split to verify a change.
- Use a new, unique run ID for any separately requested experiment. Label simulator output, trained synthetic results and real ULB results separately. Include the run ID, split and verification status with reported results.
- Keep scratch CSVs in `.local-tests/`. Do not commit datasets, credentials, local logs or generated workspaces.

## Submit a pull request

Create a focused branch, add regression tests and update the relevant documentation. Match the surrounding formatting and run applicable lint checks. Review `git diff --check` and your staged files before committing. Link the issue, explain the change, list test results and describe any breaking changes or migration steps. [CODEOWNERS](CODEOWNERS) routes reviews to the maintainer.
