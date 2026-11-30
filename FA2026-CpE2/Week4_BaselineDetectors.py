"""
Week4_BaselineDetectors.py
Fall CpE-2: Anomaly Detection for CC3220SF Vibration Test Rig — Week 4
Dimitri Cromarty | Howard University CEA | Design for Dependability Lab

Simple rule-based and statistical-threshold baselines, plus the evaluation
helpers used to benchmark them.

Packet-level detectors (Spring CpE-1 log, one row per packet):
    crypto_verdict     the receiver's own ACCEPT/REJECT/SKIP result
    payload_validity   decrypted payload parses and DUTY is in spec
    missing_fields     seq_num or timestamp_ms absent
    continuity_live    seq/timing continuity over packets a live receiver sees
    timing_zscore      robust z-score of the inter-arrival interval

Sensor-level detectors (ME-2 baseline runs, synthetic attacks):
    RangeCheckDetector      static min/max per sensor, ignores operating condition
    TwinThresholdDetector   |twin z-score| > k, conditioned on load and PWM

Thresholds come from earlier project code, not from tuning on the benchmark:
    750 ms jitter tolerance and 7000-10000 us duty range: Sp2026-CpE1 validate.py
    3 sigma twin threshold: Week 3 false-alarm analysis
"""

import re
import numpy as np
import pandas as pd

from Week3_FeatureExtractor import DigitalTwinInterface, FeatureExtractor

NOMINAL_INTERVAL_MS = 3000
JITTER_TOL_MS = 750
DUTY_MIN, DUTY_MAX = 7000, 10000
_PAYLOAD = re.compile(r"^SEQ=(\d+),TS=(\d+),DUTY=(\d+)$")


def wilson(k, n, z=1.96):
    """95% Wilson score interval for a proportion k/n."""
    if n == 0:
        return (np.nan, np.nan)
    p = k / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    half = z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def evaluate(y_true, y_pred):
    """Binary metrics with attack = 1. FAR = FP / (FP + TN)."""
    y_true, y_pred = np.asarray(y_true, bool), np.asarray(y_pred, bool)
    tp = int((y_true & y_pred).sum())
    fp = int((~y_true & y_pred).sum())
    tn = int((~y_true & ~y_pred).sum())
    fn = int((y_true & ~y_pred).sum())
    prec = tp / (tp + fp) if (tp + fp) else np.nan
    rec = tp / (tp + fn) if (tp + fn) else np.nan
    far = fp / (fp + tn) if (fp + tn) else np.nan
    f1 = 2 * prec * rec / (prec + rec) if (tp and prec == prec and rec == rec) else 0.0
    rlo, rhi = wilson(tp, tp + fn)
    flo, fhi = wilson(fp, fp + tn)
    return {
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "accuracy": (tp + tn) / len(y_true), "precision": prec, "recall": rec, "f1": f1, "far": far,
        "recall_ci_lo": rlo, "recall_ci_hi": rhi, "far_ci_lo": flo, "far_ci_hi": fhi,
    }


# ---------------------------------------------------------------- packet-level

def always_normal(df):
    return pd.Series(False, index=df.index)


def crypto_verdict(df):
    """The existing defense's verdict, as logged. Not a detector built here."""
    return df["detection_result"].isin(["REJECTED", "SKIPPED"])


def payload_validity(df):
    """Flag packets whose decrypted payload does not parse or whose duty is out of spec."""
    def bad(text):
        if not isinstance(text, str):
            return True
        m = _PAYLOAD.match(text)
        return m is None or not (DUTY_MIN <= int(m.group(3)) <= DUTY_MAX)
    return df["decrypted"].map(bad)


def missing_fields(df):
    return df["seq_num"].isna() | df["timestamp_ms"].isna()


def _valid_rows(df):
    return df["seq_num"].notna() & df["timestamp_ms"].notna()


def continuity_live(df, tol_ms=JITTER_TOL_MS):
    """Sequence/timing continuity over the packets a live receiver actually sees.

    Placeholder rows (no seq/timestamp) never reach a live receiver, so they are
    skipped and cannot be flagged here.
    """
    valid = _valid_rows(df)
    v = df.loc[valid]
    seq_break = v["seq_num"].diff().fillna(1) != 1
    late = (v["timestamp_ms"].diff().fillna(NOMINAL_INTERVAL_MS) - NOMINAL_INTERVAL_MS).abs() > tol_ms
    out = pd.Series(False, index=df.index)
    out.loc[valid] = (seq_break | late).values
    return out


def timing_zscore(df, z=3.0, scale_floor_ms=1.0):
    """Robust z-score (median/MAD) of the inter-arrival interval over valid packets."""
    valid = _valid_rows(df)
    interval = df.loc[valid, "timestamp_ms"].diff()
    med = interval.median()
    mad = (interval - med).abs().median() * 1.4826
    score = (interval - med).abs() / max(mad, scale_floor_ms)
    out = pd.Series(False, index=df.index)
    out.loc[valid] = (score > z).fillna(False).values
    return out


# ---------------------------------------------------------------- sensor-level

class RangeCheckDetector:
    """Static per-sensor min/max from healthy data. Blind to operating condition."""

    def __init__(self, frame, cols=("strain_total", "accel_rms")):
        self.cols = list(cols)
        self.lo = frame[self.cols].min()
        self.hi = frame[self.cols].max()

    def predict(self, df):
        return ((df[self.cols] < self.lo) | (df[self.cols] > self.hi)).any(axis=1)


class TwinThresholdDetector:
    """Flag when |z| of strain or acceleration residual exceeds k sigma."""

    def __init__(self, twin, k=3.0):
        self.extractor = FeatureExtractor(twin)
        self.k = k

    def predict(self, df):
        z = self.extractor.extract_residual_features(df)[["strain_z", "accel_z"]].abs()
        return (z > self.k).any(axis=1)


def synthetic_benchmark(master, strain_kg=(0.05, 0.1, 0.2, 0.4), accel_g=(0.0025, 0.005, 0.01, 0.02),
                        replay_min_gap_kg=0.25, ks=(2.0, 3.0)):
    """Score range-check and twin detectors on healthy ME-2 runs and synthetic spoofs.

    Every detector is refit without the run being scored (leave-one-out), so all
    numbers are out-of-sample. Attacks are synthetic: offsets added to a healthy
    run's measured values, or the readings of a run at a different load replayed
    under this run's conditions.
    """
    frame = DigitalTwinInterface(data=master).baseline_frame()
    records = []
    for i in master.index:
        twin = DigitalTwinInterface(data=master.drop(index=i))
        dets = {"Range check": RangeCheckDetector(twin.baseline_frame())}
        for k in ks:
            dets[f"Twin {k:g} sigma"] = TwinThresholdDetector(twin, k)
        slope = twin._strain_model.coef_[0]
        base = frame.loc[[i]]

        def score(scenario, magnitude, row):
            for name, det in dets.items():
                records.append((scenario, magnitude, name, bool(det.predict(row).iloc[0])))

        score("healthy", 0.0, base)
        for mag in strain_kg:
            for sign in (1, -1):
                r = base.copy()
                r["strain_total"] += sign * mag * slope
                score("strain_offset_kg", mag, r)
        for mag in accel_g:
            for sign in (1, -1):
                r = base.copy()
                r["accel_rms"] += sign * mag
                score("accel_offset_g", mag, r)
        for j in master.index:
            gap = abs(frame.loc[i, "load_kg"] - frame.loc[j, "load_kg"])
            if gap >= replay_min_gap_kg - 1e-9:
                r = base.copy()
                r["strain_total"] = frame.loc[j, "strain_total"]
                r["accel_rms"] = frame.loc[j, "accel_rms"]
                score("replay_load_gap_kg", round(gap, 2), r)

    rec = pd.DataFrame(records, columns=["scenario", "magnitude", "detector", "flagged"])
    out = rec.groupby(["scenario", "magnitude", "detector"])["flagged"].agg(["sum", "count"]).reset_index()
    out.columns = ["scenario", "magnitude", "detector", "flagged", "n"]
    out["rate"] = out.flagged / out.n
    # Samples from one run are not independent (both offset signs, many replay
    # donors), so intervals use the number of runs as the effective sample size.
    n_runs = len(master)
    ci = out["rate"].map(lambda r: wilson(r * n_runs, n_runs))
    out["ci_lo"] = [c[0] for c in ci]
    out["ci_hi"] = [c[1] for c in ci]
    return out
