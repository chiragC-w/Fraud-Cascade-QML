"""Atomic, run-local training checkpoints; never used to reopen a holdout."""
from functools import lru_cache
import hashlib
import json
import os

import joblib

from src.common import ROOT, CONFIG, config, sha256, require_unfrozen


@lru_cache(maxsize=1)
def identity():
    paths = [CONFIG, ROOT/'source_hashes.json', ROOT/'requirements.resolved.txt',
             ROOT/'data/processed/split_indices.npz', ROOT/'data/processed/features.npz',
             ROOT/'data/processed/development_labels.npz']
    return {str(p.relative_to(ROOT)): sha256(p) for p in paths}


def cached(key, compute):
    if not config()['project'].get('training_checkpoints', False):
        return compute()
    require_unfrozen()
    folder = ROOT/'checkpoints/training'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/(hashlib.sha256(key.encode()).hexdigest()+'.joblib')
    expected = identity()
    if path.exists():
        record = joblib.load(path)
        if record['identity'] != expected or record['key'] != key:
            raise RuntimeError('Checkpoint provenance mismatch')
        print(f'Resumed {key}', flush=True)
        return record['value']
    value = compute()
    temporary = path.with_suffix('.tmp')
    joblib.dump({'identity': expected, 'key': key, 'value': value}, temporary)
    os.replace(temporary, path)
    print(f'Checkpointed {key}', flush=True)
    return value
