"""Render tables and a reliability plot entirely from saved result files."""
from __future__ import annotations

import argparse
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from src.common import ROOT, config


def run():
    cfg = config()
    out = ROOT / cfg["paths"]["reports"]
    if (out / "performance_report.md").exists():
        raise RuntimeError("Report already exists; frozen reports cannot be overwritten")
    result = json.loads((out / "results.json").read_text())
    selection = json.loads((out / "quantum_selection.json").read_text())
    quantum_trials = json.loads((out / "quantum_trials.json").read_text())
    manifest = json.loads((out / "model_manifest.json").read_text())
    attempt_path = out / "evaluation_attempt_v1.json"
    stats = json.loads((out / "circuit_stats.json").read_text()) if (out / "circuit_stats.json").exists() else None
    metrics = result["model_metrics"]
    lines = ["# Performance report", "", f"**{result['data_type']}**. Quantum backend: **{result['backend']}**.", "",
             f"Source data SHA-256: `{result['data_sha256']}`.", "",
             f"Test rows: {result['test_rows']}; frauds: {result['test_frauds']}; fraud rate: {result['test_fraud_rate']:.6f}.",
             f"Stage 1 was selected by validation average precision: {manifest['stage1']['name']}. The QSVM selected {selection['method']}, {selection['k']} qubits, bandwidth {selection['gamma']}, and C={selection['C']} from the {quantum_trials['trial_budget']}-trial training search.",
             f"Missed fraud cost uses the transaction Amount; false alarm review fee: {result['review_fee']:.2f} per alert.", "",
             "Average precision is the primary ranking metric. Accuracy is shown beside the always-legitimate accuracy.", "",
             "| System | Backend | AP | ROC-AUC | Precision | Recall | F1 | FPR | Cost | Accuracy | Always legitimate | Score s |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    if attempt_path.exists():
        attempt = json.loads(attempt_path.read_text())
        anchor = lines.index("Average precision is the primary ranking metric. Accuracy is shown beside the always-legitimate accuracy.")
        lines[anchor:anchor] = [f"Evaluation audit: freeze {attempt['freeze_version']} {attempt['status']} before scores were produced ({attempt['reason']}); the scored evaluation used freeze {manifest['version']}.", ""]
    for name, m in metrics.items():
        lines.append(f"| {name} | {m['backend']} | {m['average_precision']:.6f} | {m['roc_auc']:.6f} | {m['precision']:.6f} | {m['recall']:.6f} | {m['f1']:.6f} | {m['false_positive_rate']:.6f} | {m['expected_cost']:.2f} | {m['accuracy']:.6f} | {m['do_nothing_accuracy']:.6f} | {m['score_seconds']:.4f} |")
    lines += ["", "| System | Recall at FPR limit | Precision in top alerts | MCC | Brier | Confusion [[TN,FP],[FN,TP]] |",
              "|---|---:|---:|---:|---:|---|"]
    for name, m in metrics.items():
        lines.append(f"| {name} | {m['recall_at_fpr_limit']:.6f} | {m['precision_top_alerts']:.6f} | {m['mcc']:.6f} | {m['brier']:.6f} | {m['confusion_matrix']} |")
    lines += ["", "## Paired stratified bootstrap", "",
              f"Resamples: {result['bootstrap_resamples']}. A difference is treated as supported only when its 95% interval excludes zero.", "",
              "| AP difference | Difference (observed in new runs; bootstrap mean in historical runs) | 95% interval | Excludes zero |", "|---|---:|---:|---|"]
    for name, stat in result["paired_stratified_bootstrap"].items():
        lines.append(f"| {name} | {stat['difference']:.6f} | [{stat['ci95'][0]:.6f}, {stat['ci95'][1]:.6f}] | {stat['interval_excludes_zero']} |")
    lines += [""]
    for name, stat in result["paired_stratified_bootstrap"].items():
        outcome = ("higher" if stat["difference"] > 0 else "lower") if stat["interval_excludes_zero"] else "unresolved"
        lines.append(f"- {name}: {outcome} by the paired 95% interval.")
    lines += ["", "## Quantum seed variation", "", "| Seed | Backend | AP |", "|---:|---|---:|"]
    for item in result["quantum_seeds"]:
        lines.append(f"| {item['seed']} | {item['backend']} | {item['average_precision']:.6f} |")
    band = result["cascade_band"]
    quantum_ap = metrics["cascade_quantum"]["average_precision"]
    classical_ap = metrics["classical_only"]["average_precision"]
    rbf_ap = metrics["cascade_rbf"]["average_precision"]
    ap_text = (f"The quantum cascade's test AP ({quantum_ap:.6f}) was below classical only ({classical_ap:.6f}) and the RBF cascade ({rbf_ap:.6f})."
               if quantum_ap < classical_ap and quantum_ap < rbf_ap else
               f"The quantum cascade's test AP was {quantum_ap:.6f}; classical only was {classical_ap:.6f} and the RBF cascade was {rbf_ap:.6f}.")
    stage_cost = metrics["classical_only"]["expected_cost"]
    xgboost_cost = metrics["full_strength/xgboost"]["expected_cost"]
    lines += ["", "## Cascade", "",
              ap_text,
              f"At the frozen cost threshold, classical Stage 1 cost {stage_cost:.2f}; full-strength XGBoost cost {xgboost_cost:.2f} on this test. Stage 1 was selected for validation AP, not test cost.",
              f"Quantum band: {band['quantum_rows']} transactions, including {band['quantum_frauds']} frauds. RBF control band: {band['rbf_rows']} transactions, including {band['rbf_frauds']} frauds.",
              f"The quantum band covered {band['quantum_rows'] / result['test_rows']:.1%} of test transactions, so it provided little routing reduction on this split.",
              "A small number of frauds in a band makes its comparison weak. The Stage-1 score is used if the quantum stage fails, times out, or triggers drift fallback.",
              "", "## Other metrics", "",
              "All thresholds and five seed results are in `results.json`.",
              f"The ideal state uses {result['state_memory_bytes']} bytes per transaction at the selected qubit count.",
              f"Measured ideal training kernel and SVM fit: {result['quantum_training_kernel_seconds']:.6f} s. Measured one-transaction ideal scoring: {result['quantum_single_transaction_seconds']:.6f} s (preprocessing included).",
              "The quadratic-form shortcut applies to ideal simulation. Hardware requires overlap circuits against support vectors per transaction; these ideal runtimes must not be presented as hardware runtimes.",
              "", "## Limitations", "",
              f"The selected {selection['k']}-qubit ideal fidelity kernel is classically easy to simulate. No quantum advantage is claimed.",
              f"The test set has {result['test_frauds']} frauds; one more or fewer detected fraud changes recall by {1 / result['test_frauds']:.1%}. The cascade band has still fewer.",
              "The ULB data, if provided, cover only two days and may not transfer to other fraud patterns. Synthetic results do not measure real fraud-detection accuracy.",
              f"Evaluated split: {result.get('split_method', 'stratified')}. Each split has its own frozen experiment; results must not be used to retune another split.",
              "PCA on V1–V28 mostly selects high-variance directions; high variance need not be fraud-relevant.",
              "Bandwidth tuning changes kernel concentration. If pairwise values crowd together, the classifier has little discrimination (Thanasilp et al.; Shaydulin and Wild).", ""]
    if stats:
        lines += ["## Circuit diagnostics", "", "| Map | Qubits | Depth | Two-qubit gates |", "|---|---:|---:|---:|"]
        for name, c in stats["circuits"].items():
            lines.append(f"| {name} | {c['qubits']} | {c['depth']} | {c['two_qubit_gates']} |")
        lines += ["", "| Gamma | Product mean/std | Qiskit default mean/std |", "|---:|---:|---:|"]
        for gamma, values in stats["concentration"].items():
            a, b = values["zz_linear"], values["zz_default"]
            lines.append(f"| {gamma} | {a['mean']:.6f} / {a['std']:.6f} | {b['mean']:.6f} / {b['std']:.6f} |")
        noisy = stats["noisy_overlap_study"]
        lines += ["", f"Noisy Aer overlap study: {noisy['shots']} shots, mean {noisy['mean_off_diagonal']:.6f}, standard deviation {noisy['std_off_diagonal']:.6f}. Backend: **noisy**; these values are separate from ideal model results."]
    scaling_path = out / "scaling.json"
    if scaling_path.exists():
        scaling = json.loads(scaling_path.read_text())
        lines += ["", "## Development scaling study", "", "**Synthetic validation only; backend ideal.**", "",
                  "| Rows | Qubits | Seed | Fit s | Score s | Validation AP | Kernel bytes |", "|---:|---:|---:|---:|---:|---:|---:|"]
        for item in scaling["row_curve"] + scaling["qubit_curve"]:
            lines.append(f"| {item['rows']} | {item['qubits']} | {item['seed']} | {item['fit_seconds']:.4f} | {item['score_seconds']:.4f} | {item['validation_average_precision']:.6f} | {item['kernel_memory_bytes']} |")
        lines += ["", "| Nyström landmarks | Rows | Fit s | Score s | Validation AP |", "|---:|---:|---:|---:|---:|"]
        for item in scaling["nystrom"]:
            lines.append(f"| {item['landmarks']} | {item['rows']} | {item['fit_seconds']:.4f} | {item['score_seconds']:.4f} | {item['validation_average_precision']:.6f} |")
    lines += ["", "## PR-AUC intervals and operational counts", "",
              "PR-AUC means average precision. Intervals are 95% stratified percentile bootstrap intervals, conditional on the fitted model and observed class counts; they do not account for temporal dependence.", "",
              "| Model | AP | 95% interval | Recall | False positives | Cost |",
              "|---|---:|---|---:|---:|---:|"]
    for name, m in metrics.items():
        interval = m.get("average_precision_ci95")
        interval_text = f"[{interval[0]:.6f}, {interval[1]:.6f}]" if interval else "not saved"
        lines.append(f"| {name} | {m['average_precision']:.6f} | {interval_text} | {m['recall']:.6f} | {m['confusion_matrix'][0][1]} | {m['expected_cost']:.2f} |")
    (out / "performance_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    reliability = result["reliability"]
    fig, ax = plt.subplots(figsize=(5, 5))
    ax.plot([0, 1], [0, 1], "--", color="gray")
    ax.plot(reliability["predicted"], reliability["observed"], marker="o")
    ax.set(xlabel="Predicted fraud probability", ylabel="Observed fraud fraction", title=f"Reliability ({result['data_type']})")
    fig.tight_layout()
    fig.savefig(out / "figures" / "reliability.png", dpi=150)
    plt.close(fig)
    return out / "performance_report.md"


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    print(run())
