"""Secondary-path identification and profile storage.

Procedure (mirrors the hardware procedure): play a known probe through the cancellation
speaker with the noise source off; record the error mic; fit an FIR s_hat that maps
probe -> recording. NLMS (as in the proposal) is the primary estimator; a least-squares
solution is provided as an independent cross-check. The fit is validated on a held-out
segment that was not used for training.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
from scipy import linalg

from ..algorithms.sysid import identify


def estimate_nlms(probe, rec, L, mu=0.5, passes=3, eps=1e-6):
    w = np.zeros(L)
    for _ in range(passes):
        w = identify(probe, rec, L, mu, True, eps, w0=w)
    return w


def estimate_lstsq(probe, rec, L):
    col = np.concatenate([probe, np.zeros(L - 1)])[:len(probe)]
    A = linalg.toeplitz(col, np.zeros(L))
    return np.linalg.lstsq(A, rec, rcond=None)[0]


def validate(s_hat, probe, rec):
    """Normalised residual power (dB) of the model on data: 10 log10(|rec - s*probe|^2/|rec|^2).
    Lower is better; < -20 dB is a good fit."""
    pred = np.convolve(probe, s_hat)[:len(rec)]
    return float(10 * np.log10(np.sum((rec - pred) ** 2) / np.sum(rec ** 2)))


def identify_secondary_path(probe, rec, L, holdout_frac=0.25, method="nlms", **kw):
    """Train on the first (1-holdout) of the data, validate on the rest. Returns (s_hat, report)."""
    k = int(len(probe) * (1 - holdout_frac))
    fit = estimate_nlms if method == "nlms" else estimate_lstsq
    s_hat = fit(probe[:k], rec[:k], L, **kw)
    # Held-out validation: filter state at the segment start is unknown, so skip first L samples.
    rep = {
        "method": method,
        "train_fit_db": validate(s_hat, probe[:k], rec[:k]),
        "holdout_fit_db":
        float(10 * np.log10(np.sum((rec[k + L:] - np.convolve(probe, s_hat)[k + L:len(rec)]) ** 2)
                            / np.sum(rec[k + L:] ** 2))),
    }
    return s_hat, rep


def save_profile(path, s_hat, *, fs, block_size, source, report=None, device=None, note=""):
    """Profile JSON. `source` must be 'hardware' | 'simulation' | 'file'."""
    if source not in ("hardware", "simulation", "file"):
        raise ValueError("source must be hardware|simulation|file")
    prof = {
        "format": "anc-secondary-path/1",
        "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": source,
        "sample_rate": fs,
        "block_size": block_size,
        "device": device,
        "taps": len(s_hat),
        "fit": report or {},
        "note": note,
        "impulse_response": [float(v) for v in s_hat],
    }
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(prof, indent=1))


def load_profile(path, *, fs=None, block_size=None):
    """Load a profile; refuse if rate/block size don't match what the caller will run with."""
    prof = json.loads(Path(path).read_text())
    if fs is not None and prof["sample_rate"] != fs:
        raise ValueError(f"profile sample_rate {prof['sample_rate']} != {fs}: recalibrate")
    if block_size is not None and prof["block_size"] != block_size:
        raise ValueError(f"profile block_size {prof['block_size']} != {block_size}: recalibrate")
    return np.array(prof["impulse_response"]), prof
