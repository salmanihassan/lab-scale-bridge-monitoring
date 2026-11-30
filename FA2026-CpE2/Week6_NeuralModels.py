"""
Week6_NeuralModels.py
Fall CpE-2: Anomaly Detection for CC3220SF Vibration Test Rig — Week 6
Dimitri Cromarty | Howard University CEA | Design for Dependability Lab

Compact neural detectors (shallow MLP classifiers) on twin-referenced residual windows.

    TwinBaseline     expected value and tolerance of each packet channel, fit on clean training
                     packets. Nothing in the clean packets predicts temperature or humidity
                     (no dependence on PWM duty, sequence number or each other), so the
                     expectation is constant. The class is the place to plug in a
                     condition-dependent twin when one exists for these channels.
    residual windows four features per window of the last W packets: mean and standard
                     deviation of the temperature residual and of the humidity residual,
                     where residual = (measured - expected) / tolerance.
    MLPDetector      small MLP with L2 weight decay, class-balanced training and early stopping
                     on a validation block that never overlaps the training data.

Splits are by seq range, as in Week 5 (the firmware sensor read is an unseeded rand(), so
every clean session repeats the same values at the same seq_num):
    TRAIN  packets with seq <= 254, plus the attacked copies built on them
    TUNE   first half of the remaining packets, plus attacked copies  (early stopping, threshold)
    TEST   second half of the remaining packets, plus attacked copies
"""

import copy
import numpy as np
import pandas as pd
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import log_loss, roc_auc_score

from Week5_UnsupervisedModels import (HELD_SESSION, TRAIN_MAX_SEQ, SEED, WINDOWS, window_features,
                                      threshold_for_far, roc_points)

CHANNELS = ["temp_c", "humidity"]


# ------------------------------------------------------------------ twin

class TwinBaseline:
    def fit(self, clean):
        self.mu = clean[CHANNELS].mean()
        self.sd = clean[CHANNELS].std()
        return self

    def expected(self, packets):
        return pd.DataFrame({c: self.mu[c] for c in CHANNELS}, index=packets.index)

    def residual(self, packets):
        return (packets[CHANNELS] - self.expected(packets)) / self.sd


def residual_windows(twin, packets, W):
    r = twin.residual(packets)
    return window_features(r.temp_c, r.humidity, W)


def raw_windows(packets, W):
    return window_features(packets.temp_c, packets.humidity, W)


FEATS = ["mean_t", "mean_h", "std_t", "std_h"]


# ------------------------------------------------------------------ splits

def build_supervised_splits(df):
    """Clean packets and per-condition attack streams for train / tune / test (seq-range split)."""
    clean = df[~df.is_attack]
    held = clean[clean.session == HELD_SESSION].sort_values("packet_id").reset_index(drop=True)
    assert held.seq_num.is_monotonic_increasing
    n_train = int((held.seq_num <= TRAIN_MAX_SEQ).sum())
    tune_end = n_train + (len(held) - n_train) // 2
    pos = {pid: i for i, pid in enumerate(held.packet_id)}
    att = df[df.is_attack & (df.base_session == HELD_SESSION)].copy()
    att["pos"] = att.base_packet_id.map(pos)
    bounds = {"train": (0, n_train), "tune": (n_train, tune_end), "test": (tune_end, len(held))}
    out = {"clean": {k: held.iloc[a:b].reset_index(drop=True) for k, (a, b) in bounds.items()}, "attacks": {}}
    for key, g in att.groupby(["family", "channel", "severity"]):
        g = g.sort_values("pos")
        out["attacks"][key] = {k: g[(g.pos >= a) & (g.pos < b)].reset_index(drop=True) for k, (a, b) in bounds.items()}
    return out


def make_xy(featurize, splits, part, keys):
    """Windows and labels for one part ('train', 'tune' or 'test'). Windows never cross a stream boundary."""
    f0 = featurize(splits["clean"][part])
    X, y, cond = [f0[FEATS].values], [np.zeros(len(f0))], [["clean"] * len(f0)]
    for k in keys:
        f = featurize(splits["attacks"][k][part])
        X.append(f[FEATS].values); y.append(np.ones(len(f))); cond.append([k] * len(f))
    cond = [c for block in cond for c in block]
    return np.vstack(X), np.concatenate(y), cond


# ------------------------------------------------------------------ model

def balanced_weights(y):
    n1, n0 = (y == 1).sum(), (y == 0).sum()
    return np.where(y == 1, 0.5 / n1, 0.5 / n0) * len(y)


def balance_by_repeat(X, y):
    n1, n0 = int((y == 1).sum()), int((y == 0).sum())
    if n1 > n0:
        X = np.vstack([X[y == 1], np.repeat(X[y == 0], int(round(n1 / n0)), axis=0)])
        y = np.r_[np.ones(n1), np.zeros(n0 * int(round(n1 / n0)))]
    return X, y


class MLPDetector:
    def __init__(self, hidden, alpha=1e-2, lr=0.01, max_epochs=300, patience=30, seed=SEED):
        self.hidden, self.alpha, self.lr = tuple(hidden), alpha, lr
        self.max_epochs, self.patience, self.seed = max_epochs, patience, seed

    @property
    def name(self):
        return "MLP " + "-".join(str(h) for h in self.hidden)

    def fit(self, Xtr, ytr, Xva, yva):
        self.scaler = StandardScaler().fit(Xtr)
        Xs, Xv = self.scaler.transform(Xtr), self.scaler.transform(Xva)
        Xb, yb = balance_by_repeat(Xs, ytr)
        w_tr, w_va = balanced_weights(ytr), balanced_weights(yva)
        model = MLPClassifier(hidden_layer_sizes=self.hidden, alpha=self.alpha, learning_rate_init=self.lr,
                              batch_size=64, random_state=self.seed)
        rng = np.random.default_rng(self.seed)
        best, best_model, wait, self.history = np.inf, None, 0, []
        for epoch in range(self.max_epochs):
            idx = rng.permutation(len(Xb))
            model.partial_fit(Xb[idx], yb[idx], classes=np.array([0, 1]))
            l_tr = log_loss(ytr, model.predict_proba(Xs)[:, 1], sample_weight=w_tr, labels=[0, 1])
            l_va = log_loss(yva, model.predict_proba(Xv)[:, 1], sample_weight=w_va, labels=[0, 1])
            self.history.append((l_tr, l_va))
            if l_va < best - 1e-4:
                best, best_model, wait, self.best_epoch = l_va, copy.deepcopy(model), 0, epoch + 1
            else:
                wait += 1
                if wait >= self.patience:
                    break
        self.model = best_model
        self.n_params = sum(c.size for c in best_model.coefs_) + sum(b.size for b in best_model.intercepts_)
        return self

    def score(self, X):
        return self.model.predict_proba(self.scaler.transform(X))[:, 1]


def operating_point(clean_scores_tune, clean_scores_test, attack_scores_by_cond, far=0.02):
    """Threshold at `far` on tuning clean windows, applied unchanged to test."""
    thr = threshold_for_far(clean_scores_tune, far)
    rec = {k: float((s > thr).mean()) for k, s in attack_scores_by_cond.items()}
    return {"threshold": thr, "test_far": float((clean_scores_test > thr).mean()),
            "recall_all": float(np.mean(list(rec.values()))), "recall_by_cond": rec}
