import numpy as np
from ancdsp.evaluation import Duct, disturbance, run_anc, run_anc_off, noise_reduction_db, rms

FS = 16000


def run_case(cls, x, p, s, L=128, mu=0.01, s_hat=None, mic_noise=0.0, dur_tail=0.5, **kw):
    """Returns (NR_dB over last dur_tail seconds, e_on, ctrl). Same x/d for off and on."""
    d = disturbance(x, p)
    off = run_anc_off(Duct(d, s, mic_noise, seed=3), len(x))
    ctrl = cls(L, mu, s_hat=s_hat, **kw)
    e = run_anc(ctrl, Duct(d, s, mic_noise, seed=3), x)
    k = int(dur_tail * FS)
    return noise_reduction_db(off[-k:], e[-k:]), e, ctrl
