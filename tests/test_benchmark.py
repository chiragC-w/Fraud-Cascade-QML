import numpy as np
import pytest


def test_real_run_never_falls_back_to_synthetic(tmp_path, monkeypatch):
    from src.data import prepare
    from src.common import config
    cfg = config()
    cfg['data']['require_real'] = True
    monkeypatch.setattr(prepare, 'ROOT', tmp_path)
    monkeypatch.setattr(prepare, 'config', lambda: cfg)
    monkeypatch.setattr(prepare, 'require_unfrozen', lambda: None)
    with pytest.raises(FileNotFoundError, match='Explicit real-data'):
        prepare.prepare()


def test_time_ordered_split_is_actually_used(tmp_path, monkeypatch):
    from src.data import prepare
    from src.common import config
    cfg = config()
    cfg['data'].update(split_method='time_ordered', synthetic_rows=1000, synthetic_fraud_rate=.05)
    monkeypatch.setattr(prepare, 'ROOT', tmp_path)
    monkeypatch.setattr(prepare, 'config', lambda: cfg)
    monkeypatch.setattr(prepare, 'require_unfrozen', lambda: None)
    (tmp_path/'docs').mkdir()
    metadata = prepare.prepare()
    with np.load(tmp_path/'data/processed/split_indices.npz') as splits:
        assert np.array_equal(splits['train'], np.arange(600))
        assert np.array_equal(splits['validation'], np.arange(600, 800))
        assert np.array_equal(splits['test'], np.arange(800, 1000))
    assert metadata['split_method'] == 'time_ordered'


def test_ap_intervals_use_shared_stratified_draws():
    from src.evaluate.final import _bootstrap
    from src.common import config
    cfg = config()
    cfg['evaluation']['bootstrap_resamples'] = 20
    y = np.array([0, 0, 1, 1])
    scores = {name: np.array([.1, .2, .8, .9]) for name in
              ['cascade_quantum', 'classical_only', 'cascade_rbf', 'quantum_only', 'like_for_like/rbf_svm']}
    comparisons, intervals = _bootstrap(y, scores, cfg, include_intervals=True)
    assert all(value == [1., 1.] for value in intervals.values())
    assert all(value['ci95'] == [0., 0.] for value in comparisons.values())
