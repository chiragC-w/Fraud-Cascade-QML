# Troubleshooting

[Quick start](../README.md#quick-start) · [Portal setup](setup.md) · [Benchmark reproduction](benchmarks.md) · [Legacy console](legacy-streamlit.md)

## Managed portal

| Symptom | What to check |
| --- | --- |
| The portal did not open | Run `python run_desktop.py status` and open the reported URL. Use `python3` on Unix. For Compose, check `docker compose ps` and the [published port](setup.md#network-settings-and-storage). |
| A preview expired after restart | Upload the CSV again. The signed session can survive a restart, but the preview is held in memory. |
| A batch stopped | Restore scoring and resubmit the same inputs in the same workspace and mode to resume. See [operating limits](setup.md#staff-checks-and-operating-limits). |
| A demo run is incomplete | Preserve `runs/demo` and inspect `runs/demo/logs/`. Follow the [native setup checks](setup.md#native-desktop-setup). |

## Batch API and local verification

Five verified failure cases (negative tests deliberately exercise errors; these are not claims of five accidental installation failures):

| Failure | Fix |
|---|---|
| Missing/wrong API key: HTTP 401; missing key configuration prevents startup | Re-run the [legacy API session assignments](legacy-streamlit.md#start-the-console) and launch both processes with the same environment. |
| Wrong CSV headers: HTTP 422 | Supply the exact schema in [Using your own data](legacy-streamlit.md#using-your-own-data); do not rename unrelated banking fields to anonymized ULB features. |
| Nonfinite feature value: HTTP 422 | Correct/remove the invalid source row before upload; NaN and infinity are rejected. |
| Negative Amount: HTTP 422 | Supply valid nonnegative ULB-compatible values; do not silently reinterpret refunds as ordinary purchases. |
| `Use service-data or an external directory for backend storage` (encountered during clean verification) | Do not point TEMP/TMP or test storage at the clone root; use `service-data/temp` as shown below. |

If you need to confine all temporary files to the clone, run these commands at its root before tests/verifiers (otherwise leave normal Windows TEMP/TMP unchanged):

```powershell
New-Item -ItemType Directory -Force service-data/temp
$env:TEMP = Join-Path (Get-Location) 'service-data/temp'
$env:TMP = $env:TEMP
```

These create the permitted runtime folder and redirect temporary files for this session only. Activation blocked, missing files and wrong working folder were **not encountered in the clean setup**. If activation is blocked, use the [explicit interpreter commands](benchmarks.md#manual-research-workflow) (no policy change needed). If `requirements.txt` or `tests` cannot be found, use `Get-Location` and return to the clone root containing README.md. If `creditcard.csv` is missing, [download and verify the ULB file](benchmarks.md#get-the-data); if models are missing, complete [synthetic setup](benchmarks.md#manual-research-workflow) step 8 or [run the benchmark](benchmarks.md#run-the-benchmark) before serving. Never copy arbitrary downloaded joblib files as a shortcut.
