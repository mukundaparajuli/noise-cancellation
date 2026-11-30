"""FastAPI control & monitoring service. Never in the audio path."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import time
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from .engine_client import ControlClient, EngineUnavailable, TelemetryReader
from .experiments import ExperimentRunner
from .spectrum import spectrum_db
from .stats import sanitize


class Params(BaseModel):
    algo: str | None = None
    L: int | None = None
    mu: float | None = None
    eps: float | None = None
    out_limit: float | None = None
    noise: str | None = None
    f0: float | None = None
    amp: float | None = None
    mic_noise: float | None = None
    p_delay: int | None = None


class Service:
    def __init__(self, engine_dir: str, data_dir: Path):
        self.engine = ControlClient(f"{engine_dir}/control.sock")
        self.telemetry = TelemetryReader(f"{engine_dir}/telemetry.sock")
        self.data = Path(data_dir)
        (self.data / "calibration").mkdir(parents=True, exist_ok=True)
        (self.data / "experiments").mkdir(parents=True, exist_ok=True)
        self.experiments: dict[str, ExperimentRunner] = {}
        self.before: dict | None = None
        self._last_state = None
        self._cpu_prev = None
        self.telemetry.add_listener(self._on_frame)
        self.telemetry.start()

    def fs(self):
        f = self.telemetry.last
        return f.fs if f else 16000

    def _on_frame(self, f):
        # "before" spectrum = error spectrum at the end of the ANC-off baseline measurement
        if self._last_state == "measuring_baseline" and f.state == "idle":
            w = self.telemetry.waveform(1.0)
            if w:
                fs, d = w
                fr, e = spectrum_db(d["err"], fs)
                _, r = spectrum_db(d["ref"], fs)
                self.before = {"f": fr[::2].tolist(), "err_db": e[::2].tolist(), "ref_db": r[::2].tolist(),
                               "captured": time.strftime("%H:%M:%S"), "source": f.source}
        self._last_state = f.state

    def cpu_percent(self, pid: int):
        try:
            with open(f"/proc/{pid}/stat") as fh:
                parts = fh.read().rsplit(")", 1)[1].split()
            ticks = int(parts[11]) + int(parts[12])
        except (OSError, IndexError, ValueError):
            return None
        now = time.time()
        prev, self._cpu_prev = self._cpu_prev, (now, ticks)
        if not prev or now - prev[0] < 0.2:
            return None
        return 100 * (ticks - prev[1]) / os.sysconf("SC_CLK_TCK") / (now - prev[0])

    def status(self):
        """Structured so the UI can label provenance: measured / estimated / configured."""
        try:
            s = self.engine.call(cmd="status")
        except EngineUnavailable as e:
            return {"connected": False, "mode": "disconnected", "error": str(e)}
        f = self.telemetry.last
        fresh = f is not None and not self.telemetry.stale()
        cpu = self.cpu_percent(s["pid"]) if s.get("pid") else None
        period_ms = 1000 * s["block"] / s["fs"]
        return sanitize({
            "connected": True, "mode": s["source"].upper(), "state": s["state"], "muted": s["muted"], "tripped": s["tripped"],
            "measured": {
                "err_rms": f.err_rms if fresh else None, "ref_rms": f.ref_rms if fresh else None, "out_rms": f.out_rms if fresh else None,
                "baseline_rms": s["baseline_rms"] if s["baseline_ok"] else None,
                "noise_reduction_db": f.nr_db if fresh and f.state == "anc_on" else None,
                "proc_time_us": f.proc_us if fresh else None, "engine_cpu_pct": cpu,
                "xruns": s["xruns"], "dropped_telemetry_frames": s["dropped_frames"],
                "calibration_fit_db": s["cal_holdout_fit_db"] if s["calibrated"] else None, "end_to_end_latency_ms": None,
            },
            "estimated": {"io_loop_latency_ms": period_ms,
                          "note_latency": "one audio period of buffering in the engine loop; true end-to-end latency needs a hardware loopback measurement"},
            "configured": {k: s[k] for k in ("algo", "L", "mu", "eps", "out_limit", "fs", "block", "noise", "f0", "amp", "p_delay", "mic_noise")},
            "calibration": {"calibrated": s["calibrated"], "taps": s["cal_Ls"], "source": s["cal_source"]},
            "baseline_ok": s["baseline_ok"],
        })


def create_app(engine_dir: str, data_dir: str | Path) -> FastAPI:
    svc = Service(engine_dir, Path(data_dir))
    app = FastAPI(title="ANC control service")
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    app.state.svc = svc

    def call(**kw):
        try:
            r = svc.engine.call(**kw)
        except EngineUnavailable as e:
            raise HTTPException(503, str(e))
        if not r.get("ok"):
            raise HTTPException(400, r.get("error", "engine error"))
        return r

    @app.get("/api/status")
    def status():
        return svc.status()

    @app.post("/api/params")
    def params(p: Params):
        return call(cmd="set", **{k: v for k, v in p.model_dump().items() if v is not None})

    @app.post("/api/baseline")
    def baseline(seconds: float = 2.0):
        return call(cmd="baseline", seconds=seconds)

    @app.post("/api/anc/{on}")
    def anc(on: str):
        if on not in ("on", "off"):
            raise HTTPException(404)
        return call(cmd="anc_on" if on == "on" else "anc_off")

    @app.post("/api/mute")
    def mute():
        return call(cmd="mute")

    @app.post("/api/calibrate")
    def calibrate(Ls: int = 192):
        return call(cmd="calibrate", Ls=Ls)

    @app.get("/api/secondary_path")
    def secondary_path():
        r = call(cmd="secondary_path")
        s = svc.status()
        return {"taps": r["taps"], "fs": s["configured"]["fs"], "source": s["calibration"]["source"], "fit_db": s["measured"]["calibration_fit_db"]}

    def prof_path(name: str):
        if not name.replace("-", "").replace("_", "").isalnum():
            raise HTTPException(400, "profile name: letters, digits, - and _ only")
        return svc.data / "calibration" / f"{name}.json"

    @app.get("/api/profiles")
    def profiles():
        out = []
        for p in sorted((svc.data / "calibration").glob("*.json")):
            j = json.loads(p.read_text())
            out.append({"name": p.stem, **{k: j.get(k) for k in ("created", "source", "sample_rate", "block_size", "taps", "fit")}})
        return sanitize(out)

    @app.post("/api/profiles/{name}/save")
    def save_prof(name: str):
        return call(cmd="save_profile", path=str(prof_path(name)))

    @app.post("/api/profiles/{name}/load")
    def load_prof(name: str):
        if not prof_path(name).exists():
            raise HTTPException(404, "no such profile")
        return call(cmd="load_profile", path=str(prof_path(name)))

    @app.get("/api/spectrum")
    def spectrum(seconds: float = 1.0):
        w = svc.telemetry.waveform(seconds)
        if not w:
            raise HTTPException(503, "no telemetry yet")
        fs, d = w
        f, e = spectrum_db(d["err"], fs)
        _, r = spectrum_db(d["ref"], fs)
        return sanitize({"f": f[::2].tolist(), "err_db": e[::2].tolist(), "ref_db": r[::2].tolist(), "before": svc.before,
                         "unit": "dB re full-scale^2/Hz (relative; not calibrated SPL)", "source": svc.telemetry.last.source})

    # ---------------- experiments ----------------
    @app.post("/api/experiments")
    def start_experiment(cfg: dict):
        if any(r.state == "running" for r in svc.experiments.values()):
            raise HTTPException(409, "an experiment is already running")
        r = ExperimentRunner(svc, cfg, svc.data / "experiments")
        svc.experiments[r.id] = r
        r.start()
        return r.info()

    def disk_experiments():
        out = []
        for p in sorted((svc.data / "experiments").glob("*/results.json"), reverse=True):
            try:
                out.append(json.loads(p.read_text()))
            except ValueError:
                pass
        return out

    @app.get("/api/experiments")
    def list_experiments():
        live = {k: v.info() for k, v in svc.experiments.items()}
        res = []
        for e in disk_experiments():
            i = e["info"]
            res.append(live.pop(i["id"], i))
        return sorted(res + list(live.values()), key=lambda e: e["id"], reverse=True)   # newest first

    @app.get("/api/experiments/{eid}")
    def get_experiment(eid: str):
        r = svc.experiments.get(eid)
        if r:
            return sanitize({"info": r.info(), "runs": r.rows, "aggregate": r.aggregate()})
        p = svc.data / "experiments" / eid / "results.json"
        if not eid.replace("-", "").isalnum() or not p.exists():
            raise HTTPException(404)
        return json.loads(p.read_text())

    @app.post("/api/experiments/{eid}/cancel")
    def cancel(eid: str):
        r = svc.experiments.get(eid)
        if not r:
            raise HTTPException(404)
        r.cancel.set()
        return {"ok": True}

    @app.get("/api/experiments/{eid}/csv", response_class=PlainTextResponse)
    def export_csv(eid: str):
        p = svc.data / "experiments" / eid / "results.csv"
        if not eid.replace("-", "").isalnum() or not p.exists():
            raise HTTPException(404)
        return PlainTextResponse(p.read_text(), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename={eid}.csv"})

    # ---------------- live stream ----------------
    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()
        try:
            n = 0
            while True:
                msg = {"type": "live", "status": await asyncio.to_thread(svc.status)}
                w = svc.telemetry.waveform(0.25)
                if w and not svc.telemetry.stale():
                    fs, d = w
                    k = int(0.05 * fs)                       # last 50 ms at full rate
                    msg["wave"] = {"fs": fs, **{n_: d[n_][-k:].round(5).tolist() for n_ in d}}
                    if n % 2 == 0:
                        w1 = svc.telemetry.waveform(1.0)
                        f, e = spectrum_db(w1[1]["err"], fs)
                        _, r = spectrum_db(w1[1]["ref"], fs)
                        msg["spectrum"] = {"f": f[::2].tolist(), "err_db": e[::2].tolist(), "ref_db": r[::2].tolist(), "before": svc.before}
                await sock.send_text(json.dumps(sanitize(msg)))
                n += 1
                await asyncio.sleep(0.2)
        except (WebSocketDisconnect, RuntimeError):
            return

    return app
