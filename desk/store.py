"""Local analyst workspace. Each mutation and its audit trail share a transaction."""

import json
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import manual

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
 id TEXT PRIMARY KEY, workspace TEXT, kind TEXT, state TEXT, done INTEGER, total INTEGER,
 started REAL, updated REAL, info TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS cases (
 id INTEGER PRIMARY KEY, workspace TEXT, job TEXT, pos INTEGER, source TEXT, payload TEXT,
 result TEXT, score REAL, route TEXT, band TEXT, status TEXT, assignee TEXT, created REAL,
 updated REAL, mode TEXT, effects TEXT, UNIQUE(job,pos));
CREATE TABLE IF NOT EXISTS history (
 id INTEGER PRIMARY KEY, case_id INTEGER, at REAL, actor TEXT, handled_by TEXT,
 mode TEXT, action TEXT, note TEXT, request TEXT, UNIQUE(case_id,request));
CREATE TABLE IF NOT EXISTS mutations (request TEXT PRIMARY KEY, body TEXT);
CREATE TABLE IF NOT EXISTS submissions (
 workspace TEXT, request TEXT, case_id INTEGER, PRIMARY KEY(workspace,request));
CREATE INDEX IF NOT EXISTS priority ON cases(workspace,score DESC);
"""
ACTIONS = (
    "open",
    "escalated",
    "confirmed_fraud",
    "dismissed",
    "resolved",
    "assign",
    "note",
)
STAFF = ("clear", "hold", "supervisor")


def stamp(value):
    return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def decode(row):
    item = dict(row)
    for name in ("result", "payload", "effects", "info"):
        if item.get(name):
            item[name] = json.loads(item[name])
    item["when"] = stamp(item.get("at", item.get("created", item.get("started"))))
    if "updated" in item:
        item["updated_when"] = stamp(item["updated"])
    return item


class ExplanationCache:
    """A separate table in the desktop database. Never hold a lock during inference."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS explanation_cache (
                   model_version TEXT NOT NULL, transaction_hash TEXT NOT NULL,
                   stage1 REAL NOT NULL, effects TEXT NOT NULL,
                   PRIMARY KEY (model_version, transaction_hash)) WITHOUT ROWID"""
            )

    def connection(self):
        # Optional work should not wait behind long workspace writes.
        return closing(sqlite3.connect(self.path, timeout=0.1, isolation_level=None))

    def get(self, version, digest):
        with self.connection() as db:
            return db.execute(
                """SELECT stage1, effects FROM explanation_cache
                   WHERE model_version=? AND transaction_hash=?""",
                (version, digest),
            ).fetchone()

    def put(self, version, digest, result):
        effects = json.dumps(result["effects"], allow_nan=False, separators=(",", ":"))
        with self.connection() as db:
            db.execute(
                """INSERT OR REPLACE INTO explanation_cache
                   (model_version, transaction_hash, stage1, effects) VALUES (?,?,?,?)""",
                (version, digest, result["stage1"], effects),
            )


class Store:
    def __init__(self, path: Path, workspace: str):
        self.path, self.workspace = path, workspace
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def db(self, write=False):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def create(
        self,
        payload,
        result,
        source,
        mode,
        job=None,
        pos=None,
        effects=None,
        submission=None,
    ):
        now = time.time()
        score = result.get("score")
        band = result.get("tier") or (
            "High"
            if result["decision"] == "review"
            else "Moderate"
            if result["stage_used"] != "classical"
            else "Low"
        )
        with self.db(True) as db:
            if submission:
                previous = db.execute(
                    "SELECT case_id FROM submissions WHERE workspace=? AND request=?",
                    (self.workspace, submission),
                ).fetchone()
                if previous:
                    return previous[0]
            cursor = db.execute(
                """INSERT INTO cases VALUES(NULL,?,?,?,?,?,?,?,?,?,'open','',?,?,?,?)""",
                (
                    self.workspace,
                    job,
                    pos,
                    source,
                    json.dumps(payload),
                    json.dumps(result),
                    score,
                    result.get("stage_used", "manual"),
                    band,
                    now,
                    now,
                    mode,
                    json.dumps(effects),
                ),
            )
            cid = cursor.lastrowid
            if submission:
                db.execute(
                    "INSERT INTO submissions VALUES(?,?,?)",
                    (self.workspace, submission, cid),
                )
            db.execute(
                "INSERT INTO history VALUES(NULL,?,?,?,?,?,?,?,?)",
                (
                    cid,
                    now,
                    "system",
                    "system",
                    mode,
                    "created",
                    source,
                    uuid.uuid4().hex,
                ),
            )
            if job:
                db.execute(
                    "UPDATE jobs SET done=?,updated=? WHERE id=? AND workspace=?",
                    (pos, now, job, self.workspace),
                )
            return cid

    def case(self, cid):
        with self.db() as db:
            row = db.execute(
                "SELECT * FROM cases WHERE workspace=? AND id=?", (self.workspace, cid)
            ).fetchone()
            if not row:
                raise ValueError("Case unavailable in this run.")
            case = decode(row)
            case["history"] = [
                decode(x)
                for x in db.execute(
                    "SELECT * FROM history WHERE case_id=? ORDER BY id DESC", (cid,)
                )
            ]
            return case

    def cache(self, cid, effects):
        with self.db(True) as db:
            db.execute(
                "UPDATE cases SET effects=? WHERE id=? AND workspace=?",
                (json.dumps(effects), cid, self.workspace),
            )

    def queue(self, filters, limit=100, offset=0, *, pending_staff=False):
        clause, args = "workspace=?", [self.workspace]
        if pending_staff:
            # A staff clearance still awaits formal analyst review.
            clause += """ AND COALESCE((SELECT action FROM history
                         WHERE case_id=cases.id AND action IN ('clear','open')
                         ORDER BY id DESC LIMIT 1),'open') != 'clear'"""
        for key in ("band", "route", "status", "assignee", "job", "mode"):
            if key == "route" and filters.get(key) == "fallback":
                clause += " AND route LIKE '%fallback'"
            elif key == "status" and filters.get(key) == "resolved":
                clause += " AND status IN ('confirmed_fraud','dismissed','resolved')"
            elif filters.get(key):
                clause += f" AND {key}=?"
                args.append(filters[key])
        for field, op in (("min_score", ">="), ("max_score", "<=")):
            if filters.get(field) not in (None, ""):
                clause += f" AND score {op} ?"
                args.append(float(filters[field]))
        order = {
            "route": "route,score DESC",
            "status": "CASE status WHEN 'escalated' THEN 0 WHEN 'open' THEN 1 ELSE 2 END,status,score DESC",
            "lowest": "score IS NULL,score ASC,created DESC",
            "updated": "updated DESC",
            "oldest": "created",
            "recent": "created DESC",
            "urgent": "CASE band WHEN 'High' THEN 0 WHEN 'Moderate' THEN 1 ELSE 2 END,score DESC",
        }.get(filters.get("sort"), "score DESC,created DESC")
        with self.db() as db:
            return [
                decode(x)
                for x in db.execute(
                    f"SELECT * FROM cases WHERE {clause} ORDER BY {order},id LIMIT ? OFFSET ?",  # Only internal SQL fragments, values bound separately.  # nosec B608
                    (*args, limit, offset),
                )
            ]

    def has_score(self) -> bool:
        with self.db() as db:
            return (
                db.execute(
                    "SELECT 1 FROM cases WHERE workspace=? AND score IS NOT NULL LIMIT 1",
                    (self.workspace,),
                ).fetchone()
                is not None
            )

    def metrics(self):
        with self.db() as db:
            db.execute("BEGIN")
            activity = db.execute(
                """WITH reviewed AS (
                     SELECT cases.id, cases.created, min(at) first_review, max(at) latest
                     FROM cases JOIN history ON case_id=cases.id
                     WHERE workspace=? AND json_extract(result,'$.decision')='review'
                       AND action IN ('confirmed_fraud','dismissed','resolved','note',
                                      'escalated','open','hold','supervisor','clear')
                     GROUP BY cases.id
                   )
                   SELECT count(*) FILTER (WHERE date(latest,'unixepoch')=date('now')) reviewed_today,
                          avg(first_review-created) avg_review_seconds FROM reviewed""",
                (self.workspace,),
            ).fetchone()
            workload = db.execute(
                """SELECT assignee, count(*) pending, sum(status='escalated') escalated
                   FROM cases WHERE workspace=? AND status IN ('open','escalated')
                   GROUP BY assignee ORDER BY pending DESC, assignee""",
                (self.workspace,),
            ).fetchall()
            rates = db.execute(
                """SELECT date(created,'unixepoch') day, count(*) scored,
                          100.0*avg(json_extract(result,'$.decision')='review') pct
                   FROM cases WHERE workspace=? AND score IS NOT NULL
                   GROUP BY day ORDER BY day DESC LIMIT 7""",
                (self.workspace,),
            ).fetchall()
            row = db.execute(
                """SELECT count(*) volume, count(score) scored,
                sum(CASE WHEN json_extract(result,'$.decision')='review' THEN 1 ELSE 0 END) alerts,
                sum(status='confirmed_fraud') confirmed, sum(status IN ('confirmed_fraud','dismissed','resolved')) closed,
                avg(CASE WHEN status IN ('confirmed_fraud','dismissed','resolved') THEN
                (SELECT max(at) FROM history WHERE case_id=cases.id AND action IN
                ('confirmed_fraud','dismissed','resolved')) - created END) seconds
                FROM cases WHERE workspace=?""",
                (self.workspace,),
            ).fetchone()
            trends = db.execute(
                """SELECT date(at,'unixepoch') day,count(*) actions FROM history
                JOIN cases ON cases.id=case_id WHERE workspace=? AND actor!='system'
                GROUP BY day ORDER BY day DESC LIMIT 7""",
                (self.workspace,),
            ).fetchall()
            return {
                **dict(row),
                **dict(activity),
                "workload": [dict(r) for r in workload],
                "rates": [dict(r) for r in rates],
                "alerts_pct": 100 * row["alerts"] / row["scored"]
                if row["scored"]
                else None,
                "confirmed_pct": 100 * row["confirmed"] / row["closed"]
                if row["closed"]
                else None,
                "trends": [dict(r) for r in trends],
            }

    @staticmethod
    def _seen(db, key, body):
        old = db.execute(
            "SELECT body FROM mutations WHERE request=?", (key,)
        ).fetchone()
        if not old:
            return False
        if old[0] != body:
            raise ValueError(
                "Request already used. Reload before submitting a new action."
            )
        return True

    def seen(self, key, body):
        with self.db() as db:
            return self._seen(db, key, body)

    def review(
        self, ids, action, actor, note, key, assignee="", staff=False, checks=()
    ):
        try:
            ids = sorted(set(map(int, ids)))
            if any(not 0 < cid <= 2**63 - 1 for cid in ids):
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            raise ValueError(
                "Invalid case selection. Reload the queue and select cases again."
            ) from None
        actor, note, assignee = actor.strip(), note.strip(), assignee.strip()
        if (
            not ids
            or not actor
            or not key
            or not note
            or len(note) > 2000
            or len(actor) > 80
            or len(assignee) > 80
            or action not in (STAFF if staff else ACTIONS)
        ):
            raise ValueError(
                "Select cases and enter a staff ID, valid action and note (up to 2,000 characters)."
            )
        if staff and (
            len(ids) != 1
            or (
                action == "clear"
                and set(checks) != {"amount", "timing", "signals", "customer"}
            )
        ):
            raise ValueError(
                "Complete all four checks before marking normal. Otherwise hold or escalate."
            )
        if action == "assign" and not assignee:
            raise ValueError("Enter the reviewer to assign.")
        body = json.dumps([ids, action, actor, note, assignee, staff, sorted(checks)])
        now = time.time()
        with self.db(True) as db:
            if self._seen(db, key, body):
                return False
            db.execute("INSERT INTO mutations VALUES(?,?)", (key, body))
            for cid in ids:
                row = db.execute(
                    "SELECT * FROM cases WHERE workspace=? AND id=?",
                    (self.workspace, cid),
                ).fetchone()
                if not row:
                    raise ValueError("Case unavailable. No changes applied.")
                if (
                    staff
                    and action == "clear"
                    and (
                        row["band"] == "High"
                        or row["status"] != "open"
                        or manual.check(json.loads(row["payload"]))["tier"] == "High"
                        or json.loads(row["payload"]).get("Amount") is None
                    )
                ):
                    raise ValueError(
                        "Urgent, incomplete or already reviewed. Hold or escalate for review."
                    )
                status = {
                    "hold": "escalated",
                    "supervisor": "escalated",
                    "clear": "open",
                    "note": row["status"],
                    "assign": row["status"],
                }.get(action, action)
                owner = assignee if action == "assign" else row["assignee"]
                mode = (
                    (
                        "manual_fallback"
                        if row["route"] == "manual"
                        else "no_analyst_available"
                    )
                    if staff
                    else row["mode"]
                )
                db.execute(
                    "UPDATE cases SET status=?,assignee=?,updated=?,mode=? WHERE id=? AND workspace=?",
                    (status, owner, now, mode, cid, self.workspace),
                )
                detail = note + (
                    " · Assigned to " + owner if action == "assign" else ""
                )
                if staff:
                    detail += " · Checks: " + ", ".join(checks)
                db.execute(
                    "INSERT INTO history VALUES(NULL,?,?,?,?,?,?,?,?)",
                    (
                        cid,
                        now,
                        actor,
                        "bank_employee" if staff else "analyst",
                        mode,
                        action,
                        detail,
                        key,
                    ),
                )
        return True

    def submit(self, key, kind, total, source):
        now = time.time()
        with self.db(True) as db:
            resumed = db.execute(
                """UPDATE jobs SET state='queued',started=?,updated=?,info='{}'
                   WHERE id=? AND workspace=? AND state='failed'""",
                (now, now, key, self.workspace),
            )
            if resumed.rowcount:
                return True
            # IDs are unique across workspaces. A collision must never claim a job.
            created = db.execute(
                """INSERT INTO jobs VALUES(?,?,?,'queued',0,?,?,?,'{}',?)
                   ON CONFLICT(id) DO NOTHING""",
                (key, self.workspace, kind, total, now, now, source),
            )
            return created.rowcount == 1

    def begin_job(self, key: str, done: int) -> None:
        """Measure this attempt from worker admission, excluding queued time."""
        now = time.time()
        with self.db(True) as db:
            db.execute(
                "UPDATE jobs SET state='running',started=?,updated=?,done=?,info=? WHERE id=? AND workspace=?",
                (now, now, done, json.dumps({"resumed": done}), key, self.workspace),
            )

    def progress(self, key, done, state="running", info=None):
        with self.db(True) as db:
            db.execute(
                "UPDATE jobs SET done=?,state=?,updated=?,info=? WHERE id=? AND workspace=?",
                (done, state, time.time(), json.dumps(info or {}), key, self.workspace),
            )

    def jobs(self, key=None, *, kind=None):
        with self.db() as db:
            rows = db.execute(
                """SELECT * FROM jobs WHERE workspace=? AND (? IS NULL OR id=?)
                               AND (? IS NULL OR kind=?)
                               ORDER BY (state='running') DESC, started DESC LIMIT 20""",
                (self.workspace, key, key, kind, kind),
            )
            result = []
            for row in rows:
                item = decode(row)
                seconds = (
                    time.time() if row["state"] == "running" else row["updated"]
                ) - row["started"]
                seconds = max(0, seconds)
                processed = row["done"] - item["info"].get("resumed", 0)
                item.update(
                    elapsed=round(seconds),
                    eta=round(seconds * (row["total"] - row["done"]) / processed)
                    if processed > 0
                    and row["done"] < row["total"]
                    and row["state"] == "running"
                    else None,
                )
                result.append(item)
            return result

    def handoff(
        self, cid, result, effects, actor, key, payload=None, *, request_body=None
    ):
        if not actor.strip() or not key:
            raise ValueError("Staff ID required.")
        body = request_body or json.dumps(
            ["rescore", self.workspace, cid, actor, payload], sort_keys=True
        )
        with self.db(True) as db:
            if self._seen(db, key, body):
                return False
            db.execute("INSERT INTO mutations VALUES(?,?)", (key, body))
            row = db.execute(
                "SELECT * FROM cases WHERE workspace=? AND id=?", (self.workspace, cid)
            ).fetchone()
            if not row or row["route"] != "manual":
                raise ValueError("Only pending manual cases can be rescored.")
            now = time.time()
            db.execute(
                "INSERT INTO history VALUES(NULL,?,?,?,?,?,?,?,?)",
                (
                    cid,
                    now,
                    actor,
                    "analyst",
                    row["mode"],
                    "rescored",
                    row["payload"] + " · " + row["result"],
                    key,
                ),
            )
            if payload:
                db.execute(
                    "UPDATE cases SET payload=? WHERE id=? AND workspace=?",
                    (json.dumps(payload), cid, self.workspace),
                )
            band = (
                "High"
                if result["decision"] == "review"
                else "Moderate"
                if result["stage_used"] != "classical"
                else "Low"
            )
            db.execute(
                """UPDATE cases SET result=?,score=?,route=?,band=?,status=?,updated=?,effects=?
                          WHERE id=? AND workspace=?""",
                (
                    json.dumps(result),
                    result["score"],
                    result["stage_used"],
                    band,
                    "open",
                    now,
                    json.dumps(effects),
                    cid,
                    self.workspace,
                ),
            )
        return True
