"""Classic system-identification LMS / NLMS (descent form, positive sign):

    y = w.x ; e = d - y ; w <- w + mu e x [/ (eps + |x|^2)]

Used for secondary-path identification and to validate the LMS/NLMS cores in the
setting where they are textbook-correct (no secondary path).
"""
from __future__ import annotations

import numpy as np


def identify(x: np.ndarray, d: np.ndarray, L: int, mu: float, normalized: bool = True,
             eps: float = 1e-6, w0: np.ndarray | None = None, return_error: bool = False):
    x = np.asarray(x, float)
    d = np.asarray(d, float)
    n_samp = len(x)
    w = np.zeros(L) if w0 is None else np.array(w0, float)
    xp = np.concatenate([np.zeros(L - 1), x])
    err = np.empty(n_samp)
    for n in range(n_samp):
        u = xp[n:n + L][::-1]                  # newest first
        e = d[n] - w @ u
        err[n] = e
        w += (mu / (eps + u @ u) if normalized else mu) * e * u
    return (w, err) if return_error else w
