import numpy as np
import pytest
from ancdsp.calibration import (estimate_nlms, estimate_lstsq, identify_secondary_path,
                                save_profile, load_profile)
from ancdsp.signal_generation import white
from ancdsp.evaluation import make_secondary_path, Duct, run_anc, disturbance
from ancdsp.algorithms import FxNLMS
from ancdsp.signal_generation import tone

FS = 16000


def _probe_record(s, noise=0.01, n=FS * 3):
    probe = 0.3 * white(n, seed=5)
    rec = np.convolve(probe, s)[:n] + noise * white(n, seed=6)
    return probe, rec


def test_nlms_identifies_secondary_path():
    s = make_secondary_path(FS)
    noise = 0.01
    probe, rec = _probe_record(s, noise)
    s_hat, rep = identify_secondary_path(probe, rec, 96)
    floor_db = 10 * np.log10(noise**2 / np.mean(np.convolve(probe, s)[:len(rec)] ** 2))
    assert rep["holdout_fit_db"] < floor_db + 3, (rep, floor_db)   # within 3 dB of the noise floor
    assert np.max(np.abs(s_hat[:len(s)] - s)) < 0.03


def test_lstsq_cross_check_agrees_with_nlms():
    s = make_secondary_path(FS)
    probe, rec = _probe_record(s, n=FS)
    a = estimate_nlms(probe, rec, 96, passes=5)
    b = estimate_lstsq(probe, rec, 96)
    assert np.max(np.abs(a - b)) < 0.05


def test_estimated_path_gives_anc(paths_fixture=None):
    from ancdsp.evaluation import make_primary_path, noise_reduction_db, run_anc_off
    s = make_secondary_path(FS)
    p = make_primary_path(FS)
    probe, rec = _probe_record(s, noise=0.02)
    s_hat, _ = identify_secondary_path(probe, rec, 96)
    x = tone(FS, 3.0, 500)
    d = disturbance(x, p)
    off = run_anc_off(Duct(d, s), len(x))
    e = run_anc(FxNLMS(64, 0.05, s_hat=s_hat), Duct(d, s), x)
    assert noise_reduction_db(off[-8000:], e[-8000:]) > 25


def test_profile_roundtrip_and_mismatch(tmp_path):
    s = make_secondary_path(FS)
    f = tmp_path / "prof.json"
    save_profile(f, s, fs=FS, block_size=64, source="simulation", report={"x": 1})
    s2, prof = load_profile(f, fs=FS, block_size=64)
    assert np.array_equal(s, s2) and prof["source"] == "simulation"
    with pytest.raises(ValueError):
        load_profile(f, fs=48000)
    with pytest.raises(ValueError):
        load_profile(f, block_size=32)
    with pytest.raises(ValueError):
        save_profile(f, s, fs=FS, block_size=64, source="made-up")
