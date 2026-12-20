"""Safe client diagnostics. Never forward upstream text, inputs or credentials."""

import re


class ServiceError(Exception):
    """Only locally authored messages may be displayed or persisted."""


class RateLimited(ServiceError):
    def __init__(self, seconds):
        super().__init__("Too many requests. Wait briefly and retry.")
        self.seconds = seconds


def field_issue(issue: dict) -> str:
    loc = issue.get("loc")
    kind = issue.get("type")
    if not isinstance(loc, (tuple, list)):
        return ""
    if kind == "extra_forbidden":
        return "Remove extra fields. Send only Time, Amount and V for scoring."
    if "V" in loc:
        index = loc[-1]
        if type(index) is int and 0 <= index < 28:
            return f"V{index + 1} needs a finite number."
        return "Supply V as a list of exactly 28 numbers in V1 to V28 order."
    for field in ("Time", "Amount"):
        if field in loc:
            if kind == "missing":
                return f"Add the missing {field} field."
            return f"{field} must be a finite number of zero or more."
    for name, hint in (
        (
            "transaction_id",
            "Use a transaction ID of 1 to 128 characters starting with a letter or digit.",
        ),
        ("note", "Shorten the review note to 2,000 characters."),
        ("verdict", "Choose fraud, legitimate or uncertain."),
        ("mode", "Choose classical or quantum mode."),
        ("dataset_id", "Select an uploaded dataset."),
        ("model", "Select a configured model run."),
    ):
        if name in loc:
            return hint
    return ""


def validation_message(detail: object) -> str:
    if isinstance(detail, list):
        hints = [field_issue(e) for e in detail[:8] if isinstance(e, dict)]
        if any(hints):
            return " ".join(dict.fromkeys(filter(None, hints)))
    if isinstance(detail, str):
        if detail == "CSV has no data rows":
            return "Add at least one transaction below the CSV header."
        if detail == "Row limit exceeded":
            return "Split the CSV into files containing at most 300,000 transactions."
        if detail.startswith("Expected Time"):
            return "Include Time, V1 through V28 and Amount once each. Only Class and transaction_id are optional."
        row = re.fullmatch(r"Row ([0-9]{1,7}): (.*)", detail)
        if row:
            fixes = {
                "incorrect column count": "Match the number of fields to the header.",
                "duplicate transaction_id": "Give each transaction_id a unique value.",
                "invalid numeric value, identifier or label": "Check finite numbers, nonnegative Time and Amount, binary Class and transaction_id format.",
            }
            if row[2] in fixes:
                return f"CSV data row {row[1]}. {fixes[row[2]]}"
    return "Check Time and Amount are nonnegative and V1 through V28 are finite numbers. Then submit again."


def api_message(status: int, body: object, *, legacy: bool = False) -> str:
    detail = body.get("detail") if isinstance(body, dict) else None
    if status in (401, 403):
        if legacy:
            return "Access denied. Match FRAUD_CASCADE_QML_UI_PRINCIPAL to its entry in FRAUD_CASCADE_QML_API_KEYS and restart both services."
        return "Access denied. Use the same STUDIO_API_KEY in Django and FastAPI, then restart both services."
    if status == 422:
        return validation_message(detail)
    if status == 503:
        if detail in (
            "Inference unavailable",
            "Scoring unavailable",
            "Explanation unavailable",
        ):
            return "Model computation failed. Retry once, then check service logs or use manual verification."
        return "Model unavailable or integrity check failed. Run python run_desktop.py doctor and select a verified run in FRAUD_CASCADE_QML_MODEL_RUNS."
    if status == 404 and legacy:
        if detail == "Unknown model":
            return "Model not registered. Choose a run listed in FRAUD_CASCADE_QML_MODEL_RUNS."
        return "Record not found for this account. Reselect the dataset, job or transaction."
    return {
        400: "Check the request format and retry with a sample transaction.",
        404: "Endpoint missing. Point FRAUD_CASCADE_QML_API_URL at the studio FastAPI service and restart Django.",
        409: "This record has changed. Reopen it and check the current status.",
        413: "Upload too large. Split the CSV into smaller files before retrying.",
        415: "Save the file as a UTF-8 comma-separated CSV and upload it again.",
        429: "Too many requests. Wait briefly and retry.",
        502: "Backend unreachable. Check FRAUD_CASCADE_QML_API_URL and restart FastAPI.",
        504: "Backend timed out. Check service health before retrying.",
    }.get(
        status,
        f"API request failed (HTTP {status}). Check FRAUD_CASCADE_QML_API_URL and the backend logs before retrying.",
    )
