"""Integration: real anc_engine process (SIMULATION, paced to real time) + service API.
Skipped if the engine binary is not built."""
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from anc_service.app import create_app

ENGINE = Path(__file__).resolve().parents[2] / "anc-engine" / "build" / "anc_engine"
pytestmark = pytest.mark.skipif(not ENGINE.exists(), reason="build anc-engine first")


def wait(pred, timeout, what):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.25)
    raise AssertionError(f"timeout: {what}")


@pytest.fixture(scope="module")
def stack():
    sock = tempfile.mkdtemp(prefix="anc_", dir="/tmp")
    data = tempfile.mkdtemp(prefix="anc_data_")
    eng = subprocess.Popen([str(ENGINE), "--serve", sock, "--realtime-sim", "--algo", "fxnlms", "--limit", "1"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait(lambda: Path(sock, "control.sock").exists(), 5, "engine sockets")
    with TestClient(create_app(sock, data)) as c:
        wait(lambda: c.get("/api/status").json().get("connected"), 5, "service connected")
        yield c, Path(data)
    eng.terminate()
    eng.wait(5)
    shutil.rmtree(sock, ignore_errors=True)
    shutil.rmtree(data, ignore_errors=True)


def status(c):
    return c.get("/api/status").json()


def test_full_flow(stack):
    c, data = stack
    s = status(c)
    assert s["mode"] == "SIMULATION" and s["state"] == "idle"
    assert s["measured"]["end_to_end_latency_ms"] is None          # never fabricated
    # safety / validation
    assert c.post("/api/anc/on").status_code == 400                # no baseline yet
    assert c.post("/api/params", json={"mu": 50}).status_code == 400
    assert c.post("/api/params", json={"out_limit": 5}).status_code == 400
    # calibrate -> baseline -> ANC
    assert c.post("/api/calibrate?Ls=192").status_code == 200
    wait(lambda: status(c)["calibration"]["calibrated"], 20, "calibration")
    assert status(c)["measured"]["calibration_fit_db"] < -20
    tp = c.get("/api/secondary_path").json()
    assert len(tp["taps"]) == 192
    assert c.post("/api/params", json={"noise": "tone", "f0": 500, "mu": 0.008}).status_code == 200
    assert c.post("/api/baseline?seconds=1.5").status_code == 200
    wait(lambda: status(c)["baseline_ok"] and status(c)["state"] == "idle", 10, "baseline")
    assert c.post("/api/anc/on").status_code == 200
    nr = wait(lambda: (status(c)["measured"]["noise_reduction_db"] or 0) > 15 and status(c)["measured"]["noise_reduction_db"], 20, "NR>15 dB")
    s = status(c)
    assert s["state"] == "anc_on" and s["measured"]["xruns"] == 0
    assert s["measured"]["proc_time_us"] > 0
    sp = c.get("/api/spectrum").json()
    assert sp["before"] is not None and len(sp["f"]) > 100
    with c.websocket_connect("/ws") as ws:
        m = ws.receive_json()
        assert m["type"] == "live" and m["status"]["mode"] == "SIMULATION" and "wave" in m
    # profile save / load round-trip, with mismatch protection done by the engine
    assert c.post("/api/profiles/test_prof/save").status_code == 200
    assert c.get("/api/profiles").json()[0]["source"] == "simulation"
    # emergency mute
    assert c.post("/api/mute").status_code == 200
    wait(lambda: status(c)["state"] == "idle" and status(c)["muted"], 3, "mute")
    wait(lambda: status(c)["measured"]["out_rms"] is not None and status(c)["measured"]["out_rms"] < 1e-3, 3, "silent output")
    assert c.post("/api/profiles/test_prof/load").status_code == 200
    assert c.post("/api/profiles/../x/load").status_code in (400, 404)


def test_experiment_runs_and_exports(stack):
    c, data = stack
    cfg = {"name": "smoke", "algorithms": ["nlms", "fxnlms"], "trials": 2, "run_s": 4, "baseline_s": 1,
           "conditions": [{"name": "tone 500 Hz", "noise": "tone", "f0": 500, "amp": 0.5},
                          {"name": "tone 250 Hz", "noise": "tone", "f0": 250, "amp": 0.5}]}
    eid = c.post("/api/experiments", json=cfg).json()["id"]
    assert c.post("/api/experiments", json=cfg).status_code == 409  # one at a time
    r = wait(lambda: (lambda j: j if j["info"]["state"] in ("done", "failed") else None)(c.get(f"/api/experiments/{eid}").json()), 180, "experiment")
    assert r["info"]["state"] == "done", r["info"]["error"]
    assert len(r["runs"]) == 8 and all(x["source"] == "simulation" for x in r["runs"])
    agg = {(a["condition"], a["algorithm"]): a for a in r["aggregate"]}
    assert agg[("tone 500 Hz", "fxnlms")]["NR_dB_mean"] > 20 and agg[("tone 500 Hz", "fxnlms")]["trials"] == 2
    # baselines depend on S phase: fail at 250 Hz where FxNLMS works (same finding as the offline study)
    assert agg[("tone 250 Hz", "fxnlms")]["NR_dB_mean"] > agg[("tone 250 Hz", "nlms")]["NR_dB_mean"] if agg[("tone 250 Hz", "nlms")]["stable_trials"] else True
    csv = c.get(f"/api/experiments/{eid}/csv").text
    assert csv.splitlines()[0].startswith("source,") and "simulation" in csv
    assert (data / "experiments" / eid / "results.json").exists()
