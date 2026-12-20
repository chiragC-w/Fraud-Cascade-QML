"""Durable SQLite queue; restart resumes after last committed transaction."""
import json
import os
import threading
import time
from contextlib import nullcontext
from src.serve.runtime import Registries, report
from src.serve.schemas import Transaction


class Worker:
    def __init__(self, store, registry, metrics=None):
        self.metrics = metrics
        self.store, self.registry = store, registry
        try:
            days = int(os.getenv("FRAUD_CASCADE_QML_AUDIT_RETENTION_DAYS", "30"))
            self.retention = float(days * 86400) if days > 0 else 0
        except (ValueError, OverflowError):
            self.retention = 0
        self.next_prune = 0
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.loop,daemon=True,name='scoring-jobs')

    def prune_if_due(self):
        if self.retention and time.monotonic() >= self.next_prune:
            self.next_prune = time.monotonic() + 3600
            try:
                self.store.prune_audit(time.time() - self.retention)
            except Exception as exc:
                report("audit_prune_failed", exc)

    def process(self, job):
        lease = self.registry.borrow() if isinstance(self.registry, Registries) else nullcontext(self.registry)
        with lease as registry:
            self._process(job, registry)

    def _process(self, job, registry):
        try:
            model = registry.get(job['model'])
            if model.version != job['model_version']:
                raise ValueError('Queued model version changed')
            while not self.stop.is_set():
                self.prune_if_due()
                row = self.store.next_row(job)
                if row is None:
                    self.store.finish(job,'completed')
                    return
                result, events = model.score(Transaction(**json.loads(row['features'])), mode=job['mode'])
                if not self.store.commit_row(job,row,result,events):
                    return
                if self.metrics is not None:
                    self.metrics.scored(job['mode'], result['stage_used'])
            self.store.release(job)
        except Exception as exc:
            report("job_failed", exc, job_id=job["id"])
            self.store.finish(job,'failed','Scoring failed; inspect model configuration and integrity')

    def loop(self):
        while not self.stop.is_set():
            try:
                self.prune_if_due()
                job = self.store.claim()
                if job:
                    self.process(job)
                else:
                    self.stop.wait(.2)
            except Exception as exc:
                report("worker_failed", exc)
                self.stop.wait(1)

    def start(self):
        self.prune_if_due()
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=15)
