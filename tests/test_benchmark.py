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


def test_full_rbf_cap_is_fit_only_and_stratified(monkeypatch):
    from src.baselines import train
    from src.common import config
    cfg = config()
    cfg['baselines'].update(full_rbf_max_rows=100, svm_cache_mb=128)
    monkeypatch.setattr(train, 'config', lambda: cfg)
    X = np.random.default_rng(1).normal(size=(400, 8))
    y = np.array([0]*360 + [1]*40)
    observed = {}
    original = train.make_model
    def capture(name, params, seed, labels):
        observed['rows'] = len(labels)
        observed['frauds'] = int(labels.sum())
        return original(name, params, seed, labels)
    monkeypatch.setattr(train, 'make_model', capture)
    model = train.fit_candidate('rbf_svm', {'C':1, 'gamma':.1}, X, y, 42, 'full_strength')
    assert observed == {'rows':100, 'frauds':10}
    assert model['model'].cache_size == 128
    assert len(train._score(model, X)) == 400


def test_chunked_qsvm_matches_full_kernel():
    from sklearn.svm import SVC
    from src.quantum.feature_maps import states
    from src.hybrid.qsvm import chunked_kernel_scores
    from src.common import config
    cfg = config()
    cfg['quantum']['chunk_rows'] = 3
    X = np.random.default_rng(42).normal(size=(15, 4))*.1
    psi = states(X)
    K = abs(psi.conj()@psi.T)**2
    svc = SVC(kernel='precomputed').fit(K, np.array([0,1,0]*5))
    assert np.allclose(chunked_kernel_scores(svc, psi, X, cfg), svc.decision_function(K), atol=1e-10)


def test_training_checkpoint_reuses_work_and_rejects_changed_identity(tmp_path, monkeypatch):
    from src import checkpoints
    monkeypatch.setattr(checkpoints, 'ROOT', tmp_path)
    monkeypatch.setattr(checkpoints, 'config', lambda: {'project': {'training_checkpoints': True}})
    monkeypatch.setattr(checkpoints, 'require_unfrozen', lambda: None)
    monkeypatch.setattr(checkpoints, 'identity', lambda: {'config': 'first'})
    assert checkpoints.cached('fold', lambda: 42) == 42
    assert checkpoints.cached('fold', lambda: pytest.fail('recomputed completed fold')) == 42
    monkeypatch.setattr(checkpoints, 'identity', lambda: {'config': 'changed'})
    with pytest.raises(RuntimeError, match='provenance'):
        checkpoints.cached('fold', lambda: 12)


def test_completed_stage_is_not_executed_again(tmp_path):
    from src.benchmark_state import stage, atomic_json
    from src.benchmark import digest
    (tmp_path/'reports').mkdir()
    output = tmp_path/'reports/selection.json'
    output.write_text('{}')
    atomic_json(tmp_path/'checkpoints/stages/not.a.real.module.json', {'outputs': {'reports/selection.json': digest(output)}})
    stage(tmp_path, 'not.a.real.module', tmp_path, digest)
    output.write_text('{"changed":true}')
    with pytest.raises(RuntimeError, match='artifact changed'):
        stage(tmp_path, 'not.a.real.module', tmp_path, digest)
