"""Verified stage checkpoints and process ownership for the ULB runner."""
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import psutil


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2), encoding='utf-8')
    os.replace(temp, path)


def snapshot(child, digest):
    return {p.relative_to(child).as_posix(): digest(p)
            for folder in ('data', 'models', 'reports', 'docs', 'checkpoints/training')
            for p in (child/folder).rglob('*') if p.is_file() and p.suffix != '.tmp'}


def stage(child, module, source, digest):
    checkpoint = child/'checkpoints/stages'/f'{module}.json'
    if checkpoint.exists():
        saved = json.loads(checkpoint.read_text())
        for relative, sha in saved['outputs'].items():
            if digest(child/relative) != sha:
                raise RuntimeError(f'Completed stage artifact changed: {relative}')
        print(f'{child.name}: resumed completed {module}', flush=True)
        return
    active = child/'checkpoints/active.json'
    if active.exists():
        prior = json.loads(active.read_text())
        try:
            process = psutil.Process(prior['pid'])
            if process.create_time() == prior['created'] and process.is_running():
                raise RuntimeError('A stage process is still running; refusing concurrent resume')
        except psutil.NoSuchProcess:
            pass
    before = snapshot(child, digest)
    env = {**os.environ, 'FRAUD_CASCADE_QML_RUN_ROOT': str(child.resolve()), 'PYTHONUNBUFFERED': '1',
           'OMP_NUM_THREADS': '2', 'MKL_NUM_THREADS': '2', 'OPENBLAS_NUM_THREADS': '2'}
    command = [sys.executable, '-m', f'src.{module}']
    reports = child/'reports'
    if module == 'evaluate.final' and (reports/'evaluation_started.json').exists():
        if (reports/'results.json').exists():
            command = None
        elif (reports/'evaluation_pending.json').exists():
            command += ['--resume-evidence']
        else:
            raise RuntimeError('Evaluation was interrupted before evidence checkpoint; test will not be reopened')
    if module == 'hybrid.cascade' and (reports/'freeze_marker.json').exists():
        manifest = json.loads((reports/'model_manifest.json').read_text())
        marker = json.loads((reports/'freeze_marker.json').read_text())
        if digest(reports/'model_manifest.json') != marker['manifest_sha256']:
            raise RuntimeError('Interrupted freeze has invalid manifest')
        for relative, sha in manifest['artifacts'].items():
            if digest(child/relative) != sha:
                raise RuntimeError('Interrupted freeze artifact mismatch')
        command = None
    if module == 'evaluate.report' and (reports/'performance_report.md').exists():
        raise RuntimeError('Report exists without stage checkpoint; preserve and inspect it before continuing')
    if command:
        log_path = child/'logs'/f'{module}-{uuid.uuid4().hex[:8]}.log'
        print(f'{child.name}: {module}; log {log_path.name}', flush=True)
        with log_path.open('x', encoding='utf-8') as log:
            process = subprocess.Popen(command, cwd=source, env=env, stdout=log, stderr=subprocess.STDOUT)
            atomic_json(active, {'pid': process.pid, 'created': psutil.Process(process.pid).create_time(), 'stage': module})
            code = process.wait()
        if code:
            raise subprocess.CalledProcessError(code, command)
    after = snapshot(child, digest)
    outputs = {k: v for k, v in after.items() if before.get(k) != v}
    if command is None:
        outputs = {k: v for k, v in after.items() if k.startswith(('reports/', 'models/'))}
    atomic_json(checkpoint, {'stage': module, 'outputs': outputs})
