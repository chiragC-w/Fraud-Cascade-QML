"""HTTP and Streamlit workflow checks; fixtures are synthetic, not benchmark evidence."""
import hashlib
import io
import json
import time

import pytest
from streamlit.testing.v1 import AppTest

from app.client import Client, APIError, comparison_rows, quantum_finding
from src.common import SOURCE_ROOT
from test_backend import http_backend, FakeModel, csv_bytes


def wait_job(request, identity):
    for _ in range(200):
        _, job = request('/jobs/' + identity)
        if job['status'] in {'completed', 'failed'}:
            break
        time.sleep(.05)
    assert job['status'] == 'completed'
    return job


def element(elements, label):
    return next(item for item in elements if item.label == label)


def test_streamlit_upload_score_review_export(http_backend, monkeypatch):
    request, app, tmp, keys = http_backend
    class AlertFixture(FakeModel):
        def score(self, transaction, mode='classical'):
            result, events = super().score(transaction, mode)
            if transaction.Amount > 1:
                result.update(score=.8, decision='review')
            return result, events
    monkeypatch.setattr(app.state.registry, 'get', lambda _: AlertFixture())
    raw = csv_bytes([[0]+[0]*28+[1,0], [1]+[0]*28+[2,1]])
    # Streamlit AppTest lacks file-uploader interaction; inject only the browser file object.
    # Validation/upload/scoring/review/export still cross real authenticated HTTP and SQLite.
    monkeypatch.setattr('streamlit.file_uploader', lambda *a, **kw: io.BytesIO(raw))
    at = AppTest.from_file(str(SOURCE_ROOT/'app/streamlit_demo.py'), default_timeout=20).run()
    assert not at.exception and not at.error
    element(at.button, 'Validate and upload').click().run()
    assert not at.exception and not at.error
    assert element(at.checkbox, 'Opt in to quantum cascade research mode').value is False
    assert any('validation passed' in item.value for item in at.success)
    element(at.button, 'Score dataset').click().run()
    identity = at.session_state['active_job']
    assert wait_job(request, identity)['mode'] == 'classical'
    at.sidebar.radio[0].set_value('Dashboard').run()
    assert not at.exception and not at.error
    assert {metric.label: metric.value for metric in at.metric} == {'Scored transactions': '2', 'Alerts': '1', 'Alert rate': '50.00%'}
    at.sidebar.radio[0].set_value('Transactions and review').run()
    element(at.selectbox, 'Decision filter').set_value('review').run()
    transaction = element(at.selectbox, 'Inspect transaction').value
    element(at.text_input, 'Search transaction or client ID').set_value(transaction).run()
    for action, verdict in [('Confirm alert','fraud'), ('Dismiss alert','legitimate'), ('Add a note','uncertain')]:
        element(at.selectbox, 'Review action').set_value(action)
        at.text_area[0].set_value('Synthetic workflow verification: ' + action)
        element(at.button, 'Save review').click().run()
        assert not at.exception and not at.error
        detail = request('/transactions/' + transaction)[1]
        assert detail['reviews'][-1]['verdict'] == verdict
        assert detail['reviews'][-1]['reviewer'] == 'alice'
        assert detail['reviews'][-1]['created'] > 0
        assert detail['uploaded_label'] == 1
    at.sidebar.radio[0].set_value('Export').run()
    element(at.button, 'Prepare report').click().run()
    report = json.loads(at.session_state['export_snapshot']['payload'])
    assert report['dataset']['sha256'] == hashlib.sha256(raw).hexdigest()
    assert report['dataset']['data_type'] == 'synthetic'
    assert len(report['transactions']) == 2
    assert sum(len(row['analyst_reviews']) for row in report['transactions']) == 3
    assert any(row['action'] == 'report_exported' for row in report['audit_log'])
    assert all(key not in json.dumps(report) for key in keys.values())
    for page in ('Model comparison', 'Circuit diagnostics'):
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception and not at.error


def test_owner_scoping_filters_empty_results_and_auth(http_backend):
    request, app, tmp, keys = http_backend
    raw = csv_bytes([[0]+[0]*28+[1,0]])
    dataset = request('/datasets?data_type=synthetic', raw, content_type='text/csv')[1]['dataset_id']
    job = request('/score/batch', {'dataset_id': dataset, 'model':'default'})[1]['job_id']
    wait_job(request, job)
    transaction = request('/jobs/'+job+'/transactions')[1]['transactions'][0]['transaction_id']
    paths = ['/datasets','/jobs','/jobs/'+job+'/summary','/jobs/'+job+'/transactions','/jobs/'+job+'/export','/transactions/'+transaction, '/research/results','/research/diagnostics']
    for path in paths:
        assert request(path, owner=None)[0] == 401
        assert request(path, owner='wrong')[0] == 401
    assert request('/datasets', owner='bob')[1]['datasets'] == []
    assert request('/jobs', owner='bob')[1]['jobs'] == []
    for path in paths[2:6]:
        assert request(path, owner='bob')[0] == 404
    assert request('/jobs/'+job+'/transactions?search=%27%20OR%201=1')[1]['total'] == 0
    assert request('/jobs/'+job+'/transactions?decision=review')[1]['total'] == 0
    assert request('/jobs/'+job+'/transactions?min_score=0.5&max_score=0.1')[0] == 422
    assert request('/score/batch', {'dataset_id':dataset,'model':'default','mode':'tune'})[0] == 422
    assert request('/score?mode=tune', {'Time':0,'Amount':1,'V':[0]*28})[0] == 422


def test_client_fails_closed_without_disclosing_keys(http_backend, monkeypatch):
    request, app, tmp, keys = http_backend
    monkeypatch.setenv('FRAUD_CASCADE_QML_API_URL', 'http://example.com')
    with pytest.raises(APIError):
        Client()
    monkeypatch.setenv('FRAUD_CASCADE_QML_API_URL', 'https://example.com/?key='+keys['alice'])
    with pytest.raises(APIError) as error:
        Client()
    assert keys['alice'] not in str(error.value)
    monkeypatch.delenv('FRAUD_CASCADE_QML_API_KEYS')
    at = AppTest.from_file(str(SOURCE_ROOT/'app/streamlit_demo.py')).run()
    assert at.error and not at.exception
    assert all(keys['alice'] not in row.value for row in at.error)


def test_saved_metrics_only_and_missing_results(http_backend, monkeypatch, tmp_path):
    request, app, tmp, keys = http_backend
    for record in request('/research/results')[1]['splits'].values():
        saved = json.loads((SOURCE_ROOT/record['source']).read_text())
        assert record['result'] == saved
        for row in comparison_rows(saved):
            metric = saved['model_metrics'][row['Model']]
            assert row['Accuracy'] == metric['accuracy']
            assert row['Always-legitimate accuracy'] == metric['do_nothing_accuracy']
            assert row['95% lower'] == metric['average_precision_ci95'][0]
    assert comparison_rows({'model_metrics':{'missing':{}}})[0]['PR-AUC (AP)'] is None
    assert 'incomplete' in quantum_finding({})
    from src.serve import views
    monkeypatch.setattr(views, 'SOURCE_ROOT', tmp_path)
    assert request('/research/results')[1] == {'splits':{}}
    assert request('/research/diagnostics')[1]['records'] == []


def test_classical_default_never_calls_quantum_and_uses_own_threshold(monkeypatch):
    import numpy as np
    from src.serve.registry import FrozenModel
    from src.serve.schemas import Transaction
    model = object.__new__(FrozenModel)
    model.version = 'synthetic-test'
    model.cfg = {'data': {'time_period_seconds':86400}}
    model.stage = {}
    model.cal = {'stage':None}
    model.settings = {'quantum_cascade': {'low':0,'high':1,'thresholds':{'cost':.9}}, 'stage1_thresholds':{'cost':.4}, 'deployment_threshold_strategy':'cost'}
    monkeypatch.setattr('src.serve.registry._score', lambda *a: np.array([.5]))
    monkeypatch.setattr('src.serve.registry.probability', lambda *a: np.array([.5]))
    model.quantum_probability = lambda *a: pytest.fail('Classical request invoked quantum')
    value, events = model.score(Transaction(Time=0, Amount=1, V=[0]*28))
    assert value['decision'] == 'review' and value['stage_used'] == 'classical' and not events


def test_explicit_quantum_mode_is_passed_and_persisted(http_backend, monkeypatch):
    request, app, tmp, keys = http_backend
    modes = []
    class ModeFixture(FakeModel):
        def score(self, transaction, mode='classical'):
            modes.append(mode)
            return super().score(transaction, mode)
    monkeypatch.setattr(app.state.registry, 'get', lambda _: ModeFixture())
    request('/score?mode=quantum', {'Time':0,'Amount':1,'V':[0]*28})
    raw = csv_bytes([[0]+[0]*28+[1,0]])
    dataset = request('/datasets?data_type=synthetic', raw, content_type='text/csv')[1]['dataset_id']
    job = request('/score/batch', {'dataset_id':dataset,'model':'default','mode':'quantum'})[1]['job_id']
    assert wait_job(request, job)['mode'] == 'quantum'
    assert modes == ['quantum', 'quantum']
    assert request('/jobs/'+job+'/export')[1]['transactions'][0]['mode'] == 'quantum'
    with app.state.store.connect() as db:
        assert {row['mode'] for row in db.execute('SELECT mode FROM scores')} == {'quantum'}


def test_legacy_database_migration_preserves_quantum_mode(tmp_path):
    from src.serve.store import SCHEMA, Store
    import sqlite3
    from contextlib import closing
    path = tmp_path/'legacy.db'
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO datasets VALUES('data','alice','synthetic','fixture',0,0,0,0,0)")
        db.execute("INSERT INTO jobs(id,owner,dataset_id,model,model_version,status,created) VALUES('job','alice','data','default','fixture','queued',0)")
        db.commit()
    store = Store(path)
    assert store.owned('jobs', 'job', 'alice')['mode'] == 'quantum'
    new = store.enqueue('alice','data','default','fixture')
    assert store.owned('jobs', new, 'alice')['mode'] == 'classical'
