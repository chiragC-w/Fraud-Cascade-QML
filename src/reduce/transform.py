"""Fold-local feature reducers and quantum input scaling."""
from __future__ import annotations

import numpy as np
from functools import partial
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.decomposition import PCA
from sklearn.feature_selection import SelectKBest, mutual_info_classif
from sklearn.preprocessing import RobustScaler

from src.common import config, set_all_seeds


class LegitimateAutoencoder(BaseEstimator, TransformerMixin):
    def __init__(self, k=8, seed=42, epochs=20, hidden=16, lr=0.001):
        self.k, self.seed, self.epochs, self.hidden, self.lr = k, seed, epochs, hidden, lr

    def fit(self, X, y):
        import torch
        from torch import nn
        set_all_seeds(self.seed)
        X = np.asarray(X, dtype=np.float32)
        legit = torch.tensor(X[np.asarray(y) == 0])
        self.encoder_ = nn.Sequential(nn.Linear(X.shape[1], self.hidden), nn.ReLU(), nn.Linear(self.hidden, self.k))
        decoder = nn.Sequential(nn.Linear(self.k, self.hidden), nn.ReLU(), nn.Linear(self.hidden, X.shape[1]))
        net = nn.Sequential(self.encoder_, decoder)
        optim = torch.optim.Adam(net.parameters(), lr=self.lr)
        for _ in range(self.epochs):
            for batch in legit.split(256):
                optim.zero_grad()
                loss = ((net(batch) - batch) ** 2).mean()
                loss.backward()
                optim.step()
        self.encoder_.eval()
        return self

    def transform(self, X):
        import torch
        with torch.no_grad():
            return self.encoder_(torch.tensor(np.asarray(X, dtype=np.float32))).numpy()


class QuantumReducer(BaseEstimator, TransformerMixin):
    def __init__(self, method="mutual_info", k=8, gamma=0.25, seed=42,
                 clip=3.0, ae_epochs=20, ae_hidden=16, ae_lr=0.001):
        self.method, self.k, self.gamma, self.seed = method, k, gamma, seed
        self.clip, self.ae_epochs, self.ae_hidden, self.ae_lr = clip, ae_epochs, ae_hidden, ae_lr

    def fit(self, X, y):
        X = np.asarray(X)
        if self.method == "pca":
            self.reducer_ = PCA(n_components=self.k, random_state=self.seed)
            self.reducer_.fit(X)
        elif self.method == "mutual_info":
            self.reducer_ = SelectKBest(partial(mutual_info_classif, random_state=self.seed), k=self.k)
            self.reducer_.fit(X, y)
        elif self.method == "autoencoder":
            self.reducer_ = LegitimateAutoencoder(self.k, self.seed, self.ae_epochs, self.ae_hidden, self.ae_lr).fit(X, y)
        else:
            raise ValueError(self.method)
        self.scaler_ = RobustScaler().fit(self.reducer_.transform(X))
        self.fit_rows_ = len(X)
        return self

    def transform(self, X):
        reduced = self.reducer_.transform(np.asarray(X))
        return np.clip(self.scaler_.transform(reduced), -self.clip, self.clip) * self.gamma


def make_reducer(method, k, gamma, seed):
    cfg = config()["reduce"]
    base = config()["baselines"]
    return QuantumReducer(method, k, gamma, seed, cfg["clip"], base["autoencoder_epochs"],
                          base["autoencoder_hidden"], base["autoencoder_lr"])
