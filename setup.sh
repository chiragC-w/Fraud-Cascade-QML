#!/bin/sh
set -eu
CDPATH= cd -P "$(dirname "$0")"
if [ -z "${PYTHON:-}" ]; then
    for candidate in .venv/bin/python python3.13 python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 &&
            "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
            PYTHON=$candidate
            break
        fi
    done
fi
if [ -z "${PYTHON:-}" ] || ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo 'Install Python 3.11 or newer, or run PYTHON=/path/to/python bash setup.sh.' >&2
    exit 1
fi
exec "$PYTHON" -m launcher.setup "$@"
