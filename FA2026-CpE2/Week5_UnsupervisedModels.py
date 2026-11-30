"""
Week5_UnsupervisedModels.py
Fall CpE-2: Anomaly Detection for CC3220SF Vibration Test Rig — Week 5
Dimitri Cromarty | Howard University CEA | Design for Dependability Lab

Unsupervised detectors trained on clean Fall CpE-1 packets only. Each detector
scores a window of the last W packets, using four features per window:
mean and standard deviation of temperature and of humidity.

    IForestScorer       Isolation Forest, score = -score_samples
    AutoencoderScorer   MLP autoencoder (scikit-learn), score = reconstruction MSE
    WindowZScorer       Week 4 window-mean z-score, kept as the reference to compare against

Splits. The firmware sensor read is an unseeded rand(), so every clean session replays the
same temperature and humidity at the same seq_num. Sessions S20260501-01, -03 and -04 are
subsets of session S20260501-02, so the only unique clean data is session 02 (428 packets,
seq 1-582). Splits are therefore by seq range, not by session:
    TRAIN  clean packets with seq <= 254 (the packets the other sessions also contain)
    TUNE   first half of the remaining packets (seq > 254), plus A1.1 temperature attacks built on them
    TEST   second half of the remaining packets, plus every attack condition built on them
No packet in TUNE or TEST has values that appear in TRAIN.
"""

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import roc_auc_score, roc_curve

SEED = 0
WINDOWS = (10, 30, 50)
FEATS = ["mean_t", "mean_h", "std_t", "std_h"]
HELD_SESSION = "S20260501-02"
TRAIN_MAX_SEQ = 254


# ------------------------------------------------------------------ features

def window_features(temp, hum, W):
    """One row per full window of the last W packets. 'end' is the position of the last packet."""
    t, h = pd.Series(np.asarray(temp, float)), pd.Series(np.asarray(hum, float))
    f = pd.DataFrame({"mean_t": t.rolling(W).mean(), "mean_h": h.rolling(W).mean(),
                      "std_t": t.rolling(W).std(), "std_h": h.rolling(W).std()}).dropna()
    f.insert(0, "end", f.index.values)
    return f.reset_index(drop=True)


# ------------------------------------------------------------------ scorers

class IForestScorer:
    name = "Isolation Forest"

    def fit(self, X):
        self.scaler = StandardScaler().fit(X)
        self.model = IsolationForest(n_estimators=300, random_state=SEED).fit(self.scaler.transform(X))
        return self

    def score(self, X):
        return -self.model.score_samples(self.scaler.transform(X))


class AutoencoderScorer:
    name = "Autoencoder"

    def fit(self, X):
        self.scaler = StandardScaler().fit(X)
        Xs = self.scaler.transform(X)
        self.model = MLPRegressor(hidden_layer_sizes=(8, 2, 8), activation="tanh", alpha=1e-3,
                                  max_iter=3000, random_state=SEED).fit(Xs, Xs)
        return self

    def score(self, X):
        Xs = self.scaler.transform(X)
        return ((Xs - self.model.predict(Xs)) ** 2).mean(axis=1)


class WindowZScorer:
    name = "Window z (Week 4 rule)"

    def __init__(self, W):
        self.W = W

    def fit(self, X):
        X = pd.DataFrame(X, columns=FEATS)
        self.mu = X[["mean_t", "mean_h"]].mean().values
        self.sd = X[["std_t", "std_h"]].mean().values
        return self

    def score(self, X):
        X = pd.DataFrame(X, columns=FEATS)
        z = (X[["mean_t", "mean_h"]].values - self.mu) / (self.sd / np.sqrt(self.W))
        return np.abs(z).max(axis=1)


def make_scorer(kind, W):
    return {"iforest": IForestScorer, "autoencoder": AutoencoderScorer}.get(kind, lambda: WindowZScorer(W))()


# ------------------------------------------------------------------ splits

def build_splits(df):
    """Seq-range split of the unique clean data, plus attack streams per condition.

    'train' is a one-element list so train_windows() can take it unchanged.
    """
    clean = df[~df.is_attack]
    held = clean[clean.session == HELD_SESSION].sort_values("packet_id").reset_index(drop=True)
    assert held.seq_num.is_monotonic_increasing
    n_train = int((held.seq_num <= TRAIN_MAX_SEQ).sum())
    tune_end = n_train + (len(held) - n_train) // 2
    pos = {pid: i for i, pid in enumerate(held.packet_id)}
    att = df[df.is_attack & (df.base_session == HELD_SESSION)].copy()
    att["pos"] = att.base_packet_id.map(pos)
    streams = {}
    for key, g in att.groupby(["family", "channel", "severity"]):
        g = g.sort_values("pos")
        streams[key] = {"tune": g[(g.pos >= n_train) & (g.pos < tune_end)].reset_index(drop=True),
                        "test": g[g.pos >= tune_end].reset_index(drop=True)}
    return {"train": [held.iloc[:n_train]],
            "tune_clean": held.iloc[n_train:tune_end].reset_index(drop=True),
            "test_clean": held.iloc[tune_end:].reset_index(drop=True), "streams": streams}


def train_windows(train_sessions, W):
    parts = [window_features(s.temp_c, s.humidity, W) for s in train_sessions if len(s) >= W]
    return pd.concat(parts)[FEATS].values


def scores_of(scorer, packets, W):
    f = window_features(packets.temp_c, packets.humidity, W)
    return f["end"].values, scorer.score(f[FEATS].values)


def is_tuning_attack(key):
    return key[0] == "A1.1" and key[1] == "temperature_c"


# ------------------------------------------------------------------ threshold, metrics

def threshold_for_far(clean_scores, far):
    """Smallest threshold whose false-alarm rate on the clean scores is at most far."""
    return float(np.quantile(clean_scores, 1 - far, method="higher"))


def roc_points(clean_scores, attack_scores):
    y = np.r_[np.zeros(len(clean_scores)), np.ones(len(attack_scores))]
    s = np.r_[clean_scores, attack_scores]
    fpr, tpr, _ = roc_curve(y, s)
    return fpr, tpr, roc_auc_score(y, s)


# ------------------------------------------------------------------ latency

def detection_latency(scorer, thr, W, clean_test, attack_test, onsets=(50, 60, 70)):
    """Splice a clean stream into its attacked version at each onset and time the first alarm.

    Both streams cover the same base packets, so packet k of the attack stream is the
    attacked copy of clean packet k. Latency counts from the onset packet to the first
    alarm at or after it. An alarm counts only if the same window on the unspliced clean
    stream stays quiet, so a false alarm already in progress at the onset is not credited
    as a detection. Returns one row per onset with NaN when no alarm occurs.
    """
    rows = []
    _, clean_sc = scores_of(scorer, clean_test, W)
    for k in onsets:
        temp = np.r_[clean_test.temp_c.values[:k], attack_test.temp_c.values[k:]]
        hum = np.r_[clean_test.humidity.values[:k], attack_test.humidity.values[k:]]
        ts = clean_test.timestamp_ms.values
        end, sc = scores_of(scorer, pd.DataFrame({"temp_c": temp, "humidity": hum}), W)
        hit = end[(sc > thr) & (clean_sc <= thr) & (end >= k)]
        if len(hit):
            rows.append({"onset": k, "packets": int(hit[0] - k), "seconds": (ts[hit[0]] - ts[k]) / 1000.0})
        else:
            rows.append({"onset": k, "packets": np.nan, "seconds": np.nan})
    return pd.DataFrame(rows)
