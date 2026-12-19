# CodeRed: hybrid fraud-detection research

CodeRed is a local research portal for scoring transactions, reviewing alerts and comparing classical and simulated quantum models. It has not been validated for payment decisions.

## Quick start

1. **Clone** with `git clone https://github.com/chiragC-w/credit-codered.git` and run `cd credit-codered`.
2. **Start one deployment** from the repository root.

   | Environment | Command |
   | --- | --- |
   | Docker with Compose v2 and Linux containers | `docker compose up --build -d --wait` |
   | Windows PowerShell with Python 3.11+ | `.\setup.ps1` |
   | Linux or macOS with Python 3.11+ | `bash setup.sh` |

3. **Open the portal.** Docker serves [127.0.0.1:8001](http://127.0.0.1:8001/). Native setup opens a free loopback port. Find it with `python run_desktop.py status` (`python3` on Unix).
4. **Score a sample.** On Overview, choose **Getting started → Load a sample transaction → Score transaction**. Inspect the route and the **Why this score?** panel.
5. **Review a batch.** In **Dataset upload**, choose **Load synthetic sample** or **Preview CSV** with a compatible file. Check the preview, choose **Score batch**, then open **Live batches → Review this batch**.

**Data provenance.** Both demos run without Kaggle. Docker uses an illustrative simulator. Native setup trains on generated transactions. Uploading a CSV leaves the active model unchanged. For real ULB scoring, select a [verified ULB run](docs/setup.md#real-ulb-assessment).

Stop Docker with `docker compose down` to retain saved cases. For native setup, use `python run_desktop.py stop` (`python3` on Unix).

## Guides

| Goal | Guide |
| --- | --- |
| Install or configure | [Native setup](docs/setup.md) · [Docker Compose](docs/setup.md#docker-deployment) · [Frozen inference](docs/setup.md#optional-frozen-inference) |
| Review and export cases | [Five-minute demo](docs/setup.md#five-minute-demo) · [Operating limits](docs/setup.md#staff-checks-and-operating-limits) |
| Diagnose a problem | [Troubleshooting](docs/troubleshooting.md) · [Operator runbook](docs/ops.md) |
| Verify a checkout | [Platform checks](docs/setup.md#platform-checks) · [Test results](docs/platform-verification.md) · [Repository layout](docs/setup.md#repository-layout) |
| Reproduce the research | [Benchmark reproduction](docs/benchmarks.md) · [ULB results](docs/ulb_benchmark_report.md) · [Legacy Streamlit console](docs/legacy-streamlit.md) |

The simulated quantum cascade scored below both classical baselines on average precision in both ULB splits. See [results and caveats](docs/benchmarks.md#reading-the-results) for the exact figures and statistical limitations.

[Release notes](docs/releases/v0.1.0.md) · [Changelog](CHANGELOG.md) · [Known limitations](docs/setup.md#known-limitations)

## License and data attribution

CodeRed software is available under the [MIT License](LICENSE). Third-party components retain their own notices, including [Chart.js](frontend/static/chart-LICENSE.md). See [Contributing](CONTRIBUTING.md) for setup, verification and pull requests.

The real-data benchmark uses the **ULB Credit Card Fraud Detection** dataset linked in the [data guide](docs/benchmarks.md#get-the-data). The software license does not cover the dataset. Check the publisher's terms and attribution requirements before reuse or redistribution. Raw data is not distributed here.
