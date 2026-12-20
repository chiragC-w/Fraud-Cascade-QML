"""Windows shortcut and portable CLI entry point. Standard library bootstrap."""

import argparse
import contextlib
import json
import os
import secrets
import signal as signals
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from launcher.setup import PYTHON, install
from src.local_config import load_env, selected_run

ROOT = Path(__file__).resolve().parent
HOME = ROOT / "service-data" / "desktop"
STATE = HOME / "state.json"
LOG = HOME / "logs" / "desktop.log"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def probe(url: str, instance: str) -> bool:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            url, timeout=1
        ) as r:
            return json.load(r).get("instance") == instance
    except (OSError, ValueError):
        return False


def active():
    try:
        state = json.loads(STATE.read_text())
        if probe(state["url"] + "/ready/", state["instance"]):
            return state
    except (OSError, KeyError, ValueError):
        pass


def stop(state):
    if state:
        (HOME / state["instance"]).touch()
        for _ in range(100):
            if not STATE.exists():
                return
            time.sleep(0.15)
        raise RuntimeError("Shutdown timed out. Check desktop.log.")


def serve(args):
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.wsgi import get_wsgi_application
    from waitress import create_server

    HOME.mkdir(parents=True, exist_ok=True)
    stopping = threading.Event()
    if os.name != "nt":
        signals.signal(signals.SIGTERM, lambda *_: stopping.set())
    instance = secrets.token_hex(16)
    signal = HOME / instance
    focus = HOME / (instance + ".focus")
    endpoint = urlsplit(os.environ["FRAUD_CASCADE_QML_API_URL"])
    if endpoint.scheme == "http" and endpoint.hostname in ("127.0.0.1", "localhost"):
        os.environ["DESK_API_PORT"] = str(endpoint.port or 8000)
    os.environ.setdefault("STUDIO_API_KEY", secrets.token_hex(32))
    os.environ.update(
        DESK_INSTANCE=instance,
        DESK_DEMO=str(int(not args.run)),
        DJANGO_SETTINGS_MODULE="app.portal.settings",
        DJANGO_DEBUG="0",
        FRAUD_CASCADE_QML_API_URL="http://127.0.0.1:0",
    )
    os.environ.pop("FRAUD_CASCADE_QML_RUN_ROOT", None)
    if args.run:
        selected = (ROOT / "runs" / args.run).resolve()
        if (
            not selected.is_relative_to(ROOT / "runs")
            or not (selected / "complete.json").is_file()
        ):
            raise RuntimeError("Select a completed run below runs/ using --run.")
        os.environ["FRAUD_CASCADE_QML_RUN_ROOT"] = str(selected)
    proc = server = None
    try:
        if not args.offline:
            proc = subprocess.Popen(
                [sys.executable, "-m", "launcher.backend"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                creationflags=FLAGS,
            )
            port = proc.stdout.readline().strip()
            if port.isdigit():
                url = "http://127.0.0.1:" + port.decode()
                deadline = time.monotonic() + 40
                while not stopping.is_set() and time.monotonic() < deadline:
                    if proc.poll() is not None:
                        break
                    if probe(url + "/health", instance):
                        os.environ["FRAUD_CASCADE_QML_API_URL"] = url
                        break
                    time.sleep(0.25)
                if os.environ["FRAUD_CASCADE_QML_API_URL"].endswith(":0"):
                    print(
                        "Backend not ready. Opening manual desk. Run doctor.",
                        flush=True,
                    )
        if stopping.is_set():
            return
        if args.container and os.environ["FRAUD_CASCADE_QML_API_URL"].endswith(":0"):
            raise RuntimeError("Container inference service failed to start")
        server = create_server(
            StaticFilesHandler(get_wsgi_application()),
            host="0.0.0.0" if args.container else "127.0.0.1",  # Container listener, published on loopback by Compose.  # nosec B104
            port=8001 if args.container else 0,
            threads=8,
            max_request_body_size=12_000_000,
        )

        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        url = "http://127.0.0.1:" + str(server.effective_port)
        if not probe(url + "/ready/", instance):
            raise RuntimeError("Django readiness failed")
        state = {
            "instance": instance,
            "pid": os.getpid(),
            "backend_pid": proc.pid if proc else None,
            "url": url,
            "api": os.environ["FRAUD_CASCADE_QML_API_URL"],
            "run": args.run or "simulator",
            "offline": args.offline,
        }

        def publish(handle=None, button=None):
            state.update(window=handle, button=button)
            temp = STATE.with_suffix(".tmp")
            temp.write_text(json.dumps(state))
            temp.replace(STATE)
            print(state, flush=True)

        def running():
            if not stopping.is_set() and not signal.exists():
                if not thread.is_alive():
                    raise RuntimeError("Portal worker exited unexpectedly")
                if args.container and proc.poll() is not None:
                    raise RuntimeError("Container inference process exited")
                return True
            return False

        def focus_requested():
            if focus.exists():
                focus.unlink(missing_ok=True)
                return True
            return False

        if os.name != "nt" or args.no_browser:
            publish()
        while running():
            if os.name == "nt" and (not args.no_browser or focus_requested()):
                from launcher.window import run

                run(url, running, focus_requested, publish)
                break
            time.sleep(0.25)
    finally:
        if server:
            from desk.jobs import shutting_down

            shutting_down.set()
            server.close()
        if proc:
            proc.stdin.close()
            proc.stdout.close()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        STATE.unlink(missing_ok=True)
        signal.unlink(missing_ok=True)
        focus.unlink(missing_ok=True)


def open_browser(url):
    if not webbrowser.open(url):
        raise RuntimeError("Open " + url + " in your browser.")


def command(args):
    state = active()
    if args.action == "status":
        print(state or "Stopped")
        return
    if args.action in ("stop", "restart"):
        stop(state)
        if args.action == "stop":
            return
        state = None
    if args.action == "doctor":
        install(full=False)
        from launcher.doctor import diagnose

        diagnose(ROOT, PYTHON, state)
        return
    if state and args.run and args.run != state["run"]:
        raise RuntimeError("Already active. Use restart --run " + args.run)
    if state and args.offline and not state.get("offline"):
        raise RuntimeError(
            "Online instance already running. Use restart --offline to switch modes."
        )
    existing = bool(state)
    if not state:
        install(full=bool(args.run) and not args.offline)
        options = ["--run", args.run] if args.run else []
        if args.no_browser:
            options.append("--no-browser")
        if args.offline:
            options.append("--offline")
        proc = subprocess.Popen(
            [PYTHON, str(Path(__file__).resolve()), "serve", *options],
            stdin=subprocess.DEVNULL,
            stdout=sys.stdout,
            stderr=sys.stderr,
            creationflags=FLAGS,
            start_new_session=os.name != "nt",
        )
        for _ in range(240):
            if proc.poll() is not None:
                raise RuntimeError("Service stopped during startup. Check " + str(LOG))
            state = active()
            if state:
                break
            time.sleep(0.25)
        if not state:
            proc.terminate()
            raise RuntimeError("Startup timed out. Check " + str(LOG))
    print(state["url"])
    if not args.no_browser and os.name == "nt":
        if existing:
            (HOME / (state["instance"] + ".focus")).touch()
    elif not args.no_browser:
        open_browser(state["url"])


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=["start", "serve", "restart", "stop", "status", "doctor"],
        nargs="?",
        default="start",
    )
    parser.add_argument("--run")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--container", action="store_true", help="Foreground Docker portal on port 8001"
    )
    args = parser.parse_args()
    if args.container:
        if args.action != "serve" or args.offline:
            parser.error("--container requires serve with the managed backend")
        args.no_browser = True
    if args.action not in ("stop", "status"):
        load_env()
        if args.action in ("start", "restart") and not args.run:
            run = selected_run()
            if run:
                args.run = run.relative_to(ROOT / "runs").as_posix()
    if args.action == "serve":
        serve(args)
        return
    LOG.parent.mkdir(parents=True, exist_ok=True)

    # Exclusive lock across first-time setup, health checks and process creation.
    def open_lock(path, flags):
        return os.open(path, flags | getattr(os, "O_TEMPORARY", 0), 0o600)

    with open(HOME / "launch.lock", "a+b", opener=open_lock) as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        if LOG.exists() and LOG.stat().st_size > 2_000_000 and not active():
            LOG.replace(LOG.with_suffix(".previous"))
        with LOG.open("a", encoding="utf8", buffering=1) as log:
            console = sys.stdout
            with (
                contextlib.redirect_stdout(
                    console if args.action == "doctor" and console else log
                ),
                contextlib.redirect_stderr(log),
            ):
                try:
                    command(args)
                except Exception:
                    traceback.print_exc()
                    raise
            if console:
                current = active()
                if current:
                    print(
                        "App:", current["url"], "| Run:", current["run"], file=console
                    )
                    print(
                        "FastAPI:",
                        current["api"]
                        if not current["api"].endswith(":0")
                        else "offline",
                        file=console,
                    )
                else:
                    print("Stopped", file=console)
                print("Log:", LOG, file=console)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if sys.stdout is None and os.name == "nt":
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, f"{exc}\n{LOG}", "Fraud-Cascade-QML", 16)
        raise
