"""Owner-scoped frontend queries. Research views read saved aggregates only."""
import json
import time

from fastapi import Depends, HTTPException, Query, Request

from src.common import SOURCE_ROOT, sha256


def saved_record(path):
    return {'source': path.relative_to(SOURCE_ROOT).as_posix(),
            'sha256': sha256(path), 'result': json.loads(path.read_text(encoding='utf-8-sig'))}


def register_views(app, authenticated):
    def owned_job(store, identity, owner):
        job = store.owned('jobs', identity, owner)
        if job is None:
            raise HTTPException(404, 'Job not found')
        return job

    @app.get('/datasets')
    def datasets(request: Request, owner=Depends(authenticated)):
        with request.app.state.store.connect() as db:
            rows = db.execute('SELECT * FROM datasets WHERE owner=? ORDER BY created DESC', (owner,))
            return {'datasets': [dict(row) for row in rows]}

    @app.get('/jobs')
    def jobs(request: Request, owner=Depends(authenticated)):
        with request.app.state.store.connect() as db:
            rows = db.execute('SELECT id,dataset_id,model,model_version,mode,status,processed,error,created FROM jobs WHERE owner=? ORDER BY created DESC', (owner,))
            return {'jobs': [dict(row) for row in rows]}

    @app.get('/jobs/{job_id}/summary')
    def summary(job_id: str, request: Request, owner=Depends(authenticated)):
        store = request.app.state.store
        job = owned_job(store, job_id, owner)
        dataset = store.owned('datasets', job['dataset_id'], owner)
        with store.connect() as db:
            # One read snapshot keeps counts and histogram consistent during active jobs.
            db.execute('BEGIN')
            total, alerts = db.execute("SELECT COUNT(*),COALESCE(SUM(decision='review'),0) FROM scores WHERE job_id=? AND owner=?", (job_id, owner)).fetchone()
            bins = db.execute('SELECT MIN(CAST(score*10 AS INTEGER),9) AS bin,COUNT(*) AS count FROM scores WHERE job_id=? AND owner=? GROUP BY bin', (job_id, owner)).fetchall()
        histogram = {row['bin']: row['count'] for row in bins}
        return {'scored': total, 'alerts': alerts, 'alert_rate': alerts/total if total else None,
                'data_type': dataset['data_type'], 'dataset_sha256': dataset['sha256'],
                'histogram': [{'lower': i/10, 'upper': (i+1)/10, 'count': histogram.get(i, 0)} for i in range(10)]}

    @app.get('/jobs/{job_id}/transactions')
    def transactions(job_id: str, request: Request, search: str = Query(default='', max_length=128),
                     decision: str = Query(default='all', pattern='^(all|review|legitimate)$'),
                     min_score: float = Query(default=0, ge=0, le=1),
                     max_score: float = Query(default=1, ge=0, le=1),
                     offset: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=1000),
                     owner=Depends(authenticated)):
        store = request.app.state.store
        owned_job(store, job_id, owner)
        if min_score > max_score:
            raise HTTPException(422, 'Minimum score exceeds maximum score')
        where = "s.job_id=? AND s.owner=? AND s.score BETWEEN ? AND ? AND (?='all' OR s.decision=?) AND (instr(t.id,?)>0 OR instr(COALESCE(t.client_id,''),?)>0)"
        args = (job_id, owner, min_score, max_score, decision, decision, search, search)
        with store.connect() as db:
            db.execute('BEGIN')
            total = db.execute('SELECT COUNT(*) FROM scores s JOIN transactions t ON t.id=s.transaction_id WHERE '+where, args).fetchone()[0]
            rows = db.execute('SELECT t.id AS transaction_id,t.client_id,t.row_number,s.score,s.decision,s.stage_used,s.model_version,s.latency_ms,s.created FROM scores s JOIN transactions t ON t.id=s.transaction_id WHERE '+where+' ORDER BY s.score DESC,t.row_number LIMIT ? OFFSET ?', (*args, limit, offset))
            return {'total': total, 'transactions': [dict(row) for row in rows]}

    @app.get('/transactions/{transaction_id}')
    def detail(transaction_id: str, request: Request, owner=Depends(authenticated)):
        store = request.app.state.store
        transaction = store.owned('transactions', transaction_id, owner)
        if transaction is None:
            raise HTTPException(404, 'Transaction not found')
        transaction['features'] = json.loads(transaction['features'])
        transaction['uploaded_label'] = transaction.pop('label')
        transaction.pop('owner')
        with store.connect() as db:
            transaction['scores'] = [dict(row) for row in db.execute('SELECT job_id,mode,score,decision,stage_used,model_version,latency_ms,created FROM scores WHERE transaction_id=? AND owner=? ORDER BY id', (transaction_id, owner))]
            transaction['reviews'] = [dict(row) for row in db.execute('SELECT id,owner AS reviewer,verdict,note,created FROM reviews WHERE transaction_id=? AND owner=? ORDER BY id', (transaction_id, owner))]
        return transaction

    @app.get('/jobs/{job_id}/export')
    def export(job_id: str, request: Request, owner=Depends(authenticated)):
        store = request.app.state.store
        owned_job(store, job_id, owner)
        with store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            # Take a consistent snapshot, including reviews and provenance, even mid-job.
            job = dict(db.execute('SELECT * FROM jobs WHERE id=? AND owner=?', (job_id, owner)).fetchone())
            for key in ('owner', 'token', 'lease'):
                job.pop(key)
            dataset = dict(db.execute('SELECT * FROM datasets WHERE id=? AND owner=?', (job['dataset_id'], owner)).fetchone())
            dataset.pop('owner')
            rows = [dict(row) for row in db.execute('SELECT t.id AS transaction_id,t.client_id,t.row_number,t.features,s.score,s.decision,s.stage_used,s.model_version,s.latency_ms,s.mode,s.created AS scored_at FROM scores s JOIN transactions t ON s.transaction_id=t.id WHERE s.job_id=? AND s.owner=? ORDER BY t.row_number', (job_id, owner))]
            for row in rows:
                row['features'] = json.loads(row['features'])
                row['analyst_reviews'] = []
            index = {row['transaction_id']: row for row in rows}
            for review in db.execute('SELECT r.id,r.transaction_id,r.owner AS reviewer,r.verdict,r.note,r.created FROM reviews r JOIN scores s ON r.transaction_id=s.transaction_id WHERE s.job_id=? AND r.owner=? ORDER BY r.id', (job_id, owner)):
                index[review['transaction_id']]['analyst_reviews'].append(dict(review))
            store.audit(db, owner, 'report_exported', job_id, {'scored_rows': len(rows)})
            events = [dict(row) for row in db.execute('SELECT id,action,entity,detail,created FROM audit_log WHERE owner=? AND (entity IN (?,?,?) OR entity IN (SELECT transaction_id FROM scores WHERE job_id=?)) ORDER BY id', (owner, job_id, dataset['id'], '', job_id))]
        return {'schema_version': '1', 'generated_at': time.time(), 'reviewer': owner,
                'notice': 'Research prototype; not validated for operational use',
                'review_semantics': 'Analyst opinions, not confirmed-outcome labels',
                'job': job, 'dataset': dataset, 'transactions': rows, 'audit_log': events}

    @app.get('/research/results')
    def results(owner=Depends(authenticated)):
        root = SOURCE_ROOT/'runs/ulb-20261212-resumable'
        records = {}
        for split in ('stratified', 'time_ordered'):
            path = root/split/'reports/results.json'
            if path.is_file():
                records[split] = saved_record(path)
        return {'splits': records}

    @app.get('/research/diagnostics')
    def diagnostics(owner=Depends(authenticated)):
        # No circuit execution, test-score loading or recomputation here.
        records = []
        for name in ('circuit_stats.json', 'scaling.json'):
            path = SOURCE_ROOT/'reports'/name
            if path.is_file():
                records.append(saved_record(path))
        return {'data_type': 'synthetic', 'scope': 'Historical synthetic development diagnostics; not ULB benchmark diagnostics', 'records': records}
