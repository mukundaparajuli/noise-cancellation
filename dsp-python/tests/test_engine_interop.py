"""Engine <-> Python interoperability (skipped if the C++ engine has not been built)."""
import subprocess
from pathlib import Path
import numpy as np
import pytest
from ancdsp.calibration import load_profile

ENGINE = Path(__file__).resolve().parents[2] / "anc-engine" / "build" / "anc_engine"


@pytest.mark.skipif(not ENGINE.exists(), reason="build anc-engine first")
def test_engine_profile_loads_in_python_and_includes_block_latency(tmp_path):
    f = tmp_path / "p.json"
    subprocess.run([str(ENGINE), "--algo", "fxnlms", "--Ls", "192", "--run-s", "1", "--limit", "1",
                    "--profile-out", str(f)], check=True, capture_output=True)
    s, prof = load_profile(f, fs=16000, block_size=64)
    assert prof["source"] == "simulation" and len(s) == 192
    assert prof["fit"]["holdout_fit_db"] < -20
    assert np.sum(np.abs(s[:64])) < 0.1 * np.sum(np.abs(s))          # one block of latency at the front
    with pytest.raises(ValueError):
        load_profile(f, block_size=32)
