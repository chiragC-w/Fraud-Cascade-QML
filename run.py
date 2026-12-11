"""One-command setup and synthetic execution on Windows or POSIX (Python 3.13)."""
import os
from pathlib import Path
import subprocess
import sys
import venv

root = Path(__file__).resolve().parent
if sys.version_info[:2] != (3, 13):
    raise SystemExit("Use Python 3.13")
environment = root / ".venv"
python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if not python.exists():
    venv.EnvBuilder(with_pip=True).create(environment)
subprocess.run([str(python), "-m", "pip", "install", "-r", str(root / "requirements.lock")], check=True)
subprocess.run([str(python), "-m", "src.run", "fresh", *sys.argv[1:]], cwd=root, check=True)
