"""Run a loopback-only API. EOF on the private pipe signals loss of supervisor."""

import os
import socket
import sys
import threading

import uvicorn


def bind_loopback(sock, port: int):
    try:
        sock.bind(("127.0.0.1", port))
    except OSError:
        if not port:
            raise
        print(
            f"Port {port} unavailable. Selecting a free loopback port.", file=sys.stderr
        )
        sock.bind(("127.0.0.1", 0))


def watch(server):
    if os.name == "nt":
        # A blocking CRT read of stdin can stall native extension imports.
        import ctypes
        import msvcrt
        import time

        handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno()))
        while ctypes.windll.kernel32.PeekNamedPipe(handle, None, 0, None, None, None):
            time.sleep(0.25)
    else:
        os.read(sys.stdin.fileno(), 1)
    server.should_exit = True
    # Bound cleanup if a native model call hangs after the parent disappears.
    threading.Event().wait(6)
    os._exit(0)


if __name__ == "__main__":
    with socket.socket() as sock:
        bind_loopback(sock, int(os.getenv("DESK_API_PORT", "0")))
        print(sock.getsockname()[1], flush=True)
        server = uvicorn.Server(
            uvicorn.Config(
                "studio_api:app", access_log=False, proxy_headers=False, log_level="warning", ws="none"
            )
        )
        threading.Thread(target=watch, args=(server,), daemon=True).start()
        server.run(sockets=[sock])
