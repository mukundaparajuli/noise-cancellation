"""Deterministic (seeded) test-signal generators. All return float64 arrays, unit-ish RMS."""
from __future__ import annotations

import numpy as np
from scipy import signal as sps


def tone(fs, dur, f, amp=1.0, phase=0.0):
    t = np.arange(int(fs * dur)) / fs
    return amp * np.sin(2 * np.pi * f * t + phase)


def multitone(fs, dur, freqs, amp=1.0):
    return sum(tone(fs, dur, f, amp / len(freqs), phase=0.7 * i) for i, f in enumerate(freqs))


def broadband(fs, dur, f_lo=100.0, f_hi=3000.0, amp=1.0, seed=0):
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(int(fs * dur))
    sos = sps.butter(4, [f_lo, min(f_hi, 0.45 * fs)], btype="band", fs=fs, output="sos")
    x = sps.sosfilt(sos, x)
    return amp * x / np.std(x)


def white(n, amp=1.0, seed=0):
    return amp * np.random.default_rng(seed).standard_normal(n)


def amplitude_step(x, fs, t_change, gain):
    """Multiply x by `gain` from t_change seconds onward."""
    y = x.copy()
    y[int(t_change * fs):] *= gain
    return y


def frequency_step(fs, dur, f1, f2, t_change, amp=1.0):
    """Phase-continuous tone that switches from f1 to f2 at t_change."""
    n = int(fs * dur)
    f = np.where(np.arange(n) / fs < t_change, f1, f2)
    return amp * np.sin(2 * np.pi * np.cumsum(f) / fs)


def chirp(fs, dur, f0, f1, amp=1.0):
    t = np.arange(int(fs * dur)) / fs
    return amp * sps.chirp(t, f0, dur, f1)
