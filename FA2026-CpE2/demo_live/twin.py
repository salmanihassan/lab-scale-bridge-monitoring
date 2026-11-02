"""
twin.py: pure-Python evaluator for the frozen digital twin (twin_v2_export.json, from Week 3 DigitalTwinV2).

Expected load-cell reading = piecewise-linear lookup through the tested load levels (0, 0.25, 0.5, 1.0 kg) for the
chosen load position, plus a provisional right-cell temperature correction. Expected acceleration = mean RMS for
the position and motor command. Tolerance = the twin's cross-session scale (see Week 3 report).
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


class Twin:
    def __init__(self, path=None):
        d = json.load(open(path or os.path.join(HERE, "twin_v2_export.json")))
        self.levels = {k: sorted((float(load), v) for load, v in pts.items()) for k, pts in d["levels"].items()}
        self.tolerance = d["tolerance"]
        self.accel_means = d["accel_means"]
        self.temp_ref = d["temp_ref_right"]
        self.temp_coef = d["temp_coef_right"]
        self.n_fit = d["n_fit_runs"]
        self.zero = d["zero_nominal"]              # empty-bridge level of each load cell in the fit data
        self.tol_tared = d["tolerance_tared"]      # tolerance once the day's zero has been measured
        # motor-off accel level for a no-load, motor-off condition that the fit data does not contain
        off = [v for k, v in self.accel_means.items() if k.endswith("|0")]
        self._accel_motor_off = sum(off) / len(off) if off else 0.0047

    @staticmethod
    def _interp(pts, x):
        if x <= pts[0][0]:
            return pts[0][1]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            if x <= x1:
                return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
        return pts[-1][1]

    def strain(self, cell, load_kg, position, temp_c=None):
        """cell: 'left' or 'right'. temp_c: temperature near the right cell (used only for the right cell)."""
        pos = position if position in ("PL", "PC", "PR") else "PC"
        v = self._interp(self.levels[f"{cell}|{pos}"], float(load_kg))
        if cell == "right" and temp_c is not None:
            v += self.temp_coef * (float(temp_c) - self.temp_ref)
        return v

    def kg_from_strain(self, cell, position, counts, temp_c=None):
        """Mass the twin would report for a load-cell reading. None for a cell the mass barely moves (the far cell)."""
        pos = position if position in ("PL", "PC", "PR") else "PC"
        pts = self.levels[f"{cell}|{pos}"]
        slope = (pts[-1][1] - pts[0][1]) / (pts[-1][0] - pts[0][0])
        if abs(slope) < 150_000:
            return None
        v = float(counts)
        if cell == "right" and temp_c is not None:
            v -= self.temp_coef * (float(temp_c) - self.temp_ref)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            if min(y0, y1) <= v <= max(y0, y1):
                return x0 + (v - y0) * (x1 - x0) / (y1 - y0)
        (x0, y0), (x1, y1) = (pts[0], pts[1]) if (v - pts[0][1]) * slope < 0 else (pts[-2], pts[-1])
        return x0 + (v - y0) * (x1 - x0) / (y1 - y0)

    def accel(self, load_kg, position, pwm):
        pos = "P00" if float(load_kg) == 0 else position
        key = f"{pos}|{int(pwm)}"
        if key in self.accel_means:
            return self.accel_means[key]
        return self._accel_motor_off if int(pwm) == 0 else self.accel_means.get(f"PC|{int(pwm)}", self._accel_motor_off)
