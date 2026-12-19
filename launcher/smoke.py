"""Exercise a running practice portal over HTTP using synthetic inputs only."""

import argparse
import csv
import io
import json
import re
import time
from http.cookiejar import CookieJar
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, ProxyHandler, build_opener

from launcher.health import healthy
from run_desktop import STATE


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def exercise(url: str, simulator: bool) -> None:
    endpoint = urlsplit(url)
    require(
        endpoint.scheme == "http"
        and endpoint.hostname == "127.0.0.1"
        and not endpoint.username
        and not endpoint.password
        and not endpoint.path.strip("/")
        and not endpoint.query
        and not endpoint.fragment,
        "Use the local loopback portal URL.",
    )
    browser = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def visit(path, fields=None):
        data = urlencode(fields).encode() if fields else None
        with browser.open(url.rstrip("/") + path, data, timeout=60) as response:
            return response.read().decode("utf-8-sig")

    def submit(path, fields):
        page = visit(path)
        for name in ("csrfmiddlewaretoken", "key"):
            match = re.search(f'name="{name}" value="([^"]+)"', page)
            if match:
                fields[name] = match[1]
        return visit(path, fields)

    require(
        json.loads(visit("/ready/"))["instance"], "Missing managed service identity"
    )
    home = visit("/")
    require(
        "Practice workspace" in home
        and "Demo / Synthetic Data" in home
        and "Real ULB Data" not in home,
        "Refusing to write outside a synthetic practice workspace.",
    )
    expected = "Synthetic simulator" if simulator else "Frozen scoring ready"
    require(
        expected in home
        and "service-issue" not in home
        and (simulator or "SHA-256 Verified" in home),
        "Check scoring health and provenance",
    )
    print("Ready:", expected, flush=True)
    for path, label in (
        ("/static/desk.js", "activity"),
        ("/static/studio.css", ".guide"),
        ("/static/portal.svg", "<svg"),
        ("/upload/", "Preview CSV"),
        ("/export/", "Export cases"),
        ("/dataset/", "ULB dataset assessment"),
        ("/benchmarks/", "Cascade benchmarks"),
        ("/diagnostics/", "Quantum kernel"),
        ("/bank/", "Manual / Rule Fallback"),
    ):
        require(label in visit(path), f"Missing content at {path}")
    result = submit(
        "/score/", {"Time": 3600, "Amount": 42, **{f"V{i}": 0 for i in range(1, 29)}}
    )
    case = re.search(r'href="(/queue/[0-9]+/)"', result)
    require(
        case and 'data-score="' in result and 'data-cut="' in result,
        "Missing score or threshold",
    )
    require(
        "Why this score?" in result and "Largest changes in Stage 1" in result,
        "Missing score explanation summary",
    )
    reviewed = submit(
        case[1],
        {"actor": "smoke", "action": "escalated", "note": "Synthetic workflow check"},
    )
    require(
        "All 30 local effects" in reviewed
        and all(
            f"<code>{name}</code>" in reviewed
            for name in ["Time", "Amount", *(f"V{i}" for i in range(1, 29))]
        ),
        "Missing case feature effects",
    )
    require(
        "Saved to analyst queue" in reviewed
        and "Synthetic workflow check" in visit(case[1]),
        "Review failed",
    )
    print("Reports, score, explanation and review passed.", flush=True)

    preview = submit("/upload/", {"action": "sample"})
    token = re.search(r'name="token" value="([a-f0-9]+)"', preview)
    require(token and "Score batch" in preview, "Synthetic CSV preview failed")
    page = submit("/upload/", {"action": "score", "token": token[1]})
    match = re.search(r'data-job="([a-f0-9]{64})"', page)
    require(match, "Sample batch failed to start")
    job = match[1]
    deadline = time.monotonic() + 120
    previous = 0
    while True:
        item = json.loads(visit(f"/progress/{job}/"))
        require(previous <= item["done"] <= item["total"], "Invalid progress")
        previous = item["done"]
        if item["state"] == "complete":
            break
        require(
            item["state"] in ("queued", "running") and time.monotonic() < deadline,
            "Batch stalled or failed",
        )
        time.sleep(0.2)
    require(
        previous == item["total"] > 0 and "manual" not in item["info"]["routes"],
        "Incomplete scoring",
    )
    require(
        "Duplicate submission suppressed" in submit("/batch/", {"kind": "samples"}),
        "Duplicate job",
    )
    require(
        "Back to batch monitor" in visit("/queue/?job=" + job), "Missing queue filter"
    )
    rows = list(csv.DictReader(io.StringIO(visit("/queue/export/?job=" + job))))
    require(
        len(rows) == previous
        and all(
            row["job"] == job
            and row["score"]
            and row["model_version"] == row["workspace"]
            for row in rows
        ),
        "Invalid CSV export",
    )
    print(
        "CSV preview, batch, deduplication, filtered queue and export passed:",
        previous,
        "rows",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Published loopback URL for Docker")
    parser.add_argument("--simulator", action="store_true")
    args = parser.parse_args()
    if not args.url:
        require(healthy(), "Start the practice portal and its API first.")
        args.url = json.loads(STATE.read_text())["url"]
    exercise(args.url, args.simulator)


if __name__ == "__main__":
    main()
