"""Fraud-Cascade-QML console: python -m streamlit run app/streamlit_demo.py."""
import json
import uuid
import hashlib
from datetime import datetime, timezone
from pathlib import Path
import sys
import time

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.client import APIError, Client, comparison_rows, quantum_finding


def timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def watch_job(client, job, total, *, preview=False):
    """Only rerun the progress fragment while the legacy worker is active."""
    terminal = ('completed', 'failed')
    pending = job['status'] not in terminal

    @st.fragment(run_every=1 if pending else None)
    def monitor():
        try:
            current = client.request('/jobs/' + job['id']) if pending else job
            if pending and current['status'] in terminal:
                st.rerun()
            done = current['processed']
            label = f"{current['status'].title()} | {done} / {total}"
            if pending:
                elapsed = max(0, time.time() - current['created'])
                eta = f"~{elapsed * (total - done) / done:.0f}s remaining" if done else "Estimating..."
                label += f" | {elapsed:.0f}s elapsed | {eta}"
            st.progress(min(1.0, done / max(1, total)), text=label)
            if preview:
                show_score_results(client, current)
        except APIError as exc:
            st.error(str(exc))

    monitor()


def show_score_results(client, job):
    job_id = job['id']
    st.subheader('Scoring results')
    left, middle, right = st.columns(3)
    left.metric('Job status', job['status'].title())
    middle.metric('Rows scored', job['processed'])
    right.metric('Mode', job['mode'].title())
    if job['status'] == 'failed':
        st.error(job.get('error') or 'Scoring failed. Check the backend logs.')
    rows = client.request('/jobs/' + job_id + '/scores', params={'limit': 100})['scores']
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
        if job['processed'] > 100:
            st.caption('Showing the first 100 rows. Open Transactions and review to browse all results.')
    elif job['status'] == 'completed':
        st.warning('This job completed without scored rows. Check the uploaded dataset.')


def upload_page(client):
    st.header('Dataset upload')
    st.write('Upload UTF-8 CSV with Time, V1..V28 and Amount. Optional Class is stored separately and never enters the model. Optional transaction_id must be unique. Duplicate feature rows are reported and retained.')
    kind = st.selectbox('Data provenance declaration', ['synthetic', 'real'])
    file = st.file_uploader('Historical transactions CSV', type=['csv'])
    if st.button('Validate and upload', disabled=file is None):
        record = client.request('/datasets', raw=file.getvalue(), params={'data_type': kind})
        st.session_state['uploaded_dataset'] = record['dataset_id']
        st.success('Schema and finite-value validation passed. Dataset saved.')
    records = client.request('/datasets')['datasets']
    if not records:
        st.info('No datasets uploaded for this reviewer.')
        return
    choices = [row['id'] for row in records]
    selected = st.selectbox('Saved dataset', choices, index=choices.index(st.session_state['uploaded_dataset']) if st.session_state.get('uploaded_dataset') in choices else 0)
    record = client.request('/datasets/' + selected)
    st.info('Data: ' + record['data_type'] + ' — uploader declaration, not independently verified')
    st.code(record['sha256'], language=None)
    st.dataframe(pd.DataFrame([{key: record[key] for key in ('rows', 'duplicates', 'feature_duplicates', 'label_conflicts')}]), hide_index=True)
    st.caption('Preview; uploaded labels below are not analyst reviews.')
    st.dataframe(pd.DataFrame([{'transaction_id': row['transaction_id'], **row['features'], 'uploaded_label': row['label']} for row in record['preview']]), hide_index=True)
    models = client.request('/models')['models']
    if not models:
        st.warning('No frozen model runs are configured. Set FRAUD_CASCADE_QML_MODEL_RUNS in the backend environment.')
        return
    model = st.selectbox('Frozen model', models)
    quantum = st.checkbox('Opt in to quantum cascade research mode', value=False)
    st.caption('Classical is the default. Quantum mode uses the saved cascade and may fall back to classical; it does not train or tune.')
    payload = {"dataset_id": selected, "model": model, "mode": "quantum" if quantum else "classical"}
    keys = st.session_state.setdefault("submission_keys", {})
    signature = json.dumps(payload, sort_keys=True)
    if signature in keys and st.button("Start a separate scoring run"):
        del keys[signature]
    if st.button('Score dataset', type='primary'):
        key = keys.setdefault(signature, uuid.uuid4().hex)
        job = client.request('/score/batch', payload, idempotency_key=key)
        st.session_state['active_job'] = job['job_id']
        st.success(f"Scoring job {job['status']}. Retrying these inputs returns the same job.")
    if st.session_state.get('active_job'):
        job = client.request('/jobs/' + st.session_state['active_job'])
        if job['dataset_id'] == selected:
            watch_job(client, job, record['rows'], preview=True)


def choose_job(client):
    jobs = client.request('/jobs')['jobs']
    if not jobs:
        st.info('Upload and score a dataset first.')
        return None
    identities = [row['id'] for row in jobs]
    active = st.session_state.get('active_job')
    identity = st.selectbox('Scoring job', identities, index=identities.index(active) if active in identities else 0)
    st.session_state['active_job'] = identity
    job = client.request('/jobs/' + identity)
    dataset = client.request('/datasets/' + job['dataset_id'])
    st.info('Data: ' + dataset['data_type'] + ' — uploader declaration, not independently verified')
    st.write({'mode': job['mode'], 'model': job['model'], 'model_version': job['model_version']})
    if job.get('error'):
        st.error(job['error'])
    watch_job(client, job, dataset['rows'])
    return job


def dashboard(client):
    st.header('Dashboard')
    job = choose_job(client)
    if job is None:
        return
    summary = client.request('/jobs/' + job['id'] + '/summary')
    columns = st.columns(3)
    columns[0].metric('Scored transactions', summary['scored'])
    columns[1].metric('Alerts', summary['alerts'])
    columns[2].metric('Alert rate', 'Unavailable' if summary['alert_rate'] is None else f"{summary['alert_rate']:.2%}")
    st.caption('Alerts are model decisions, not confirmed fraud. Totals cover committed scores in the selected job only.')
    distribution = pd.DataFrame(summary['histogram'])
    distribution['Score interval'] = distribution.apply(lambda row: f"{row['lower']:.1f}–{row['upper']:.1f}", axis=1)
    st.bar_chart(distribution, x='Score interval', y='count')


def review_payload(action, note):
    verdict = {
        "Confirm alert": "fraud", "Confirm fraud": "fraud",
        "Dismiss alert": "legitimate", "Dismiss as legitimate": "legitimate",
    }.get(action, "uncertain")
    status = {"Escalate": "escalated", "Resolve": "resolved", "Reopen": "open"}.get(action)
    return {"verdict": verdict, "status": status, "note": note}


def transactions_page(client):
    st.header('Transactions and analyst review')
    job = choose_job(client)
    if job is None:
        return
    if message := st.session_state.pop("review_notice", None):
        st.success(message)
    summary = client.request("/reviews/summary")
    st.subheader("Review summary - All jobs")
    counts = summary["workload"]
    columns = st.columns(3)
    columns[0].metric("Alerts reviewed today (UTC)", summary["reviewed_today"])
    seconds = summary["avg_review_seconds"]
    columns[1].metric("Mean time to first review", "No reviews" if seconds is None else f"{seconds:.1f}s")
    columns[2].metric("Outstanding alerts", counts["open"] + counts["escalated"])
    st.caption(f"Reviewer {summary['reviewer']} - {counts['open']} open - "
               f"{counts['escalated']} escalated - {counts['resolved']} resolved")
    with st.expander("Alert rate by scoring day (UTC)"):
        for day in summary["trends"]:
            st.progress(day["alert_rate"], text=f"{day['day']} - {day['alert_rate']:.1%} of {day['scored']} scores")
    columns = st.columns(4)
    filters = {
        "band": columns[0].selectbox("Risk band", ["all", "high", "medium", "low"]),
        "route": columns[1].selectbox("Route", ["all", "quantum", "classical", "fallback"]),
        "status": columns[2].selectbox("Case status", ["all", "open", "escalated", "resolved"]),
        "sort": columns[3].selectbox("Sort by", ["score", "lowest", "band", "route", "status"]),
    }
    search = st.text_input('Search transaction or client ID')
    decision = st.selectbox('Decision filter', ['all', 'review', 'legitimate'])
    low, high = st.slider('Score range', 0.0, 1.0, (0.0, 1.0))
    page = st.number_input('Page', min_value=1, value=1, step=1)
    result = client.request('/jobs/' + job['id'] + '/transactions', params={**filters, 'search': search, 'decision': decision, 'min_score': low, 'max_score': high, 'offset': (page-1)*100, 'limit': 100})
    st.write({'matching_transactions': result['total']})
    if not result['transactions']:
        st.info('No matching scored transactions on this page.')
        return
    frame = pd.DataFrame(result["transactions"])
    selection = hashlib.sha256((job["id"] + "|".join(frame.transaction_id)).encode()).hexdigest()
    edited = st.data_editor(
        frame.assign(Select=False), disabled=list(frame.columns), hide_index=True,
        column_order=["Select", "score", "band", "route", "status", *[
            c for c in frame.columns if c not in {"score", "band", "route", "status"}
        ]], key=f"queue-{selection}-{st.session_state.get('review_revision', 0)}",
    )
    selected = edited.loc[edited["Select"], "transaction_id"].tolist()
    if selected:
        with st.form("bulk-" + selection):
            st.subheader(f"Review {len(selected)} selected transactions")
            action = st.selectbox("Bulk action", ["Add a note", "Confirm fraud", "Dismiss as legitimate",
                                                  "Escalate", "Resolve", "Reopen"])
            note = st.text_area("Shared note", max_chars=2000)
            apply = st.form_submit_button("Apply to selection")
        if apply:
            if action == "Add a note" and not note.strip():
                st.warning("Enter a shared note.")
            else:
                body = {"transaction_ids": selected, **review_payload(action, note)}
                client.request(f"/jobs/{job['id']}/bulk-reviews", body)
                st.session_state["review_notice"] = f"Saved {len(selected)} reviews."
                st.session_state["review_revision"] = st.session_state.get("review_revision", 0) + 1
                st.rerun()
    identity = st.selectbox('Inspect transaction', [row['transaction_id'] for row in result['transactions']])
    detail = client.request('/transactions/' + identity)
    st.json({key: detail[key] for key in ('id', 'client_id', 'features', 'uploaded_label', 'scores')})
    st.subheader("Why this score?")
    try:
        explanation = client.request(
            f"/transactions/{identity}/explanation", params={"job_id": job["id"]}
        )
        if explanation["available"]:
            st.caption("Stage 1 probability minus the probability with one input zeroed. "
                       "Effects can overlap and exclude the final quantum combination.")
            items = explanation["top_features"]
            if not items:
                st.info("No individual change detected.")
            for item in items:
                st.progress(item["magnitude"] / items[0]["magnitude"],
                            text=f"{item['feature']} {item['direction']} risk ({item['delta']:+.5g})")
        else:
            st.info(explanation["message"])
    except APIError:
        st.info("Explanation unavailable for this score.")
    st.subheader('Analyst review')
    st.caption('Append-only analyst opinions. Confirm/dismiss does not create or change a confirmed-outcome label. Reviewer is the authenticated server principal.')
    st.caption(f"Case status: {detail['status']}")
    with st.form("review-" + identity):
        action = st.selectbox('Review action', ['Add a note', 'Confirm alert', 'Dismiss alert', 'Escalate', 'Resolve', 'Reopen'])
        note = st.text_area('Review note', max_chars=2000)
        submitted = st.form_submit_button('Save review')
    if submitted:
        if action == 'Add a note' and not note.strip():
            st.warning('Enter a note before saving.')
        else:
            client.request('/transactions/' + identity + '/reviews', review_payload(action, note))
            st.session_state["review_notice"] = "Review saved with server timestamp and authenticated reviewer."
            st.rerun()
    st.dataframe(pd.DataFrame([{**row, 'created': timestamp(row['created'])} for row in detail['reviews']]), hide_index=True)


def comparison(client):
    st.header('Frozen model comparison')
    splits = client.request('/research/results')['splits']
    if not splits:
        st.info('Saved ULB results are unavailable. No metrics are substituted.')
        return
    st.warning(quantum_finding(splits))
    split = st.selectbox('Benchmark split', list(splits))
    record = splits[split]
    result = record['result']
    st.info('Data: ' + result['data_type'] + ' — saved benchmark provenance')
    st.caption(record['source'] + ' | SHA-256: ' + record['sha256'])
    st.dataframe(pd.DataFrame(comparison_rows(result)), hide_index=True)
    st.caption('PR-AUC is average precision. Intervals are saved 95% stratified bootstrap intervals conditional on fitted models; they do not account for temporal dependence or model selection. Always-legitimate accuracy is shown beside each model because high accuracy alone is misleading on rare fraud.')
    st.write({'test_rows': result.get('test_rows'), 'test_frauds': result.get('test_frauds'), 'bootstrap_resamples': result.get('bootstrap_resamples'), 'false_positive_review_fee': result.get('review_fee')})
    st.caption('Cost is missed fraud Amount plus the saved fee per false positive; it is an offline assumption, not proven savings. These metrics are not calculated on uploaded datasets.')
    st.subheader('Saved paired PR-AUC differences')
    st.json(result.get('paired_stratified_bootstrap', {}))
    st.caption('Reduced-budget deviations and scientific limitations are documented in docs/ulb_benchmark_report.md. No retuning or evaluation is available in this console.')


def diagnostics(client):
    st.header('Circuit diagnostics')
    data = client.request('/research/diagnostics')
    st.info('Data: ' + data['data_type'] + ' — ' + data['scope'])
    if not data['records']:
        st.info('No saved diagnostics are available.')
    for record in data['records']:
        with st.expander(record['source'], expanded=True):
            st.caption('SHA-256: ' + record['sha256'])
            st.json(record['result'])
    st.caption('No circuits are executed here. Missing ULB circuit sweeps, hardware validation and ablations remain unavailable.')


def export_page(client):
    st.header('Auditable report export')
    job = choose_job(client)
    if job is None:
        return
    st.write('The JSON snapshot includes dataset SHA-256, declared provenance, scoring mode, model version, committed scores, analyst reviews with reviewer and timestamp, and audit events. An unfinished job exports a clearly identified partial snapshot.')
    if st.button('Prepare report'):
        report = client.request('/jobs/' + job['id'] + '/export')
        st.session_state['export_snapshot'] = {'job_id': job['id'], 'payload': json.dumps(report, indent=2).encode()}
    snapshot = st.session_state.get('export_snapshot')
    if snapshot and snapshot['job_id'] == job['id']:
        st.download_button('Download audit report', data=snapshot['payload'], file_name='fraud-cascade-qml-' + job['id'] + '.json', mime='application/json')
        st.caption('This is a fixed snapshot. Prepare again to include later scores or reviews.')


def main():
    st.set_page_config(page_title='Fraud-Cascade-QML research console', layout='wide')
    st.markdown('''<style>
        .stApp {background: #f7f8fc; color: #17233b;}
        .block-container {max-width: 1220px; padding-top: 2rem;}
        h1, h2, h3 {color: #17233b; letter-spacing: -.025em;}
        h1 {font-size: 2.3rem; margin-bottom: .25rem;}
        [data-testid="stSidebar"] {background: #17233b;}
        [data-testid="stSidebar"] * {color: #f8fafc;}
        [data-testid="stMetric"] {background: white; border: 1px solid #e4e9f2;
            border-radius: 12px; padding: 1rem; box-shadow: 0 3px 12px #17233b0a;}
        div.stButton > button[kind="primary"] {background: #b42335; border-color: #b42335;}
    </style>''', unsafe_allow_html=True)
    st.title('Fraud-Cascade-QML')
    st.caption('Fraud detection research console  ·  Dataset scoring and analyst review')
    st.warning('Research prototype; not validated for operational use')
    st.caption('Data provenance is shown with each selected dataset or saved research result. No data is selected on the upload screen until a dataset is available.')
    try:
        client = Client()
        if st.session_state.get('_principal') != client.principal:
            st.session_state.clear()
            st.session_state['_principal'] = client.principal
        page = st.sidebar.radio('Page', ['Dataset upload', 'Dashboard', 'Transactions and review', 'Model comparison', 'Circuit diagnostics', 'Export'])
        st.sidebar.caption('Reviewer: ' + client.principal)
        pages = {'Dataset upload': upload_page, 'Dashboard': dashboard, 'Transactions and review': transactions_page,
                 'Model comparison': comparison, 'Circuit diagnostics': diagnostics, 'Export': export_page}
        pages[page](client)
    except APIError as exc:
        st.error(str(exc))


if __name__ == '__main__':
    main()
