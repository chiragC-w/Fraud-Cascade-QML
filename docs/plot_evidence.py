"""Render the three headline models from one completed evaluation."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from matplotlib.figure import Figure
from sklearn.metrics import (
    average_precision_score, confusion_matrix, precision_recall_curve, roc_auc_score, roc_curve,
)

MODELS = {
    "classical_only": ("Classical only", "#007568", "-"),
    "cascade_rbf": ("RBF cascade", "#3357bb", "--"),
    "cascade_quantum": ("Quantum cascade", "#bf4824", ":"),
}


def render(run, output):
    path = run / "reports/test_score_evidence.npz"
    if not path.exists():
        print(f"Skipped: no {path}")
        return
    report = json.loads(path.with_name("results.json").read_text())
    if hashlib.sha256(path.read_bytes()).hexdigest() != report["score_evidence"]["sha256"]:
        raise ValueError("Score evidence hash mismatch")
    source = report["data_type"]
    split = report["split_method"]
    prefix = {"ULB creditcard.csv": "ulb", "SYNTHETIC - not ULB data": "synthetic"}[source]
    if split not in ("stratified", "time_ordered"):
        raise ValueError(split)
    metrics = report["model_metrics"]
    figures = {}
    for key, title in [("pr", "Precision vs recall"), ("roc", "ROC"),
                       ("ap", "Average precision with 95% bootstrap intervals"),
                       ("confusion", "Confusion counts at frozen thresholds")]:
        fig = Figure(figsize=(10, 5), layout="constrained")
        fig.suptitle(title, fontsize=17, weight="bold", color="#142d43")
        fig.supxlabel(f"{source}   /   {split.replace('_', ' ')}   /   {report['test_rows']:,} test rows   /   {report['test_frauds']:,} frauds", fontsize=10)
        figures[key] = fig
    pr, roc, ap = [figures[k].subplots() for k in ("pr", "roc", "ap")]
    matrices = figures["confusion"].subplots(1, 3)
    with np.load(path, allow_pickle=False) as saved:
        y = saved["labels"]
        if len(y) != report["test_rows"] or y.sum() != report["test_frauds"]:
            raise ValueError("Test population mismatch")
        for i, (key, (name, color, style)) in enumerate(MODELS.items()):
            m, score = metrics[key], saved[key]
            value, auc = m["average_precision"], m["roc_auc"]
            threshold = m["threshold"]
            cm = confusion_matrix(y, score >= threshold, labels=[0, 1])
            np.testing.assert_array_equal(cm, m["confusion_matrix"])
            np.testing.assert_allclose(
                [average_precision_score(y, score), roc_auc_score(y, score)],
                [value, auc], rtol=1e-9,
            )
            precision, recall, _ = precision_recall_curve(y, score)
            fp, tp, _ = roc_curve(y, score)
            pr.step(recall, precision, where="post", color=color, ls=style, lw=2,
                    label=f"{name}   AP {value:.6f}")
            roc.plot(fp, tp, color=color, ls=style, lw=2, label=f"{name}   AUC {auc:.6f}")
            low, high = m["average_precision_ci95"]
            ap.barh(name, value, height=.52, color=color)
            ap.hlines(i, low, high, color="#101828", lw=2)
            ap.vlines([low, high], i-.08, i+.08, color="#101828", lw=2)
            ap.text(.02, i, f"{value:.6f}", color="white", va="center", weight="bold")
            ax = matrices[i]
            ax.set_title(f"{name}\nThreshold {threshold:.5g}", color=color)
            ax.imshow(np.log1p(cm), cmap="Blues", vmin=0, vmax=np.log1p(len(y)))
            for (row, col), count in np.ndenumerate(cm):
                ax.text(col, row, f"{count:,}", ha="center", va="center", fontsize=16,
                        color="white" if np.log1p(count) > .55*np.log1p(len(y)) else "#142d43")
            ax.set_xticks([0, 1], ["Legit", "Fraud"])
            ax.set_yticks([0, 1], ["Legit", "Fraud"])
            ax.set(xlabel="Predicted", ylabel="Actual")
    ap.set(xlim=(0, 1), xlabel="Average precision")
    ap.invert_yaxis()
    for ax, x, y in [(pr,"Recall","Precision"), (roc,"False positive rate","True positive rate")]:
        ax.set(xlabel=x, ylabel=y, xlim=(-.005,1.005), ylim=(-.01,1.01))
        ax.legend(loc="lower left" if ax is pr else "lower right")
    output.mkdir(parents=True, exist_ok=True)
    for key, fig in figures.items():
        if key != "confusion":
            ax = fig.axes[0]
            ax.set_axisbelow(True)
            ax.grid(axis="x" if ax is ap else "both", color="#e2e8f0")
            ax.spines[["top", "right"]].set_visible(False)
        fig.savefig(output / f"{prefix}-{split}-{key}.png", dpi=160)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, default=Path("docs/figures"))
    args = parser.parse_args()
    for run in args.run:
        render(run, args.output)
