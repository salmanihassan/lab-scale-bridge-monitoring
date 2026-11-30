"""
Week3_FeatureExtractor.py
Fall CpE-2: Anomaly Detection for CC3220SF Vibration Test Rig — Week 3
Dimitri Cromarty | Howard University CEA | Design for Dependability Lab

DigitalTwinInterface: wraps the ME-2 digital twin baseline database
(lab-scale-bridge-monitoring/SP2026-ME2/Fall 2026/Digital Twin Database/9_4_26/
ME2_master_features.csv) and exposes expected-value + tolerance predictions
per the twin spec in "REPS Digital Twin - Fall Week 3 Deliverable Report - ME-2":
    x = [load_kg, load_position, frequency_Hz, vibration_pwm, T_left, T_center, T_right]
    y = [LC_left, LC_right, accel_RMS, dominant_frequency]

FeatureExtractor: builds timing features (available now, from CpE packet
seq/timestamp fields) and residual features (actual - twin-expected; requires
real sensor telemetry per packet, which Fall CpE-1's attack dataset has not
yet delivered — see NOTE in extract_residual_features).
"""

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.preprocessing import RobustScaler

DEFAULT_TWIN_PATH = (
    "lab-scale-bridge-monitoring/SP2026-ME2/Fall 2026/"
    "Digital Twin Database/Twin Data/9_4_26/ME2_master_features.csv"
)


class DigitalTwinInterface:
    """Behavioral reference model fit from the ME-2 baseline database.

    Uses median load-cell columns (lc_left_median / lc_right_median) rather
    than the *_mean columns: the mean columns still carry uncorrected sensor
    glitches per ME2_QC_report.csv even though every run is QC-flagged
    'CHECK', while the medians are clean.
    """

    def __init__(self, master_features_path=DEFAULT_TWIN_PATH, data=None):
        self.data = data.copy() if data is not None else pd.read_csv(master_features_path)
        self._fit_strain_model()
        self._fit_acceleration_model()
        self._fit_frequency_model()

    def _fit_strain_model(self):
        # Total reaction force (left + right load cell) is ~invariant to load
        # position on a simply-supported beam, so it tracks load_kg cleanly
        # even though the individual left/right columns split differently
        # depending on where the load sits.
        df = self.data
        total_reaction = df["lc_left_median"] + df["lc_right_median"]
        X = df[["load_kg"]].values
        y = total_reaction.values
        self._strain_model = LinearRegression().fit(X, y)
        residuals = y - self._strain_model.predict(X)
        self._strain_tolerance = float(np.std(residuals))
        # Typical left/right split ratio at each load, for decomposing
        # a predicted total back into per-side expectations.
        self._left_share = float((df["lc_left_median"] / total_reaction).mean())

    def _fit_acceleration_model(self):
        df = self.data
        X = df[["vibration_pwm"]].values
        y = df["accel_rms_g"].values
        self._accel_model = LinearRegression().fit(X, y)
        residuals = y - self._accel_model.predict(X)
        self._accel_tolerance = float(np.std(residuals))

    def _fit_frequency_model(self):
        # dominant_frequency_Hz is noise-dominated at these excitation
        # levels (no clean trend vs. vibration_pwm), so the twin reports
        # empirical bounds per commanded PWM level rather than a regression.
        grouped = self.data.groupby("vibration_pwm")["dominant_frequency_Hz"]
        self._freq_lookup = grouped.agg(["mean", "std"]).to_dict("index")
        self._freq_fallback = {
            "mean": self.data["dominant_frequency_Hz"].mean(),
            "std": self.data["dominant_frequency_Hz"].std(),
        }

    def baseline_frame(self):
        """ME-2 runs as a sensor frame in the column layout FeatureExtractor expects."""
        d = self.data
        return pd.DataFrame({
            "load_kg": d["load_kg"],
            "vibration_pwm": d["vibration_pwm"],
            "strain_total": d["lc_left_median"] + d["lc_right_median"],
            "accel_rms": d["accel_rms_g"],
            "dominant_frequency": d["dominant_frequency_Hz"],
        }, index=d.index)

    def predict_strain(self, load_kg):
        """Expected total load-cell reaction (proxy for structural strain)."""
        expected = float(self._strain_model.predict([[load_kg]])[0])
        tol = self._strain_tolerance
        return {
            "expected": expected,
            "expected_left": expected * self._left_share,
            "expected_right": expected * (1 - self._left_share),
            "tolerance": tol,
            "min": expected - 2 * tol,
            "max": expected + 2 * tol,
        }

    def predict_acceleration(self, vibration_pwm):
        """Expected RMS acceleration magnitude for a given motor PWM command (0-255)."""
        expected = float(self._accel_model.predict([[vibration_pwm]])[0])
        tol = self._accel_tolerance
        return {
            "expected": expected,
            "tolerance": tol,
            "min": expected - 2 * tol,
            "max": expected + 2 * tol,
        }

    def predict_dominant_frequency(self, vibration_pwm):
        """Expected dominant structural response frequency band for a PWM command."""
        stats = self._freq_lookup.get(vibration_pwm, self._freq_fallback)
        expected, tol = stats["mean"], stats["std"]
        return {
            "expected": expected,
            "tolerance": tol,
            "min": expected - 2 * tol,
            "max": expected + 2 * tol,
        }

    def residual(self, measured: dict, x: dict):
        """Compare measured sensor readings against twin expectations.

        measured: any of {"strain_total", "accel_rms", "dominant_frequency"}
        x: {"load_kg": ..., "vibration_pwm": ...} (inputs to condition the twin on)
        Returns raw residual and a tolerance-normalized z-score per channel.
        """
        out = {}
        if "strain_total" in measured:
            pred = self.predict_strain(x["load_kg"])
            r = measured["strain_total"] - pred["expected"]
            out["strain_residual"] = r
            out["strain_z"] = r / pred["tolerance"] if pred["tolerance"] else np.nan
        if "accel_rms" in measured:
            pred = self.predict_acceleration(x["vibration_pwm"])
            r = measured["accel_rms"] - pred["expected"]
            out["accel_residual"] = r
            out["accel_z"] = r / pred["tolerance"] if pred["tolerance"] else np.nan
        if "dominant_frequency" in measured:
            pred = self.predict_dominant_frequency(x["vibration_pwm"])
            r = measured["dominant_frequency"] - pred["expected"]
            out["frequency_residual"] = r
            out["frequency_z"] = r / pred["tolerance"] if pred["tolerance"] else np.nan
        return out


class FeatureExtractor:
    """Builds the timing + residual feature matrix for CpE packet streams."""

    NOMINAL_INTERVAL_MS = 3000  # matches Sp2026-CpE1 twin_feed validator

    def __init__(self, twin: DigitalTwinInterface = None):
        self.twin = twin
        self.scaler = RobustScaler()

    def extract_timing_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Timing features from seq_num / timestamp_ms — available for every
        packet regardless of whether sensor telemetry or a digital twin exist.
        """
        timing = pd.DataFrame(index=df.index)
        timing["inter_arrival_time"] = df["timestamp_ms"].diff()
        timing["time_jitter"] = (timing["inter_arrival_time"] - self.NOMINAL_INTERVAL_MS).abs()
        timing["seq_gap"] = df["seq_num"].diff()
        timing["time_consistency"] = timing["inter_arrival_time"].rolling(5, min_periods=1).std()
        timing["packet_missing"] = (df["timestamp_ms"].isna() | df["seq_num"].isna()).astype(int)
        return timing

    def extract_residual_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Digital-twin residual features.

        NOTE: requires per-packet physical sensor telemetry (e.g. strain,
        acceleration) plus the twin's conditioning inputs (load_kg,
        vibration_pwm). The Spring CpE-1 dataset only carries
        SEQ/TS/DUTY in its decrypted payload — no sensor readings — so
        this returns all-NaN columns for that dataset. It activates once
        Fall CpE-1 delivers packets with real temp/humidity/strain/
        acceleration fields (Weeks 5-6 per the handoff plan).
        """
        required = {"load_kg", "vibration_pwm"}
        sensor_cols = {"strain_total", "accel_rms", "dominant_frequency"}
        available_sensors = sensor_cols & set(df.columns)

        residual = pd.DataFrame(index=df.index)
        if self.twin is None or not required.issubset(df.columns) or not available_sensors:
            for col in ("strain_residual", "strain_z", "accel_residual", "accel_z",
                        "frequency_residual", "frequency_z"):
                residual[col] = np.nan
            return residual

        rows = []
        for _, row in df.iterrows():
            measured = {k: row[k] for k in available_sensors if pd.notna(row.get(k))}
            x = {"load_kg": row["load_kg"], "vibration_pwm": row["vibration_pwm"]}
            rows.append(self.twin.residual(measured, x))
        return pd.DataFrame(rows, index=df.index)

    def normalize(self, feature_df: pd.DataFrame) -> pd.DataFrame:
        """RobustScaler normalization (median/IQR-based, resistant to outliers)."""
        filled = feature_df.fillna(0)
        normalized = pd.DataFrame(
            self.scaler.fit_transform(filled),
            columns=feature_df.columns,
            index=feature_df.index,
        )
        return normalized

    def build_feature_matrix(self, df: pd.DataFrame, include_frequency: bool = False) -> pd.DataFrame:
        """Timing + strain/acceleration residuals. Frequency residuals are off by
        default: the frequency twin is not usable yet (see Week 3 report, 3.3)."""
        timing = self.extract_timing_features(df)
        residual = self.extract_residual_features(df)
        if not include_frequency:
            residual = residual.drop(columns=["frequency_residual", "frequency_z"], errors="ignore")
        return pd.concat([timing, residual], axis=1)



# ======================================================================================
# Twin v2: refit on the ME-2 redo sessions (9/11, 9/18, 9/25), October 2026.
# DigitalTwinInterface above is unchanged because Week4_BaselineDetectors.py still uses it
# for the ME-2 synthetic benchmark on the old 9/4 data.
#
# What the redo data showed, and how it shapes this class:
#   - 9/18 and 9/25 agree to a few percent; 9/11 sits on a different zero (right cell reads
#     ~2k counts with 0.5 kg on the left, below the no-load reading of the later sessions).
#     The twin is fit on 9/18 + 9/25 and 9/11 is scored as a held-out check.
#   - Motor on vs off moves the load cells by 0.1-2% within a session, so there is no motor term.
#   - Each load cell responds per position (PL mostly left, PR mostly right, PC split), so the
#     model is per cell and per position; the sum of the cells is not constant.
#   - Reading versus labeled load_kg is not a straight line (steps scale about 1 : 4 : 8 for
#     0.25 / 0.5 / 1.0 kg), so load is a level lookup, not a regression variable.
# ======================================================================================

import os

NEW_MASTER_PATH = (
    "lab-scale-bridge-monitoring/SP2026-ME2/Fall 2026/"
    "Digital Twin Database/Twin Data/cleaned_data/ME2_master_features.csv"
)
POSITIONS = ("PL", "PC", "PR")
CELLS = {"left": "lc_left_median", "right": "lc_right_median"}
ACCEL_COL = "accel_z_dynamic_rms_g"
FIT_SESSIONS = ("918 load variation", "918 vibration variation", "918_freq", "9_25_loadvib")
SETUP_CHANGED_SESSION = "911_data"
SCRAPPED_SESSION = "9_4_26"


def load_redo_runs(path=NEW_MASTER_PATH, include_events=False):
    """ME-2 redo runs with the measured channels present, minus the scrapped 9/4 rows and QC failures.

    include_events=False keeps baseline runs only; True also returns the wind / impact /
    thermal-transient runs (test_condition not empty), which are not part of any baseline.
    """
    m = pd.read_csv(path)
    qc_path = os.path.join(os.path.dirname(path), "ME2_QC_report.csv")
    failed = set()
    if os.path.exists(qc_path):
        qc = pd.read_csv(qc_path)
        failed = set(qc.loc[qc.qc_status == "FAIL", "test_id"])
    ok = (m.source_subfolder.notna() & (m.source_subfolder != SCRAPPED_SESSION)
          & m.load_kg.notna() & m.vibration_pwm.notna() & m.position_code.notna()
          & m.lc_left_median.notna() & m.lc_right_median.notna() & m[ACCEL_COL].notna()
          & ~m.test_id.isin(failed))
    if not include_events:
        ok &= m.test_condition.isna()
    runs = m[ok].copy()
    runs["session"] = runs.source_subfolder
    return relabel_runs(runs.reset_index(drop=True))


def relabel_runs(runs, near=20_000, tol=100_000):
    """ME recorded labels by hand and asked that a run be taken as what its data says it is.

    A run that is more than `tol` counts from its labeled condition (see flag_inconsistent_runs)
    and within `near` counts of another load level at the same session and position gets that
    load level. The original label is kept in `load_label_original`. Runs that match no level
    stay flagged and are excluded from the fit.
    """
    runs = runs.copy()
    runs["load_label_original"] = runs.load_kg
    bad = flag_inconsistent_runs(runs, tol)
    for i in runs.index[runs.test_id.isin(bad)]:
        r = runs.loc[i]
        peers = runs[(runs.session == r.session) & (runs.position_code == r.position_code)
                     & (runs.load_kg != r.load_kg) & (runs.load_kg > 0) & (runs.index != i)]
        if peers.empty:
            continue
        med = peers.groupby("load_kg")[list(CELLS.values())].median()
        dist = np.hypot(med.lc_left_median - r.lc_left_median, med.lc_right_median - r.lc_right_median)
        if dist.min() < near:
            runs.loc[i, "load_kg"] = float(dist.idxmin())
    return runs


# Runs cut from the fit as extremes, with the reason. Rule used to find them (see notebook Section 1): a run must be
# both a robust outlier inside its own session / position / load / PWM condition (more than 8 robust SD from the
# condition median) AND materially far from the twin (more than 2 tolerances). Runs that fail either test stay,
# because a tight cluster of replicates makes a tiny absolute deviation look extreme.
EXCLUDED_RUNS = {
    "T0182": "first run of 918 PR 1.0 kg: right cell 78k counts (3%) below its two replicates, which agree to under 1k; "
             "most likely the load had not settled",
}


def flag_inconsistent_runs(runs, tol=100_000):
    """Test ids whose load-cell reading sits more than `tol` counts from the median of the runs
    that share its session, position and load label (replicates agree to a few thousand counts,
    so a run this far off was recorded under a different load or setup than its label says).
    """
    r = runs[runs.position_code != "P00"]
    key = ["session", "position_code", "load_kg"]
    dev = pd.concat([(r[c] - r.groupby(key)[c].transform("median")).abs() for c in CELLS.values()], axis=1).max(axis=1)
    return set(r.loc[dev > tol, "test_id"])


def fit_runs(runs):
    """Runs the twin is fit on: sessions that agree with each other, minus runs flagged above."""
    return runs[runs.session.isin(FIT_SESSIONS) & ~runs.test_id.isin(flag_inconsistent_runs(runs))
                & ~runs.test_id.isin(EXCLUDED_RUNS)].copy()


def _level_tables(runs):
    """Mean over sessions of the per-session median reading, for each cell, position and load level.

    Averaging session medians (not runs) keeps a session with many runs from outweighing the others.
    No-load readings are taken from the P00 runs and shared by every position.
    """
    tables = {}
    for cell, col in CELLS.items():
        per_session = runs.groupby(["position_code", "load_kg", "session"])[col].median()
        level = per_session.groupby(["position_code", "load_kg"]).mean()
        zero = level.get(("P00", 0.0), np.nan)
        for pos in POSITIONS:
            pts = {0.0: zero}
            pts.update({k: v for (p, k), v in level.items() if p == pos and k > 0})
            tables[(cell, pos)] = pts
    return tables


def thermal_coefficients(path=NEW_MASTER_PATH):
    """Right and left load-cell reading versus the nearest temperature sensor, inside each of ME's
    thermal-transient runs (counts per degree C). These are the only runs where temperature moved by
    several degrees with nothing else changing, so they give an estimate that does not depend on the
    session-to-session comparison it is later used to explain."""
    import glob
    rows = []
    for f in sorted(glob.glob(os.path.join(os.path.dirname(path), "thermal_transient", "*.csv"))):
        d = pd.read_csv(f)
        for c in d.columns:
            if c != "motor_state":
                d[c] = pd.to_numeric(d[c], errors="coerce")
        d = d.dropna(subset=["loadcell_left_raw", "loadcell_right_raw", "temp_left_C", "temp_right_C"])
        for c in ("loadcell_left_raw", "loadcell_right_raw"):        # drop corrupted counts
            med = d[c].median(); mad = (d[c] - med).abs().median() + 1
            d = d[(d[c] - med).abs() < 50 * mad + 50_000]
        row = {"run": os.path.basename(f).replace("_clean.csv", ""), "samples": len(d)}
        for cell, lc, tc in (("right", "loadcell_right_raw", "temp_right_C"), ("left", "loadcell_left_raw", "temp_left_C")):
            row[f"slope_{cell}"] = float(np.polyfit(d[tc], d[lc], 1)[0])
            row[f"corr_{cell}"] = float(np.corrcoef(d[tc], d[lc])[0, 1])
            row[f"temp_range_{cell}"] = f"{d[tc].min():.1f}-{d[tc].max():.1f}"
        rows.append(row)
    return pd.DataFrame(rows)


class DigitalTwinV2:
    """Per-cell, per-position strain lookup plus a dynamic-acceleration lookup (by position and PWM).

    expected()   piecewise-linear through the tested load levels (0, 0.25, 0.5, 1.0 kg); loads
                 outside 0-1 kg are clipped to the end level, so nothing beyond 1 kg is claimed.
    tolerance    strain: RMS difference between a session's condition mean and the mean of the
                 other session(s), over conditions measured in more than one session (how far a
                 new session can sit from the twin). accel: leave-one-run-out std.
    """

    def __init__(self, runs, temp_coef=None):
        self.runs = runs.reset_index(drop=True)
        self.tables = _level_tables(self.runs)
        # Provisional temperature correction: counts per degree C for each cell, from temperature
        # sensors next to it, relative to the median temperature of the fit runs. None = no correction.
        self.temp_coef = dict(temp_coef or {})
        self.temp_ref = {"left": float(self.runs.temp_left_mean_C.median()),
                         "right": float(self.runs.temp_right_mean_C.median())}
        self.accel_means = self.runs.groupby(["position_code", "vibration_pwm"])[ACCEL_COL].mean().to_dict()
        self.cross_session = self._cross_session_table()
        self.tolerance = {c: float(np.sqrt((self.cross_session[c].astype(float) ** 2).mean())) if len(self.cross_session) else np.nan
                          for c in CELLS}
        self.tolerance["accel"] = float(self._accel_loo().std())
        self.n_conditions_for_tolerance = int(self.cross_session.groupby(["position_code", "load_kg"]).ngroups)

    # -- prediction
    def expected(self, load_kg, position, pwm, temp=None):
        """temp: optional {"left": C, "right": C} sensor temperatures; used only if temp_coef was given."""
        pos = "PC" if position == "P00" else position       # no-load: every position shares the zero level
        out = {}
        for cell in CELLS:
            pts = self.tables[(cell, pos)]
            x = np.array(sorted(pts)); y = np.array([pts[k] for k in x])
            out[cell] = float(np.interp(load_kg, x, y))
            t = (temp or {}).get(cell)
            if t is not None and np.isfinite(t) and cell in self.temp_coef:
                out[cell] += self.temp_coef[cell] * (t - self.temp_ref[cell])
        out["accel"] = self.accel_means.get(("P00" if load_kg == 0 else position, float(pwm)), np.nan)
        return out

    def residual_frame(self, runs):
        """Expected value, residual and tolerance-normalized z for every run in `runs`."""
        rows = []
        for _, r in runs.iterrows():
            temp = {"left": r.get("temp_left_mean_C"), "right": r.get("temp_right_mean_C")}
            e = self.expected(r.load_kg, r.position_code, r.vibration_pwm, temp)
            rows.append({"strain_left_residual": r.lc_left_median - e["left"],
                         "strain_right_residual": r.lc_right_median - e["right"],
                         "accel_residual": r[ACCEL_COL] - e["accel"]})
        out = pd.DataFrame(rows, index=runs.index)
        out["strain_left_z"] = out.strain_left_residual / self.tolerance["left"]
        out["strain_right_z"] = out.strain_right_residual / self.tolerance["right"]
        out["accel_z"] = out.accel_residual / self.tolerance["accel"]
        return out

    # -- tolerance
    def _cross_session_table(self):
        rows = []
        for (pos, load), g in self.runs[self.runs.load_kg > 0].groupby(["position_code", "load_kg"]):
            if g.session.nunique() < 2:
                continue
            for cell, col in CELLS.items():
                med = g.groupby("session")[col].median()
                for s in med.index:
                    rows.append({"position_code": pos, "load_kg": load, "session": s, "cell": cell,
                                 "diff": med[s] - med.drop(s).mean()})
        if not rows:                       # one session only: no cross-session comparison possible
            return pd.DataFrame(columns=["position_code", "load_kg", "session", "left", "right"])
        t = pd.DataFrame(rows)
        return t.pivot_table(index=["position_code", "load_kg", "session"], columns="cell", values="diff").reset_index()

    def _accel_loo(self):
        res = []
        for key, g in self.runs.groupby(["position_code", "vibration_pwm"]):
            v = g[ACCEL_COL].values
            if len(v) < 2:
                continue
            res.extend(v - (v.sum() - v) / (len(v) - 1))
        return pd.Series(res)

    def repeatability(self):
        """Std of the run medians inside one session and condition, pooled (counts)."""
        out = {}
        for cell, col in CELLS.items():
            g = self.runs.groupby(["session", "position_code", "load_kg", "vibration_pwm"])[col]
            s = g.std(); n = g.size()
            keep = n >= 3
            out[cell] = float(np.sqrt((s[keep] ** 2).mean()))
        return out


class FeatureExtractorV2(FeatureExtractor):
    """Timing features from FeatureExtractor plus twin-v2 residual features for ME-2 style runs."""

    RESIDUAL_COLS = ["strain_left_residual", "strain_left_z", "strain_right_residual", "strain_right_z",
                     "accel_residual", "accel_z"]

    def extract_residual_features(self, runs: pd.DataFrame) -> pd.DataFrame:
        needed = {"load_kg", "position_code", "vibration_pwm", "lc_left_median", "lc_right_median", ACCEL_COL}
        if self.twin is None or not needed.issubset(runs.columns):
            return pd.DataFrame(np.nan, index=runs.index, columns=self.RESIDUAL_COLS)
        return self.twin.residual_frame(runs)[self.RESIDUAL_COLS]

    def build_feature_matrix(self, df: pd.DataFrame) -> pd.DataFrame:
        return pd.concat([self.extract_timing_features(df), self.extract_residual_features(df)], axis=1)
