# Completed ULB benchmark

Run: `runs/ulb-20261212-resumable`. Reporting uses saved aggregates only; no evaluation, tuning or test-label reopening.

**The quantum stage did not beat the classical baselines on PR-AUC in either split.** The quantum cascade is significantly worse than classical-only on the stratified split and significantly worse than the RBF cascade on the time-ordered split (paired 95% intervals exclude zero). Other comparisons whose intervals cross zero are inconclusive, not wins.

PR-AUC below means average precision. Intervals are 95% stratified percentile bootstrap intervals (2000 draws), conditional on fitted models and observed class counts. They do not account for temporal dependence or model-selection uncertainty.

## stratified

Test rows: 56746; frauds: 95. Data: **ULB creditcard.csv**. Stage 1: `xgboost`.

| Model | AP | 95% AP interval | Recall | FP | FN | Cost |
|---|---:|---|---:|---:|---:|---:|
| cascade_quantum | 0.820572 | [0.743017, 0.893355] | 0.842105 | 122 | 15 | 3099.10 |
| cascade_rbf | 0.821819 | [0.744489, 0.894589] | 0.842105 | 68 | 15 | 2829.10 |
| classical_only | 0.856142 | [0.788852, 0.917194] | 0.789474 | 3 | 20 | 2930.70 |
| full_strength/autoencoder | 0.558553 | [0.469599, 0.652766] | 0.800000 | 128 | 19 | 3126.72 |
| full_strength/isolation_forest | 0.387554 | [0.298864, 0.498845] | 0.694737 | 254 | 29 | 4956.79 |
| full_strength/logistic | 0.716964 | [0.620718, 0.817516] | 0.747368 | 9 | 24 | 3074.60 |
| full_strength/random_forest | 0.855708 | [0.786246, 0.919652] | 0.778947 | 4 | 21 | 3254.90 |
| full_strength/rbf_svm | 0.484560 | [0.392420, 0.586780] | 0.484211 | 72 | 49 | 10903.27 |
| full_strength/xgboost | 0.856142 | [0.788852, 0.917194] | 0.789474 | 3 | 20 | 2930.70 |
| like_for_like/autoencoder | 0.324891 | [0.232582, 0.419747] | 0.600000 | 453 | 38 | 9715.39 |
| like_for_like/isolation_forest | 0.044914 | [0.034620, 0.058356] | 0.368421 | 452 | 60 | 11047.09 |
| like_for_like/logistic | 0.315706 | [0.222931, 0.417694] | 0.673684 | 651 | 31 | 9029.45 |
| like_for_like/random_forest | 0.587882 | [0.483604, 0.700884] | 0.736842 | 305 | 25 | 8995.41 |
| like_for_like/rbf_svm | 0.524436 | [0.426702, 0.642422] | 0.736842 | 249 | 25 | 5331.33 |
| like_for_like/xgboost | 0.581981 | [0.478183, 0.696987] | 0.821053 | 518 | 17 | 6584.02 |
| quantum_only | 0.487139 | [0.389767, 0.611557] | 0.757895 | 577 | 23 | 7052.61 |

| Paired AP difference | Difference | 95% interval | Excludes zero |
|---|---:|---|---|
| cascade_quantum_minus_cascade_rbf | -0.001247 | [-0.004318, 0.001002] | False |
| cascade_quantum_minus_classical_only | -0.035570 | [-0.064252, -0.010784] | True |
| quantum_only_minus_like_for_like/rbf_svm | -0.037297 | [-0.078114, 0.008854] | False |

Saved row-level scores: `stratified/reports/test_score_evidence.npz`; SHA-256 `c7f237e86c95dbf4bd1cc5c8894ceea9a6e074f27808c07fc8ba6f89f21a302a`. File existence and hash verified; test-label arrays were not loaded.

## time_ordered

Test rows: 56746; frauds: 74. Data: **ULB creditcard.csv**. Stage 1: `xgboost`.

| Model | AP | 95% AP interval | Recall | FP | FN | Cost |
|---|---:|---|---:|---:|---:|---:|
| cascade_quantum | 0.776509 | [0.679053, 0.860967] | 0.662162 | 4 | 25 | 3993.33 |
| cascade_rbf | 0.792646 | [0.702379, 0.872919] | 0.662162 | 4 | 25 | 3993.33 |
| classical_only | 0.792987 | [0.702639, 0.873151] | 0.662162 | 4 | 25 | 3993.33 |
| full_strength/autoencoder | 0.260679 | [0.196427, 0.354110] | 0.500000 | 78 | 37 | 4808.02 |
| full_strength/isolation_forest | 0.125405 | [0.091904, 0.173101] | 0.581081 | 289 | 31 | 4861.01 |
| full_strength/logistic | 0.744561 | [0.634334, 0.856491] | 0.648649 | 2 | 26 | 3075.73 |
| full_strength/random_forest | 0.813122 | [0.726233, 0.889246] | 0.864865 | 209 | 10 | 3394.89 |
| full_strength/rbf_svm | 0.227203 | [0.158454, 0.331990] | 0.743243 | 560 | 19 | 6121.50 |
| full_strength/xgboost | 0.792987 | [0.702639, 0.873151] | 0.662162 | 4 | 25 | 3993.33 |
| like_for_like/autoencoder | 0.686831 | [0.573743, 0.789045] | 0.716216 | 32 | 21 | 2656.71 |
| like_for_like/isolation_forest | 0.640401 | [0.530460, 0.745678] | 0.689189 | 102 | 23 | 3567.26 |
| like_for_like/logistic | 0.761001 | [0.660693, 0.846292] | 0.621622 | 1 | 28 | 3231.63 |
| like_for_like/random_forest | 0.793448 | [0.701723, 0.873386] | 0.824324 | 113 | 13 | 2936.20 |
| like_for_like/rbf_svm | 0.777928 | [0.687072, 0.858301] | 0.689189 | 7 | 23 | 3959.06 |
| like_for_like/xgboost | 0.772304 | [0.677219, 0.858432] | 0.810811 | 247 | 14 | 3608.42 |
| quantum_only | 0.317347 | [0.243487, 0.422290] | 0.770270 | 165 | 17 | 3699.47 |

| Paired AP difference | Difference | 95% interval | Excludes zero |
|---|---:|---|---|
| cascade_quantum_minus_cascade_rbf | -0.016137 | [-0.036882, -0.001485] | True |
| cascade_quantum_minus_classical_only | -0.016478 | [-0.042061, 0.003912] | False |
| quantum_only_minus_like_for_like/rbf_svm | -0.460581 | [-0.533009, -0.360061] | True |

Saved row-level scores: `time_ordered/reports/test_score_evidence.npz`; SHA-256 `7d397b2c53db6f39bcd106f3dc915c75940f5d2937dc152fcb82d27ab6e61777`. File existence and hash verified; test-label arrays were not loaded.

## Interpretation

Stratified: the quantum cascade increases recall from 0.789474 to 0.842105 but increases false positives from 3 to 122 and cost from 2930.70 to 3099.10. The RBF cascade achieves the same recall with 68 false positives and cost 2829.10. Thus the quantum cascade has no cost or ranking win over these comparators.
Time-ordered: both cascades and classical-only produce recall 0.662162, four false positives and cost 3993.33 at their frozen thresholds; quantum-cascade AP is lower. Quantum-only has higher recall (0.770270) and lower assumed cost (3699.47), but 165 false positives and substantially worse AP (0.317347); this tradeoff is not an overall superiority claim.

Costs = missed fraud transaction Amount plus 5 per false positive. These are declared offline assumptions, not proven production savings. Both splits share source rows and are not independent replications.

## Blueprint deviations

- 15 rather than 50 search trials per model; 3 rather than 5 training CV folds; 3 rather than 5 quantum seeds (42, 43, 44).
- Full-feature RBF-SVM uses a 15000-row stratified training cap and 128 MB cache. Other full-strength estimators use full fit folds; the RBF comparison is resource-limited.
- Held-fold quantum scoring uses 256-row chunks to avoid the earlier memory failure; the kernel and held-out row set are unchanged. Four estimator workers and two BLAS/Torch threads.
- No new circuit/scaling diagnostics sweep; optional hardware, HQNN and QAOA were not run.
- Fold/stage checkpoints and evidence-only interval recovery support interrupted execution. Both runs were frozen before either test evaluation; no test-driven retuning.

## Provenance and remaining blockers

Real supplied ULB CSV SHA-256: `76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89`. Raw CSV is gitignored. Deduplication leaves 283726 rows and 473 frauds. Split indices match the original registered definitions. The full-budget run remains cancelled; the earlier failed bounded run is not evidence of completed evaluation.
- Calibration, Stage-1 selection, routing and thresholds reuse validation labels; validation optimism and non-nested selection remain limitations.
- Two days of ULB data do not establish performance on current or independently sourced fraud. Test fraud counts are small.
- Full-budget/full-row RBF comparison, comprehensive diagnostics/ablations, operational load/latency tests and production monitoring/security review remain outstanding.
- Historical synthetic runs lack row-score evidence; these ULB runs preserve it. This report does not repair or replace historical results.

Sources: each split `reports/results.json`, `model_manifest.json`, `test_score_evidence.npz`, and parent `preregistration.json`, `both_frozen.json`, `benchmark.md`. All results and evidence were verified present before backend work.
