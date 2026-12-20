# ULB benchmark resume record

2026-12-12: inspected disk and Windows process inventory before restarting. No Python process was running. `ulb-20261211-full` remains cancelled; it is never resumed. `ulb-20261211-bounded` failed in QSVM cross-validation with an ArrayMemoryError allocating 443 MiB for held-fold states. Its test evaluator never started. No freeze, evaluation-start marker, row-level test scores or results exist in either split of that failed run.

Both prior reduced-run train/validation/test index arrays exactly match the cancelled full run's stratified and chronological definitions. The new run checks the same reference again before any training. This is evidence from the pipeline and saved artifacts, not an OS-wide audit of file access.

Raw CSV remains gitignored at `fraud-cascade-qml/.gitignore:4`. SHA-256: `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89`. Original rows: 284807, frauds: 492; exact deduplication removes 1081 rows including 19 frauds, leaving 283726 rows and 473 frauds. No historical frozen experiment was changed.

## New run and preregistered deviations

Run ID: `ulb-20261212-resumable`. Both stratified and time-ordered 60/20/20 splits are retained. All settings are fixed before test evaluation:

- 15 trials per model rather than 50; three training CV folds rather than five.
- Quantum seeds 42, 43, 44 rather than five seeds.
- Full-feature RBF-SVM uses a stratified training cap of 15000 rows and 128 MB kernel cache. Logistic/RF/XGBoost use their full fit folds. This makes RBF a resource-limited comparison; its cap applies to fit data only.
- Held-fold quantum kernel scoring now uses 256-row chunks. This fixes memory allocation without changing the kernel, feature grid, held-out rows or selection criterion. A numerical-equivalence test compares chunked decisions with the full kernel.
- Four workers for classical estimators and two BLAS/Torch threads. No new circuit/scaling sweep; this execution covers the requested predictive benchmark.
- 2000 stratified paired bootstrap resamples remain unchanged. Individual AP intervals and paired AP-difference intervals are saved. These intervals do not account for temporal dependence or model-selection uncertainty.

Both experiments must be frozen before either test is evaluated. Row-level scores, row indices, labels, amounts and all quantum seed scores are saved. No tuning after test results. Both experiments use the same source dataset and are not independent replications.

## Checkpoints and resume

Completed training folds and final training models are saved atomically under each split's `checkpoints/training/`. Stage checkpoints hash outputs and skip completed stages. The runner checks source, config and installed-package identities on resume and uses a controller lock plus process ownership checks to prevent concurrent execution. Interrupted training repeats only unfinished work. Interrupted freeze recovery verifies existing artifacts without refitting.

Evaluation has exclusive one-time access. After scoring, `evaluation_pending.json` and hashed score evidence allow interval aggregation to resume without loading sealed test labels again. If interrupted before that evidence checkpoint, the runner stops rather than reopening test. Historical/final results cannot be overwritten. A report interrupted after writing its output but before its checkpoint requires inspection rather than silent replacement.

Start:

```text
python -m src.benchmark --run-id ulb-20261212-resumable --csv data/raw/creditcard.csv --trials 15 --bounded --split-reference runs/ulb-20261211-full/stratified/data/processed
```

Resume the same registered run (never use the cancelled ID):

```text
python -m src.benchmark --run-id ulb-20261212-resumable --resume
```

Use the installed Python 3.13 environment. The final comparison report will be `runs/ulb-20261212-resumable/benchmark.md`, with each split's complete metrics and row-level evidence in its `reports/`. No new ULB test metrics are claimed in this status record.
