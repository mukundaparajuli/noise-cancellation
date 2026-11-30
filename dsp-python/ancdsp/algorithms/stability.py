import numpy as np


def max_stable_mu(L: int, filtered_ref_power: float, delay_samples: int = 0,
                  normalized: bool = False, narrowband: bool = False) -> float:
    """Conservative upper bound on the FxLMS/FxNLMS step size.

    delay_samples = delay of the secondary path (group delay of S, in samples).
    P = power of the filtered reference x'.

    * broadband (white-ish x'):  lambda_max ~ P,  mu < 1 / (P (L + delay))   [Kuo & Morgan]
    * narrowband (tone(s)):      lambda_max ~ L P / 2 (rank-2 autocorrelation) and the
      delay limits the usable gain: mu < 2 sin(pi / (4 delay + 2)) / lambda_max   [Elliott]
    Normalised variants divide the update by ||x'||^2 ~ L P, so the bound is expressed in
    the normalised step size (dimensionless).
    These are rules of thumb; the dashboard/experiments verify stability empirically.
    """
    if narrowband:
        mu = 2.0 * np.sin(np.pi / (4 * delay_samples + 2))
        lam = L * filtered_ref_power / 2.0
        mu_abs = mu / lam
    else:
        mu_abs = 1.0 / (filtered_ref_power * (L + delay_samples))
    return mu_abs * L * filtered_ref_power if normalized else mu_abs
