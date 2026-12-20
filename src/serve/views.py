"""Owner-scoped frontend queries. Research views read saved aggregates only."""
import json
import time

from fastapi import Depends, HTTPException, Query, Request

from src.serve.store import CASE_STATUS
from src.serve.metrics import version_info
from src.common import SOURCE_ROOT, sha256


def saved_record(path):
    return {'source': path.relative_to(SOURCE_ROOT).as_posix(),
            'sha256': sha256(path), 'result': json.loads(path.read_text(encoding='utf-8-sig'))}


def register_views(app, authenticated):
    @app.get('/version')
    def version(request: Request, owner=Depends(authenticated)):
        with request.app.state.models.borrow() as registry:
            choices = registry.choices
            name = 'default' if 'default' in choices else next(iter(choices), None)
            return version_info(registry.get(name).version if name else None)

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
        with store.connect() as db:
            # Keep ownership and counts in the same snapshot during deletion or scoring.
            db.execute('BEGIN')
            dataset = db.execute(
                '''SELECT d.data_type,d.sha256 FROM datasets d JOIN jobs j
                   ON j.dataset_id=d.id AND j.owner=d.owner WHERE j.id=? AND j.owner=?''',
                (job_id, owner),
            ).fetchone()
            if dataset is None:
                raise HTTPException(404, 'Job not found')
            total, alerts = db.execute("SELECT COUNT(*),COALESCE(SUM(decision='review'),0) FROM scores WHERE job_id=? AND owner=?", (job_id, owner)).fetchone()
            bins = db.execute('SELECT MIN(CAST(score*10 AS INTEGER),9) AS bin,COUNT(*) AS count FROM scores WHERE job_id=? AND owner=? GROUP BY bin', (job_id, owner)).fetchall()
        histogram = {row['bin']: row['count'] for row in bins}
        return {'scored': total, 'alerts': alerts, 'alert_rate': alerts/total if total else None,
                'data_type': dataset['data_type'], 'dataset_sha256': dataset['sha256'],
                'histogram': [{'lower': i/10, 'upper': (i+1)/10, 'count': histogram.get(i, 0)} for i in range(10)]}

    @app.get("/reviews/summary")
    def review_summary(request: Request, owner=Depends(authenticated)):
        with request.app.state.store.connect() as db:
            db.execute("BEGIN")
            summary = db.execute(
                """WITH alerts AS (
                     SELECT transaction_id, min(created) AS started FROM scores
                     WHERE owner=? AND decision='review' GROUP BY transaction_id
                   ), activity AS (
                     SELECT a.transaction_id, a.started, min(r.created) AS first_review,
                            max(r.created) AS latest
                     FROM alerts a LEFT JOIN reviews r ON r.owner=?
                       AND r.transaction_id=a.transaction_id AND r.created>=a.started
                     GROUP BY a.transaction_id
                   )
                   SELECT count(*) FILTER (WHERE date(latest,'unixepoch')=date('now')) reviewed_today,
                          avg(first_review-started) avg_review_seconds FROM activity""",
                (owner, owner),
            ).fetchone()
            workload = db.execute(
                f"""SELECT {CASE_STATUS} AS status, count(*) AS cases FROM transactions t
                    WHERE t.owner=? AND t.id IN (
                      SELECT transaction_id FROM scores WHERE owner=? AND decision='review')
                    GROUP BY 1""", (owner, owner)  # Only internal SQL fragments, values bound separately.  # nosec B608
            )
            counts = {"open": 0, "escalated": 0, "resolved": 0}
            counts.update(dict(workload))
            trends = db.execute(
                """SELECT date(created,'unixepoch') day, count(*) scored,
                          avg(decision='review') alert_rate FROM scores WHERE owner=?
                   GROUP BY day ORDER BY day DESC LIMIT 7""", (owner,)
            )
            return {**dict(summary), "reviewer": owner, "workload": counts,
                    "trends": list(reversed([dict(r) for r in trends]))}

    @app.get('/jobs/{job_id}/transactions')
    def transactions(job_id: str, request: Request, search: str = Query(default='', max_length=128),
                     decision: str = Query(default='all', pattern='^(all|review|legitimate)$'),
                     band: str = Query("all", pattern="^(all|low|medium|high)$"),
                     route: str = Query("all", pattern="^(all|classical|quantum|fallback)$"),
                     status: str = Query("all", pattern="^(all|open|resolved|escalated)$"),
                     sort: str = Query("score", pattern="^(score|lowest|band|route|status)$"),
                     min_score: float = Query(default=0, ge=0, le=1),
                     max_score: float = Query(default=1, ge=0, le=1),
                     offset: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=1000),
                     owner=Depends(authenticated)):
        store = request.app.state.store
        owned_job(store, job_id, owner)
        if min_score > max_score:
            raise HTTPException(422, 'Minimum score exceeds maximum score')
        # Match desktop bands, which respect the frozen decision threshold.
        query = f"""SELECT t.id AS transaction_id,t.client_id,t.row_number,s.score,
                    s.decision,s.stage_used,s.model_version,s.latency_ms,s.created,
                    CASE WHEN s.decision='review' THEN 'high'
                         WHEN s.stage_used='classical' THEN 'low' ELSE 'medium' END AS band,
                    CASE WHEN s.stage_used LIKE '%fallback' THEN 'fallback'
                         ELSE s.stage_used END AS route, {CASE_STATUS} AS status
                    FROM scores s JOIN transactions t ON t.id=s.transaction_id AND t.owner=s.owner
                    WHERE s.job_id=? AND s.owner=? AND s.score BETWEEN ? AND ?
                    AND (instr(t.id,?)>0 OR instr(COALESCE(t.client_id,''),?)>0)"""  # Only internal SQL fragments, values bound separately.  # nosec B608
        args = [job_id, owner, min_score, max_score, search, search]
        filters = []
        for name, value in (("decision", decision), ("band", band), ("route", route), ("status", status)):
            if value != "all":
                filters.append(name + "=?")
                args.append(value)
        source = f" FROM ({query})"
        if filters:
            source += " WHERE " + " AND ".join(filters)
        order = {
            "score": "score DESC",
            "lowest": "score ASC",
            "band": "CASE band WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, score DESC",
            "route": "route, score DESC",
            "status": "CASE status WHEN 'escalated' THEN 0 WHEN 'open' THEN 1 ELSE 2 END, score DESC",
        }[sort]
        with store.connect() as db:
            db.execute("BEGIN")
            total = db.execute("SELECT COUNT(*)" + source, args).fetchone()[0]
            rows = db.execute("SELECT *" + source + f" ORDER BY {order},row_number LIMIT ? OFFSET ?",
                              (*args, limit, offset))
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
            db.execute("BEGIN")
            status = db.execute(
                f"SELECT {CASE_STATUS} FROM transactions t WHERE t.id=? AND t.owner=?",  # Only internal SQL fragments, values bound separately.  # nosec B608
                (transaction_id, owner),
            ).fetchone()
            if status is None:
                raise HTTPException(404, 'Transaction not found')
            transaction["status"] = status[0]
            transaction['scores'] = [dict(row) for row in db.execute('SELECT job_id,mode,score,decision,stage_used,model_version,latency_ms,created FROM scores WHERE transaction_id=? AND owner=? ORDER BY id', (transaction_id, owner))]
            transaction['reviews'] = [dict(row) for row in db.execute('SELECT id,owner AS reviewer,verdict,note,status,created FROM reviews WHERE transaction_id=? AND owner=? ORDER BY id', (transaction_id, owner))]
        return transaction

    @app.get('/jobs/{job_id}/export')
    def export(job_id: str, request: Request, owner=Depends(authenticated)):
        store = request.app.state.store
        with store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            # Take a consistent snapshot, including reviews and provenance, even mid-job.
            saved = db.execute('SELECT * FROM jobs WHERE id=? AND owner=?', (job_id, owner)).fetchone()
            if saved is None:
                raise HTTPException(404, 'Job not found')
            job = dict(saved)
            for key in ('owner', 'token', 'lease'):
                job.pop(key)
            dataset = dict(db.execute('SELECT * FROM datasets WHERE id=? AND owner=?', (job['dataset_id'], owner)).fetchone())
            dataset.pop('owner')
            rows = [dict(row) for row in db.execute(f'SELECT {CASE_STATUS} AS status,t.id AS transaction_id,t.client_id,t.row_number,t.features,s.score,s.decision,s.stage_used,s.model_version,s.latency_ms,s.mode,s.created AS scored_at FROM scores s JOIN transactions t ON s.transaction_id=t.id WHERE s.job_id=? AND s.owner=? ORDER BY t.row_number', (job_id, owner))]  # Only internal SQL fragments, values bound separately.  # nosec B608
            for row in rows:
                row['features'] = json.loads(row['features'])
                row['analyst_reviews'] = []
            index = {row['transaction_id']: row for row in rows}
            for review in db.execute('SELECT r.id,r.transaction_id,r.owner AS reviewer,r.verdict,r.note,r.status,r.created FROM reviews r JOIN scores s ON r.transaction_id=s.transaction_id WHERE s.job_id=? AND r.owner=? ORDER BY r.id', (job_id, owner)):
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
