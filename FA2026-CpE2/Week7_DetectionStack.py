"""
Week7_DetectionStack.py
Fall CpE-2: Anomaly Detection for CC3220SF Vibration Test Rig — Week 7
Dimitri Cromarty | Howard University CEA | Design for Dependability Lab

The selected detection stack for the physical-plausibility layer (spoofed temperature or
humidity that passes crypto): a window-mean residual z-rule at two window lengths, with
thresholds set from a false-alarm budget instead of from a tuning sample.

Model of the clean data: temperature and humidity are independent, roughly iid noise around a
constant expected value (nothing in the clean packets predicts them). For a window of the last W
packets the statistic is z = (window mean - baseline mean) / (baseline sd / sqrt(W)). Under no
attack z is approximately N(0, 1 + W/n), where n is the number of packets the baseline was fit
on; the W/n term is the baseline-estimation margin and vanishes as n grows.

    threshold_for_budget   threshold T for a false-alarm budget (alarms per day, whole stack)
    far_for_threshold      false-alarm probability of one decision at threshold T
    detection_probability  chance one decision flags a persistent offset of a given size
    WindowZStack           loads the JSON configuration and applies it to a packet stream

One decision is made per W packets (non-overlapping windows); the false-alarm accounting
assumes that. Packet interval is a parameter because false alarms per day scale with it.
"""

import json
import numpy as np
import pandas as pd
from scipy.stats import norm

CHANNELS = ["temp_c", "humidity"]


def decisions_per_day(W, interval_ms):
    return 86_400_000.0 / (W * interval_ms)


def inflation(W, n_base):
    return float(np.sqrt(1.0 + W / n_base))


def threshold_for_budget(alarms_per_day, W, n_base, interval_ms, n_channels=2):
    far = alarms_per_day / decisions_per_day(W, interval_ms)
    return float(norm.isf(far / (2 * n_channels)) * inflation(W, n_base))


def far_for_threshold(T, W, n_base, n_channels=2):
    tail = norm.sf(T / inflation(W, n_base))
    return float(1 - (1 - 2 * tail) ** n_channels)


def detection_probability(offset_sigma, W, T, n_base):
    s, shift = inflation(W, n_base), offset_sigma * np.sqrt(W)
    return float(norm.cdf((shift - T) / s) + norm.cdf((-shift - T) / s))


def offset_for_power(power, W, T, n_base):
    """Smallest persistent offset, in per-packet sigma, flagged with the given probability."""
    return float((T + norm.ppf(power) * inflation(W, n_base)) / np.sqrt(W))


class WindowZStack:
    def __init__(self, config):
        self.cfg = config
        self.mu = pd.Series(config["twin"]["expected"])
        self.sd = pd.Series(config["twin"]["tolerance"])
        self.windows = [w["W"] for w in config["windows"]]

    @classmethod
    def from_json(cls, path):
        return cls(json.load(open(path)))

    def threshold(self, W, tier):
        return next(w["thresholds"][tier] for w in self.cfg["windows"] if w["W"] == W)

    def window_z(self, packets, W):
        """z of the temperature and humidity window means for every full window (rolling)."""
        m = packets[CHANNELS].rolling(W).mean().dropna()
        z = (m - self.mu) / (self.sd / np.sqrt(W))
        z.columns = ["z_temp", "z_hum"]
        z["z_max"] = z.abs().max(axis=1)
        z.insert(0, "end", z.index.values)
        return z.reset_index(drop=True)

    def decide(self, packets, hop=None):
        """One row per decision and window length. hop=None scores every window (rolling);
        hop='window' makes one decision per W packets, the basis of the false-alarm budget."""
        rows = []
        packets = packets.reset_index(drop=True)
        for W in self.windows:
            z = self.window_z(packets, W)
            if hop == "window":
                z = z.iloc[::W]
            z["W"] = W
            z["tier"] = np.where(z.z_max > self.threshold(W, "alarm"), "alarm",
                                 np.where(z.z_max > self.threshold(W, "advisory"), "advisory", "none"))
            rows.append(z)
        return pd.concat(rows, ignore_index=True)
