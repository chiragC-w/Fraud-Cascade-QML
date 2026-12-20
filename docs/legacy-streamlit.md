# Legacy Streamlit batch console

[Quick start](../README.md#quick-start) · [Portal setup](setup.md) · [Benchmark reproduction](benchmarks.md) · [Troubleshooting](troubleshooting.md)

This optional console uses the separate batch API and its own database. The [managed portal](setup.md#five-minute-demo) has different upload limits and exports CSV. The legacy console exports JSON.

## Start the console

A completed **synthetic** run from the [manual research workflow](benchmarks.md#manual-research-workflow) is sufficient; ULB data is optional for opening the app. In PowerShell at the clone root, set these values for the current session only. Never put credentials in files, source control, browser widgets or URLs.

```powershell
$env:FRAUD_CASCADE_QML_API_KEYS = & .\.venv\Scripts\python.exe -c "import json,secrets; print(json.dumps({'analyst':secrets.token_urlsafe(32)}))"
$env:FRAUD_CASCADE_QML_UI_PRINCIPAL = 'analyst'
$env:FRAUD_CASCADE_QML_MODEL_RUNS = '{"default":"synthetic-check"}'
.\.venv\Scripts\Activate.ps1
.\.venv\Scripts\python.exe -m app.launch --legacy
```

The first command generates a secret without displaying it; the next two select its owner and the completed model run. The last starts the backend and Streamlit UI, prints the local URL and logs directory. Open `http://127.0.0.1:8501`; Ctrl+C stops both. **Classical is the default; quantum research mode requires explicit opt-in.** Starting the app never trains or evaluates a benchmark.

After completing [the ULB benchmark](benchmarks.md#run-the-benchmark), replace the model mapping before launching:

```powershell
$env:FRAUD_CASCADE_QML_MODEL_RUNS = '{"default":"ulb-20261212-resumable/stratified","temporal":"ulb-20261212-resumable/time_ordered"}'
```

This selects the two locally generated ULB models. Saved ULB comparisons remain unavailable without these results; Git alone supplies only historical synthetic circuit diagnostics.

For separately managed services, the exact commands (clone root, environment above inherited by both processes) are:

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.serve.api:app --host 127.0.0.1 --port 8000 --no-access-log
.\.venv\Scripts\python.exe -m streamlit run app/streamlit_demo.py --server.address 127.0.0.1 --server.headless true --browser.gatherUsageStats false
```

The first runs the backend until stopped; the second belongs in another terminal inheriting the **same** session environment. Use `app.launch --legacy` if you are unsure how to provide matching secrets to both processes.

| Environment variable | Meaning |
|---|---|
| `FRAUD_CASCADE_QML_API_KEYS` | Required JSON mapping of principal names to distinct secrets of at least 32 characters. |
| `FRAUD_CASCADE_QML_UI_PRINCIPAL` | UI identity; use `analyst` as above. Required to disambiguate multiple keys. |
| `FRAUD_CASCADE_QML_MODEL_RUNS` | Operator-selected aliases to trusted completed runs inside `runs/`. |
| `FRAUD_CASCADE_QML_API_URL` | UI backend address; default `http://127.0.0.1:8000`. Launcher sets it. HTTP allowed only on loopback; redirects refused. |
| `FRAUD_CASCADE_QML_STORAGE` | Optional runtime state directory; leave unset for `service-data/`. Other source/data/report/run directories are rejected. |
| `FRAUD_CASCADE_QML_RUN_ROOT` | Legacy chosen-run fallback when no model map is set; the run CLI sets it. Leave unset for the commands above. |

See [frontend](frontend.md) and [backend](backend.md) contracts. Preserve principal names across key rotation to retain access to their stored records.

## User flow

- **Upload - Dataset upload:** choose the CSV and declare `synthetic` or `real` (a declaration, not proof).
- **Validate - Dataset upload:** click **Validate and upload**; inspect schema checks, preview, hash, duplicates and label conflicts.
- **Score - Dataset upload:** select the saved dataset and frozen model, leave quantum unchecked for classical scoring, then click **Score dataset**.
- **Inspect alerts - Dashboard / Transactions and review:** refresh job progress, inspect counts, filter decisions to `review`, select a transaction; an alert is not confirmed fraud.
- **Record review - Transactions and review:** confirm, dismiss or add a note; the authenticated reviewer and server timestamp are saved separately from uploaded labels.
- **Export - Export:** prepare and download the JSON snapshot; it includes provenance, scores, reviews and audit events, and identifies partial jobs.

## Using your own data

Required UTF-8 CSV headers: `Time`, `V1` through `V28`, `Amount`. `Class` is optional for scoring (0 or 1); `transaction_id` is optional and must be unique when provided. All features must be finite numeric values; Time and Amount must be nonnegative. Header order may vary. `Time` is elapsed seconds, not an actual timestamp. Labels are kept separate and do not enter scoring.

Normal bank/payment exports **will be rejected** because their fields do not match the ULB anonymized V1-V28 features. Renaming unrelated columns to V1-V28 does not make their meaning compatible. Using other fields requires retraining on those fields with confirmed labels and adapting the schema/feature pipeline; there is no ready-made retraining workflow for arbitrary exports here. Any history features must use only information available **before each transaction**, never later transactions or outcomes.

Verified in `src/serve/upload.py`, backend handling and rejection tests: missing, extra or duplicate headers are rejected with HTTP **422**; invalid rows/values/labels are also rejected. Database inserts roll back, the temporary raw upload is deleted, and an `upload_rejected` audit event is recorded. The UI displays a validation message; it does not silently map unknown columns, partially accept the file or retrain. Duplicate feature rows are reported but retained. Upload limits are 200 MiB and 300,000 rows.

## Security and privacy

Keep real customer data local. Never commit it, exported private records, models containing sensitive information, databases or secrets; gitignore is not a security boundary. Keep API keys server-side and bind services to localhost. Every browser session on one Streamlit server uses the configured principal: this is not multi-user authentication. Operate in **shadow mode**: observe scores alongside existing decisions, with human review, without automatically blocking or approving transactions. Reviews do not change models or establish verified labels. Hashes check integrity, not authenticity; load only trusted artifacts.
