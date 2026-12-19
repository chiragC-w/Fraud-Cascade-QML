"""Check both services inside a container without publishing the API."""

import json

from run_desktop import STATE, probe


def healthy() -> bool:
    try:
        state = json.loads(STATE.read_text())
        return probe(state["url"] + "/ready/", state["instance"]) and probe(
            state["api"] + "/health", state["instance"]
        )
    except (OSError, ValueError, KeyError):
        return False


if __name__ == "__main__":
    raise SystemExit(0 if healthy() else 1)
