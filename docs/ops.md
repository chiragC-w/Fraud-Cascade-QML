# CodeRed operator runbook

Use this guide for a supervised research deployment. Scoring and reviews do not authorize payment actions. The duty operator owns traffic isolation and recovery. Involve the security lead for suspected compromise and the model owner for any change to a trusted release.

## Identify the service before making changes

| Component | State and checks |
| --- | --- |
| Historical FastAPI service, `src.serve.api:app` | `CODERED_STORAGE` defaults to `service-data/`. Protect `backend.sqlite3`. Uploaded CSVs are temporary staging files. SQLite contains normalized transactions, jobs, scores, review history, retry keys and audit events. |
| Studio FastAPI, `studio_api:app` | Native Studio caches derived explanations in the current desktop database. The default Compose API uses an isolated `explanation-cache` volume. It does not create the historical database. |
| Django studio and portal | `service-data/desktop/workspace.sqlite3` or `practice.sqlite3` under `DESK_PRACTICE=1`. Compose mounts the workspace volume here. In-memory upload previews expire on restart. |
| Frozen models | Keep the complete `runs/` tree, external read-only run mounts, release reports, source revision, lockfile and trusted offline checksums. The frozen Compose override mounts `CODERED_RUN_PATH` at `/app/runs/selected`. |

Record the service name, release revision, model alias and manifest SHA-256, process supervisor, storage paths, last verified backup, incident contact and UTC start time. Do not paste environment dumps or credentials into tickets.

## Production hardening checklist

- [ ] Use a reviewed revision and a fresh environment installed with `python -m pip install --require-hashes -r requirements.txt`. Run `python -m pip check`. Require passing security checks. Verify frozen files against a protected release baseline **before** loading joblib objects. Never accept a model from an upload directory.
- [ ] Set `DJANGO_DEBUG=0`, `CODERED_REQUIRE_SECRETS=1`, an explicit stable random `DJANGO_SECRET_KEY` (generated local keys are ignored in this mode) and an explicit comma-separated `DJANGO_ALLOWED_HOSTS` list, for example `review.example.org,127.0.0.1,localhost`. This sets Django's `ALLOWED_HOSTS`. Use host names without schemes, paths, ports or wildcards. Retain loopback entries for local probes. Run `python frontend/manage.py check --deploy` with the deployed settings and review every warning against the [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/).
- [ ] Require an authenticated gateway with an operator access policy and MFA before the portal. Non-loopback allowed hosts produce a warning unless `CODERED_ALLOW_REMOTE_PORTAL=1` acknowledges the proxy requirement. This flag adds no authentication. Staff identifiers and API principal names do not provide browser authentication. Restrict debug, docs, health, readiness and administrative routes to appropriate networks. Never expose `/reload` publicly.
- [ ] Keep listeners on loopback or a private container network. The supplied Compose mapping publishes only the portal on 127.0.0.1. Terminate TLS with a managed certificate at the gateway, redirect HTTP there and monitor certificate expiry. Keep certificate verification enabled for remote `CODERED_API_URL` endpoints. Plain HTTP is for loopback only.
- [ ] At the trusted edge validate Host, preserve the approved host, remove untrusted forwarding headers and overwrite `X-Forwarded-Proto` from the actual TLS connection. Block direct access to the upstream. Only then set `DJANGO_TRUST_PROXY_HTTPS=1` for secure session and CSRF cookies and Django's HTTPS detection. Leave it unset on a local HTTP desktop. Check a real CSRF-protected submission over HTTPS. Enable HSTS at the edge after HTTPS validation.
- [ ] Set request size, timeout and rate limits at the edge. Keep `CODERED_RATE_LIMIT` enabled. It is per process. Set `WEB_CONCURRENCY` and `UVICORN_WORKERS` to 1. Values above 1 block startup unless `CODERED_ALLOW_MULTI_WORKER=1` explicitly bypasses the guard. Limits, job workers and preview caches remain process-local. Use one writer service per SQLite store and avoid sharing SQLite over network filesystems. Monitor worker health and disk headroom.
- [ ] Use distinct service accounts. Restrict private directories to the owner (0700) and credentials, databases, uploads and logs to 0600 or equivalent ACLs. SQLite needs directory write access for WAL and shared memory. Make code and frozen runs read-only to runtime users. Keep Compose UID 10001, dropped capabilities, read-only root filesystem and the portal's read-only credential mount. Grant backup access separately.
- [ ] Inject secrets from a protected secret store. Keep credentials out of source, images, process arguments, browser code, log metadata and general backups. Environment variables override local .env values, which override `service-data/desktop/.credentials.env`. Compose does not automatically forward arbitrary host variables. Explicitly map required settings in a protected override and check the effective behavior without printing secrets.

## Correlate requests and check health

The application writes one JSON access record to stderr per handled request. Collect the service stream separately from supervisor messages. The desktop launcher also uses `service-data/desktop/logs/desktop.log`. Legacy console processes write `service-data/console-<id>/api.log` and `ui.log`. A request may generate additional failure events. Match the response's `X-Request-ID` to `request_id` in both `codered.portal` and `codered.service`. The portal forwards the ID on scoring, metadata, health and explanation calls, including work queued by the desk. Historical worker failures use `job_id` independently of HTTP lifetime.

Generate a fresh opaque ID at the trusted gateway and overwrite external IDs. IDs accept 1-96 ASCII letters, digits and `_.:-`. Missing or invalid IDs are replaced. IDs are for tracing only. Never put credentials or client identifiers in them. Do not cache a previous response ID at the proxy. Log the route template, method, status, duration and request ID at the edge. Exclude query strings, cookies, authentication headers, form data and request bodies. Disable raw server access logs, including Uvicorn's with `--no-access-log`.

Run these probes from the service network, adjusting ports for managed services.

```sh
curl -fsSi -H 'X-Request-ID: ops-probe-17' http://127.0.0.1:8000/healthz
curl -fsSi http://127.0.0.1:8000/readyz
curl -fsSi http://127.0.0.1:8001/ready/
```

Expect HTTP 200 and an ID on each response. Open the portal score page with a fresh ID and check both logger names in the collected events. For a JSON-lines stream use `jq -R 'fromjson? | select(.request_id == "ops-probe-17")'`. Check UTC `timestamp`, `level`, `logger`, `message`, `endpoint`, `method`, `status` and `duration_ms`. A 401 spike may indicate stale credentials or misuse. Respect 429 Retry-After. On readiness 503 remove the instance from traffic, check disk permissions, model mounts, worker status and database health. Liveness alone does not establish readiness. Studio simulator readiness does not prove a frozen model is loaded.

## Rotate secrets

1. Inventory consumers and owners. Schedule a coordinated restart, pause submissions and drain active jobs. Generate independent high-entropy values using a secret manager (at least 32 random bytes per key, encoded as printable hex). Keep an audit of secret version identifiers only.
2. For historical scoring replace the value under the **same owner name** in `CODERED_API_KEYS` and update that owner's clients. Changing the name changes data visibility. Set a separate `CODERED_ADMIN_KEY` explicitly. A sole scoring key can otherwise become the default admin key. Rotate both if they were shared.
3. For Studio update `STUDIO_API_KEY` in both services. In Compose, stop both services, snapshot the protected credentials volume separately and replace only `/app/auth/studio.key` atomically with 64 lowercase hex characters owned by UID 10001, mode 0600. Use a trusted maintenance process. Keep the portal mount read-only. Do not delete the workspace volume. Rotate `DJANGO_SECRET_KEY` separately and require new signed-cookie sessions.
4. Restart the API, then its clients and Django. A model reload does not reload secrets. Confirm readiness, a successful authenticated read with the new key and HTTP 401 for the old key through a secure test client. Confirm owner history remains visible. Revoke superseded secret versions, clear stale overrides and record the change. Never roll back to compromised credentials.

### Rotate the Django signing key

Changing `DJANGO_SECRET_KEY` invalidates existing signed portal sessions. Warn analysts to finish pending forms and save their batch IDs before the restart. Staff mode, the selected batch and the CSV preview token are session state. Analysts need to reopen the portal, select the intended mode and upload any unsubmitted CSV again. Saved cases, jobs and review history remain in SQLite.

Replace only the signing key in the active secret source. The process environment takes precedence over `.env`, then `service-data/desktop/.credentials.env` (under `/app` in the Compose portal). Preserve the other credentials and file permissions. Restart all portal workers together with the same new key. A restart also clears in-memory previews even when the signing key stays the same.

Check that a pre-rotation browser session no longer restores its selected batch and that a fresh session can open existing cases. Verify any upstream sign-in separately. Rotating this key leaves scoring API keys unchanged.

## Back up a consistent recovery set

Suggested starting targets are daily backups, a recovery point within 24 hours and a four-hour recovery window. Agree stricter targets with the data owner when needed. Back up before migrations and model changes, and rehearse recovery quarterly.

1. Block new writes at the gateway. Drain jobs, record counts and the last audit ID, then stop writers and training processes. Stop the desktop with `python run_desktop.py stop` or Compose with `docker compose stop` using the deployment's original overrides. Stop the historical service through its supervisor separately. Do not use `down -v`.
2. From the project root, mount an encrypted backup destination outside the checkout. Set `BACKUP_DIR` to a **new** timestamped directory. Set `CODERED_STORAGE` to the actual backend directory if customized. Use the following Python 3.11+ example for the historical host. It includes any local desktop databases. For portal-only deployments use the same SQLite backup function on the mounted workspace database and omit the historical database. Snapshot any external frozen mounts and centralized logs separately. If the legacy console is deployed, archive `service-data/console-*/api.log` and `ui.log` under the same backup identifier. Never archive the entire desktop directory as it can contain credentials.

```python
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

os.umask(0o077)
root = Path.cwd()
store = Path(os.environ.get("CODERED_STORAGE", "service-data")).resolve()
desk = root / "service-data/desktop"
dest = Path(os.environ["BACKUP_DIR"]).resolve()
if dest.is_relative_to(root) or dest.is_relative_to(store):
    raise ValueError("Choose a separate backup destination")
dest.mkdir(mode=0o700, parents=True, exist_ok=False)

def snapshot(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(target)) as db:
            src.backup(db)
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise RuntimeError("SQLite integrity check failed")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("SQLite foreign key check failed")

snapshot(store / "backend.sqlite3", dest / "backend.sqlite3")
for name in ("workspace.sqlite3", "practice.sqlite3"):
    if (desk / name).is_file():
        snapshot(desk / name, dest / "desktop" / name)
for source, name in [(desk / "logs", "logs"),
                     (root / "runs", "runs"), (root / "reports", "reports")]:
    if source.exists():
        if source.is_symlink() or any(p.is_symlink() for p in source.rglob("*")):
            raise RuntimeError("Review linked paths separately")
        shutil.copytree(source, dest / name)
shutil.copy2(root / "requirements.txt", dest / "requirements.txt")
with closing(sqlite3.connect(dest / "backend.sqlite3")) as db:
    print("Last audit ID", db.execute("SELECT max(id) FROM audit_log").fetchone()[0])
```

3. Use the [SQLite backup API](https://www.sqlite.org/backup.html) as above. Copying a live main database alone can lose WAL commits. Confirm the expected databases, logs and completed runs are present. Compare the audit ID, dataset and review counts against the drained service. Treat any exception, missing expected file or mismatch as a failed backup.
4. On a GNU/Linux backup host run the following in the new backup directory. Sign the manifest or save its digest in an independent protected system alongside the release revision and model digests. A checksum stored only with the files cannot establish authenticity.

```sh
find . -type f ! -path './SHA256SUMS' -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
sha256sum -c SHA256SUMS
```

5. Replicate the encrypted set to immutable off-host storage. Protect the decryption key separately. Record backup time, size, verification result and location. Restart services in dependency order, verify readiness, then reopen traffic. Retain the last known good set if a backup fails.

## Restore and validate

1. Isolate the recovery host and stop all writers. Select a backup before the failure. Verify the manifest signature or independently recorded digest, then run `sha256sum -c SHA256SUMS` in the backup directory. Reject unexpected extra files. Keep the original failed storage and its WAL/SHM files intact for investigation.
2. Provision the recorded application revision and locked environment. Restore to **empty staging directories**. Place `backend.sqlite3` under the configured storage root. Put desktop databases back under `service-data/desktop/` or the workspace volume. Never mix old WAL or SHM sidecars with restored databases. Keep historical logs in a separate read-only archive. Do not restore stale PID/state files, tokens or .env files.
3. Restore the exact trusted run directories and reports into a clean release location. Verify every file against the signed release inventory, including `complete.json`, `reports/freeze_marker.json`, `reports/model_manifest.json` and all listed artifacts. Compare the manifest SHA-256 with the approved value and queued job versions. Mount runs read-only. Never repair hashes in place.
4. Restore current secrets separately and reapply ownership and ACLs. Before startup open each restored database read-only. Require `PRAGMA integrity_check` to return one `ok` row and `PRAGMA foreign_key_check` to return no rows. Compare counts for datasets, scores, jobs, reviews and audit events against the backup record. Check the desktop cases and history separately.
5. Start one API instance in isolation. The historical worker can resume queued or expired leased jobs immediately. Confirm the intended model mappings first, then inspect job progress and failures. Start Django, check probes, authenticated owner access, the expected model version and a known synthetic case in a disposable workspace. Verify the request ID across both logs. Check for duplicate processing before reopening traffic. Record actual recovery time and data loss. On failure, isolate the staged copy and retry from a verified set.

## Rotation, retention and capacity

- Send stderr to a protected collector with UTC clock synchronization. Restrict reads to operators, encrypt transport and storage, and audit access. Follow the [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) when configuring third-party and proxy logs.
- Compose currently limits each container's json-file driver to three 10 MB files. The desktop launcher rolls `desktop.log` to `desktop.previous` above 2,000,000 bytes on an inactive launch. Long-lived processes need external rotation. Prefer supervisor-managed capture with daily or 50 MiB rotation, compression and tested reopen behavior.
- As a starting policy, keep operational logs searchable for 14 days and encrypted archives for 90 days, subject to approved privacy, legal hold and incident policies. Keep 30 daily recovery sets plus 12 monthly sets if approved. Historical audit events expire after 30 days by default. Configure `CODERED_AUDIT_RETENTION_DAYS` before startup to match policy. Review history remains until explicit dataset deletion.
- Monitor filesystem bytes, inodes, WAL growth, upload growth, explanation cache size and backup age. Cache entries persist across reloads without automatic expiry. When required by retention policy, stop writers and clear only the `explanation_cache` table in the appropriate store. The service can recompute these results. Warn at 75% used or a missed daily backup. Page at 90%, a failed integrity check or insufficient space for the next upload and backup. Pause ingestion, expand storage or move verified archives. Never delete live WAL, uploads or frozen runs to free space.

## Incident response

### Suspected key compromise

1. Page security, timestamp the incident in UTC and block the affected route or principal at the gateway. If scope is unclear, isolate the service. Preserve protected logs, SQLite state and gateway evidence before cleanup. Use request IDs and secret version identifiers in tickets.
2. Revoke and replace affected scoring, admin and session secrets using the rotation procedure. Investigate leaked configuration, build logs, backups and client machines. Treat any shared or exposed admin capability as compromised.
3. Review `auth_rejected`, `upload_rejected`, scoring, export and review events, reload requests and abnormal volume. Failed authentication can have no owner, so inspect a protected read-only audit snapshot as well as owner-scoped views. Identify affected datasets, jobs and reviewers. Preserve append-only records and flag disputed decisions separately.
4. Verify old-key rejection, new-key access, owner isolation and normal traffic. Get security approval before reopening. Notify the data owner, follow reporting obligations and record the remediation timeline.

### Unexpected or corrupted model artifacts

1. Remove affected nodes from traffic and stop scoring workers. Do not reload, deserialize, retrain, overwrite or regenerate a freeze marker. Treat an untrusted pickle or joblib file as potentially executable.
2. Preserve a read-only copy of the suspect files, metadata, release inventory, deployment logs and relevant request IDs. Compare hashes offline with an independently trusted baseline. Readiness checks file metadata. Startup and reload verify manifest hashes, which alone cannot detect replacement of both artifacts and their manifest.
3. Identify the last known good time and all exposed model versions, jobs, scores and reviews. Quarantine outputs for analyst reassessment. If untrusted artifacts may have loaded, isolate and rebuild the host from a trusted image and rotate accessible secrets.
4. Restore the complete approved release in a fresh location using the recovery procedure. Require model-owner and security approval, successful readiness and synthetic checks before reopening. Preserve the originals and document the cause, impact and follow-up actions.
