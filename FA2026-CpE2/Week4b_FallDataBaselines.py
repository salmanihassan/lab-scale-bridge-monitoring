"""
Week4b_FallDataBaselines.py
Fall CpE-2: Anomaly Detection for CC3220SF Vibration Test Rig
Dimitri Cromarty | Howard University CEA | Design for Dependability Lab

Rule-based and statistical-threshold baselines for the Fall CpE-1 static-spoofing
data (temperature and humidity telemetry). Every detector takes an ordered packet
DataFrame and returns (flag, eligible): flag is True where it raises an alarm,
eligible is True where the detector has enough history to decide (windowed
detectors need a full window).

Thresholds: 3 sigma (project convention from Week 3); timing rule 3000 +/- 750 ms
is the Spring validator setting, kept here to show it does not transfer.
"""

import numpy as np
import pandas as pd

COLS = ["temp_c", "humidity"]


class CleanBaseline:
    """Per-channel mean, std and range of clean packets."""

    def __init__(self, clean):
        x = clean[COLS]
        self.mu, self.sd = x.mean(), x.std()
        self.lo, self.hi = x.min(), x.max()


def crypto_verdict(df, b=None):
    return df["detection_result"] != "ACCEPTED", pd.Series(True, index=df.index)


def timing_rule(df, b=None, nominal_ms=3000, tol_ms=750):
    interval = df["timestamp_ms"].diff()
    return (interval - nominal_ms).abs() > tol_ms, interval.notna()


def range_check(df, b):
    flag = ((df[COLS] < b.lo) | (df[COLS] > b.hi)).any(axis=1)
    return flag, pd.Series(True, index=df.index)


def packet_z(df, b, z=3.0):
    flag = (((df[COLS] - b.mu) / b.sd).abs() > z).any(axis=1)
    return flag, pd.Series(True, index=df.index)


def window_mean_z(df, b, W, z=3.0):
    """Flag when the mean of the last W packets is more than z standard errors from baseline."""
    m = df[COLS].rolling(W, min_periods=W).mean()
    score = (m - b.mu) / (b.sd / np.sqrt(W))
    eligible = m.notna().all(axis=1)
    return (score.abs() > z).any(axis=1) & eligible, eligible


def detectors(windows=(10, 50, 200)):
    d = {
        "Crypto verdict": crypto_verdict,
        "Timing (3000 +/- 750 ms)": timing_rule,
        "Range check": range_check,
        "Packet z > 3": packet_z,
    }
    for W in windows:
        d[f"Window mean z > 3 (W={W})"] = (lambda df, b, W=W: window_mean_z(df, b, W))
    return d


def packets_needed(shift, sd, z=3.0):
    """Window length at which a persistent mean shift reaches z standard errors."""
    if shift == 0:
        return np.inf
    return int(np.ceil((z * sd / abs(shift)) ** 2))
