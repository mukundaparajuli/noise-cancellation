"""Algorithm correctness tests. Everything here is simulation / generated signals."""
import numpy as np
import pytest
from scipy import signal as sps

from ancdsp.algorithms import LMS, NLMS, FxLMS, FxNLMS, identify, max_stable_mu
from ancdsp.evaluation import Duct, disturbance, run_anc, run_anc_off, noise_reduction_db, is_stable
from ancdsp.signal_generation import tone, multitone, broadband, white
from helpers import run_case, FS


# ---------- LMS / NLMS vs independent reference (system-ID setting) ----------
def naive_lms_reference(x, d, L, mu, normalized, eps=1e-6):
    """Deliberately naive, index-based textbook implementation (no shared code)."""
    w = [0.0] * L
    for n in range(len(x)):
        y = sum(w[k] * (x[n - k] if n - k >= 0 else 0.0) for k in range(L))
        e = d[n] - y
        nrm = sum((x[n - k] if n - k >= 0 else 0.0) ** 2 for k in range(L))
        g = mu / (eps + nrm) if normalized else mu
        for k in range(L):
            w[k] += g * e * (x[n - k] if n - k >= 0 else 0.0)
    return np.array(w)


@pytest.mark.parametrize("normalized,mu", [(False, 0.01), (True, 0.5)])
def test_sysid_matches_naive_reference(normalized, mu):
    x = white(300, seed=1)
    h = np.array([0.5, -0.3, 0.2, 0.1])
    d = np.convolve(x, h)[:300]
    w = identify(x, d, 6, mu, normalized)
    ref = naive_lms_reference(x, d, 6, mu, normalized)
    assert np.allclose(w, ref, atol=1e-12)


def test_nlms_sysid_converges_to_wiener_solution():
    x = white(8000, seed=2)
    h = sps.firwin(32, 0.3)
    d = np.convolve(x, h)[:len(x)] + 0.01 * white(len(x), seed=9)
    w = identify(x, d, 32, 0.5, True)
    # Wiener / least-squares solution for white input
    A = np.array([[x[n - k] if n >= k else 0 for k in range(32)] for n in range(len(x))])
    w_ls = np.linalg.lstsq(A, d, rcond=None)[0]
    assert np.max(np.abs(w - w_ls)) < 0.02
    assert np.max(np.abs(w - h)) < 0.02


# ---------- sign convention ----------
def test_textbook_proposal_convention_equivalent(paths):
    """Proposal form: e = d - s'*y, w += mu e x'' with s' = -s, x'' = s'^ * x.
    Must produce the same weights as our physical convention."""
    p, s = paths
    x = tone(FS, 0.5, 500)
    d = disturbance(x, p)
    L, mu = 32, 0.01
    ours = FxLMS(L, mu, s_hat=s)
    run_anc(ours, Duct(d, s), x)

    sp = -s
    w = np.zeros(L)
    xh, yh, xsh = np.zeros(L), np.zeros(len(s)), np.zeros(len(s))
    xf = np.zeros(L)
    for n in range(len(x)):
        xh = np.roll(xh, 1); xh[0] = x[n]
        xsh = np.roll(xsh, 1); xsh[0] = x[n]
        xf = np.roll(xf, 1); xf[0] = sp @ xsh
        y = w @ xh
        yh = np.roll(yh, 1); yh[0] = y
        e = d[n] - sp @ yh
        w = w + mu * e * xf
    assert np.allclose(ours.w, w, atol=1e-9)


def test_wrong_sign_update_diverges(paths):
    p, s = paths
    x = tone(FS, 1.0, 500)
    nr, e, _ = run_case(FxLMS, x, p, s, L=32, mu=0.01, s_hat=-s)   # sign-flipped s_hat
    assert not is_stable(e) or nr < 0


# ---------- ANC performance (simulation) ----------
@pytest.mark.parametrize("cls", [FxLMS, FxNLMS])
def test_single_tone_cancels(paths, cls):
    p, s = paths
    x = tone(FS, 3.0, 500)
    mu = 0.002 if cls is FxLMS else 0.05
    nr, e, _ = run_case(cls, x, p, s, L=64, mu=mu, s_hat=s)
    assert nr > 30, nr


@pytest.mark.parametrize("f", [250, 500, 1000, 2000])
def test_fxnlms_tone_frequencies(paths, f):
    p, s = paths
    nr, e, _ = run_case(FxNLMS, tone(FS, 3.0, f), p, s, L=64, mu=0.05, s_hat=s)
    assert nr > 25, (f, nr)


def test_multitone_cancels(paths):
    p, s = paths
    x = multitone(FS, 4.0, [250, 500, 1000])
    nr, _, _ = run_case(FxNLMS, x, p, s, L=128, mu=0.05, s_hat=s)
    assert nr > 20, nr


def test_broadband_cancels(paths):
    p, s = paths
    x = broadband(FS, 8.0, 200, 3000)
    nr, _, _ = run_case(FxNLMS, x, p, s, L=128, mu=0.2, s_hat=s)
    assert nr > 8, nr


def test_unfiltered_lms_fails_where_secondary_path_phase_exceeds_90deg(paths):
    """LMS/NLMS ignore S(z). With this simulated S, the phase of S is -177 deg at 250 Hz
    and +6 deg at 500 Hz (see test_secondary_path_phase_table). Baselines therefore fail at
    250 Hz and (by luck of the phase) work at 500 Hz; FxLMS/FxNLMS work at both."""
    p, s = paths
    x = tone(FS, 3.0, 250)
    nr_fx, *_ = run_case(FxNLMS, x, p, s, L=64, mu=0.05, s_hat=s)
    nr_n, e_n, c_n = run_case(NLMS, x, p, s, L=64, mu=0.05)
    nr_l, e_l, c_l = run_case(LMS, x, p, s, L=64, mu=0.002)
    assert nr_fx > 25
    for nr, e, c in ((nr_n, e_n, c_n), (nr_l, e_l, c_l)):
        assert nr < 3 or not is_stable(e) or c.diverged, nr


def test_unfiltered_lms_works_only_when_phase_is_benign(paths):
    p, s = paths
    nr_n, *_ = run_case(NLMS, tone(FS, 3.0, 500), p, s, L=64, mu=0.05)
    assert nr_n > 20      # phase of S at 500 Hz ~ +6 deg: baseline happens to converge


def test_secondary_path_phase_table(paths):
    from scipy.signal import freqz
    _, s = paths
    _, h = freqz(s, worN=[250, 500], fs=FS)
    assert abs(np.degrees(np.angle(h[0]))) > 150
    assert abs(np.degrees(np.angle(h[1]))) < 20


def test_small_secondary_path_error_ok_large_phase_error_fails(paths):
    p, s = paths
    x = tone(FS, 3.0, 1000)
    s_small = s * 1.1                                   # 10 % gain error
    nr_small, *_ = run_case(FxNLMS, x, p, s, L=64, mu=0.05, s_hat=s_small)
    assert nr_small > 20
    # delay mismatch of 8 samples = 180 deg at 1 kHz @16k (T=16 samples) -> wrong-phase gradient
    s_bad = np.concatenate([np.zeros(8), s])[:len(s)]
    nr_bad, e, _ = run_case(FxNLMS, x, p, s, L=64, mu=0.05, s_hat=s_bad)
    assert nr_bad < 3 or not is_stable(e)


def test_adapts_after_primary_path_change(paths):
    p, s = paths
    x = broadband(FS, 8.0, 200, 3000)
    p2 = 0.7 * np.concatenate([np.zeros(6), p])             # 6 samples longer delay, lower gain
    d = disturbance(x, p, p2, 4.0, FS)
    ctrl = FxNLMS(128, 0.2, s_hat=s)
    e = run_anc(ctrl, Duct(d, s), x)
    off = run_anc_off(Duct(d, s), len(x))
    k = FS // 2
    nr_before = noise_reduction_db(off[3 * FS + FS // 2:4 * FS], e[3 * FS + FS // 2:4 * FS])
    nr_after = noise_reduction_db(off[-k:], e[-k:])
    assert nr_before > 8 and nr_after > 8, (nr_before, nr_after)


def test_amplitude_step_normalized_stays_stable(paths):
    from ancdsp.signal_generation import amplitude_step
    p, s = paths
    x = amplitude_step(tone(FS, 4.0, 500), FS, 2.0, 5.0)
    nr, e, _ = run_case(FxNLMS, x, p, s, L=64, mu=0.05, s_hat=s)
    assert nr > 25 and is_stable(e)


# ---------- stability / numerical protections ----------
def test_step_size_bound(paths):
    """Narrowband bound: 0.5x bound is stable, 6x bound diverges (tone, FxNLMS)."""
    p, s = paths
    x = tone(FS, 2.0, 500)
    L = 64
    delay = int(round(np.sum(np.arange(len(s)) * s**2) / np.sum(s**2)))   # energy-weighted group delay
    mu_b = max_stable_mu(L, 1.0, delay, normalized=True, narrowband=True)
    _, e_ok, _ = run_case(FxNLMS, x, p, s, L=L, mu=0.5 * mu_b, s_hat=s)
    _, e_bad, c_bad = run_case(FxNLMS, x, p, s, L=L, mu=6 * mu_b, s_hat=s)
    assert is_stable(e_ok)
    assert (not is_stable(e_bad)) or c_bad.diverged


def test_zero_init_silent_start():
    c = FxLMS(16, 0.01, s_hat=np.array([0.0, 1.0]))
    assert np.all(c.w == 0)
    assert c.output(1.0) == 0.0


def test_nan_inputs_are_contained():
    c = FxNLMS(16, 0.1, s_hat=np.array([0.0, 1.0]))
    for n in range(100):
        c.output(np.sin(n))
        c.adapt(0.1)
    w_before = c.w.copy()
    y = c.output(float("nan"))
    assert np.isfinite(y)
    c.adapt(float("nan"))
    assert c.n_skipped == 1 and np.array_equal(c.w, w_before)


def test_output_limit_enforced(paths):
    p, s = paths
    c = FxLMS(32, 0.05, s_hat=s, output_limit=0.2)
    d = disturbance(tone(FS, 1.0, 500, 5.0), p)
    _, y = run_anc(c, Duct(d, s), tone(FS, 1.0, 500, 5.0), record_y=True)
    assert np.max(np.abs(y)) <= 0.2 + 1e-12


def test_requires_secondary_path_estimate():
    with pytest.raises(ValueError):
        FxLMS(16, 0.01)
    with pytest.raises(ValueError):
        FxNLMS(16, 0.01, s_hat=np.array([]))


def test_chunked_equals_whole_run(paths):
    """Buffer boundaries: running in arbitrary chunks gives bit-identical results."""
    p, s = paths
    x = broadband(FS, 1.0)
    d = disturbance(x, p)
    a = FxNLMS(32, 0.2, s_hat=s)
    ea = run_anc(a, Duct(d, s), x)
    b = FxNLMS(32, 0.2, s_hat=s)
    duct = Duct(d, s)
    parts = []
    i = 0
    for size in [1, 7, 64, 333, 5000, 20000]:
        j = min(i + size, len(x))
        parts.append(run_anc(b, duct, x, i, j))
        i = j
        if i >= len(x):
            break
    if i < len(x):
        parts.append(run_anc(b, duct, x, i, len(x)))
    assert np.array_equal(ea, np.concatenate(parts))
    assert np.array_equal(a.w, b.w)


def test_deterministic(paths):
    p, s = paths
    x = broadband(FS, 0.5, seed=4)
    r = [run_case(FxNLMS, x, p, s, L=32, mu=0.2, s_hat=s, mic_noise=0.01)[1] for _ in range(2)]
    assert np.array_equal(*r)
