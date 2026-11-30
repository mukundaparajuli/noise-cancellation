"""Algorithm comparison on SIMULATED duct. Every output is labelled SIMULATION.

Usage:  uv run python -m ancdsp.evaluation.compare [outdir]
"""
from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import lfilter

from ..algorithms import ALGORITHMS
from ..signal_generation import tone, multitone, broadband, amplitude_step, frequency_step
from .metrics import noise_reduction_db, convergence_time, is_stable, error_envelope_db
from .simulator import (Duct, disturbance, run_anc, run_anc_off, make_primary_path,
                        make_secondary_path, SOURCE)

FS = 16000
L = 128
DUR = 6.0


def conditions(p, s):
    """name -> (x_ref, d, s_plant_after(optional), t_change(optional), eval_window)."""
    w_end = (DUR - 1.0, DUR)
    c = {}
    c["tone 250 Hz"] = (tone(FS, DUR, 250), None, w_end)
    c["tone 500 Hz"] = (tone(FS, DUR, 500), None, w_end)
    c["tone 1000 Hz"] = (tone(FS, DUR, 1000), None, w_end)
    c["multitone 250+500+1000"] = (multitone(FS, DUR, [250, 500, 1000]), None, w_end)
    c["broadband 200-3000 Hz"] = (broadband(FS, DUR, 200, 3000), None, w_end)
    c["amplitude x5 at 3 s (500 Hz)"] = (amplitude_step(tone(FS, DUR, 500), FS, 3.0, 5.0), None, w_end)
    c["freq 500->1000 Hz at 3 s"] = (frequency_step(FS, DUR, 500, 1000, 3.0), None, w_end)
    p2 = 0.7 * np.concatenate([np.zeros(6), p])
    c["primary path change at 3 s (broadband)"] = (broadband(FS, DUR, 200, 3000), (p2, 3.0), w_end)
    return c


def step_size(cls, mu_n, x, s, L):
    """Same *normalised* step for all four: absolute mu = mu_n / (L * P_ref)."""
    if cls.normalized:
        return mu_n
    P = np.var(lfilter(s, 1, x)) if cls.uses_secondary_path else np.var(x)
    return mu_n / (L * P)


def run_all(outdir: Path, mu_tone=0.05, mu_bb=0.2, mic_noise=0.003):
    p, s = make_primary_path(FS), make_secondary_path(FS)
    rows, curves = [], {}
    for cname, (x, pchg, (t0, t1)) in conditions(p, s).items():
        d = disturbance(x, p, *(pchg if pchg else (None, None)), fs=FS) if pchg else disturbance(x, p)
        off = run_anc_off(Duct(d, s, mic_noise, seed=11), len(x))
        i0, i1 = int(t0 * FS), int(t1 * FS)
        mu_n = mu_bb if "broadband" in cname or "path" in cname else mu_tone
        for aname, cls in ALGORITHMS.items():
            ctrl = cls(L, step_size(cls, mu_n, x, s, L), s_hat=s if cls.uses_secondary_path else None,
                       output_limit=10.0)
            tic = time.perf_counter()
            e = run_anc(ctrl, Duct(d, s, mic_noise, seed=11), x)
            wall = time.perf_counter() - tic
            stable = is_stable(e, 10) and not ctrl.diverged
            nr = noise_reduction_db(off[i0:i1], e[i0:i1]) if stable else float("nan")
            rows.append(dict(source=SOURCE, condition=cname, algorithm=aname, L=L, mu_normalised=mu_n,
                             NR_dB=nr, conv_time_s=convergence_time(e, FS) if stable else float("nan"),
                             residual_rms=float(np.sqrt(np.mean(e[i0:i1] ** 2))), stable=stable,
                             python_us_per_sample=1e6 * wall / len(x)))
            curves[(cname, aname)] = (error_envelope_db(e, FS)[0], error_envelope_db(off, FS)[0])
            print(f"{cname:42s} {aname:6s} NR={nr:7.1f} dB stable={stable}", flush=True)
    outdir.mkdir(parents=True, exist_ok=True)
    with open(outdir / "comparison_sim.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    write_md(rows, outdir / "comparison_sim.md")
    plot(curves, rows, outdir)
    return rows


def write_md(rows, path):
    algs = list(ALGORITHMS)
    lines = ["# Algorithm comparison — SIMULATION ONLY (no hardware)",
             "", f"Simulated duct, fs={FS} Hz, L={L}, mic noise 0.003. NR = 20 log10(RMS_off/RMS_on) over the last 1 s.",
             "`unstable` = diverged or error grew >10x. Single trial per cell (no variance yet; repeated trials come with the experiment runner).", "",
             "| condition | " + " | ".join(algs) + " |", "|---|" + "---|" * len(algs)]
    for c in dict.fromkeys(r["condition"] for r in rows):
        cells = []
        for a in algs:
            r = next(r for r in rows if r["condition"] == c and r["algorithm"] == a)
            cells.append(f"{r['NR_dB']:.1f} dB ({r['conv_time_s']:.2f} s)" if r["stable"] else "unstable")
        lines.append(f"| {c} | " + " | ".join(cells) + " |")
    lines += ["", "Cell = NR in dB (convergence time).",
              "Python per-sample timings are in the CSV but are NOT representative of the C++ real-time path."]
    path.write_text("\n".join(lines) + "\n")


def plot(curves, rows, outdir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    conds = list(dict.fromkeys(r["condition"] for r in rows))
    fig, axs = plt.subplots(4, 2, figsize=(13, 13), sharex=True)
    for ax, c in zip(axs.ravel(), conds):
        for a in ALGORITHMS:
            env, off = curves[(c, a)]
            t = np.arange(len(env)) * 0.1
            ax.plot(t, np.clip(env, -120, 40), label=a, lw=1)
        ax.plot(t, off, "k--", lw=1, label="ANC off")
        ax.set_title(c, fontsize=9); ax.set_ylim(-120, 20); ax.grid(alpha=.3)
    axs[0, 0].legend(fontsize=7)
    for ax in axs[-1]:
        ax.set_xlabel("time (s)")
    for ax in axs[:, 0]:
        ax.set_ylabel("error power (dB)")
    fig.suptitle("SIMULATION — error-mic power vs time (identical noise for every algorithm)", fontsize=11)
    fig.tight_layout()
    fig.savefig(outdir / "comparison_sim.png", dpi=110)

    s = make_secondary_path(FS)
    fig, ax = plt.subplots(figsize=(6, 3))
    ax.stem(s, markerfmt=" "); ax.set_title("SIMULATION — secondary path used"); ax.grid(alpha=.3)
    fig.savefig(outdir / "secondary_path_sim.png", dpi=110)


if __name__ == "__main__":
    run_all(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[3] / "docs" / "figures")
