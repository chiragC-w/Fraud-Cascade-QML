"""Verify a completed run using saved score evidence and an actual HTTP request."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import secrets
import tempfile
from urllib.error import URLError
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    from src.run import run_path, SOURCE
    root = run_path(args.run_id)
    if not (root / "complete.json").exists():
        parser.error("Run is incomplete")
    os.environ["FRAUD_CASCADE_QML_RUN_ROOT"] = str(root.resolve())
    import numpy as np
    from src.common import config, sha256
    from src.evaluate.final import _metrics, _verify_freeze
    from src.serve.api import Transaction, score
    report = json.loads((root / "reports/results.json").read_text())
    evidence = root / report["score_evidence"]["file"]
    assert sha256(evidence) == report["score_evidence"]["sha256"]
    with np.load(evidence) as saved:
        for name, expected in report["model_metrics"].items():
            actual = _metrics(saved["labels"], saved[name], expected["threshold"], saved["amount"],
                              config(), report["test_rows"] and 1-report["test_fraud_rate"])
            for key, value in actual.items():
                assert np.allclose(value, expected[key]), (name, key)
    try:
        _verify_freeze(True)
    except RuntimeError as exc:
        assert "already started" in str(exc)
    else:
        raise AssertionError("Repeated test evaluation was allowed")
    payload = {"Time": 0, "Amount": 1, "V": [0.0]*28}
    expected = score(Transaction(**payload))
    key = secrets.token_urlsafe(32)
    storage = tempfile.TemporaryDirectory(prefix="fraud-cascade-qml-verify-")
    os.environ["FRAUD_CASCADE_QML_API_KEYS"] = json.dumps({"verification": key})
    os.environ["FRAUD_CASCADE_QML_STORAGE"] = storage.name
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen([sys.executable, "-m", "src.run", "serve", "--run-id", args.run_id,
                                "--port", str(port)], cwd=SOURCE,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                with urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:  # Verification uses the local loopback server.  # nosec B310
                    assert json.load(response)["status"] == "ok"
                break
            except URLError:
                if process.poll() is not None:
                    raise RuntimeError("Server exited before readiness")
                time.sleep(.2)
        else:
            raise RuntimeError("Server did not become ready")
        req = Request(f"http://127.0.0.1:{port}/score?mode=quantum", data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json", "X-API-Key": key})
        with urlopen(req, timeout=20) as response:  # Verification uses the local loopback server.  # nosec B310
            actual = json.load(response)
        assert abs(actual["score"] - expected["fraud_probability"]) < 1e-12
        assert (actual["decision"] == "review") == expected["alert"]
    finally:
        # The serving CLI replaces itself with uvicorn so this is the only process.
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            process.terminate()
        process.wait(timeout=15)
        storage.cleanup()
    print(f"PASS: {len(report['model_metrics'])} saved metric sets; repeat evaluation refused; HTTP score matches offline; {report['data_type']}")


if __name__ == "__main__":
    main()
