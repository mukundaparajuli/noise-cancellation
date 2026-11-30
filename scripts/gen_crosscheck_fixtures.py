"""Generate reference vectors from the Python oracle for the C++ cross-check test.
Run:  cd dsp-python && uv run python ../scripts/gen_crosscheck_fixtures.py
"""
from pathlib import Path
import numpy as np
from ancdsp.algorithms import ALGORITHMS
from ancdsp.evaluation import Duct, disturbance, run_anc, make_primary_path, make_secondary_path
from ancdsp.signal_generation import tone, broadband

FS = 16000
out = Path(__file__).resolve().parents[1] / "anc-engine" / "tests" / "fixtures"
out.mkdir(parents=True, exist_ok=True)
p, s = make_primary_path(FS), make_secondary_path(FS)
cases = [("fxnlms_broadband", "FxNLMS", broadband(FS, 0.25, seed=3), 64, 0.2),
         ("fxlms_tone500", "FxLMS", tone(FS, 0.25, 500), 64, 0.002),
         ("nlms_tone500", "NLMS", tone(FS, 0.25, 500), 64, 0.05),
         ("lms_tone500", "LMS", tone(FS, 0.25, 500), 64, 0.002),
         ("fxnlms_tone1000_L16", "FxNLMS", tone(FS, 0.25, 1000), 16, 0.05)]
fmt = lambda a: " ".join(f"{v:.17g}" for v in a)
for name, alg, x, L, mu in cases:
    d = disturbance(x, p)
    c = ALGORITHMS[alg](L, mu, s_hat=s if alg.startswith("Fx") else None)
    e = run_anc(c, Duct(d, s), x)
    with open(out / f"{name}.txt", "w") as f:
        f.write(f"{alg} {L} {mu!r} 1e-6\n")
        for key, arr in (("s", s), ("x", x), ("d", d), ("e", e), ("w", c.w)):
            f.write(f"{key} {len(arr)} {fmt(arr)}\n")
    print(name, "final |e|", np.abs(e[-200:]).max())
