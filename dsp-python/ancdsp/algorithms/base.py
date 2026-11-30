"""Adaptive FIR controller base class.

Sign / alignment conventions (see docs/ARCHITECTURE.md section 3):

* Reference history is stored newest-first: ``xbuf[0] = x[n]``.
* Controller output ``y[n] = w . xbuf`` is the DAC drive.
* Error microphone measures ``e[n] = d[n] + (s * y)[n]`` (acoustic superposition).
* Update descends the gradient of e^2:  ``w <- w - mu * e[n] * u[n] / norm``,
  where u is the unfiltered reference (LMS/NLMS) or the secondary-path-filtered
  reference x' (FxLMS/FxNLMS).

Call order per sample n:  ``y = c.output(x_n)``  ->  (plant produces e[n])  ->  ``c.adapt(e_n)``.
"""
from __future__ import annotations

import numpy as np


class _Hist:
    """Newest-first history with O(1) push and a contiguous view (double-length buffer)."""

    def __init__(self, n: int):
        self.n = n
        self.buf = np.zeros(2 * n)
        self.p = 0

    def push(self, v: float) -> None:
        self.p = (self.p - 1) % self.n
        self.buf[self.p] = v
        self.buf[self.p + self.n] = v

    def view(self) -> np.ndarray:
        return self.buf[self.p:self.p + self.n]

    def reset(self) -> None:
        self.buf[:] = 0.0
        self.p = 0


class AncController:
    name = "base"
    uses_secondary_path = False
    normalized = False

    def __init__(self, L: int, mu: float, eps: float = 1e-6,
                 s_hat: np.ndarray | None = None, output_limit: float | None = None,
                 leak: float = 0.0):
        if L < 1:
            raise ValueError("L must be >= 1")
        if not (mu > 0 and np.isfinite(mu)):
            raise ValueError("mu must be positive and finite")
        if self.uses_secondary_path:
            if s_hat is None or len(s_hat) == 0:
                raise ValueError(f"{self.name} requires a secondary-path estimate s_hat")
            self.s_hat = np.asarray(s_hat, dtype=float)
        else:
            self.s_hat = None
        self.L, self.mu, self.eps = int(L), float(mu), float(eps)
        self.leak = float(leak)              # leakage gamma: w <- (1-mu*gamma) w - ...
        self.output_limit = output_limit
        self.w = np.zeros(self.L)            # zero init -> silent start
        self._x = _Hist(self.L)
        self._xs = _Hist(len(self.s_hat)) if self.uses_secondary_path else None
        self._xf = _Hist(self.L) if self.uses_secondary_path else None
        self.diverged = False
        self.n_skipped = 0

    # -- per-sample API -------------------------------------------------
    def output(self, x_n: float) -> float:
        """Push reference sample x[n]; return controller output y[n]."""
        if not np.isfinite(x_n):
            x_n = 0.0
        self._x.push(x_n)
        if self.uses_secondary_path:
            self._xs.push(x_n)
            self._xf.push(float(self.s_hat @ self._xs.view()))   # x'[n] = (s_hat * x)[n]
        if self.diverged:
            return 0.0
        y = float(self.w @ self._x.view())
        if self.output_limit is not None:
            y = max(-self.output_limit, min(self.output_limit, y))
        return y

    def adapt(self, e_n: float) -> None:
        """Update weights with the error measured for the current sample."""
        if self.diverged:
            return
        if not np.isfinite(e_n):
            self.n_skipped += 1
            return
        u = self._xf.view() if self.uses_secondary_path else self._x.view()
        step = self.mu * e_n
        if self.normalized:
            step /= (self.eps + float(u @ u))
        if self.leak:
            self.w *= (1.0 - self.mu * self.leak)
        self.w -= step * u
        if not np.all(np.isfinite(self.w)):
            self.diverged = True
            self.w[:] = 0.0

    def reset(self) -> None:
        self.w[:] = 0.0
        for h in (self._x, self._xs, self._xf):
            if h is not None:
                h.reset()
        self.diverged = False
        self.n_skipped = 0
