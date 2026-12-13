import csv
import io
import json
import secrets
import socket
import threading
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import numpy as np
import pytest
import uvicorn

from src.serve.backend import create_app
from src.serve.store import Store
from src.serve.jobs import Worker
from src.serve.schemas import Transaction
from src.serve.upload import ingest, FEATURES


class FakeModel:
    version = 'fixture-model-version'
    def score(self, transaction, mode="classical"):
        return {'score':.2,'decision':'legitimate','stage_used':'classical',
                'model_version':self.version,'latency_ms':1.0}, []


class FakeRegistry:
    def __init__(self,*args):
        self.choices = {'default':'fixture'}
    def get(self,name):
        if name!='default':raise KeyError(name)
        return FakeModel()
    def close(self):pass


def csv_bytes(rows, labels=True):
    stream=io.StringIO(newline='')
    writer=csv.writer(stream)
    writer.writerow(FEATURES+(['Class'] if labels else []))
    writer.writerows(rows)
    return stream.getvalue().encode()


@pytest.fixture
def http_backend(tmp_path,monkeypatch):
    from src.serve import backend
    monkeypatch.setattr(backend,'ModelRegistry',FakeRegistry)
    keys={'alice':secrets.token_urlsafe(32),'bob':secrets.token_urlsafe(32)}
    monkeypatch.setenv('CODERED_API_KEYS',json.dumps(keys))
    monkeypatch.setenv('CODERED_STORAGE',str(tmp_path/'service'))
    monkeypatch.setenv('CODERED_MODEL_RUNS','{}')
    monkeypatch.delenv('CODERED_RUN_ROOT',raising=False)
    app=create_app()
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='error'))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.05)
    assert server.started
    monkeypatch.setenv('CODERED_API_URL',f'http://127.0.0.1:{port}')
    monkeypatch.setenv('CODERED_UI_PRINCIPAL','alice')
    def request(path,body=None,owner='alice',content_type='application/json',method=None):
        data=body if isinstance(body,bytes) else json.dumps(body).encode() if body is not None else None
        headers={'Content-Type':content_type}
        if owner is not None:headers['X-API-Key']=keys.get(owner,owner)
        req=Request(f'http://127.0.0.1:{port}'+path,data=data,headers=headers,method=method)
        try:
            with urlopen(req,timeout=10) as response:return response.status,json.load(response)
        except HTTPError as exc:return exc.code,json.load(exc)
    yield request,app,tmp_path,keys
    server.should_exit=True;thread.join(10);sock.close()
    assert not thread.is_alive()


def test_auth_and_single_contract(http_backend):
    request,app,tmp,keys=http_backend
    payload={'Time':0,'Amount':1,'V':[0]*28}
    assert request('/score',payload,owner=None)[0]==401
    assert request('/score',payload,owner='wrong')[0]==401
    status,value=request('/score',payload)
    assert status==200
    assert set(value)=={'transaction_id','score','decision','stage_used','model_version','latency_ms'}
    assert request('/score',{**payload,'Class':1})[0]==422
    assert request('/score',{**payload,'V':[float('nan')]*28})[0]==422
    assert request('/score',{**payload,'Amount':-1})[0]==422
    assert request('/transactions/'+value['transaction_id']+'/reviews',{'verdict':'fraud'},owner='bob')[0]==404
    assert request('/transactions/'+value['transaction_id']+'/reviews',{'verdict':'uncertain'})[0]==201
    with app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM reviews').fetchone()[0]==1
        assert db.execute('SELECT COUNT(*) FROM transactions').fetchone()[0]==1
        dumped='\n'.join(db.iterdump())
        assert not any(key in dumped for key in keys.values())


def test_upload_batch_and_owner_isolation(http_backend):
    request,app,tmp,keys=http_backend
    raw=csv_bytes([[0]+[0]*28+[1,0],[0]+[0]*28+[1,1],[0]+[0]*28+[1,1]])
    status,data=request('/datasets?data_type=synthetic',raw,content_type='text/csv')
    assert status==201
    assert data['duplicate_rows']==1 and data['feature_duplicates']==2 and data['label_conflicts']==2
    assert data['data_type']=='synthetic'
    identity=data['dataset_id']
    assert request('/datasets/'+identity,owner='bob')[0]==404
    assert request('/score/batch',{'dataset_id':identity,'model':'default'},owner='bob')[0]==404
    status,job=request('/score/batch',{'dataset_id':identity,'model':'default'})
    assert status==202
    for _ in range(100):
        status,state=request('/jobs/'+job['job_id'])
        if state['status']=='completed':break
        time.sleep(.05)
    assert state['status']=='completed' and state['processed']==3
    status,scores=request('/jobs/'+job['job_id']+'/scores')
    assert len(scores['scores'])==3
    assert request('/jobs/'+job['job_id']+'/scores',owner='bob')[0]==404
    with app.state.store.connect() as db:
        for row in db.execute('SELECT features,label FROM transactions'):
            assert 'Class' not in json.loads(row['features']) and 'label' not in json.loads(row['features'])
        assert db.execute('SELECT COUNT(*) FROM audit_log WHERE action=?',('job_completed',)).fetchone()[0]==1


@pytest.mark.parametrize('bad',[
    b'bad,column\n1,2\n',
    csv_bytes([[0]+[0]*27+[float('inf')]+[1,0]]),
    csv_bytes([[0]+[0]*28+[-1,0]]),
    csv_bytes([[0]+[0]*28+[1,2]]),
    csv_bytes([]),
    b'\xff\xff',
    csv_bytes([[0]+[0]*28+[1,0]])+b'1,2\n',
])
def test_upload_rejects_bad_files_without_partial_rows(http_backend,bad):
    request,app,tmp,keys=http_backend
    assert request('/datasets?data_type=real',bad,content_type='text/csv')[0]==422
    with app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM transactions').fetchone()[0]==0
    assert not list((app.state.storage/'uploads').glob('*.csv'))


def test_jobs_resume_from_committed_row_after_store_restart(tmp_path):
    import hashlib
    store=Store(tmp_path/'state.db')
    path=tmp_path/'fixture.csv'
    path.write_bytes(csv_bytes([[0]+[0]*28+[1,0],[1]+[0]*28+[2,1]]))
    ingest(path,store,'alice','synthetic','dataset',hashlib.sha256(path.read_bytes()).hexdigest())
    job_id=store.enqueue('alice','dataset','default',FakeModel.version)
    claimed=store.claim();row=store.next_row(claimed)
    value,events=FakeModel().score(Transaction(**json.loads(row['features'])))
    assert store.commit_row(claimed,row,value,events)
    with store.connect() as db:db.execute('UPDATE jobs SET lease=0')
    restarted=Store(tmp_path/'state.db')
    job=restarted.claim()
    assert job['processed']==1
    Worker(restarted,FakeRegistry()).process(job)
    with restarted.connect() as db:
        assert db.execute('SELECT status FROM jobs WHERE id=?',(job_id,)).fetchone()[0]=='completed'
        assert db.execute('SELECT COUNT(*) FROM scores').fetchone()[0]==2
        assert not store.commit_row(claimed,row,value,events)


def test_registry_path_escape_and_manifest_tamper(tmp_path):
    from src.serve.registry import ModelRegistry,FrozenModel
    registry=ModelRegistry(tmp_path,{'bad':'../elsewhere'})
    with pytest.raises(ValueError,match='escapes'):registry.get('bad')
    root=tmp_path/'model';(root/'reports').mkdir(parents=True)
    (root/'reports/model_manifest.json').write_text('{}')
    (root/'reports/freeze_marker.json').write_text('{"manifest_sha256":"incorrect"}')
    with pytest.raises(ValueError,match='hash mismatch'):FrozenModel(root)


def test_fallback_uses_classical_threshold_and_logs_event():
    from src.serve.registry import FrozenModel
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import patch
    class Prep:
        def transform(self,X):return np.zeros_like(X)
    model=object.__new__(FrozenModel)
    model.version='fixture';model.cfg={'data':{'time_period_seconds':86400},'hybrid':{'drift_max_mean_shift':3,'timeout_seconds':1}}
    model.settings={'quantum_cascade':{'low':.1,'high':.9,'thresholds':{'cost':.9}},'stage1_thresholds':{'cost':.4},'deployment_threshold_strategy':'cost'}
    model.stage={'prepare':Prep()};model.cal={'stage':None};model.executor=ThreadPoolExecutor(max_workers=1);model.quantum_slot=threading.BoundedSemaphore(1)
    model.quantum_probability=lambda X:(_ for _ in ()).throw(RuntimeError('fixture failure'))
    with patch('src.serve.registry._score',return_value=np.array([.5])),patch('src.serve.registry.probability',return_value=np.array([.5])):
        result,events=model.score(Transaction(Time=0,Amount=1,V=[0]*28), mode="quantum")
    assert result['score']==.5 and result['decision']=='review' and result['stage_used']=='quantum_fallback'
    assert events==['quantum_fallback']
    model.close()


def test_fallback_is_persisted_in_audit(http_backend,monkeypatch):
    request,app,tmp,keys=http_backend
    class Fallback(FakeModel):
        def score(self,transaction, mode="classical"):
            result,_=super().score(transaction)
            result['stage_used']='quantum_fallback'
            return result,['quantum_fallback']
    monkeypatch.setattr(app.state.registry,'get',lambda _:Fallback())
    status,result=request('/score',{'Time':0,'Amount':1,'V':[0]*28})
    assert status==200 and result['stage_used']=='quantum_fallback'
    with app.state.store.connect() as db:
        row=db.execute("SELECT detail FROM audit_log WHERE action='fallback'").fetchone()
        assert json.loads(row[0])['reason']=='quantum_fallback'


def test_changed_model_version_fails_queued_job_without_scoring(tmp_path):
    import hashlib
    store=Store(tmp_path/'state.db');path=tmp_path/'fixture.csv'
    path.write_bytes(csv_bytes([[0]+[0]*28+[1,0]]))
    ingest(path,store,'alice','synthetic','dataset',hashlib.sha256(path.read_bytes()).hexdigest())
    identity=store.enqueue('alice','dataset','default','old-version')
    Worker(store,FakeRegistry()).process(store.claim())
    assert store.owned('jobs',identity,'alice')['status']=='failed'
    with store.connect() as db:assert db.execute('SELECT COUNT(*) FROM scores').fetchone()[0]==0


def test_registry_preserves_frozen_float32_cascade_rounding():
    from src.serve.registry import FrozenModel
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import patch
    class Prep:
        def transform(self,X):return np.zeros_like(X)
    class Combiner:
        def predict_proba(self,X):return np.array([[1-.123456789,.123456789]])
    model=object.__new__(FrozenModel)
    model.version='fixture';model.cfg={'data':{'time_period_seconds':86400},'hybrid':{'drift_max_mean_shift':3,'timeout_seconds':1}}
    model.settings={'quantum_cascade':{'low':.500000001,'high':.9,'thresholds':{'cost':.5}},'stage1_thresholds':{'cost':.5},'deployment_threshold_strategy':'cost'}
    model.stage={'prepare':Prep()};model.cal={'stage':None,'quantum_combiner':Combiner()}
    model.executor=ThreadPoolExecutor(max_workers=1);model.quantum_slot=threading.BoundedSemaphore(1)
    model.quantum_probability=lambda X:np.array([.4])
    with patch('src.serve.registry._score',return_value=np.array([.5],dtype=np.float32)),patch('src.serve.registry.probability',return_value=np.array([.5],dtype=np.float32)):
        result,events=model.score(Transaction(Time=0,Amount=1,V=[0]*28), mode="quantum")
    assert result['score']==float(np.float32(.123456789)) and not events
    model.close()


def test_missing_environment_keys_fail_closed(tmp_path,monkeypatch):
    import asyncio
    monkeypatch.delenv('CODERED_API_KEYS',raising=False)
    app=create_app()
    async def startup():
        async with app.router.lifespan_context(app):
            pytest.fail('Started without keys')
    with pytest.raises(RuntimeError,match='CODERED_API_KEYS'):
        asyncio.run(startup())
