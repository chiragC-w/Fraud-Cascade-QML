"""Preregister and run real ULB splits; freeze BOTH before opening either test."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime, timezone

from src.run import SOURCE, run_path


def digest(path):
    with Path(path).open('rb') as stream:
        checksum = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(chunk)
        return checksum.hexdigest()


def benchmark(run_id, csv, trials=50, bounded=False, split_reference=None, resume=False):
    import yaml
    root = run_path(run_id)
    if (root/'cancelled.json').exists():
        raise RuntimeError('Cancelled runs cannot be resumed')
    if resume:
        plan = json.loads((root/'preregistration.json').read_text())
        source_hashes = plan['source_hashes']
        raw_hash = plan['raw_sha256']
        split_reference = plan.get('split_reference')
        children = [root/name for name in ('stratified', 'time_ordered')]
        packages = subprocess.check_output([sys.executable, '-m', 'pip', 'freeze'], text=True)
        for child in children:
            if (child/'requirements.resolved.txt').read_text() != packages:
                raise RuntimeError('Resume package environment differs from registration')
    else:
        csv = Path(csv).resolve()
        if not csv.is_file():
            raise FileNotFoundError(csv)
        ignored = subprocess.run(['git', 'check-ignore', '-v', str(csv)], cwd=SOURCE, capture_output=True, text=True)
        if ignored.returncode:
            raise ValueError('Raw CSV must be gitignored before benchmarking')
        raw_hash = digest(csv)
        root = run_path(run_id)
        root.parent.mkdir(exist_ok=True)
        root.mkdir(exist_ok=False)
        source_hashes = {p.relative_to(SOURCE).as_posix(): digest(p) for p in (SOURCE/'src').rglob('*.py')}
        packages = subprocess.check_output([sys.executable, '-m', 'pip', 'freeze'], text=True)
        children = []
        for split in ('stratified', 'time_ordered'):
            child = root / split
            for folder in ('configs', 'data/raw', 'data/processed', 'models', 'reports/figures', 'docs', 'logs'):
                (child/folder).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(csv, child/'data/raw/creditcard.csv')
            if digest(child/'data/raw/creditcard.csv') != raw_hash:
                raise RuntimeError('CSV changed while copying')
            cfg = yaml.safe_load((SOURCE/'configs/experiment.yaml').read_text())
            cfg['project'].update(run_id=f'{run_id}/{split}', profile='ULB-benchmark', training_checkpoints=True)
            cfg['data'].update(require_real=True, raw_sha256=raw_hash, split_method=split)
            cfg['baselines']['trials'] = trials
            cfg['quantum']['trials'] = trials
            if bounded:
                cfg['data']['cv_folds'] = 3
                cfg['project']['seeds'] = [42, 43, 44]
                cfg['baselines'].update(full_rbf_max_rows=15000, svm_cache_mb=128, n_jobs=4)
                cfg['project']['compute_budget'] = '3-fold CV; 15,000-row stratified cap only for full-feature RBF-SVM; cache 128 MB; 4 estimator workers; BLAS/Torch threads 2'
    
            (child/'configs/experiment.yaml').write_text(yaml.safe_dump(cfg, sort_keys=False), encoding='utf-8')
            (child/'source_hashes.json').write_text(json.dumps(source_hashes, indent=2), encoding='utf-8')
            (child/'requirements.resolved.txt').write_text(packages, encoding='utf-8')
            children.append(child)
        plan = {'created_utc': datetime.now(timezone.utc).isoformat(), 'raw_sha256': raw_hash,
                'gitignore_evidence': ignored.stdout.strip(), 'source_hashes': source_hashes,
                'split_reference': str(Path(split_reference).resolve()) if split_reference else None,
                'budget_deviations': ['15 instead of 50 trials', '3 instead of 5 folds', '3 instead of 5 quantum seeds', 'Full-feature RBF-SVM stratified training cap 15000; cache 128 MB', 'Held-fold QSVM scoring chunked at 256 rows; identical kernel, no row reduction', 'No new circuit/scaling diagnostic sweep; requested predictive benchmark only'],
                'trials_per_model': trials, 'bounded': bounded, 'bootstrap_resamples': 2000,
                'test_policy': 'Freeze both split experiments before either evaluation; no retuning after test.',
                'split_caveat': 'Same source rows participate in different roles across splits; these are robustness views, not independent replications.',
                'config_hashes': {c.name: digest(c/'configs/experiment.yaml') for c in children}}
        (root/'preregistration.json').write_text(json.dumps(plan, indent=2), encoding='utf-8')
        print(f'Preregistered {root}; CSV SHA-256 {raw_hash}', flush=True)
    # OS releases this lock even if the controller crashes.
    controller_lock = (root/'controller.lock').open('a+b')
    if controller_lock.tell() == 0:
        controller_lock.write(b'0')
        controller_lock.flush()
    controller_lock.seek(0)
    if os.name == 'nt':
        import msvcrt
        msvcrt.locking(controller_lock.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(controller_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    def stage(child, module):
        if digest(child/'configs/experiment.yaml') != plan['config_hashes'][child.name]:
            raise RuntimeError('Preregistered config changed')
        for relative, sha in source_hashes.items():
            if digest(SOURCE/relative) != sha:
                raise RuntimeError(f'Preregistered source changed: {relative}')
        from src.benchmark_state import stage as checkpoint_stage
        checkpoint_stage(child, module, SOURCE, digest)
    for child in children:
        stage(child, 'data.prepare')
    if split_reference:
        import numpy as np
        reference = Path(split_reference)
        evidence = {}
        for child in children:
            reference_file = 'split_indices.npz' if child.name == 'stratified' else 'time_split_indices.npz'
            with np.load(reference/reference_file) as prior, np.load(child/'data/processed/split_indices.npz') as current:
                assert all(np.array_equal(prior[key], current[key]) for key in ('train', 'validation', 'test'))
            evidence[child.name] = 'All train/validation/test indices exactly match the cancelled run'
        (root/'split_identity.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
        print('Both split index sets match the original sealed split definitions', flush=True)
    # Only the requested benchmark stages; diagnostics are not part of model selection.
    for child in children:
        for module in ('hybrid.qsvm', 'baselines.train', 'hybrid.cascade'):
            stage(child, module)
    frozen = {c.name: digest(c/'reports/model_manifest.json') for c in children}
    (root/'both_frozen.json').write_text(json.dumps(frozen, indent=2), encoding='utf-8')
    for child in children:
        stage(child, 'evaluate.final')
        stage(child, 'evaluate.report')
        (child/'complete.json').write_text(json.dumps({'data_type': 'ULB creditcard.csv', 'split': child.name}), encoding='utf-8')
    lines = ['# ULB benchmark', '', f'Raw SHA-256: `{raw_hash}`.', '',
             'Both experiments were frozen before either test was evaluated. No test-based retuning.',
             'PR-AUC is average precision; 95% stratified percentile intervals condition on observed class counts and fitted models.',
             'Time-ordered results use the latest 20% of transactions; intervals do not model temporal dependence.',
             'Costs = missed fraud Amount + 5 per false positive. No operational cost-saving or quantum-advantage claim.', '',
             '| Split | Model | AP [95% interval] | Recall | FP | FN | Cost |',
             '|---|---|---|---:|---:|---:|---:|']
    for child in children:
        result = json.loads((child/'reports/results.json').read_text())
        for name in ('classical_only', 'quantum_only', 'cascade_quantum', 'cascade_rbf'):
            m = result['model_metrics'][name]
            lo, hi = m['average_precision_ci95']
            lines.append(f"| {child.name} | {name} | {m['average_precision']:.6f} [{lo:.6f}, {hi:.6f}] | {m['recall']:.6f} | {m['confusion_matrix'][0][1]} | {m['confusion_matrix'][1][0]} | {m['expected_cost']:.2f} |")
        lines += ['', f"{child.name}: {result['test_rows']} test rows, {result['test_frauds']} frauds."]
        for name, comparison in result['paired_stratified_bootstrap'].items():
            lines.append(f"- {name}: observed AP difference {comparison['difference']:.6f}, 95% interval {comparison['ci95']}; excludes zero: {comparison['interval_excludes_zero']}.")
        lines += ['']
    lines += ['Source: each split reports/results.json and reports/test_score_evidence.npz. All baseline results and thresholds are retained.',
              'The full-feature RBF-SVM uses a 15,000-row stratified cap in bounded runs; other full-strength models use the full training fold. This is a resource-limited comparison.',
              'The two split experiments share source rows and are not independent replications. Validation is reused for calibration, routing and thresholds; no post-test changes were made.']
    lines += ['', '## Budget deviations', '', *['- '+item for item in plan.get('budget_deviations', [])]]
    (root/'benchmark.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    print(f'Completed {root}/benchmark.md', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--csv')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--trials', type=int, default=50)
    parser.add_argument('--bounded', action='store_true')
    parser.add_argument('--split-reference')
    args = parser.parse_args()
    if args.trials < 1:
        parser.error('trials must be positive')
    if not args.resume and not args.csv:
        parser.error('--csv is required for a new run')
    benchmark(args.run_id, args.csv, args.trials, args.bounded, args.split_reference, args.resume)
