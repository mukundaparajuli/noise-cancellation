"""The four ANC controllers compared in the project.

LMS / NLMS are *baselines*: they update with the raw reference x(n) and ignore the
secondary path S(z). In a real ANC loop the gradient of e^2 w.r.t. w involves
s * x, not x, so these updates use a wrong-phase gradient: they converge only if the
phase of S at the signal frequencies is within +-90 deg (and even then slowly / to a
worse residual) and diverge otherwise. FxLMS / FxNLMS correct this using s_hat.
"""
from .base import AncController


class LMS(AncController):
    name = "LMS"


class NLMS(AncController):
    name = "NLMS"
    normalized = True


class FxLMS(AncController):
    name = "FxLMS"
    uses_secondary_path = True


class FxNLMS(AncController):
    name = "FxNLMS"
    uses_secondary_path = True
    normalized = True


ALGORITHMS = {c.name: c for c in (LMS, NLMS, FxLMS, FxNLMS)}
