"""SIMULATED acoustic duct. Results from this module are simulation, never hardware."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import signal as sps

SOURCE = "simulation"


def make_primary_path(fs=16000, delay=40, n_taps=64, f_hi=4000.0):
    """Duct primary path: pure delay + lowpass ripple."""
    h = sps.firwin(n_taps, f_hi, fs=fs)
    return np.concatenate([np.zeros(delay), h])


def make_secondary_path(fs=16000, delay=8, n_taps=48, band=(150.0, 5000.0), gain=0.8):
    """DAC->speaker->air->MEMS mic: delay + band-pass (small speaker rolls off low freq)."""
    h = sps.firwin(n_taps, band, pass_zero=False, fs=fs)
    return gain * np.concatenate([np.zeros(delay), h])


@dataclass
class Duct:
    """Stateful plant. e[n] = d[n] + sum_k s[k] y[n-k] + mic_noise.

    d is the (precomputed) disturbance at the error mic. The secondary path can be
    swapped mid-run with set_secondary() (acoustic path change).
    """
    d: np.ndarray
    s: np.ndarray
    mic_noise_std: float = 0.0
    seed: int = 1

    def __post_init__(self):
        self.rng = np.random.default_rng(self.seed)
        self.yh = np.zeros(len(self.s))
        self.n = 0

    def set_secondary(self, s):
        s = np.asarray(s, float)
        yh = np.zeros(len(s))
        m = min(len(s), len(self.yh))
        yh[:m] = self.yh[:m]
        self.s, self.yh = s, yh

    def step(self, y: float) -> float:
        self.yh = np.roll(self.yh, 1)
        self.yh[0] = y
        e = self.d[self.n] + float(self.s @ self.yh)
        if self.mic_noise_std:
            e += self.mic_noise_std * self.rng.standard_normal()
        self.n += 1
        return e


def disturbance(x_src, p, p_after=None, t_change=None, fs=16000):
    """d = p * x_src, optionally switching to p_after at t_change (modified primary path)."""
    d = sps.lfilter(p, 1.0, x_src)
    if p_after is not None:
        d2 = sps.lfilter(p_after, 1.0, x_src)
        k = int(t_change * fs)
        d[k:] = d2[k:]
    return d


def run_anc(ctrl, duct: Duct, x_ref: np.ndarray, start: int = 0, stop: int | None = None,
            record_y: bool = False):
    """Run the closed loop for samples [start, stop). Stateful: can be called in chunks.

    Returns e (and y if requested).
    """
    stop = len(x_ref) if stop is None else stop
    e = np.empty(stop - start)
    y_rec = np.empty(stop - start) if record_y else None
    for i, n in enumerate(range(start, stop)):
        y = ctrl.output(x_ref[n])
        e[i] = duct.step(y)
        ctrl.adapt(e[i])
        if record_y:
            y_rec[i] = y
    return (e, y_rec) if record_y else e


def run_anc_off(duct: Duct, n: int):
    """Baseline with ANC off (y = 0)."""
    return np.array([duct.step(0.0) for _ in range(n)])
