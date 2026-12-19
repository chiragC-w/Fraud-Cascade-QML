"""Read-only registry for operator-selected, trusted frozen artifacts."""
import json
from pathlib import Path
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import joblib
import numpy as np
import pandas as pd
import yaml

from src.common import sha256
from src.serve.runtime import report
from src.baselines.train import _score
from src.data.prepare import SCHEMA, features
from src.hybrid.cascade import probability
from src.hybrid.qsvm import quadratic_scores


class FrozenModel:
    def __init__(self, root):
        root = Path(root).resolve()
        manifest_path = root/'reports/model_manifest.json'
        marker = json.loads((root/'reports/freeze_marker.json').read_text())
        self.version = sha256(manifest_path)
        if marker['manifest_sha256'] != self.version:
            raise ValueError('Manifest hash mismatch')
        manifest = json.loads(manifest_path.read_text())
        if not (root/'complete.json').is_file():
            raise ValueError('Run is incomplete')
        self.settings = manifest['frozen_thresholds']
        artifacts = manifest['artifacts']
        self.files = {path: self.signature(path) for path in (
            manifest_path, root/'complete.json', root/'reports/freeze_marker.json'
        )}
        for relative, digest in artifacts.items():
            path = (root/relative).resolve()
            if not path.is_relative_to(root):
                raise ValueError('Artifact outside run')
            self.files[root/relative] = self.signature(path)
            if sha256(path) != digest:
                raise ValueError('Frozen artifact hash mismatch')
        def required(relative):
            path = (root/relative).resolve()
            if not path.is_relative_to(root) or relative not in artifacts:
                raise ValueError('Loaded artifact is not covered by manifest')
            return path
        self.cfg = yaml.safe_load(required('configs/experiment.yaml').read_text())
        self.stage = joblib.load(required(self.settings['stage1']['model']))
        self.cal = joblib.load(required('models/cascade_calibrators.joblib'))
        self.quantum = joblib.load(required(f"models/qsvm_seed_{self.cfg['project']['seed']}.joblib"))
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='quantum')
        self.quantum_slot = threading.BoundedSemaphore(1)

    @staticmethod
    def signature(path):
        stat = path.stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns

    def check_artifacts(self):
        # Readiness checks metadata. Startup and reload hash the entire manifest.
        for path, expected in self.files.items():
            if self.signature(path) != expected:
                raise ValueError("Frozen artifact changed")

    def quantum_probability(self, X):
        model = self.quantum
        raw = quadratic_scores(model['reducer'].transform(X), model, self.cfg['quantum']['chunk_rows'])
        return probability(model['calibrator'], raw)

    def score(self, transaction, mode='classical', *, include_stage1=False):
        if mode not in {'classical', 'quantum'}:
            raise ValueError('Unknown scoring mode')
        started = time.perf_counter()
        row = {'Time': transaction.Time, 'Amount': transaction.Amount, 'Class': 0,
               **{f'V{i+1}': v for i,v in enumerate(transaction.V)}}
        # Class is a constant required by the existing feature function; input labels never enter here.
        X = features(pd.DataFrame([row], columns=SCHEMA), self.cfg['data']['time_period_seconds']).to_numpy(dtype=float)
        stage_values = probability(self.cal['stage'], _score(self.stage, X))
        stage_score = float(stage_values[0])
        if not np.isfinite(stage_score) or not 0 <= stage_score <= 1:
            raise ValueError('Invalid Stage-1 probability')
        value, route, events = stage_score, 'classical', []
        band = self.settings['quantum_cascade']
        if mode == 'quantum' and bool(((stage_values >= band['low']) & (stage_values <= band['high']))[0]):
            if float(np.max(np.abs(self.stage['prepare'].transform(X)))) > self.cfg['hybrid']['drift_max_mean_shift']:
                route = 'drift_fallback'
            elif not self.quantum_slot.acquire(blocking=False):
                route = 'quantum_busy_fallback'
            else:
                def quantum_call():
                    try:
                        return self.quantum_probability(X)
                    finally:
                        self.quantum_slot.release()
                try:
                    future = self.executor.submit(quantum_call)
                except Exception as exc:
                    report("quantum_submission_failed", exc)
                    self.quantum_slot.release()
                    future = None
                try:
                    if future is None:
                        raise RuntimeError("Quantum executor unavailable")
                    second = np.asarray(future.result(timeout=self.cfg['hybrid']['timeout_seconds']))
                    if second.shape != (1,) or not np.isfinite(second).all() or not 0 <= second[0] <= 1:
                        raise ValueError('Invalid quantum probability')
                    combined = self.cal['quantum_combiner'].predict_proba(np.column_stack([stage_values, second]))[:,1]
                    # Match the frozen cascade's assignment into the Stage-1 score array.
                    value = float(np.asarray(combined, dtype=stage_values.dtype)[0])
                    if not np.isfinite(value) or not 0 <= value <= 1:
                        raise ValueError('Invalid combined probability')
                    route = 'quantum'
                except Exception as exc:
                    report("quantum_fallback", exc)
                    value, route = stage_score, 'quantum_fallback'
            if 'fallback' in route:
                events.append(route)
        threshold_set = self.settings['stage1_thresholds'] if mode == 'classical' or 'fallback' in route else band['thresholds']
        threshold = threshold_set[self.settings['deployment_threshold_strategy']]
        result = {'score': value, 'decision': 'review' if np.asarray([value], dtype=stage_values.dtype)[0] >= threshold else 'legitimate',
                'stage_used': route, 'model_version': self.version,
                'latency_ms': (time.perf_counter()-started)*1000}
        if include_stage1:
            result['stage1'] = stage_score
        return result, events

    def close(self):
        self.executor.shutdown(wait=False, cancel_futures=True)


class ModelRegistry:
    def __init__(self, runs_root, choices):
        self.runs_root = Path(runs_root).resolve()
        self.choices = choices
        self.loaded = {}
        self.lock = threading.Lock()

    def get(self, name):
        if name not in self.choices:
            raise KeyError('Unknown model')
        with self.lock:
            if name not in self.loaded:
                root = (self.runs_root/self.choices[name]).resolve()
                if root == self.runs_root or not root.is_relative_to(self.runs_root):
                    raise ValueError('Run path escapes registry')
                self.loaded[name] = FrozenModel(root)
            return self.loaded[name]

    def close(self):
        for model in self.loaded.values():
            model.close()
