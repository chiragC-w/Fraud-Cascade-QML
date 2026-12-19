"""Short descriptions shared by the studio and managed portal."""

_COPY = {
    "provenance": (
        "Report provenance",
        "The label identifies the data behind the saved reports. Uploading a CSV leaves that training source unchanged.",
    ),
    "verified": (
        "Model verification",
        "For a trained run, the service version must match the selected manifest digest. Simulator scores illustrate the workflow without trained inference.",
    ),
    "staff": (
        "Staff mode",
        "Staff mode uses manual checks for new submissions in this session. Switching modes does not sign you in or stop existing jobs.",
    ),
    "score": (
        "Final score",
        "Higher values indicate greater estimated fraud risk on a scale from 0 to 1. Simulator values are illustrative.",
    ),
    "stage1": (
        "Stage 1 probability",
        "The classical model estimates fraud probability before any secondary scoring. Fallback routes keep this value.",
    ),
    "band": (
        "Routing band",
        "Stage 1 scores from the low through the high limit, including both endpoints, qualify for the second stage in cascade mode.",
    ),
    "threshold": (
        "Decision threshold",
        "A final score at or above this cutoff triggers review. Fallback uses the Stage 1 cutoff.",
    ),
    "decision": (
        "Decision",
        "Review flags a transaction for inspection. Neither outcome changes a payment or confirms fraud.",
    ),
    "latency": (
        "Inference latency",
        "Milliseconds spent scoring the input, excluding network travel and saving the case.",
    ),
    "version": (
        "Scorer version",
        "A trained scorer uses the frozen manifest digest as its version. The simulator has its own identifier.",
    ),
    "route": (
        "Scoring route",
        "Classical keeps Stage 1, while quantum combines it with a quantum kernel result. Fallbacks keep Stage 1 after input drift, busy capacity or a scoring failure.",
    ),
    "classical": ("Classical route", "The classical score supplied the final result without a second-stage combination."),
    "quantum": ("Quantum route", "The logistic combiner used the Stage 1 and quantum kernel results together."),
    "drift_fallback": ("Input drift", "An input drift check ruled out secondary scoring, so Stage 1 supplied the score."),
    "quantum_busy_fallback": ("Busy quantum stage", "Secondary scoring capacity was occupied, so the scorer kept Stage 1."),
    "quantum_fallback": ("Quantum fallback", "Secondary scoring failed, timed out or returned an invalid result. The scorer kept Stage 1."),
    "effects": (
        "Local effects",
        "Delta is the original Stage 1 probability minus the probability with one input set to zero. A band change means that edit moved the score into or out of the routing band.",
    ),
    "risk": (
        "Risk band",
        "Automated alerts are High, other classical results Low and other routes Moderate. Manual checks use a separate rule-based tier.",
    ),
    "assignment": ("Assignment", "The assignee is the reviewer responsible for follow-up. Assigning a case records who should work on it."),
    "status": (
        "Review status",
        "Open and escalated cases still need attention. Confirming fraud, dismissing or resolving a case closes it until reopened.",
    ),
    "review": (
        "Review actions",
        "A verdict records the analyst's assessment. Escalate for further review or add a note to preserve the current status.",
    ),
    "checks": (
        "Staff checks",
        "Compare the amount and timing with the original record and investigate missing signals. Escalate unresolved concerns for supervisor review.",
    ),
    "csv": (
        "CSV export",
        "Each matching case includes its workspace, model version, source, timestamps, score, risk, route, status and assignee. Review notes and raw feature vectors stay out of the file.",
    ),
    "jobs": (
        "Batch states",
        "Queued jobs await a worker, running jobs are processing rows and complete jobs have finished. After a failure, correct the issue and resubmit the same input to resume.",
    ),
    "progress": (
        "Progress and ETA",
        "The count tracks processed rows against the total. Remaining time uses the pace so far and can change as slower rows finish.",
    ),
    "duplicate": (
        "Duplicate suppression",
        "Submitting the same source and rows in this workspace reuses the batch, making retries idempotent. Repeated rows within a CSV still count separately.",
    ),
    "preview": (
        "Preview token",
        "A token ties the form to the current session preview for up to 15 minutes. If it expires, is replaced or the server restarts, preview again before scoring.",
    ),
    "candidate": (
        "Candidate checks",
        "Validation checks the CSV structure and numeric inputs. It cannot verify where the transactions came from or whether labels are correct.",
    ),
    "scan": (
        "ULB verification",
        "The scan checks the local file against the expected ULB checksum. Run it again after replacing the file.",
    ),
    "kernel": ("Kernel similarity", "Each cell compares two encoded inputs. Larger values indicate greater similarity under the selected feature map."),
    "compression": ("Feature compression", "The reducer maps the original inputs to a smaller set of dimensions for the kernel."),
    "ap": ("Average precision", "AP averages precision across score thresholds, weighting each step by the additional fraud recall it captures."),
    "recall": ("Recall", "The fraction of known fraud cases flagged for review."),
    "precision": ("Precision", "The fraction of flagged transactions labeled as fraud."),
    "fpr": ("False positive rate", "The fraction of legitimate transactions incorrectly flagged for review."),
    "cost": ("Expected cost", "The calculation adds the amounts of missed fraud cases and a review fee for each false alarm."),
}

CARDS = {key: {"id": key, "name": name, "text": text} for key, (name, text) in _COPY.items()}
