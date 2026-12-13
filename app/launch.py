"""Launch both local services using inherited environment credentials; no make required."""
import argparse
import os
import subprocess
import sys
import time
import uuid

from app.client import Client, APIError
from src.common import SOURCE_ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-port', type=int, default=8000)
    parser.add_argument('--ui-port', type=int, default=8501)
    args = parser.parse_args()
    if not all(1 <= port <= 65535 for port in (args.api_port, args.ui_port)) or args.api_port == args.ui_port:
        parser.error('Choose two distinct valid ports')
    os.environ['CODERED_API_URL'] = f'http://127.0.0.1:{args.api_port}'
    try:
        Client()
    except APIError as exc:
        parser.error(str(exc))
    folder = SOURCE_ROOT/'service-data'/('console-'+uuid.uuid4().hex)
    folder.mkdir(parents=True)
    commands = [
        ['-m','uvicorn','src.serve.api:app','--host','127.0.0.1','--port',str(args.api_port)],
        ['-m','streamlit','run','app/streamlit_demo.py','--server.address','127.0.0.1','--server.port',str(args.ui_port),
         '--server.headless','true','--browser.gatherUsageStats','false'],
    ]
    processes, logs = [], []
    try:
        for name, command in zip(('api','ui'), commands):
            log = (folder/(name+'.log')).open('ab')
            logs.append(log)
            processes.append(subprocess.Popen([sys.executable,*command],cwd=SOURCE_ROOT,stdout=log,stderr=log,
                                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0))
        print(f'Opening services locally. Visit http://127.0.0.1:{args.ui_port} when ready. Ctrl+C stops both.', flush=True)
        print('Logs:', folder.relative_to(SOURCE_ROOT).as_posix(), flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(.2)
        raise SystemExit('A service stopped. Inspect the local logs for port conflicts or configuration errors.')
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            if process.poll() is None:
                if os.name == 'nt':
                    subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],capture_output=True)
                else:
                    process.terminate()
                process.wait(timeout=20)
        for log in logs:
            log.close()


if __name__ == '__main__':
    main()
