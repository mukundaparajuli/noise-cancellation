import numpy as np
from scipy.signal import welch


def spectrum_db(x: np.ndarray, fs: int, nperseg: int = 2048):
    """Welch PSD in dB re full-scale^2/Hz (relative, uncalibrated: NOT SPL)."""
    nperseg = min(nperseg, len(x))
    f, p = welch(x, fs=fs, nperseg=nperseg, noverlap=nperseg // 2, window="hann")
    return f, 10 * np.log10(p + 1e-20)


def band_rms_db(x, fs, f0, half_bw=20.0):
    f, p = welch(x, fs=fs, nperseg=min(4096, len(x)))
    m = (f >= f0 - half_bw) & (f <= f0 + half_bw)
    return float(10 * np.log10(np.sum(p[m]) * (f[1] - f[0]) + 1e-20))
