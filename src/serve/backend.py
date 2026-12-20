"""Authenticated API for uploaded historical transactions and durable scoring jobs."""
from contextlib import asynccontextmanager
import hashlib
import csv
import json
import os
from pathlib import Path
import secrets
import time
import threading
import uuid

from fastapi import FastAPI, Depends, Header, HTTPException, Query, Request
from src.serve.runtime import LIMITED_READS, configured_runs, initialize, install, report
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from src.local_config import require_single_worker, load_env

load_env()

from src.common import SOURCE_ROOT
from src.serve.schemas import Transaction, BatchRequest, Review, BulkReview
from src.serve.store import Store
from src.serve.registry import ModelRegistry
from src.serve.jobs import Worker
from src.serve.upload import ingest
from src.serve.explanations import attribution


def create_app():
    @asynccontextmanager
    async def lifespan(app):
        require_single_worker()
        keys = json.loads(os.environ.get('FRAUD_CASCADE_QML_API_KEYS','{}'))
        if not isinstance(keys,dict) or not keys or any(not isinstance(k,str) or not k or not isinstance(v,str) or len(v)<32 for k,v in keys.items()) or len(set(keys.values()))!=len(keys):
            raise RuntimeError('FRAUD_CASCADE_QML_API_KEYS must map distinct principals to distinct secrets of at least 32 characters')
        def build_registry():
            root = SOURCE_ROOT / "runs"
            choices = configured_runs(root)
            registry = ModelRegistry(root, choices)
            try:
                for name in choices:
                    registry.get(name)
            except Exception as exc:
                registry.close()
                raise RuntimeError(f"Unable to verify configured model {name!r} ({type(exc).__name__})") from None
            return registry

        storage = Path(os.environ.get('FRAUD_CASCADE_QML_STORAGE',SOURCE_ROOT/'service-data')).resolve()
        # Runtime state must never be placed inside source, data, reports or frozen run trees.
        if not storage.is_relative_to(SOURCE_ROOT/'service-data') and (storage == SOURCE_ROOT or storage.is_relative_to(SOURCE_ROOT)):
            raise RuntimeError('Use service-data or an external directory for backend storage')
        storage.mkdir(parents=True,exist_ok=True)
        app.state.storage = storage
        app.state.store = Store(storage/'backend.sqlite3')
        initialize(app, keys, build_registry)
        app.state.worker = Worker(app.state.store, app.state.models, app.state.metrics)
        app.state.worker.start()
        try:
            yield
        finally:
            app.state.worker.close()
            app.state.models.replace(None)

    app = FastAPI(title='Fraud-Cascade-QML historical scoring backend',lifespan=lifespan)

    @app.middleware('http')
    async def body_guard(request, call_next):
        if request.method=='POST' and request.url.path!='/datasets':
            length = request.headers.get('content-length')
            if length is None:
                return JSONResponse({'detail':'Content-Length required'},status_code=411)
            try:
                if int(length)<0 or int(length)>65536:
                    return JSONResponse({'detail':'Request too large'},status_code=413)
            except ValueError:
                return JSONResponse({'detail':'Invalid Content-Length'},status_code=400)
        return await call_next(request)

    install(app, persistent=True)

    def registry_for(request: Request):
        with request.app.state.models.borrow() as registry:
            yield registry

    def authenticated(request: Request, x_api_key: str | None = Header(default=None)):
        state = request.app.state
        principal = None
        provided = (x_api_key or "").encode()
        for owner, key in state.keys.items():
            if secrets.compare_digest(provided, key.encode()):
                principal = owner
        if principal is None:
            if state.quota.audit_failure(request.scope):
                state.store.event('', 'auth_rejected')
            raise HTTPException(401, 'Invalid or missing API key')
        if request.method == "GET" and request.scope["route"].path in LIMITED_READS:
            retry = state.quota.retry(request.scope, x_api_key)
            if retry:
                raise HTTPException(429, "Too many requests", headers={"Retry-After": str(retry)})
        return principal

    def model_for(registry, name):
        try:
            return registry.get(name)
        except KeyError:
            raise HTTPException(404,'Unknown model') from None
        except Exception as exc:
            report('model_unavailable', exc)
            raise HTTPException(503,'Model unavailable or integrity check failed') from None

    @app.get('/health')
    def health():
        return {'status':'ok'}

    @app.get('/models')
    def models(request: Request, owner=Depends(authenticated)):
        return {'models':list(request.app.state.registry.choices)}

    @app.post('/score')
    def score(transaction: Transaction, request: Request, model: str = Query(default='default'), mode: str = Query(default='classical',pattern='^(classical|quantum)$'), owner=Depends(authenticated), registry=Depends(registry_for)):
        scorer = model_for(registry,model)
        try:
            result, events = scorer.score(transaction, mode=mode)
        except Exception as exc:
            report('scoring_failed', exc)
            request.app.state.store.event(owner,'scoring_failed')
            raise HTTPException(503,'Scoring unavailable') from None
        saved = request.app.state.store.single(owner,transaction,result,events,mode)
        request.app.state.metrics.scored(mode, result['stage_used'])
        return saved

    explanation_slots = threading.BoundedSemaphore(2)

    @app.get("/transactions/{transaction_id}/explanation")
    def explanation(transaction_id: str, request: Request, job_id: str | None = None,
                    owner=Depends(authenticated), registry=Depends(registry_for)):
        store = request.app.state.store
        transaction = store.owned("transactions", transaction_id, owner)
        if transaction is None:
            raise HTTPException(404, "Transaction not found")
        with store.connect() as db:
            saved = db.execute(
                """SELECT job_id, model_version, score, stage_used FROM scores
                   WHERE transaction_id=? AND owner=? AND (? IS NULL OR job_id=?)
                   ORDER BY id DESC LIMIT 1""",
                (transaction_id, owner, job_id, job_id),
            ).fetchone()
        if saved is None:
            raise HTTPException(404, "Score not found")
        if not explanation_slots.acquire(blocking=False):
            raise HTTPException(429, "Explanation capacity reached")
        info = {"transaction_id": transaction_id, **dict(saved)}
        try:
            # Single scores store the manifest digest without a registry alias.
            for name in registry.choices:
                model = registry.get(name)
                if model.version == saved["model_version"]:
                    break
            else:
                raise ValueError("Missing frozen version")
            row = Transaction(**json.loads(transaction["features"]))
            result = attribution(model, row)
            if saved["stage_used"] != "quantum" and result["stage1"] != saved["score"]:
                raise ValueError("Stage 1 score mismatch")
            return {**info, **result, "available": True}
        except Exception as exc:
            report("explanation_unavailable", exc)
            return {**info, "available": False, "top_features": [],
                    "message": "Explanation unavailable for this model or score."}
        finally:
            explanation_slots.release()

    @app.post('/datasets', status_code=201)
    async def upload(request: Request, data_type: str = Query(...,pattern='^(real|synthetic)$'), owner=Depends(authenticated)):
        if request.headers.get('content-type','').split(';')[0].lower() not in {'text/csv','application/csv'}:
            raise HTTPException(415,'Use text/csv with the CSV as the request body')
        limit = 200*1024*1024
        identity = uuid.uuid4().hex
        folder = request.app.state.storage/'uploads'
        folder.mkdir(exist_ok=True)
        path = folder/(identity+'.csv')
        digest = hashlib.sha256()
        total = 0
        try:
            with path.open('xb') as stream:
                async for chunk in request.stream():
                    total += len(chunk)
                    if total>limit:
                        raise HTTPException(413,'CSV exceeds 200 MiB')
                    digest.update(chunk)
                    stream.write(chunk)
            result = await run_in_threadpool(ingest,path,request.app.state.store,owner,data_type,identity,digest.hexdigest())
        except HTTPException:
            request.app.state.store.event(owner,'upload_rejected')
            raise
        except (ValueError,csv.Error) as exc:
            request.app.state.store.event(owner,'upload_rejected')
            detail = 'Invalid CSV encoding or format' if isinstance(exc, (UnicodeError, csv.Error)) else str(exc)
            raise HTTPException(422, detail) from None
        finally:
            path.unlink(missing_ok=True)
        return result

    @app.delete('/datasets/{dataset_id}')
    def delete_dataset(dataset_id: str, request: Request, owner=Depends(authenticated)):
        try:
            request.app.state.store.delete_dataset(owner, dataset_id)
        except KeyError:
            raise HTTPException(404, 'Dataset not found') from None
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        return {"deleted": True}

    @app.get('/datasets/{dataset_id}')
    def dataset(dataset_id: str, request: Request, owner=Depends(authenticated)):
        row = request.app.state.store.owned('datasets',dataset_id,owner)
        if not row:
            raise HTTPException(404,'Dataset not found')
        with request.app.state.store.connect() as db:
            preview = db.execute('SELECT id,features,label FROM transactions WHERE dataset_id=? AND owner=? ORDER BY row_number LIMIT 5',(dataset_id,owner)).fetchall()
        row['preview'] = [{'transaction_id':item['id'],'features':json.loads(item['features']),'label':item['label']} for item in preview]
        row['provenance'] = 'uploader declaration; not independently verified'
        return row

    @app.post('/score/batch', status_code=202)
    def batch(body: BatchRequest, request: Request, owner=Depends(authenticated),
              registry=Depends(registry_for),
              idempotency_key: str | None = Header(None, min_length=1, max_length=128, pattern=r"^[!-~]+$")):
        store = request.app.state.store
        identity = None
        try:
            # Successful retries survive changes to the model registry.
            if idempotency_key:
                with store.connect() as db:
                    identity = store.replay(db, owner, idempotency_key, body.dataset_id, body.model, body.mode)
            if not identity:
                scorer = model_for(registry, body.model)
                identity = store.enqueue(owner, body.dataset_id, body.model, scorer.version,
                                         body.mode, idempotency_key)
        except KeyError:
            raise HTTPException(404,'Dataset not found') from None
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        saved = store.owned("jobs", identity, owner)
        if saved is None:
            raise HTTPException(404, "Job no longer exists")
        return {"job_id": identity, "status": saved["status"], "model_version": saved["model_version"]}

    @app.get('/jobs/{job_id}')
    def job(job_id: str, request: Request, owner=Depends(authenticated)):
        row = request.app.state.store.owned('jobs',job_id,owner)
        if not row:
            raise HTTPException(404,'Job not found')
        return {k:v for k,v in row.items() if k not in {'token','lease','owner'}}

    @app.get('/jobs/{job_id}/scores')
    def job_scores(job_id: str, request: Request, offset: int = Query(default=0,ge=0), limit: int = Query(default=100,ge=1,le=1000), owner=Depends(authenticated)):
        store = request.app.state.store
        if not store.owned('jobs',job_id,owner):
            raise HTTPException(404,'Job not found')
        with store.connect() as db:
            rows = db.execute('SELECT transaction_id,score,decision,stage_used,model_version,latency_ms FROM scores WHERE job_id=? AND owner=? ORDER BY id LIMIT ? OFFSET ?',
                              (job_id,owner,limit,offset)).fetchall()
        return {'scores':[dict(row) for row in rows]}

    @app.post('/transactions/{transaction_id}/reviews', status_code=201)
    def review(transaction_id: str, body: Review, request: Request, owner=Depends(authenticated)):
        try:
            ids = request.app.state.store.review(owner, [transaction_id], body)
        except KeyError:
            raise HTTPException(404, "Transaction not found") from None
        return {"review_id": ids[0]}

    @app.post("/jobs/{job_id}/bulk-reviews", status_code=201)
    def bulk_reviews(job_id: str, body: BulkReview, request: Request, owner=Depends(authenticated)):
        ids = body.transaction_ids
        if len(set(ids)) != len(ids):
            raise HTTPException(422, "Select each transaction once")
        if body.verdict == "uncertain" and not body.status and not body.note.strip():
            raise HTTPException(422, "Enter a note or select a status")
        try:
            reviews = request.app.state.store.review(owner, ids, body, job_id)
        except KeyError:
            raise HTTPException(404, "Job or scored transaction not found") from None
        return {"count": len(reviews), "review_ids": reviews}

    @app.get('/audit')
    def audit(request: Request, after: int = Query(default=0,ge=0), owner=Depends(authenticated)):
        with request.app.state.store.connect() as db:
            rows = db.execute('SELECT id,action,entity,detail,created FROM audit_log WHERE owner=? AND id>? ORDER BY id LIMIT 1000',(owner,after)).fetchall()
        return {'events':[dict(row) for row in rows]}
    from src.serve.views import register_views
    register_views(app, authenticated)
    return app
