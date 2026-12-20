# Fraud-Cascade-QML: hybrid fraud-detection research

[![CI](https://github.com/chiragC-w/Fraud-Cascade-QML/actions/workflows/ci.yaml/badge.svg)](https://github.com/chiragC-w/Fraud-Cascade-QML/actions/workflows/ci.yaml)
[![Release](https://img.shields.io/github/v/release/chiragC-w/Fraud-Cascade-QML)](https://github.com/chiragC-w/Fraud-Cascade-QML/releases)
[![MIT license](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![Container image](https://img.shields.io/badge/ghcr.io-fraud--cascade--qml-24292f?logo=docker)](https://github.com/chiragC-w/Fraud-Cascade-QML/pkgs/container/fraud-cascade-qml)

Fraud-Cascade-QML is a local research portal for scoring transactions, reviewing alerts and comparing classical and simulated quantum models. It has not been validated for payment decisions.

![Fraud-Cascade-QML Overview showing the synthetic run, service checks and cascade routing](docs/assets/overview.png)

**Synthetic demo** · [15-second tour](docs/assets/demo.gif) · [Single score](docs/assets/score.png) · [Why this score?](docs/assets/why.png) · [Batch review](docs/assets/review.png) · [Model comparison](docs/assets/comparison.png) · [Diagnostics](docs/assets/diagnostics.png) · [Architecture](docs/architecture.md)

**ULB test results** · Average precision (higher is better). Classical only ranked first on both splits. Some paired differences were inconclusive.

| ULB split | Classical only | RBF cascade | Simulated quantum cascade |
| --- | ---: | ---: | ---: |
| Stratified | **0.856142** | 0.821819 | 0.820572 |
| Time-ordered | **0.792987** | 0.792646 | 0.776509 |

[Result plots](docs/benchmarks.md#result-plots) · [Paired intervals and limitations](docs/ulb_benchmark_report.md)

## Quick start

1. **Clone** with `git clone https://github.com/chiragC-w/Fraud-Cascade-QML.git` and run `cd Fraud-Cascade-QML`.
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
| Verify a checkout | [Platform checks](docs/setup.md#platform-checks) · [v0.1.0 verification](docs/platform-verification.md) · [Repository layout](docs/setup.md#repository-layout) |
| Reproduce the research | [Benchmark reproduction](docs/benchmarks.md) · [ULB results](docs/ulb_benchmark_report.md) · [Legacy Streamlit console](docs/legacy-streamlit.md) |

[v0.1.0 release notes](docs/releases/v0.1.0.md) · [Changelog](CHANGELOG.md) · [Known limitations](docs/setup.md#known-limitations)

## License and data attribution

Fraud-Cascade-QML software is available under the [MIT License](LICENSE). Third-party components retain their own notices, including [Chart.js](frontend/static/chart-LICENSE.md). See [Contributing](CONTRIBUTING.md) for setup, verification and pull requests.

The real-data benchmark uses the **ULB Credit Card Fraud Detection** dataset linked in the [data guide](docs/benchmarks.md#get-the-data). The software license does not cover the dataset. Check the publisher's terms and attribution requirements before reuse or redistribution. Raw data is not distributed here.
