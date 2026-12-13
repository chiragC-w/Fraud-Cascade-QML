"""Authenticated API for uploaded historical transactions and durable scoring jobs."""
from contextlib import asynccontextmanager
import hashlib
import csv
import json
import os
from pathlib import Path
import secrets
import time
import uuid

from fastapi import FastAPI, Depends, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from src.common import SOURCE_ROOT
from src.serve.schemas import Transaction, BatchRequest, Review
from src.serve.store import Store
from src.serve.registry import ModelRegistry
from src.serve.jobs import Worker
from src.serve.upload import ingest


def create_app():
    @asynccontextmanager
    async def lifespan(app):
        keys = json.loads(os.environ.get('CODERED_API_KEYS','{}'))
        if not isinstance(keys,dict) or not keys or any(not isinstance(k,str) or not k or not isinstance(v,str) or len(v)<32 for k,v in keys.items()) or len(set(keys.values()))!=len(keys):
            raise RuntimeError('CODERED_API_KEYS must map distinct principals to distinct secrets of at least 32 characters')
        choices = json.loads(os.environ.get('CODERED_MODEL_RUNS','{}'))
        # Existing chosen-run CLI supplies CODERED_RUN_ROOT; keep it read-only.
        if not choices and os.environ.get('CODERED_RUN_ROOT'):
            chosen = Path(os.environ['CODERED_RUN_ROOT']).resolve()
            choices = {'default':chosen.relative_to(SOURCE_ROOT/'runs').as_posix()}
        if not isinstance(choices,dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in choices.items()):
            raise RuntimeError('Invalid model registry configuration')
        storage = Path(os.environ.get('CODERED_STORAGE',SOURCE_ROOT/'service-data')).resolve()
        # Runtime state must never be placed inside source, data, reports or frozen run trees.
        if not storage.is_relative_to(SOURCE_ROOT/'service-data') and (storage == SOURCE_ROOT or storage.is_relative_to(SOURCE_ROOT)):
            raise RuntimeError('Use service-data or an external directory for backend storage')
        storage.mkdir(parents=True,exist_ok=True)
        app.state.keys = keys
        app.state.storage = storage
        app.state.store = Store(storage/'backend.sqlite3')
        app.state.registry = ModelRegistry(SOURCE_ROOT/'runs', choices)
        app.state.worker = Worker(app.state.store,app.state.registry)
        app.state.worker.start()
        try:
            yield
        finally:
            app.state.worker.close()
            app.state.registry.close()

    app = FastAPI(title='CodeRed historical scoring backend',lifespan=lifespan)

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

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        return JSONResponse({'detail':[{'loc':e['loc'],'type':e['type'],'msg':'Invalid input'} for e in exc.errors()]},status_code=422)

    def authenticated(request: Request, x_api_key: str | None = Header(default=None)):
        keys = request.app.state.keys
        if x_api_key:
            for owner, key in keys.items():
                if secrets.compare_digest(x_api_key.encode(),key.encode()):
                    return owner
        request.app.state.store.event('', 'auth_rejected')
        raise HTTPException(401,'Invalid or missing API key')

    def model_for(request, name):
        try:
            return request.app.state.registry.get(name)
        except KeyError:
            raise HTTPException(404,'Unknown model') from None
        except Exception:
            raise HTTPException(503,'Model unavailable or integrity check failed') from None

    @app.get('/health')
    def health():
        return {'status':'ok'}

    @app.get('/models')
    def models(request: Request, owner=Depends(authenticated)):
        return {'models':list(request.app.state.registry.choices)}

    @app.post('/score')
    def score(transaction: Transaction, request: Request, model: str = Query(default='default'), mode: str = Query(default='classical',pattern='^(classical|quantum)$'), owner=Depends(authenticated)):
        scorer = model_for(request,model)
        try:
            result, events = scorer.score(transaction, mode=mode)
        except Exception:
            request.app.state.store.event(owner,'scoring_failed')
            raise HTTPException(503,'Scoring unavailable') from None
        return request.app.state.store.single(owner,transaction,result,events,mode)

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
            path.unlink(missing_ok=True)
            request.app.state.store.event(owner,'upload_rejected')
            raise
        except (ValueError,UnicodeError,csv.Error) as exc:
            path.unlink(missing_ok=True)
            request.app.state.store.event(owner,'upload_rejected')
            raise HTTPException(422,str(exc)) from None
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return result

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
    def batch(body: BatchRequest, request: Request, owner=Depends(authenticated)):
        scorer = model_for(request,body.model)
        try:
            identity = request.app.state.store.enqueue(owner,body.dataset_id,body.model,scorer.version,body.mode)
        except KeyError:
            raise HTTPException(404,'Dataset not found') from None
        return {'job_id':identity,'status':'queued','model_version':scorer.version}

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
        store = request.app.state.store
        if not store.owned('transactions',transaction_id,owner):
            raise HTTPException(404,'Transaction not found')
        with store.connect() as db:
            cursor = db.execute('INSERT INTO reviews(owner,transaction_id,verdict,note,created) VALUES(?,?,?,?,?)',
                                (owner,transaction_id,body.verdict,body.note,time.time()))
            store.audit(db,owner,'review_created',transaction_id,{'review_id':cursor.lastrowid})
            return {'review_id':cursor.lastrowid}

    @app.get('/audit')
    def audit(request: Request, after: int = Query(default=0,ge=0), owner=Depends(authenticated)):
        with request.app.state.store.connect() as db:
            rows = db.execute('SELECT id,action,entity,detail,created FROM audit_log WHERE owner=? AND id>? ORDER BY id LIMIT 1000',(owner,after)).fetchall()
        return {'events':[dict(row) for row in rows]}
    from src.serve.views import register_views
    register_views(app, authenticated)
    return app
