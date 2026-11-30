# Real-Time Adaptive ANC Research Prototype (Raspberry Pi + FxLMS)

Single-channel feedforward active noise cancellation in a duct: reference mic → adaptive filter → cancellation speaker → error mic, comparing LMS, NLMS, FxLMS and FxNLMS on identical conditions, with a live web dashboard and repeatable experiments.

## Status
**Phases 1 (plan) and 3 (offline DSP, simulation only) complete. No hardware tests yet.** Development/testing is on a laptop for now; the Pi comes later. Nothing in this repository claims that physical ANC has been achieved.

| Phase | State |
|---|---|
| 1 Architecture & plan | done |
| 2 Audio hardware verification | not started (scripts can run on the laptop sound card; I2S needs the Pi) |
| 3 Offline DSP (Python) | done — 30 tests pass; simulation only (`docs/DSP_ALGORITHMS.md`, `docs/figures/`) |
| 4 Physical ANC | software done (engine + `AlsaDevice`, simulated end-to-end); **no hardware run yet** |
| 5 Real-time C++ engine | started: C++ algorithms/safety/HAL, cross-checked vs Python; Pi profiling pending |
| 6 Dashboard | done for simulation: engine live mode + control service + React dashboard (Overview, Live, Calibration, Experiments, Settings); hardware re-verification pending |
| 7 Research evaluation | experiment runner (repeated trials, mean/std, CSV) exists; no hardware results yet |

## Documents
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) – components, interfaces, algorithm sign conventions, metrics, deviations from the proposal
- [docs/DSP_ALGORITHMS.md](docs/DSP_ALGORITHMS.md) – conventions, stability, tests, limits
- [docs/ROADMAP.md](docs/ROADMAP.md) – phases and task breakdown with exit criteria
- [docs/RISKS.md](docs/RISKS.md) – risk register
- [docs/HARDWARE_SETUP.md](docs/HARDWARE_SETUP.md) – wiring plan, driver options, Phase 2 checklist, verification log

## Open questions (none block Phase 3)
1. **Raspberry Pi model** – Pi 5 (per proposal) or something else?
2. **Noise-source output** – will you add a second MAX98357A (recommended, same I2S bus on the other channel), a USB audio dongle, or something else?
3. **Duct dimensions** (length, diameter, ref-mic → speaker → error-mic spacing) – determines the latency budget for broadband noise.
4. Is a sound-level meter or a third reference microphone available for independent verification?

Defaults used until answered: Pi 5, second MAX98357A, 16 kHz / period 64 starting point.

## Build and run the engine (simulation by default)
```
cd anc-engine && cmake -S . -B build && cmake --build build -j && ./build/anc_tests
./build/anc_engine --algo fxnlms --noise tone --f0 500 --mu 0.008 --limit 1   # prints SOURCE: simulation
./build/anc_engine --help                                                     # --mode alsa is UNTESTED
```

## Run the live stack (simulation)
```
scripts/run_sim_stack.sh                   # engine (paced simulation, limit 1.0) + control service on :8000
cd dashboard && npm install && npm run dev  # http://127.0.0.1:5173
```
Typical session: Overview → *Measure baseline* → Calibration → *Start calibration* → Overview → *ANC on*. The banner always shows `SIMULATION`/`HARDWARE`; every tile is tagged measured / estimated / configured. `Experiments` runs the algorithm grid with repeated trials and exports CSV (`data/experiments/<id>/`). Emergency mute works from the Overview page and via `POST /api/mute`.

Service/engine interface: `control-service/anc_service/` (REST + `/ws`), engine sockets `control.sock` (line JSON) and `telemetry.sock` (64-byte header + 3×block float32). The service is never in the audio path: stopping it leaves the engine running.

## Run the DSP tests
```
cd dsp-python && uv sync && uv run pytest -q          # ~90 s
cd control-service && uv sync && uv run pytest -q      # ~55 s, needs the built engine
uv run python -m ancdsp.evaluation.compare           # regenerates docs/figures (SIMULATION)
```
