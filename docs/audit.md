# Repository audit against QML Fraud Detection Execution Blueprint

Audit date: 2026-12-11. Verdict: **FAIL acceptance; research prototype with synthetic results.**

## Scope and preservation

Blueprint: `QML Fraud Detection Execution Blueprint.pdf`, all 19 pages extracted using pypdf. Numeric examples and optional HQNN/QAOA/hardware work are proposals, not mandatory achievements. Repository root is the parent `ORCA_projects`; audited committed snapshot is `58efe3e120026441c8a57077034511ee88df08ca`. A local clean clone was created with `git clone --no-hardlinks . C:\Users\chira\AppData\Local\Temp\codered-audit-clean`. Existing source edits and untracked stress-audit files in the working tree are separately qualified below. No source edits, model training, holdout reopening, or frozen experiment replacement were performed by this audit.

Status vocabulary: implemented means code or saved evidence exists (not a production certification); missing means required evidence/functionality absent; broken means a contract or acceptance gate is violated. Compound rows list their incomplete parts explicitly.

## Requirement ledger

Evidence paths below are relative to codered. Inspection commands: `Get-Content <path>`, `git ls-files codered/reports codered/docs`, and `git diff -- codered/src codered/tests` from the parent repository. These returned the implementations and saved outputs described below.

| Blueprint requirement | Status | Evidence and finding |
|---|---|---|
| F01 reduction then Hilbert-space mapping | Implemented | `src/reduce/transform.py`, `src/quantum/feature_maps.py`, `src/hybrid/qsvm.py`: reducer, statevector, fidelity kernel |
| F02 primary QSVM and justified choice | Implemented | README, model card, precomputed balanced SVC in qsvm.py; optional HQNN/QAE/QAOA not required |
| F03 subtle nonlinear imbalanced fraud | Broken | Synthetic nonlinear fixture and class weights exist, but saved cascade recall is 0.1; no real fraud validation or sequence context |
| Visible prepare/reduce/quantum/identify/compare workflow | Implemented | Makefile and src module layout |
| Dataset/rate treated as choices; builder audience | Implemented | README, data card, deployment roadmap; synthetic clearly labelled |
| Schema, finite values, SHA-256, exact dedup and fraud counts | Implemented | `src/data/prepare.py`: validate, duplicated, source hash, metadata |
| log1p amount and relative-time cyclic features | Implemented | prepare.py `features`; time is explicitly not wall-clock time |
| Saved stratified 60/20/20 seed 42 split, natural held-out prevalence | Implemented | prepare.py `split_indices`; config and leakage tests |
| Repeat evaluation with time-ordered split | Missing | Only indices are generated; performance report explicitly says no time-ordered run |
| Five-fold training CV and fit-fold-only resampling | Implemented | baseline train.py and qsvm.py rebuild estimators/reducers inside folds; SMOTE in ImbPipeline |
| Keep frauds, 4:1 subsampling; 500-3000 and five draws | Implemented | sample_fit_rows; configs; `src/diagnostics/scaling.py`, `reports/scaling.json` development study |
| Six baselines, two tracks, equal search budgets | Broken | All six and 50-trial logs exist in baseline_trials.json, but historical like-for-like Isolation Forest fits preprocessing on legitimate rows only; QSVM fits on mixed subsample |
| Class weighting and SMOTE comparison | Implemented | train.py balanced weights/scale_pos_weight; smote_comparison.json |
| Legitimate-only autoencoders | Implemented | baseline AnomalyAutoencoder and reducer LegitimateAutoencoder |
| PCA/MI/AE, k=4/6/8/10, robust scaling/clip/bandwidth | Implemented | transform.py, config, quantum_trials.json; 50 sampled combinations rather than exhaustive grid |
| Fold-only selection of reducer/k/gamma/C | Implemented | qsvm.py fold loop; selected PCA, k=10, gamma=.1, C=10 recorded |
| Angle, linear product ZZ, full ZZ, default comparison | Implemented | feature_maps.py; circuit_stats.json |
| Kernel symmetry/unit diagonal/PSD and Qiskit agreement | Implemented | tests/test_kernel.py and tests/test_qsvm.py; execution result below |
| Validation Platt calibration and three threshold strategies | Implemented | qsvm.py and cascade.py fit_calibrator/thresholds |
| Cached quadratic matrix and chunked ideal scoring | Implemented | qsvm.py quadratic_matrix/quadratic_scores; shortcut validation recorded |
| Classical, quantum, quantum cascade, RBF cascade | Implemented | results.json contains all four; band fraud counts included |
| Error/timeout/drift fallback and logging | Implemented | cascade.py safe_cascade_score; API uses Stage-1 threshold on fallback; timeout does not terminate an already running thread |
| Freeze/version/hash before test | Broken | Manifest and evaluator guards exist, but test-label file is not in manifest; committed preparation/training can overwrite frozen inputs; missing artifacts prevent clone verification |
| Test touched exactly once | Broken | evaluation_attempt_v1.json records aborted freeze 1; final.py loads labels before the model load that failed; freeze 2 scored. One scored result does not establish one label access |
| All Phase 4 point metrics | Implemented | results.json: AP, AUC, P/R/F1, FPR, recall-at-FPR, top alerts, MCC, confusion, Brier, accuracy baseline, cost |
| 2000 paired stratified bootstrap and five seeds | Implemented | results.json paired intervals and five quantum seeds; individual model AP intervals absent |
| Test AP uncertainty against best classical | Implemented | cascade vs classical_only paired interval; Stage 1 RBF also has highest recorded full-strength AP; no supported advantage |
| Business cost with declared assumptions | Implemented | missed Amount + false-positive review fee 5 in cascade.py; saved cost tables |
| Fit/score/memory and Nyström scaling | Implemented | scaling.json row/qubit curves and 50/100/200/300 landmarks; ideal synthetic only |
| End-to-end service latency, p99/load test | Missing | recorded kernel/model timings are not service load tests; cascade timing omits combiner overhead |
| Logical and transpiled circuit drawings | Broken | only logical text drawings in reports/figures; no transpiled drawings |
| Overlap-circuit gate growth, fixed coupling/basis, hardware layout | Broken | run.py counts a feature circuit at default 8 qubits using CX basis, not blueprint overlap circuits/CZ/heavy-hex sweep |
| Class-sorted kernel heatmap, spectrum, RBF alignment | Missing | no corresponding saved plots or generation code in inspected diagnostics/report modules |
| Concentration over k and gamma | Broken | saved gamma sweep at default k only |
| Expressibility histogram and entanglement | Missing | no saved evidence or implementation in diagnostics |
| Five shot counts and depolarizing/readout noise | Broken | only 1024-shot aggregate study; no shot sweep or readout-error model; noise basis coverage needs verification |
| PR/ROC and decision-score histograms | Missing | report.py generates only reliability plot |
| Backend labels, hardware limitations, no advantage claim | Implemented | results ideal; noisy diagnostics separate; README/report explicitly disclaim advantage |
| Every report number traceable to saved result | Broken | aggregate tables trace to JSON, but historical AP/AUC/bootstrap cannot be independently reconstructed without saved row scores; see provenance below |
| D01 clean one-command pipeline and tests | Broken | clone has existing freeze/results but omits models/data; cascade.run refuses existing freeze; setup/test execution below |
| D02 complete performance report | Broken | tables present; temporal robustness and individual intervals missing; fairness and provenance limitations |
| D03 complete visual diagnostics | Broken | gaps above |
| D04 architecture/stages/gates/monitoring/security | Broken | roadmap exists but lacks specified shadow two-week gate, analyst alert-budget gate and operational monitoring/retraining implementation |
| POST /score response contract | Broken | API returns fraud_probability/alert/route/backend/data_type; lacks transaction_id, score, decision, stage_used, model_version, latency_ms |
| Batch CLI and Streamlit demo | Broken | app/streamlit_demo.py exists; batch scoring command absent from src/Makefile |
| PSI, drift/alert/fallback rates, delayed-label AP | Missing | API single-row scaled-feature bound is not PSI/population monitoring |
| Auth, signed models, audit trail, human block review | Broken | hashes are integrity checks, not signatures; auth explicitly absent; no complete audit/review workflow |
| No PAN; input validation; sensitive cloud features | Implemented | restricted transaction feature schema; no active cloud hardware path; committed schema still permits nonfinite V inputs |
| Champion/challenger retraining gates | Missing | no executable workflow or complete specification |
| Docker/Make/pinned dependencies/CI | Broken | files exist, but Docker COPY models/data requires excluded artifacts; CI is nested under codered/.github so not discovered at actual Git root; transitive requirements not fully locked |
| requirements/task board/decision log/config handoffs | Broken | requirements.yaml only identifies Python/lock source; config and decision log exist, complete requirement/task-board handoff absent |
| Five-minute demonstration and backup video | Missing | no saved backup video or demonstrated clean reproduction |
| Innovation criterion | Broken | cascade and bandwidth mechanisms exist; no fraud-performance entanglement/bandwidth ablation isolates contribution |
| Feasibility criterion | Broken | clean end-to-end acceptance blocked |
| Impact criterion | Implemented | cost and fraud counts saved, limited to synthetic experiment |
| Scalability criterion | Implemented | synthetic scaling measurements and hardware limits documented; production scaling not established |
| Accuracy criterion | Broken | synthetic AP comparisons exist; historical evidence cannot be independently recomputed; no real-world accuracy established |
| Efficiency criterion | Broken | ideal timings/memory available, but 986/1000 test rows route to quantum and p99/gate-growth studies missing |
| Independent audit passed | Broken | this audit identifies unresolved blockers |

## Leakage, fairness, and provenance

No direct test-label fitting was found in inspected training paths. `development_data` returns training and validation labels only; test labels are loaded by final.py after freeze verification. Tests check split disjointness and source references, but do not constitute proof of all fitted-object provenance. The holdout features reside in a shared features file, and label sealing is a convention rather than access control.

The same validation labels select Stage 1, calibrate probabilities, fit the combiner, choose routing bands and thresholds. This is permitted in the blueprint but creates selection optimism; validation estimates must not be treated as independent. Like-for-like baseline reducer settings were selected by quantum CV over the same training folds: their CV scores are not a nested independent assessment. Final test is the appropriate comparison, subject to the limitations below.

Historical Isolation Forest preprocessing is not identical to QSVM preprocessing. Baseline trial subsample seeds vary by trial whereas QSVM uses a fixed seed inside its search. Final seed-42 supervised baselines share the sampling routine, but the broad statement that every comparison sees identical fit rows/representation is too strong.

Historical test scores were not saved: `reports` contains validation arrays but no test-score evidence. final.py computes metrics then discards row scores. AP, AUC, Brier, cost and bootstrap are traceable to saved aggregates, not independently recomputable evidence. Confusion-derived accuracy arithmetic was checked for all 16 entries and returned True. Historical bootstrap `difference` is the bootstrap mean, not the observed AP difference; the report labels it a mean. No fabricated or newly trained performance values are substituted here.

Performance table sources: results.json (metrics, counts, seeds, timing, reliability); quantum_selection.json and quantum_trials.json (selection/budget); model_manifest.json (Stage 1/freeze); evaluation_attempt_v1.json (failure narrative); circuit_stats.json (gate/concentration/noise summaries); scaling.json (scaling tables). Blueprint example runtimes and expressibility numbers are not repository measurements. Saved provenance identifies an earlier code commit and does not bind all current source files to the experiment. Per-trial grouped quantum durations overlap and should not be summed as independent compute costs.

## Real versus synthetic

`reports/results.json` states `SYNTHETIC - not ULB data`, with 1000 test rows and 10 frauds. Cascade confusion is [[990,0],[9,1]], accuracy .991 versus always-legitimate .99, recall .1, AP .5736909952846929. Classical-only AP is .5836176444427503 and RBF-cascade AP .5794966076908323. Paired intervals include zero. These are existing saved values, not newly measured outcomes. No real ULB result was found. Local untracked accuracy_audit/stress files also explicitly describe artificial fixtures and are not independent real-data validation.

## Existing local changes

`git diff` shows uncommitted freeze guards, MI pickle fix, Isolation Forest preprocessing correction, probability/input validation, and future test-score persistence/observed-bootstrap-difference fixes. These were present before this audit and were not committed by it. They do not repair historical artifacts retroactively. The local README warns about frozen outputs; clean clone testing concerns the committed snapshot. Original frozen artifacts and reports were left untouched.

## Blockers

1. Provide an isolated, documented fresh-experiment path compatible with shipped frozen reports, and reproducible artifact distribution for serving.
2. Resolve historical score-evidence and freeze integrity gaps without rerunning or silently replacing the frozen benchmark.
3. Complete temporal robustness, comparison fairness, required diagnostics and ablations in separately authorized new experiments.
4. Complete API/batch contract, security, monitoring, rollout gates and latency validation before operational use.
5. Fix actual repository-root CI/packaging and demonstrate clean end-to-end execution.
6. Obtain independent real fraud evidence before making any real-world detection claim; ULB itself is a proposed dataset, not a mandatory size/rate requirement.

## Executed clean-clone checks

Working directory: `C:\Users\chira\AppData\Local\Temp\codered-audit-clean\codered` (fresh local clone of committed HEAD; no local edits copied).

| Command | Actual output / result |
|---|---|
| `python -m venv .venv` | Environment created successfully |
| `.venv\Scripts\python.exe -m pip install -r requirements.lock` | Successfully installed all listed dependencies, including numpy 2.5.3, sklearn 1.9.1, Qiskit 2.6.2, Aer 0.18.4 and torch 2.9.1; full install log remains at clone `setup-audit.log` |
| `.venv\Scripts\python.exe -m pip check` | `No broken requirements found.` |
| `.venv\Scripts\python.exe -m pytest tests -q` | `23 passed in 12.86s` |
| `make --version` and `make all` | `The term 'make' is not recognized` (environment prerequisite absent) |
| `.venv\Scripts\python.exe -m src.hybrid.cascade` | `RuntimeError: Existing freeze; rerun requires --new-freeze with changed model artifacts`, cascade.py:113; exits before writes |
| Python manifest existence check | 24 frozen model/data files absent in clone, including all five QSVM models and processed split/features/labels |
| Python confusion arithmetic check over results.model_metrics | `Confusion arithmetic: True` for saved accuracy values |
| Python `list(Path('reports').glob('*test*'))` | `[]`: no saved historical row-level test evidence |
| Read-only SHA-256 comparison of existing local manifest artifacts | `Existing artifact mismatches: []` |

The shell command group that ran setup/tests ended nonzero because its final `make --version` failed; pytest itself passed. The later command group ended zero because its final pip check passed; the preceding cascade and make failures remain failures. No full training pipeline was executed after these blockers. Passing unit tests does not establish clean end-to-end reproducibility or real fraud accuracy. No current dirty-tree test result is claimed.

Blueprint SHA-256: `3b9b008813bb64ef2f92e85f7aa425c1c4268474e3298713b29da3c79552f10e`. PDF text extraction covered all pages; visual layout was not audited. Original source, data, models and saved experiment outputs were not modified. Only this audit document is included in the audit commit.
