"""Measured circuit and concentration diagnostics; no claimed advantage."""
from __future__ import annotations

import argparse
import time

import numpy as np
from qiskit import transpile
from qiskit_aer import AerSimulator
from qiskit_aer.noise import NoiseModel, depolarizing_error

from src.common import ROOT, config, require_unfrozen, write_json
from src.quantum.feature_maps import circuit, kernel, memory_bytes_per_state


def run():
    require_unfrozen()
    cfg = config()
    qcfg = cfg["quantum"]
    out = ROOT / cfg["paths"]["reports"]
    circuits = {}
    for name in qcfg["maps"]:
        qc = circuit(qcfg_k := cfg["reduce"]["default_k"], qcfg["reps"], name)
        compiled = transpile(qc, basis_gates=["rz", "sx", "x", "cx"], optimization_level=1, seed_transpiler=cfg["project"]["seed"])
        operations = {str(key): int(value) for key, value in compiled.count_ops().items()}
        circuits[name] = {"qubits": qcfg_k, "depth": compiled.depth(), "two_qubit_gates": int(operations.get("cx", 0)),
                          "operations": operations, "state_memory_bytes": memory_bytes_per_state(qcfg_k), "backend": "ideal"}
        try:
            drawing = qc.draw(output="text").single_string()
            (out / "figures" / f"circuit_{name}.txt").write_text(drawing, encoding="utf-8")
        except Exception:
            pass
    rng = np.random.default_rng(qcfg["concentration_seed"])
    X = rng.normal(size=(qcfg["concentration_samples"], cfg["reduce"]["default_k"]))
    concentration = {}
    for gamma in qcfg["gamma_values"]:
        concentration[str(gamma)] = {}
        for name in ("zz_linear", "zz_default"):
            began = time.perf_counter()
            K = kernel(X * gamma, map_name=name, chunk_rows=qcfg["chunk_rows"])
            off = K[np.triu_indices(len(K), 1)]
            concentration[str(gamma)][name] = {"mean": float(off.mean()), "std": float(off.std()),
                                                "seconds": time.perf_counter() - began, "backend": "ideal"}
    noise = NoiseModel()
    noise.add_all_qubit_quantum_error(depolarizing_error(qcfg["one_qubit_depolarizing"], 1), ["sx"])
    noise.add_all_qubit_quantum_error(depolarizing_error(qcfg["two_qubit_depolarizing"], 2), ["cx"])
    simulator = AerSimulator(noise_model=noise, seed_simulator=cfg["project"]["seed"])
    sample = X[:qcfg["noise_sample_rows"]] * qcfg["gamma_values"][1]
    feature = circuit(cfg["reduce"]["default_k"], qcfg["reps"], "zz_linear")
    circuits_to_run = []
    for i in range(len(sample)):
        for j in range(i + 1, len(sample)):
            overlap = feature.assign_parameters(sample[i]).compose(feature.assign_parameters(sample[j]).inverse())
            overlap.measure_all()
            circuits_to_run.append(overlap)
    compiled = transpile(circuits_to_run, simulator, optimization_level=1, seed_transpiler=cfg["project"]["seed"])
    shots = qcfg["noise_shots"]
    began = time.perf_counter()
    noisy_result = simulator.run(compiled, shots=shots, seed_simulator=cfg["project"]["seed"]).result()
    noisy_values = np.array([noisy_result.get_counts(i).get("0" * len(sample[0]), 0) / shots for i in range(len(compiled))])
    noisy = {"backend": "noisy", "shots": shots, "mean_off_diagonal": float(noisy_values.mean()),
             "std_off_diagonal": float(noisy_values.std()), "seconds": time.perf_counter() - began,
             "one_qubit_depolarizing": qcfg["one_qubit_depolarizing"],
             "two_qubit_depolarizing": qcfg["two_qubit_depolarizing"]}
    payload = {"data_type": cfg["project"]["synthetic_label"], "circuits": circuits,
               "concentration": concentration, "noisy_overlap_study": noisy,
               "transpiler_seed": cfg["project"]["seed"]}
    write_json(out / "circuit_stats.json", payload)
    return payload


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    print(run()["data_type"])
