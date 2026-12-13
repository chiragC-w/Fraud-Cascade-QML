"""Durable SQLite queue; restart resumes after last committed transaction."""
import json
import threading
from src.serve.schemas import Transaction


class Worker:
    def __init__(self, store, registry):
        self.store, self.registry = store, registry
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.loop,daemon=True,name='scoring-jobs')

    def process(self, job):
        try:
            model = self.registry.get(job['model'])
            if model.version != job['model_version']:
                raise ValueError('Queued model version changed')
            while not self.stop.is_set():
                row = self.store.next_row(job)
                if row is None:
                    self.store.finish(job,'completed')
                    return
                result, events = model.score(Transaction(**json.loads(row['features'])), mode=job['mode'])
                if not self.store.commit_row(job,row,result,events):
                    return
            self.store.release(job)
        except Exception:
            self.store.finish(job,'failed','Scoring failed; inspect model configuration and integrity')

    def loop(self):
        while not self.stop.is_set():
            try:
                job = self.store.claim()
                if job:
                    self.process(job)
                else:
                    self.stop.wait(.2)
            except Exception:
                self.stop.wait(1)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=15)
