"""Metrics from telemetry frame series (all derived from MEASURED error-mic frames)."""
from __future__ import annotations

import math

import numpy as np


def nr_db(base_rms: float, err_rms_tail: float) -> float:
    return 20 * math.log10(base_rms / err_rms_tail) if err_rms_tail > 0 and base_rms > 0 else float("nan")


def convergence_time(err_rms, block, fs, win_s=0.1, tol_db=3.0, final_s=1.0):
    """Same definition as ancdsp.evaluation.metrics.convergence_time, on per-block RMS values."""
    p = np.asarray(err_rms, float) ** 2
    w = max(1, int(win_s * fs / block))
    k = len(p) // w
    if k < 2:
        return float("nan")
    env = 10 * np.log10(p[:k * w].reshape(k, w).mean(axis=1) + 1e-30)
    nf = max(1, int(final_s * fs / block / w))
    final = 10 * np.log10(np.mean(10 ** (env[-nf:] / 10)))
    ok = np.abs(env - final) <= tol_db
    if not ok[-1]:
        return float("nan")
    bad = np.where(~ok)[0]
    return float((bad[-1] + 1) * w * block / fs) if len(bad) else 0.0


def mean_std(values):
    v = np.array([x for x in values if x is not None and not (isinstance(x, float) and math.isnan(x))], float)
    if len(v) == 0:
        return float("nan"), float("nan"), 0
    return float(v.mean()), float(v.std(ddof=1)) if len(v) > 1 else 0.0, int(len(v))


def sanitize(o):
    """Recursively replace NaN/inf with None so output is valid JSON."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: sanitize(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [sanitize(v) for v in o]
    if isinstance(o, np.generic):
        return sanitize(o.item())
    return o
