from __future__ import annotations

import numpy as np


def rms(x) -> float:
    x = np.asarray(x, float)
    return float(np.sqrt(np.mean(x * x)))


def noise_reduction_db(e_off, e_on) -> float:
    """NR(dB) = 20 log10(RMS_off / RMS_on). Positive = reduction."""
    r_on = rms(e_on)
    r_off = rms(e_off)
    if r_on == 0:
        return float("inf")
    return 20.0 * np.log10(r_off / r_on)


def error_envelope_db(e, fs, win_s=0.1):
    n = max(1, int(win_s * fs))
    k = len(e) // n
    p = np.mean(np.asarray(e[:k * n]).reshape(k, n) ** 2, axis=1)
    return 10 * np.log10(p + 1e-30), n / fs


def convergence_time(e, fs, win_s=0.1, tol_db=3.0, final_s=1.0):
    """First time the smoothed error power stays within tol_db of its final level.

    Final level = mean power over the last `final_s` seconds. Returns seconds, or nan if
    it never settles (stays within tolerance until the end).
    """
    env, dt = error_envelope_db(e, fs, win_s)
    nf = max(1, int(final_s / dt))
    final = 10 * np.log10(np.mean(10 ** (env[-nf:] / 10)))
    ok = np.abs(env - final) <= tol_db
    if not ok[-1]:
        return float("nan")
    bad = np.where(~ok)[0]
    return float((bad[-1] + 1) * dt) if len(bad) else 0.0


def is_stable(e, factor=10.0):
    """Unstable if non-finite or the final error RMS exceeds `factor` x the initial one."""
    e = np.asarray(e)
    if not np.all(np.isfinite(e)):
        return False
    k = max(1, len(e) // 10)
    return rms(e[-k:]) < factor * max(rms(e[:k]), 1e-12)
