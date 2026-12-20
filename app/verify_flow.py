"""Real HTTP/offline parity and process-restart check on declared synthetic inputs.

Run from fraud-cascade-qml: python -m app.verify_flow
Never trains, evaluates a benchmark, or loads holdout arrays.
"""
import csv
import io
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import uuid
from urllib.request import urlopen

import numpy as np
import pandas as pd

from app.client import Client, APIError
from src.common import SOURCE_ROOT, sha256
from src.baselines.train import _score
from src.data.prepare import features, SCHEMA
from src.hybrid.cascade import probability
from src.serve.registry import ModelRegistry


def main():
    run = 'ulb-20261212-resumable/stratified'
    storage = SOURCE_ROOT/'service-data'/('verify-'+uuid.uuid4().hex)
    storage.mkdir(parents=True)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    os.environ['FRAUD_CASCADE_QML_API_KEYS'] = json.dumps({'verification':secrets.token_urlsafe(32)})
    os.environ['FRAUD_CASCADE_QML_UI_PRINCIPAL'] = 'verification'
    os.environ['FRAUD_CASCADE_QML_API_URL'] = f'http://127.0.0.1:{port}'
    os.environ['FRAUD_CASCADE_QML_MODEL_RUNS'] = json.dumps({'default':run})
    os.environ['FRAUD_CASCADE_QML_STORAGE'] = str(storage)
    client = Client()
    process = None
    log = (storage/'server.log').open('ab')

    def start():
        child = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'src.serve.api:app', '--host', '127.0.0.1', '--port', str(port), '--log-level', 'error'],
                                 cwd=SOURCE_ROOT, stdout=log, stderr=log,
                                 creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        try:
            for _ in range(600):
                if child.poll() is not None:
                    raise RuntimeError('Verification backend failed; inspect its local log')
                try:
                    with urlopen(client.base+'/health', timeout=1) as response:  # Verification uses the local loopback server.  # nosec B310
                        if response.status == 200:
                            return child
                except (OSError, ConnectionError):
                    time.sleep(.1)
            raise RuntimeError('Verification backend startup timed out')
        except BaseException:
            stop(child)
            raise

    def stop(child):
        if child is not None and child.poll() is None:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(child.pid), '/T', '/F'], check=True, capture_output=True)
            else:
                child.kill()
            child.wait(timeout=20)

    registry = ModelRegistry(SOURCE_ROOT/'runs', {'default':run})
    try:
        model = registry.get('default')
        # Fixed artificial contract fixtures, not sampled ULB or performance evidence.
        sample = [{'Time':0,'Amount':1,'V':[0.0]*28},
                  {'Time':60,'Amount':20,'V':[.1]*28},
                  {'Time':86401,'Amount':100,'V':[-.1]*28}]
        process = start()
        errors = []
        for item in sample:
            row = {'Time':item['Time'],'Amount':item['Amount'],'Class':0,
                   **{f'V{i+1}':v for i,v in enumerate(item['V'])}}
            X = features(pd.DataFrame([row], columns=SCHEMA), model.cfg['data']['time_period_seconds']).to_numpy(dtype=float)
            expected = probability(model.cal['stage'], _score(model.stage, X))
            threshold = model.settings['stage1_thresholds'][model.settings['deployment_threshold_strategy']]
            result = client.request('/score', item)
            errors.append(abs(result['score']-float(expected[0])))
            assert result['stage_used'] == 'classical'
            assert result['decision'] == ('review' if (expected >= threshold)[0] else 'legitimate')
        assert max(errors) <= 1e-12
        try:
            client.request('/datasets', raw=b'bad,column\n1,2\n', params={'data_type':'synthetic'})
            raise AssertionError('Invalid upload accepted')
        except APIError:
            pass
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        writer.writerow(['Time',*[f'V{i}' for i in range(1,29)],'Amount','Class'])
        repetitions = 100
        for index in range(repetitions):
            for item in sample:
                writer.writerow([item['Time'],*item['V'],item['Amount'], index % 2])
        raw = stream.getvalue().encode()
        dataset = client.request('/datasets', raw=raw, params={'data_type':'synthetic'})
        job = client.request('/score/batch', {'dataset_id':dataset['dataset_id'],'model':'default'})
        deadline = time.monotonic()+120
        while time.monotonic()<deadline:
            state = client.request('/jobs/'+job['job_id'])
            if state['processed'] >= 3:
                break
            time.sleep(.02)
        assert 0 < state['processed'] < len(sample)*repetitions, 'Could not interrupt an unfinished job'
        stop(process)
        process = None
        print('Interrupted unfinished synthetic scoring job; restarting and waiting for lease recovery.', flush=True)
        process = start()
        deadline = time.monotonic()+180
        while time.monotonic()<deadline:
            final = client.request('/jobs/'+job['job_id'])
            if final['status'] in {'completed','failed'}:
                break
            time.sleep(.5)
        assert final['status'] == 'completed'
        report = client.request('/jobs/'+job['job_id']+'/export')
        rows = report['transactions']
        assert len(rows) == len(sample)*repetitions
        assert len({row['transaction_id'] for row in rows}) == len(rows)
        for index, row in enumerate(rows):
            single = client.request('/transactions/'+row['transaction_id'])
            assert 'Class' not in single['features']
            if index < len(sample):
                direct = client.request('/score', sample[index])
                assert abs(direct['score']-row['score']) <= 1e-12
        identity = rows[0]['transaction_id']
        client.request('/transactions/'+identity+'/reviews', {'verdict':'uncertain','note':'Synthetic restart verification; not a confirmed outcome'})
        stop(process)
        process = start()
        detail = client.request('/transactions/'+identity)
        assert detail['reviews'][0]['reviewer'] == 'verification'
        report = client.request('/jobs/'+job['job_id']+'/export')
        assert report['transactions'][0]['analyst_reviews']
        assert json.loads(os.environ['FRAUD_CASCADE_QML_API_KEYS'])['verification'] not in json.dumps(report)
        evidence = {'verification_data':'synthetic fixed contract inputs; not fraud-performance evidence',
                    'model_run':run, 'model_version':model.version,
                    'offline_api_samples':len(sample),'maximum_absolute_score_difference':max(errors),
                    'batch_rows':len(rows),'processed_before_interrupt':state['processed'],
                    'restart_completed_without_duplicate_scores':True,'review_persisted_after_second_restart':True,
                    'invalid_upload_rejected':True, 'export_contains_reviews_and_provenance':True,
                    'frozen_results_sha256':sha256(SOURCE_ROOT/'runs'/run/'reports/results.json')}
        (storage/'evidence.json').write_text(json.dumps(evidence,indent=2))
        print(json.dumps(evidence, indent=2))
        print('Evidence:', (storage/'evidence.json').relative_to(SOURCE_ROOT).as_posix())
    finally:
        stop(process)
        log.close()
        registry.close()


if __name__ == '__main__':
    main()
