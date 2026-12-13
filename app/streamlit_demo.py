"""CodeRed console: python -m streamlit run app/streamlit_demo.py."""
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.client import APIError, Client, comparison_rows, quantum_finding


def timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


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
        st.warning('No frozen model runs are configured. Set CODERED_MODEL_RUNS in the backend environment.')
        return
    model = st.selectbox('Frozen model', models)
    quantum = st.checkbox('Opt in to quantum cascade research mode', value=False)
    st.caption('Classical is the default. Quantum mode uses the saved cascade and may fall back to classical; it does not train or tune.')
    if st.button('Score dataset'):
        job = client.request('/score/batch', {'dataset_id': selected, 'model': model, 'mode': 'quantum' if quantum else 'classical'})
        st.session_state['active_job'] = job['job_id']
        st.success('Durable scoring job queued. Open Dashboard to monitor it.')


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
    st.write({'status': job['status'], 'processed': job['processed'], 'mode': job['mode'], 'model': job['model'], 'model_version': job['model_version']})
    if job.get('error'):
        st.error(job['error'])
    st.button('Refresh')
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


def transactions_page(client):
    st.header('Transactions and analyst review')
    job = choose_job(client)
    if job is None:
        return
    search = st.text_input('Search transaction or client ID')
    decision = st.selectbox('Decision filter', ['all', 'review', 'legitimate'])
    low, high = st.slider('Score range', 0.0, 1.0, (0.0, 1.0))
    page = st.number_input('Page', min_value=1, value=1, step=1)
    result = client.request('/jobs/' + job['id'] + '/transactions', params={'search': search, 'decision': decision, 'min_score': low, 'max_score': high, 'offset': (page-1)*100, 'limit': 100})
    st.write({'matching_transactions': result['total']})
    if not result['transactions']:
        st.info('No matching scored transactions on this page.')
        return
    st.dataframe(pd.DataFrame(result['transactions']), hide_index=True)
    identity = st.selectbox('Inspect transaction', [row['transaction_id'] for row in result['transactions']])
    detail = client.request('/transactions/' + identity)
    st.json({key: detail[key] for key in ('id', 'client_id', 'features', 'uploaded_label', 'scores')})
    st.subheader('Analyst review')
    st.caption('Append-only analyst opinions. Confirm/dismiss does not create or change a confirmed-outcome label. Reviewer is the authenticated server principal.')
    with st.form('review'):
        action = st.selectbox('Review action', ['Add a note', 'Confirm alert', 'Dismiss alert'])
        note = st.text_area('Review note', max_chars=2000)
        submitted = st.form_submit_button('Save review')
    if submitted:
        if action == 'Add a note' and not note.strip():
            st.warning('Enter a note before saving.')
        else:
            verdict = {'Add a note': 'uncertain', 'Confirm alert': 'fraud', 'Dismiss alert': 'legitimate'}[action]
            client.request('/transactions/' + identity + '/reviews', {'verdict': verdict, 'note': note})
            st.success('Review saved with server timestamp and authenticated reviewer.')
            detail = client.request('/transactions/' + identity)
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
        st.download_button('Download audit report', data=snapshot['payload'], file_name='codered-' + job['id'] + '.json', mime='application/json')
        st.caption('This is a fixed snapshot. Prepare again to include later scores or reviews.')


def main():
    st.set_page_config(page_title='CodeRed research console', layout='wide')
    st.title('CodeRed research console')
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
