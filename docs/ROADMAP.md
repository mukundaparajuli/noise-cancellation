# Roadmap and task breakdown

Each phase ends with: tests run, results reported (pass/fail), remaining hardware dependencies listed, and a documented way to verify. Items marked **[HW]** cannot be completed or claimed without the physical hardware.

## Phase 1 – Repository analysis and architecture (this phase)
- [x] Inspect repo (empty), toolchain (g++, cmake, ALSA headers, Node, numpy; no scipy → uv venv) and proposal.
- [x] ARCHITECTURE.md, ROADMAP.md, RISKS.md, HARDWARE_SETUP.md (integration plan), README.md.
- [ ] Review by team; answer open questions (see README).

## Phase 2 – Audio hardware verification
Software (can be written and unit-tested on the dev PC with ALSA loopback / `snd-aloop`):
- [ ] `scripts/audio_probe.py` – list ALSA cards, supported rates/formats/channels/period sizes (`hw_params`), without assuming anything.
- [ ] `scripts/mic_test.py` – record N s from both channels; per-channel RMS, DC offset, peak, spectrum; detect "channel dead", "both channels identical" (L/R wiring error) and clipping.
- [ ] `scripts/speaker_test.py` – tone on L only, on R only, silence on the other; guarded by a fixed low amplitude and ramp.
- [ ] `scripts/duplex_test.py` – play a known sweep while recording both mics; check xruns, drift, and measure round-trip latency by cross-correlation (speaker→mic acoustic path included).
- [ ] Device-tree overlay/`asound.conf` candidates and the pass/fail checklist in HARDWARE_SETUP.md / AUDIO_CONFIGURATION.md.
- **[HW]** Run on the Pi; record results in HARDWARE_SETUP.md with date, Pi model, kernel, overlay. Anything not run stays marked *untested*.

## Phase 3 – Offline DSP
- [x] `dsp-python` package (uv venv; numpy, scipy, pytest, matplotlib).
- [x] Reference implementations: LMS, NLMS, FxLMS, FxNLMS (sample-by-sample, readable, no vectorised tricks), FIR utilities, probe/noise/tone generators.
- [x] Simulated duct: P(z), S(z) as FIR (with delay, lowpass/highpass like a small speaker + MEMS mic), sensor noise.
- [x] Secondary-path identification (NLMS and a least-squares cross-check) + save/load profile.
- [x] Tests: sign-convention proof, LMS/NLMS system-ID vs closed-form Wiener solution, FxLMS on tone/multi-tone/broadband converges, FxLMS with wrong-sign or no S diverges/poor (expected), step-size stability boundary, buffer-boundary equivalence (block-wise == sample-wise), NaN/Inf guards, determinism with fixed seeds.
- [x] Comparison plots and a table: LMS/NLMS/FxLMS/FxNLMS on identical simulated conditions (clearly labelled *simulation*).
- Exit: all tests green; plots in `docs/figures/`.

## Phase 4 – Physical ANC integration
- [x] C++ engine skeleton: HAL interface, `SimDevice`, `AlsaDevice` (compiles, untested on hardware), safety chain, CLI. (`WavDevice` still to do.)
- [x] Port FxLMS first (all four ported); **cross-check against Python reference** with shared test vectors (max abs diff ≤ 1e-5 in float32 vs float64 oracle with documented tolerance).
- [ ] **[HW]** Secondary-path calibration on the real duct; validate fit on held-out probe.
- [ ] **[HW]** ANC on with single tone at 500 Hz → measure NR; then other frequencies. Stability test: deliberately large μ with limiter active; verify mute/guard works.
- Exit: documented measured NR at ≥1 frequency, or documented diagnosis of why not.

## Phase 5 – Real-time optimisation
- [ ] Benchmarks: per-block processing time distribution (mean/p99/max), xrun count, CPU %, at several (rate, period, L, Ls).
- [ ] Optimisations only where measured: float32 SIMD (NEON on Pi / AVX on dev), circular-buffer without modulo (double-length buffer), `-O3 -march=native`, `mlockall`, `SCHED_FIFO`, CPU isolation (`isolcpus`/affinity), IRQ affinity if needed.
- [ ] End-to-end latency measurement (loopback cross-correlation) vs. causality requirement (see RISKS R2).
- [x] Implement LMS, NLMS, FxNLMS in C++ (cross-checked as above).

## Phase 6 – Dashboard
- [x] control-service: REST + WebSocket, engine client, spectrum (Welch) computation, experiment store.
- [x] Dashboard: Overview, Live monitoring, Algorithm comparison, Calibration, Experiments, Settings. Data-provenance labels and mode banner from day one.
- [x] Works against `SimDevice` (labelled) on the dev PC; **[HW]** re-verification on the Pi still pending.

## Phase 7 – Research evaluation
- [ ] Experiment runner implementing the brief's grid (5 frequencies × 7 conditions × 4 algorithms × repeated trials), identical noise realisation per algorithm (seeded generator inside the engine).
- [ ] Statistics (mean, std, 95 % CI), CSV export, plots, tables.
- [ ] EXPERIMENTS.md with procedure, results and limitations; **only measured hardware data goes in hardware results tables.**

## Documentation deliverables
README, ARCHITECTURE, HARDWARE_SETUP, WIRING, AUDIO_CONFIGURATION, CALIBRATION, DSP_ALGORITHMS, EXPERIMENTS, TROUBLESHOOTING. Each is written when the corresponding phase produces real content (no empty stubs): WIRING/AUDIO_CONFIGURATION in Phase 2, DSP_ALGORITHMS/CALIBRATION in Phase 3–4, EXPERIMENTS in Phase 7, TROUBLESHOOTING accumulated throughout.

## Dev environment
- Dev PC (x86_64, this machine): all software phases, `snd-aloop` for ALSA tests, simulation.
- Raspberry Pi (model TBC; proposal assumes Pi 5 8 GB): Raspberry Pi OS 64-bit, cross-checks and all **[HW]** items. Engine must build natively on both (no x86-only intrinsics without fallback).
