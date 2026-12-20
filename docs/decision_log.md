# Decision log

- The project lives in `fraud-cascade-qml` because the repository root contains unrelated projects.
- The default backend is ideal Qiskit statevector simulation. Hardware is off.
- The default data source is the manually supplied ULB CSV; absent that file, generated data are labelled `SYNTHETIC - not ULB data`.
- The random stratified split is primary; the time ordered split is a robustness check.
- Time-ordered indices are saved. This run has no time-ordered performance result: evaluating that alternative split requires a separate isolated freeze to avoid reusing the primary sealed test labels.
- Stage 1 is selected by validation average precision. Logistic sigmoid calibration and all thresholds use validation only.
- Quantum and each classical baseline use 50 seeded search trials. The quantum search samples unique combinations of reducer, k, bandwidth, and C.
- The primary map is a two repeat, linear ZZ map with the product pair term. The Qiskit default pair term is diagnostic only.
- QAOA and QAE are not implemented. HQNN is optional and deferred.
- `imbalanced-learn` 0.14.2 is pinned because 0.14.0 cannot import against scikit-learn 1.9.1. Streamlit 1.67.0 supports the pinned pandas 3.0.5.
- Expected cost is missed fraud transaction amount plus a configured review fee for each false alarm.
