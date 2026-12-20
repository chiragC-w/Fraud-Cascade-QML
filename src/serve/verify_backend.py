"""Backend integration verification on fixed synthetic inputs, never test labels."""
import argparse
from contextlib import closing
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError,URLError
from urllib.request import Request,urlopen


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',required=True,help='Relative path inside runs/, including split if needed')
    args=parser.parse_args()
    from src.run import SOURCE
    root=(SOURCE/'runs'/args.run).resolve()
    if not root.is_relative_to(SOURCE/'runs'):
        raise ValueError('Run must be inside runs/')
    os.environ['FRAUD_CASCADE_QML_RUN_ROOT']=str(root)
    from src.serve.api import Transaction,score as offline_score
    samples=[{'Time':0,'Amount':1,'V':[0.0]*28},
             {'Time':60,'Amount':20,'V':[.1]*28},
             {'Time':86401,'Amount':100,'V':[-.1]*28}]
    expected=[offline_score(Transaction(**row)) for row in samples]
    key=secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory(prefix='fraud-cascade-qml-backend-') as directory:
        env={**os.environ,'FRAUD_CASCADE_QML_API_KEYS':json.dumps({'verification':key}),
             'FRAUD_CASCADE_QML_STORAGE':directory,'FRAUD_CASCADE_QML_MODEL_RUNS':json.dumps({'default':args.run})}
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        base=f'http://127.0.0.1:{port}'
        def request(path,body=None,authorized=True,content_type='application/json'):
            data=body if isinstance(body,bytes) else json.dumps(body).encode() if body is not None else None
            headers={'Content-Type':content_type}
            if authorized:headers['X-API-Key']=key
            with urlopen(Request(base+path,data=data,headers=headers),timeout=30) as response:  # Verification uses the local loopback server.  # nosec B310
                return json.load(response)
        def stop(process):
            if process.poll() is None:
                if os.name == 'nt':
                    subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                else:
                    process.kill()
                process.wait(timeout=15)
        def start():
            process=subprocess.Popen([sys.executable,'-m','uvicorn','src.serve.api:app','--host','127.0.0.1','--port',str(port),'--log-level','error'],cwd=SOURCE,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            for _ in range(200):
                try:
                    request('/health');return process
                except (URLError,ConnectionError):
                    if process.poll() is not None:raise RuntimeError('Backend exited')
                    time.sleep(.1)
            stop(process);raise RuntimeError('Startup timeout')
        process=start()
        try:
            try:
                request('/score',samples[0],authorized=False)
                raise AssertionError('Unauthenticated request accepted')
            except HTTPError as exc:assert exc.code==401
            for payload,reference in zip(samples,expected):
                actual=request('/score?mode=quantum',payload)
                assert abs(actual['score']-reference['fraud_probability'])<1e-12, (actual, reference)
                assert (actual['decision']=='review')==reference['alert']
            try:
                request('/datasets?data_type=synthetic',b'wrong,schema\n1,2\n',content_type='text/csv')
                raise AssertionError('Bad CSV accepted')
            except HTTPError as exc:assert exc.code==422
            stream=io.StringIO(newline='');writer=csv.writer(stream)
            writer.writerow(['Time',*[f'V{i}' for i in range(1,29)],'Amount','Class'])
            for index in range(1000):
                row=samples[index%3]
                writer.writerow([row['Time'],*row['V'],row['Amount'],index%2])
            raw=stream.getvalue().encode()
            dataset=request('/datasets?data_type=synthetic',raw,content_type='text/csv')
            assert dataset['sha256']==hashlib.sha256(raw).hexdigest()
            job=request('/score/batch',{'dataset_id':dataset['dataset_id'],'model':'default','mode':'quantum'})
            for _ in range(300):
                state=request('/jobs/'+job['job_id'])
                if state['processed']>=3:break
                time.sleep(.02)
            assert 0<state['processed']<1000, state
            before=state['processed']
            stop(process)
            print(f'Killed server after {before} committed rows; restarting with same SQLite database',flush=True)
            process=start()
            deadline=time.monotonic()+180
            while time.monotonic()<deadline:
                state=request('/jobs/'+job['job_id'])
                if state['status'] in ('completed','failed'):break
                time.sleep(.5)
            assert state['status']=='completed' and state['processed']==1000,state
            rows=request('/jobs/'+job['job_id']+'/scores?limit=1000')['scores']
            assert len(rows)==1000 and len({row['transaction_id'] for row in rows})==1000
            for index,row in enumerate(rows):
                assert abs(row['score']-expected[index%3]['fraud_probability'])<1e-12
            review=request('/transactions/'+rows[0]['transaction_id']+'/reviews',{'verdict':'uncertain','note':'Integration verification fixture'})
            assert review['review_id']
            with closing(sqlite3.connect(Path(directory)/'backend.sqlite3')) as db:
                assert db.execute('SELECT COUNT(*) FROM scores').fetchone()[0]==1003
                assert db.execute('SELECT COUNT(*) FROM reviews').fetchone()[0]==1
                assert db.execute("SELECT COUNT(*) FROM audit_log WHERE action='job_completed'").fetchone()[0]==1
                assert key not in '\n'.join(db.iterdump())
            print('PASS: 3 fixed synthetic samples match legacy offline inference; auth and invalid upload rejected; 1000-row job survives process kill/restart exactly once; labels excluded; review/audit persisted. No benchmark evaluation performed.',flush=True)
        finally:
            stop(process)


if __name__=='__main__':main()
