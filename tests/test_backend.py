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
    monkeypatch.setenv('FRAUD_CASCADE_QML_API_KEYS',json.dumps(keys))
    monkeypatch.setenv('FRAUD_CASCADE_QML_STORAGE',str(tmp_path/'service'))
    monkeypatch.setenv('FRAUD_CASCADE_QML_MODEL_RUNS','{}')
    monkeypatch.delenv('FRAUD_CASCADE_QML_RUN_ROOT',raising=False)
    app=create_app()
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='error',ws='none'))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.05)
    assert server.started
    monkeypatch.setenv('FRAUD_CASCADE_QML_API_URL',f'http://127.0.0.1:{port}')
    monkeypatch.setenv('FRAUD_CASCADE_QML_UI_PRINCIPAL','alice')
    def request(path,body=None,owner='alice',content_type='application/json',method=None,key=None):
        data=body if isinstance(body,bytes) else json.dumps(body).encode() if body is not None else None
        headers={'Content-Type':content_type}
        if key is not None:
            headers["Idempotency-Key"] = key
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
    job_id=store.enqueue('alice','dataset','default',FakeModel.version,key='restart')
    claimed=store.claim();row=store.next_row(claimed)
    value,events=FakeModel().score(Transaction(**json.loads(row['features'])))
    assert store.commit_row(claimed,row,value,events)
    with store.connect() as db:db.execute('UPDATE jobs SET lease=0')
    restarted=Store(tmp_path/'state.db')
    assert restarted.enqueue('alice','dataset','default','changed-version',key='restart') == job_id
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
    monkeypatch.delenv('FRAUD_CASCADE_QML_API_KEYS',raising=False)
    app=create_app()
    async def startup():
        async with app.router.lifespan_context(app):
            pytest.fail('Started without keys')
    with pytest.raises(RuntimeError,match='FRAUD_CASCADE_QML_API_KEYS'):
        asyncio.run(startup())

def test_local_explanation(http_backend, monkeypatch):
    request, *_ = http_backend
    from desk.engines import Simulator

    monkeypatch.setattr(FakeRegistry, "get", lambda self, name: Simulator())
    row = {"Time": 0, "Amount": 100, "V": [1, -2, 3, -4, 5] + [0]*23}
    _, saved = request("/score", row)
    path = f"/transactions/{saved['transaction_id']}/explanation"
    assert request(path, owner=None)[0] == 401
    assert request(path, owner="bob")[0] == 404
    assert request(path + "?job_id=missing")[0] == 404
    status, result = request(path)
    assert status == 200 and result["available"]
    top = result["top_features"]
    assert len(top) == 5
    assert len(result["effects"]) == 30
    assert [x["magnitude"] for x in top] == sorted(
        (abs(e["delta"]) for e in result["effects"]), reverse=True
    )[:5]
    assert {x["direction"] for x in top} == {"increased", "decreased"}
    for item in top:
        other = Transaction(**row)
        if item["feature"] == "Amount":
            other.Amount = 0
        else:
            other.V[int(item["feature"][1:])-1] = 0
        delta = saved["score"] - Simulator().score(other, "classical")[0]["score"]
        assert item["direction"] == ("increased" if delta > 0 else "decreased")
        assert item["magnitude"] == abs(delta)
    monkeypatch.setattr(Simulator, "version", "new-version")
    assert not request(path)[1]["available"]


def test_missing_explainer(http_backend):
    request, *_ = http_backend
    _, saved = request("/score", {"Time": 0, "Amount": 1, "V": [0]*28})
    status, result = request(f"/transactions/{saved['transaction_id']}/explanation")
    assert status == 200 and not result["available"]
    assert result["top_features"] == [] and "unavailable" in result["message"]


def test_retry_and_triage(http_backend, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    request, app, *_ = http_backend

    class Scorer(FakeModel):
        def score(self, transaction, mode="classical"):
            result, events = super().score(transaction, mode)
            if transaction.Amount > 1:
                result.update(score=0.86, decision="review", stage_used="quantum_fallback")
            return result, events

    monkeypatch.setattr(app.state.registry, "get", lambda _: Scorer())
    raw = csv_bytes([[0]+[0]*28+[1,0], [1]+[0]*28+[2,1]])
    data = request("/datasets?data_type=synthetic", raw, content_type="text/csv")[1]
    batch = {"dataset_id": data["dataset_id"], "model": "default"}
    with ThreadPoolExecutor(4) as pool:
        replies = list(pool.map(lambda _: request("/score/batch", batch, key="abc"), range(4)))
    assert all(status == 202 for status, _ in replies)
    job, = {result["job_id"] for _, result in replies}
    assert request("/score/batch", {**batch, "mode":"quantum"}, key="abc")[0] == 409
    assert request("/score/batch", batch, owner="bob", key="abc")[0] == 404
    path = "/jobs/" + job
    for _ in range(100):
        if request(path)[1]["status"] == "completed":
            break
        time.sleep(.05)
    assert request("/score/batch", {**batch, "mode":"classical"}, key="abc")[1]["status"] == "completed"
    queue = path + "/transactions"
    rows = request(queue)[1]["transactions"]
    assert [r["band"] for r in rows] == ["high", "low"]
    ids = [r["transaction_id"] for r in rows]
    assert request(queue+"?sort=lowest")[1]["transactions"][0]["transaction_id"] == ids[1]
    assert request(queue+"?band=high&route=fallback&status=open")[1]["total"] == 1
    bulk = path + "/bulk-reviews"
    body = {"transaction_ids": ids, "verdict":"fraud", "note":"checked"}
    assert request(bulk, body, owner="bob")[0] == 404
    assert request(bulk, {**body, "transaction_ids": ids + ["missing"]})[0] == 404
    assert request(bulk, {**body, "transaction_ids": ids*2})[0] == 422
    assert request(queue+"?status=open")[1]["total"] == 2
    assert request(bulk, body)[1]["count"] == 2
    assert request(bulk, {**body, "verdict":"uncertain"})[0] == 201
    assert request(queue+"?status=resolved")[1]["total"] == 2
    detail = "/transactions/" + ids[0]
    assert request(detail+"/reviews", {"verdict":"uncertain", "status":"escalated"})[0] == 201
    assert request(queue+"?status=escalated")[1]["total"] == 1
    assert request(detail)[1]["status"] == "escalated"
    assert request(detail)[1]["uploaded_label"] == 1
    assert len(request(detail)[1]["reviews"]) == 3
    summary = request("/reviews/summary")[1]
    assert summary["reviewed_today"] == summary["workload"]["escalated"] == 1
    assert summary["avg_review_seconds"] >= 0
    assert summary["trends"][0]["alert_rate"] == .5
    assert request("/reviews/summary", owner="bob")[1]["trends"] == []
    with app.state.store.connect() as db:
        assert db.execute("SELECT count(*) FROM audit_log WHERE action='review_created'").fetchone()[0] == 5
        assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1


def test_prior_reviews_survive_migration(tmp_path):
    import sqlite3
    from src.serve.schemas import Review
    from src.serve.store import CASE_STATUS

    path = tmp_path / "legacy.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE reviews(id INTEGER PRIMARY KEY, owner TEXT, transaction_id TEXT,
                             verdict TEXT, note TEXT, created REAL);
        INSERT INTO reviews VALUES(1,'alice','txn','legitimate','initial',1);
        INSERT INTO reviews VALUES(2,'alice','txn','uncertain','later note',2);
        PRAGMA user_version=2;
    """)
    db.close()
    store = Store(path)
    with store.connect() as db:
        db.execute("INSERT INTO transactions(id,owner,features) VALUES('txn','alice','{}')")
        assert db.execute(f"SELECT {CASE_STATUS} FROM transactions t").fetchone()[0] == "resolved"
    store.review("alice", ["txn"], Review(verdict="uncertain", status="open"))
    with Store(path).connect() as db:
        assert db.execute(f"SELECT {CASE_STATUS} FROM transactions t").fetchone()[0] == "open"
        assert [r[0] for r in db.execute("SELECT note FROM reviews ORDER BY id")] == [
            "initial", "later note", ""
        ]
