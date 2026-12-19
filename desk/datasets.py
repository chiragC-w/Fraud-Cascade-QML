"""Bounded CSV ingestion and streaming ULB preflight. Labels never enter payloads."""

import csv
import hashlib
import io
import math
from pathlib import Path

FEATURES = ["Time", *(f"V{i}" for i in range(1, 29)), "Amount"]
ULB_SHA = "76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89"


def payload(values):
    return {"Time": values[0], "Amount": values[29], "V": list(values[1:29])}


def parse(stream, ulb=False):
    reader = csv.reader(stream, strict=True)
    header = next(reader, [])
    allowed = [FEATURES + ["Class"]] if ulb else [FEATURES, FEATURES + ["Class"]]
    if header not in allowed:
        if not header:
            raise ValueError("Empty CSV. Add a header and at least one transaction.")
        missing = [name for name in allowed[0] if name not in header]
        if missing:
            reason = "Missing columns " + ", ".join(missing) + "."
        elif len(header) != len(set(header)):
            reason = "Duplicate column names. Keep each header once."
        elif set(header) - set(FEATURES + ["Class"]):
            reason = "Remove unexpected columns."
        else:
            reason = "Columns are out of order."
        suffix = "Class is required." if ulb else "Class is optional."
        raise ValueError(
            f"{reason} Use Time, V1 through V28, Amount, then Class. {suffix}"
        )
    for i, row in enumerate(reader, 2):
        if len(row) != len(header):
            raise ValueError(
                f"Row {i} contains {len(row)} fields. Match the {len(header)} header columns."
            )
        try:
            values = tuple(map(float, row))
        except ValueError:
            for name, text in zip(header, row, strict=True):
                try:
                    float(text)
                except ValueError:
                    raise ValueError(
                        f"Row {i}, {name} needs a number. Fill blank cells and remove currency symbols."
                    ) from None
            raise
        if not all(map(math.isfinite, values)):
            name = next(
                name
                for name, value in zip(header, values, strict=True)
                if not math.isfinite(value)
            )
            raise ValueError(
                f"Row {i}, {name} must be finite. Replace NaN or infinity with a number."
            )
        for index in (0, 29):
            if values[index] < 0:
                raise ValueError(
                    f"Row {i}, {header[index]} is negative. Enter zero or more."
                )
        if len(values) == 31 and values[30] not in (0, 1):
            raise ValueError(f"Row {i}, Class must be 0 or 1.")
        yield values


def upload(data: bytes):
    if len(data) > 10_000_000:
        raise ValueError("Maximum upload is 10 MB.")
    try:
        rows = []
        for values in parse(io.StringIO(data.decode("utf-8-sig"))):
            rows.append(payload(values))
            if len(rows) > 5000:
                raise ValueError("Select a batch of up to 5,000 transactions.")
        if not rows:
            raise ValueError("Add at least one transaction below the CSV header.")
        return rows
    except csv.Error:
        raise ValueError(
            "Malformed CSV. Check for unclosed quotes and oversized fields."
        ) from None
    except UnicodeError:
        raise ValueError("Supply UTF-8 comma-separated data.") from None


def samples():
    variants = [
        [0] * 28,
        [0.1] * 28,
        [-3, 3, -6, 5, -2, -2, -5, 1, -3, -6, 5, -7, 0, -8, 0, -4, -7, -3] + [0] * 10,
        [20] + [0] * 27,
    ]
    return [
        {"Time": 3600 + i * 90, "Amount": 42 + i, "V": variants[i % 4]}
        for i in range(40)
    ]


def stream_digest(stream) -> str:
    checksum = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        checksum.update(chunk)
    return checksum.hexdigest()


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return stream_digest(stream)


def assess(path: Path, progress, expected=ULB_SHA):
    seen = set()
    counts = [0, 0]
    raw, log, hours, cycle = [0] * 7, [0] * 7, [0] * 12, [0] * 12
    totals, squares, halves = [0.0] * 28, [0.0] * 28, [0.0] * 28
    n = 0
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for n, values in enumerate(parse(stream, True), 1):
            seen.add(values)
            counts[int(values[-1])] += 1
            raw[min(6, int(values[29] / 100))] += 1
            log[min(6, int(math.log1p(values[29])))] += 1
            hours[min(11, int(values[0] // 14400))] += 1
            cycle[int(values[0] % 86400 // 7200)] += 1
            for i, v in enumerate(values[1:29]):
                totals[i] += v
                squares[i] += v * v
                if n <= 142403:
                    halves[i] += v
            if n % 5000 == 0:
                progress(n)
    if not n:
        raise ValueError("No ULB transactions found.")
    signature = digest(path)
    if signature != expected:
        raise ValueError(
            f"SHA-256 mismatch ({n} rows). Restore the registered creditcard.csv before assessment."
        )
    features = []
    for i, total in enumerate(totals):
        sd = math.sqrt(max(0, squares[i] / n - (total / n) ** 2))
        drift = (
            (halves[i] / 142403 - (total - halves[i]) / (n - 142403)) / sd
            if sd and n > 142403
            else None
        )
        features.append([f"V{i + 1}", total / n, sd, drift])
    return {
        "rows": n,
        "columns": 31,
        "duplicates": n - len(seen),
        "missing": 0,
        "sha": signature,
        "classes": counts,
        "rate": 100 * counts[1] / n,
        "raw": raw,
        "log": log,
        "hours": hours,
        "cycle": cycle,
        "features": features,
    }


def slice_rows(path, start, count):
    if not 0 <= start < 284807 or not 1 <= count <= 5000:
        raise ValueError("Use a valid zero-based start and 1–5,000 rows.")
    with path.open("rb") as stream:
        if stream_digest(stream) != ULB_SHA:
            raise ValueError("ULB hash mismatch. Restore the registered file.")
        stream.seek(0)
        from itertools import islice

        return [
            payload(v)
            for v in islice(
                parse(io.TextIOWrapper(stream, encoding="utf-8-sig"), True),
                start,
                start + count,
            )
        ]
