"""SQLite state with atomic score/progress commits and restart-safe job leases."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

SCHEMA = '''
CREATE TABLE IF NOT EXISTS datasets(id TEXT PRIMARY KEY, owner TEXT NOT NULL, data_type TEXT NOT NULL, sha256 TEXT NOT NULL, rows INTEGER NOT NULL, duplicates INTEGER NOT NULL, feature_duplicates INTEGER NOT NULL, label_conflicts INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS transactions(id TEXT PRIMARY KEY, owner TEXT NOT NULL, dataset_id TEXT REFERENCES datasets(id), row_number INTEGER, client_id TEXT, features TEXT NOT NULL, label INTEGER, UNIQUE(dataset_id,row_number));
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, owner TEXT NOT NULL, dataset_id TEXT NOT NULL REFERENCES datasets(id), model TEXT NOT NULL, model_version TEXT NOT NULL, status TEXT NOT NULL, processed INTEGER NOT NULL DEFAULT 0, lease REAL NOT NULL DEFAULT 0, token TEXT, error TEXT, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS scores(id INTEGER PRIMARY KEY, owner TEXT NOT NULL, transaction_id TEXT NOT NULL REFERENCES transactions(id), job_id TEXT NOT NULL, model_version TEXT NOT NULL, score REAL NOT NULL, decision TEXT NOT NULL, stage_used TEXT NOT NULL, latency_ms REAL NOT NULL, created REAL NOT NULL, UNIQUE(job_id,transaction_id));
CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, owner TEXT NOT NULL, transaction_id TEXT NOT NULL REFERENCES transactions(id), verdict TEXT NOT NULL, note TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, owner TEXT NOT NULL, action TEXT NOT NULL, entity TEXT, detail TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS batch_keys(
 owner TEXT NOT NULL, key TEXT NOT NULL, job_id TEXT NOT NULL REFERENCES jobs(id),
 PRIMARY KEY(owner,key));
CREATE INDEX IF NOT EXISTS review_history ON reviews(owner,transaction_id,id);
CREATE INDEX IF NOT EXISTS transaction_dataset ON transactions(dataset_id,row_number);
CREATE INDEX IF NOT EXISTS alert_history ON scores(owner,decision,transaction_id,created);
CREATE INDEX IF NOT EXISTS score_job ON scores(job_id,id);
CREATE INDEX IF NOT EXISTS audit_created ON audit_log(created);
CREATE TABLE IF NOT EXISTS audit_cursor(id INTEGER PRIMARY KEY);
CREATE INDEX IF NOT EXISTS audit_owner ON audit_log(owner,id);
'''


# Old verdicts imply resolution. Legacy notes leave the preceding state intact.
CASE_STATUS = """COALESCE((
    SELECT COALESCE(r.status,'resolved') FROM reviews r
    WHERE r.owner=t.owner AND r.transaction_id=t.id
      AND (r.status IS NOT NULL OR r.verdict!='uncertain')
    ORDER BY r.id DESC LIMIT 1
),'open')"""


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA)
            if 'mode' not in {r['name'] for r in db.execute('PRAGMA table_info(jobs)')}:
                db.execute("ALTER TABLE jobs ADD COLUMN mode TEXT NOT NULL DEFAULT 'quantum'")
            if 'mode' not in {r['name'] for r in db.execute('PRAGMA table_info(scores)')}:
                db.execute("ALTER TABLE scores ADD COLUMN mode TEXT NOT NULL DEFAULT 'quantum'")
            if 'status' not in {r['name'] for r in db.execute('PRAGMA table_info(reviews)')}:
                db.execute("ALTER TABLE reviews ADD COLUMN status TEXT")
            db.execute('PRAGMA user_version=3')

    def check_ready(self):
        # Never recreate a missing database during a probe or wait behind long writes.
        uploads = self.path.parent / "uploads"
        if not os.access(self.path.parent, os.W_OK | os.X_OK) or (
            uploads.exists() and (not uploads.is_dir() or not os.access(uploads, os.W_OK | os.X_OK))
        ):
            raise OSError("Storage unavailable")
        db = sqlite3.connect(self.path.resolve().as_uri() + "?mode=rw", uri=True, timeout=1)
        try:
            db.execute("BEGIN IMMEDIATE")
            for table in ("jobs", "scores", "datasets", "transactions", "reviews", "audit_log"):
                db.execute(f"SELECT id FROM {table} LIMIT 0")  # Only internal SQL fragments, values bound separately.  # nosec B608
        finally:
            db.close()

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def audit(self, db, owner, action, entity='', detail=None):
        # Preserve /audit?after= cursors even when retention empties the log.
        db.execute("""INSERT INTO audit_log(id,owner,action,entity,detail,created)
                      VALUES(max(coalesce((SELECT max(id) FROM audit_log),0),
                                 coalesce((SELECT max(id) FROM audit_cursor),0))+1,?,?,?,?,?)""",
                   (owner,action,entity,json.dumps(detail or {}),time.time()))

    def prune_audit(self, cutoff):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO audit_cursor SELECT id FROM audit_log ORDER BY id DESC LIMIT 1")
            db.execute("DELETE FROM audit_cursor WHERE id < (SELECT max(id) FROM audit_cursor)")
            db.execute("DELETE FROM audit_log WHERE created < ?", (cutoff,))

    def delete_dataset(self, owner, dataset):
        params = (owner, dataset)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM datasets WHERE owner=? AND id=?", params).fetchone():
                raise KeyError
            if db.execute(
                "SELECT 1 FROM jobs WHERE owner=? AND dataset_id=? AND status IN ('queued','running')",
                params,
            ).fetchone():
                raise ValueError("Cannot delete a dataset with queued or running jobs")
            db.execute("""DELETE FROM scores WHERE owner=? AND transaction_id IN
                          (SELECT id FROM transactions WHERE owner=? AND dataset_id=?)""",
                       (owner, *params))
            db.execute("""DELETE FROM reviews WHERE owner=? AND transaction_id IN
                          (SELECT id FROM transactions WHERE owner=? AND dataset_id=?)""",
                       (owner, *params))
            db.execute("DELETE FROM transactions WHERE owner=? AND dataset_id=?", params)
            db.execute("""DELETE FROM batch_keys WHERE owner=? AND job_id IN
                          (SELECT id FROM jobs WHERE owner=? AND dataset_id=?)""",
                       (owner, *params))
            db.execute("DELETE FROM jobs WHERE owner=? AND dataset_id=?", params)
            db.execute("DELETE FROM datasets WHERE owner=? AND id=?", params)
            self.audit(db, owner, "dataset_deleted", dataset)

    def event(self, owner, action, entity='', detail=None):
        with self.connect() as db:
            self.audit(db,owner,action,entity,detail)

    def owned(self, table, entity, owner):
        if table not in {'datasets','jobs','transactions'}:
            raise ValueError('Invalid table')
        with self.connect() as db:
            row = db.execute(f'SELECT * FROM {table} WHERE id=? AND owner=?',(entity,owner)).fetchone()  # Only internal SQL fragments, values bound separately.  # nosec B608
            return dict(row) if row else None

    @staticmethod
    def replay(db, owner, key, dataset, model, mode):
        row = db.execute(
            """SELECT j.* FROM batch_keys k JOIN jobs j ON j.id=k.job_id
               WHERE k.owner=? AND k.key=? AND j.owner=k.owner""", (owner, key)
        ).fetchone()
        if row and (row["dataset_id"], row["model"], row["mode"]) != (dataset, model, mode):
            raise ValueError("Idempotency key already used for another request")
        return row["id"] if row else None

    def enqueue(self, owner, dataset, model, version, mode='classical', key=None):
        job = uuid.uuid4().hex
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if key:
                existing = self.replay(db, owner, key, dataset, model, mode)
                if existing:
                    return existing
            if not db.execute('SELECT 1 FROM datasets WHERE id=? AND owner=?',(dataset,owner)).fetchone():
                raise KeyError('Dataset not found')
            db.execute('INSERT INTO jobs(id,owner,dataset_id,model,model_version,status,created,mode) VALUES(?,?,?,?,?,?,?,?)',
                       (job,owner,dataset,model,version,'queued',time.time(),mode))
            if key:
                db.execute("INSERT INTO batch_keys VALUES(?,?,?)", (owner, key, job))
            self.audit(db,owner,'job_queued',job)
        return job

    def review(self, owner, ids, body, job=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if job is not None and not db.execute(
                "SELECT 1 FROM jobs WHERE owner=? AND id=?", (owner, job)
            ).fetchone():
                raise KeyError
            now = time.time()
            reviews = []
            for identity in ids:
                if job is not None and not db.execute(
                    "SELECT 1 FROM scores WHERE owner=? AND job_id=? AND transaction_id=?",
                    (owner, job, identity),
                ).fetchone():
                    raise KeyError
                row = db.execute(
                    f"SELECT {CASE_STATUS} FROM transactions t WHERE t.owner=? AND t.id=?",  # Only internal SQL fragments, values bound separately.  # nosec B608
                    (owner, identity),
                ).fetchone()
                if not row:
                    raise KeyError
                status = body.status or ("resolved" if body.verdict != "uncertain" else row[0])
                cursor = db.execute(
                    """INSERT INTO reviews(owner,transaction_id,verdict,note,created,status)
                       VALUES(?,?,?,?,?,?)""",
                    (owner, identity, body.verdict, body.note, now, status),
                )
                self.audit(db, owner, "review_created", identity,
                           {"review_id": cursor.lastrowid, "status": status, "job": job})
                reviews.append(cursor.lastrowid)
            return reviews

    def claim(self):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT * FROM jobs WHERE status='queued' OR (status='running' AND lease<?) ORDER BY created LIMIT 1",(time.time(),)).fetchone()
            if not row:
                return None
            job = dict(row)
            job['token'] = uuid.uuid4().hex
            db.execute("UPDATE jobs SET status='running',token=?,lease=? WHERE id=?",(job['token'],time.time()+60,job['id']))
            self.audit(db,job['owner'],'job_claimed',job['id'],{'resumed_after':job['processed']})
            return job

    def next_row(self, job):
        with self.connect() as db:
            row = db.execute('SELECT * FROM transactions WHERE dataset_id=? AND row_number>? ORDER BY row_number LIMIT 1',
                             (job['dataset_id'],job['processed'])).fetchone()
            return dict(row) if row else None

    def save_score(self, db, owner, transaction, job, result, events, mode='classical'):
        db.execute('INSERT INTO scores(owner,transaction_id,job_id,model_version,score,decision,stage_used,latency_ms,created,mode) VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (owner,transaction,job,result['model_version'],result['score'],result['decision'],result['stage_used'],result['latency_ms'],time.time(),mode))
        self.audit(db,owner,'scored',transaction,{'model_version':result['model_version'],'job':job,'mode':mode})
        for event in events:
            self.audit(db,owner,'fallback',transaction,{'reason':event,'job':job,'mode':mode})

    def commit_row(self, job, row, result, events):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current = db.execute("SELECT token FROM jobs WHERE id=? AND status='running'",(job['id'],)).fetchone()
            if not current or current['token'] != job['token']:
                return False
            self.save_score(db,job['owner'],row['id'],job['id'],result,events,job['mode'])
            db.execute('UPDATE jobs SET processed=?,lease=? WHERE id=?',(row['row_number'],time.time()+60,job['id']))
        job['processed'] = row['row_number']
        return True

    def finish(self, job, status, error=None):
        with self.connect() as db:
            changed = db.execute('UPDATE jobs SET status=?,error=?,lease=0 WHERE id=? AND token=?',
                                 (status,error,job['id'],job['token'])).rowcount
            if changed:
                self.audit(db,job['owner'],'job_'+status,job['id'])

    def release(self, job):
        with self.connect() as db:
            db.execute("UPDATE jobs SET status='queued',lease=0 WHERE id=? AND token=?",(job['id'],job['token']))

    def single(self, owner, transaction, result, events, mode='classical'):
        identity = uuid.uuid4().hex
        payload = transaction.model_dump(exclude={'transaction_id'})
        with self.connect() as db:
            db.execute('INSERT INTO transactions(id,owner,client_id,features) VALUES(?,?,?,?)',
                       (identity,owner,transaction.transaction_id,json.dumps(payload)))
            self.save_score(db,owner,identity,'',result,events,mode)
        return {'transaction_id':identity, **result}
