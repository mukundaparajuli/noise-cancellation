"""Experiment runner. Drives the engine through: set params -> ANC-off baseline -> ANC on (timed by
telemetry frame time, not wall time) -> metrics. Every run stores the full engine config and the data
source; simulation and hardware rows are never mixed silently (the `source` column is always written).
"""
from __future__ import annotations

import csv
import json
import math
import queue
import threading
import time
import uuid
from pathlib import Path

import numpy as np

from .stats import convergence_time, mean_std, nr_db, sanitize

ALGOS = ["lms", "nlms", "fxlms", "fxnlms"]
DEFAULT_CONDITIONS = [
    {"name": "tone 500 Hz", "noise": "tone", "f0": 500, "amp": 0.5},
]


def default_mu_n(noise: str) -> float:
    return 0.2 if noise == "broadband" else 0.008


class ExperimentRunner(threading.Thread):
    def __init__(self, svc, config: dict, root: Path):
        super().__init__(daemon=True)
        self.svc, self.cfg = svc, config
        self.id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.dir = root / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state = "queued"
        self.error = None
        self.rows: list[dict] = []
        self.total = 0
        self.done = 0
        self.current = ""
        self.cancel = threading.Event()
        self.q: queue.Queue = queue.Queue()

    # ---------------- helpers ----------------
    def info(self):
        return {"id": self.id, "name": self.cfg.get("name"), "state": self.state, "error": self.error,
                "progress": {"done": self.done, "total": self.total, "current": self.current}, "config": self.cfg}

    def _frame_wait(self, pred, timeout_s, what):
        end = time.time() + timeout_s
        while time.time() < end:
            if self.cancel.is_set():
                raise RuntimeError("cancelled")
            try:
                f = self.q.get(timeout=0.5)
            except queue.Empty:
                continue
            if pred(f):
                return f
        raise TimeoutError(f"timeout waiting for {what}")

    def _call(self, **kw):
        r = self.svc.engine.call(**kw)
        if not r.get("ok"):
            raise RuntimeError(f"engine refused {kw.get('cmd')}: {r.get('error')}")
        return r

    def _abs_mu(self, algo, mu_n, L, ref_pow, s_hat, f0, noise):
        if algo in ("nlms", "fxnlms"):
            return mu_n
        P = ref_pow
        if algo == "fxlms":
            if noise == "broadband" or not s_hat.size:
                P = ref_pow * float(np.sum(s_hat ** 2))
            else:
                n = np.arange(len(s_hat))
                P = ref_pow * float(abs(np.sum(s_hat * np.exp(-2j * np.pi * f0 / self.svc.fs() * n))) ** 2)
        return mu_n / (L * max(P, 1e-12))

    # ---------------- main ----------------
    def run(self):
        self.state = "running"
        self.svc.telemetry.add_listener(self.q.put)
        try:
            self._run()
            self.state = "cancelled" if self.cancel.is_set() else "done"
        except Exception as e:                      # noqa: BLE001 — report, don't crash the service
            self.state, self.error = "failed", f"{type(e).__name__}: {e}"
        finally:
            self.svc.telemetry.remove_listener(self.q.put)
            try:
                self.svc.engine.call(cmd="anc_off")
            except Exception:
                pass
            self._save()

    def _run(self):
        cfg = self.cfg
        algos = [a.lower() for a in cfg.get("algorithms", ALGOS)]
        conds = cfg.get("conditions") or DEFAULT_CONDITIONS
        trials = int(cfg.get("trials", 3))
        run_s, base_s = float(cfg.get("run_s", 8)), float(cfg.get("baseline_s", 2))
        L = int(cfg.get("L", 128))
        self.total = len(conds) * len(algos) * trials
        st = self._call(cmd="status")
        self.cfg["engine_at_start"] = st
        out_limit = float(cfg.get("out_limit", st["out_limit"]))     # default: whatever the engine is configured with
        self.cfg["out_limit"] = out_limit
        self.cfg["source"] = st["source"]
        if any(a.startswith("fx") for a in algos) and not st["calibrated"]:
            self.current = "calibrating"
            self._call(cmd="calibrate", Ls=int(cfg.get("Ls", 192)))
            self._wait_status(lambda s: s["calibrated"] and s["state"] == "idle", 90, "calibration")
        s_hat = np.array(self._call(cmd="secondary_path")["taps"], float)
        for cond in conds:
            for trial in range(trials):
                for algo in algos:
                    if self.cancel.is_set():
                        return
                    self.current = f"{cond['name']} / {algo} / trial {trial + 1}"
                    self.rows.append(self._one(cond, algo, trial, L, out_limit, base_s, run_s, s_hat))
                    self.done += 1
                    self._save()

    def _wait_status(self, pred, timeout_s, what):
        end = time.time() + timeout_s
        while time.time() < end:
            if self.cancel.is_set():
                raise RuntimeError("cancelled")
            s = self._call(cmd="status")
            if pred(s):
                return s
            time.sleep(0.3)
        raise TimeoutError(f"timeout waiting for {what}")

    def _one(self, cond, algo, trial, L, out_limit, base_s, run_s, s_hat):
        mu_n = float(cond.get("mu_n", self.cfg.get("mu_n", default_mu_n(cond["noise"]))))
        self._call(cmd="anc_off")
        self._wait_status(lambda s: s["state"] == "idle", 10, "idle")
        base = {k: cond[k] for k in ("noise", "f0", "amp", "p_delay") if k in cond}
        base.setdefault("p_delay", 40)
        # preliminary set (mu placeholder) so the engine builds the right controller; mu fixed after baseline
        self._call(cmd="set", algo=algo, L=L, mu=0.001 if algo in ("lms", "fxlms") else mu_n, out_limit=out_limit, **base)
        # drain stale frames, then baseline
        while not self.q.empty():
            self.q.get_nowait()
        self._call(cmd="baseline", seconds=base_s)
        ref_pows = []
        self._frame_wait(lambda f: f.state == "measuring_baseline", 10, "baseline start")
        while True:
            f = self._frame_wait(lambda f: True, 15, "baseline")
            if f.state == "measuring_baseline":
                ref_pows.append(f.ref_rms ** 2)
            elif f.state == "idle":
                break
        ref_pow = float(np.mean(ref_pows[len(ref_pows) // 2:])) if ref_pows else 1.0
        mu_abs = self._abs_mu(algo, mu_n, L, ref_pow, s_hat, float(base.get("f0", 500)), base["noise"])
        self._call(cmd="set", mu=mu_abs)
        st = self._call(cmd="status")
        self._call(cmd="anc_on")
        events = sorted(cond.get("events", []), key=lambda e: e["t"])
        t0 = None
        errs, procs, seq0, x0, tripped = [], [], None, None, False
        fs = block = None
        while True:
            f = self._frame_wait(lambda f: f.state in ("anc_on", "idle"), 15, "ANC frames")
            if f.state == "idle" and t0 is not None:        # engine stopped ANC (guard or mute)
                tripped = True
                break
            if f.state != "anc_on":
                continue
            fs, block = f.fs, f.block
            if t0 is None:
                t0, seq0, x0 = f.seq, f.seq, f.xruns
            t = (f.seq - t0) * block / fs
            while events and t >= events[0]["t"]:
                self._call(cmd="set", **events.pop(0)["set"])
            errs.append(f.err_rms)
            procs.append(f.proc_us)
            tripped = tripped or f.tripped
            if t >= run_s:
                break
        final = self._call(cmd="status")
        tail = int(1.0 * fs / block) if fs else 1
        stable = not tripped and not final["tripped"] and len(errs) > tail
        tail_rms = float(np.sqrt(np.mean(np.square(errs[-tail:])))) if errs else float("nan")
        base_rms = st["baseline_rms"]
        procs_a = np.array(procs) if procs else np.array([float("nan")])
        period_us = 1e6 * block / fs if fs else float("nan")
        row = {
            "source": final["source"], "experiment": self.id, "condition": cond["name"], "algorithm": algo, "trial": trial + 1,
            "noise": base["noise"], "f0": base.get("f0"), "amp": base.get("amp"), "L": L, "mu_normalised": mu_n, "mu_applied": mu_abs,
            "out_limit": out_limit, "fs": fs, "block": block,
            "baseline_rms": base_rms, "final_rms": tail_rms,
            "NR_dB": nr_db(base_rms, tail_rms) if stable else float("nan"),
            "conv_time_s": convergence_time(errs, block, fs) if stable else float("nan"),
            "proc_mean_us": float(np.mean(procs_a)), "proc_p99_us": float(np.percentile(procs_a, 99)), "proc_max_us": float(np.max(procs_a)),
            "cpu_load_pct": 100 * float(np.mean(procs_a)) / period_us if fs else float("nan"),
            "xruns": (f.xruns - x0) if x0 is not None else 0, "stable": bool(stable), "guard_tripped": bool(tripped or final["tripped"]),
            "events": json.dumps(cond.get("events", [])),
            "err_rms_series": [round(float(v), 6) for v in errs[::max(1, len(errs) // 400)]],
        }
        self._call(cmd="anc_off")
        return row

    # ---------------- persistence ----------------
    def aggregate(self):
        agg = []
        keys = dict.fromkeys((r["condition"], r["algorithm"]) for r in self.rows)
        for (c, a) in keys:
            rs = [r for r in self.rows if r["condition"] == c and r["algorithm"] == a]
            nr_m, nr_s, nr_n = mean_std([r["NR_dB"] for r in rs])
            ct_m, ct_s, _ = mean_std([r["conv_time_s"] for r in rs])
            pm, ps, _ = mean_std([r["proc_mean_us"] for r in rs])
            agg.append({"source": rs[0]["source"], "condition": c, "algorithm": a, "trials": len(rs), "stable_trials": sum(r["stable"] for r in rs),
                        "NR_dB_mean": nr_m, "NR_dB_std": nr_s, "conv_time_s_mean": ct_m, "conv_time_s_std": ct_s,
                        "proc_mean_us_mean": pm, "cpu_load_pct_mean": mean_std([r["cpu_load_pct"] for r in rs])[0],
                        "xruns": sum(r["xruns"] for r in rs)})
        return agg

    def _save(self):
        res = {"info": self.info(), "runs": self.rows, "aggregate": self.aggregate()}
        (self.dir / "results.json").write_text(json.dumps(sanitize(res), indent=1, default=str))
        if self.rows:
            cols = [k for k in self.rows[0] if k != "err_rms_series"]
            with open(self.dir / "results.csv", "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                w.writerows(self.rows)
