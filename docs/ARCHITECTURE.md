# Architecture

Status: **Phase 1 – proposed design, nothing implemented or hardware-tested yet.**
Source of requirements: the project proposal (*Design and Implementation of a Real-Time Adaptive ANC System Using Raspberry Pi and FxLMS*, IOE Pashchimanchal Campus) plus the engineering brief. Where they disagree, the choice and reason are listed in §7.

## 1. System overview

Single-channel feedforward ANC in a controlled duct.

```
 noise speaker ──► [ reference mic ] ───── duct ───── [ cancellation spk ] ─ [ error mic ]
 (primary src)        x(n)                                  y(n)                e(n)
                         │                                    ▲                   │
                         ▼                                    │                   ▼
                  ┌───────────────────── Raspberry Pi: anc-engine ───────────────────┐
                  │  capture ─► W(z) adaptive FIR ─► limiter ─► playback             │
                  │         └─► Ŝ(z) filter ─► x'(n) ─┐                              │
                  │  error ──────────────────────────► update w (LMS/NLMS/Fx*)       │
                  └──────────────────────────────────────────────────────────────────┘
```

## 2. Components and process boundaries

| Component | Language | Runs as | Real-time? | Responsibility |
|---|---|---|---|---|
| `anc-engine` | C++17 | own process, `SCHED_FIFO`, pinned core | **Yes** | Audio I/O (HAL), filters, secondary-path ID, safety, telemetry out, control in |
| `dsp-python` | Python + NumPy/SciPy | library + CLI | No | Reference algorithms, signal generation, calibration analysis, evaluation metrics, tests |
| `control-service` | Python (FastAPI, uvicorn) | own process, normal priority | No | WebSocket/REST API, spectra, experiment sessions, storage, CSV export |
| `dashboard` | React + TypeScript + Vite, Plotly | browser | No | Monitoring, control, calibration, comparison, experiments |

**Isolation rule:** the dashboard and control service can crash, stall or be disconnected without affecting the audio loop. The engine never blocks on them.

### Engine ↔ service interface
- **Control (service → engine):** UNIX-domain socket, newline-delimited JSON commands (`start`, `stop`, `mute`, `set_params`, `calibrate`, `load_profile`, `run_experiment`). Handled by a non-RT control thread; parameter changes are handed to the RT thread through a lock-free single-slot mailbox and applied at a block boundary.
- **Telemetry (engine → service):** the RT thread writes decimated blocks (ref, err, output, metrics) into a lock-free SPSC ring buffer. A separate non-RT thread drains it into a UNIX datagram/stream socket. If the ring is full the **oldest data is dropped and a counter is incremented**; the RT thread never waits.
- Service → dashboard: WebSocket, JSON for status/metrics, binary frames for waveforms.

### Engine internals
```
anc-engine/
  include/anc/
    hal/        AudioDevice.h  (interface)   AlsaDevice.h   SimDevice.h   WavDevice.h
    dsp/        Fir.h  Lms.h  Nlms.h  FxLms.h  FxNlms.h  SecondaryPathId.h  SignalGen.h
    safety/     Limiter.h  DivergenceGuard.h  MuteGate.h
    rt/         SpscRing.h  Mailbox.h  Timing.h
    ctl/        ControlServer.h  Telemetry.h  Config.h
  src/ tests/
```
- **HAL (`AudioDevice`)**: `open(cfg)`, `readwrite(in_block, out_block)` – one blocking full-duplex call per period; the same interface is implemented by:
  - `AlsaDevice` – real hardware (`hw:` devices, mmap/`snd_pcm_link`ed capture+playback, configurable rate/period/format/channel map).
  - `SimDevice` – **simulated** duct: configurable primary path P(z), secondary path S(z), noise and sensor noise. Every telemetry frame it produces is tagged `source="simulation"`.
  - `WavDevice` – replays recorded reference/error files (`source="file"`).
- **Hardware-independent DSP core**: algorithms only see `float` blocks; no ALSA types leak in.
- **Per-sample adaptation inside a block**: the engine reads one period, then runs the filter sample by sample (output for sample *n* uses only data up to *n*), so the algorithm is exactly the textbook sample loop; block size only sets I/O latency, not algorithm behaviour.
- **Safety path (always in the output chain, not optional):** output ← `MuteGate(Limiter(y))`. Limiter = hard clamp to the configured amplitude limit plus a slew limit. `DivergenceGuard` mutes and zeroes weights when error power rises above a threshold relative to the ANC-off baseline for N consecutive blocks, or on NaN/Inf. Soft ramp on start and stop. Emergency mute is a single atomic flag checked every block, also settable from a signal handler.

## 3. Algorithm conventions (decided now, tested in Phase 3)

The proposal writes `e = d − y′` and `w ← w + μ e x′`. That is correct only if `y′` is defined as the anti-noise that is *subtracted*. The physical system adds pressures, so the implementation uses:

- Controller output `y(n) = wᵀ(n) x(n)` is what is sent to the speaker (positive DAC value = positive drive).
- Error microphone: `e(n) = d(n) + (s ∗ y)(n)` (acoustic superposition; `s` is the *measured* secondary path including its own sign and gain).
- Filtered reference: `x′(n) = (ŝ ∗ x)(n)`.
- Update: `w(n+1) = w(n) − μ e(n) x′(n)` (FxLMS) and `w − μ e x′ / (ε + ‖x′‖²)` (FxNLMS).
- Equivalent to the proposal's equation with `y′ = −s∗y`. A unit test will prove both sign conventions give the same trajectory when mapped, and that the wrong sign diverges.
- **LMS / NLMS baselines** use the unfiltered `x(n)` in the update (the "no secondary-path compensation" case). They are expected to be slow, to converge to a worse residual, or to diverge, depending on the phase of S(z) at the signal frequency. That behaviour is a *result* to report, not a bug. (LMS/NLMS are also validated in a classic system-identification setting where they are correct, so the implementations themselves are tested independently of the ANC setting.)
- **Alignment:** the secondary-path estimate is the impulse response from DAC sample to ADC sample, so it already includes I/O buffer latency; ŝ is identified with the same HAL and block settings used for ANC. Changing rate/period requires re-calibration (enforced by storing these in the profile and refusing mismatched loads).
- **Stability:** step size is bounded per algorithm (`μ_max` derived from `L`, `P_x′` and the estimated delay); the control service rejects values above it unless explicitly overridden.
- **Initialisation:** `w = 0` (silent start); filter history buffers zeroed; the first `max(L, Ls)` samples are not used for metrics.
- **Secondary-path ID:** white-noise (default) or chirp probe, NLMS-identified (as in the proposal), noise source and reference path off; the fit is validated on a held-out probe segment and the normalised misalignment/residual is stored with the profile. Profile = JSON header (rate, period, device, date, L_s, fit error, mode) + impulse response.

## 4. Metrics (definitions)

- `NR(dB) = 20·log10(RMS_off / RMS_on)` on the error mic over equal-length steady-state windows, same position, same noise settings. Positive = reduction.
- Band-limited NR also reported (per test tone/band) using FFT bin or band RMS.
- Convergence time: first time the 100 ms-smoothed error envelope stays within 3 dB of its final steady-state value (definition stored in results).
- Mean/std over repeated trials; all runs record full config.
- **Caveat that the dashboard and reports must state:** NR measured at the error mic is measured *at the controlled point*, where cancellation is best. Independent validation needs a second microphone or sound-level meter at a different position. A calibrated SPL is not available from the INMP441 unless the mic is calibrated against a reference (sensitivity is nominal −26 dBFS @ 94 dB SPL; treat as *estimated*).

## 5. Dashboard data-provenance rules
Every value shown carries one of three labels: **measured** (from hardware ADC), **estimated** (derived, e.g. SPL from nominal mic sensitivity, secondary-path model), **configured** (user parameter). A permanent banner shows `HARDWARE`, `SIMULATION` or `FILE REPLAY`. Experiments store the mode; simulation runs cannot be exported without the mode column and cannot be merged into hardware comparison tables unless explicitly selected.

## 6. Repository layout
As in the brief, with `dsp-python/pyproject.toml` (uv venv), `anc-engine/CMakeLists.txt`, `control-service/` (FastAPI app), `dashboard/` (Vite). Data under `data/` is git-ignored except for small fixtures.

## 7. Deviations from the proposal (and why)

| Proposal | This design | Reason |
|---|---|---|
| Separate I2S DAC/HAT + Class-D amp | MAX98357A (DAC + amp in one) | Already purchased; one device does both. |
| One cancellation speaker + one noise speaker, unspecified amp for noise | **Recommended: second MAX98357A on the same I2S bus, set to the other stereo channel** (L = anti-noise, R = noise source). Alternative: USB audio dongle for the noise source. | One MAX98357A cannot play two different signals. Same-bus stereo keeps both outputs sample-synchronous and lets the engine generate repeatable test noise. Needs verification (§ HARDWARE_SETUP). |
| Python ALSA bindings for prototyping | Python is used only offline (no real-time audio in Python) | Avoids having two real-time paths to keep consistent. |
| Real-time path "Python first, then C++" | C++ engine with a `SimDevice` from the start; Python reference is the oracle for C++ | Lets the dashboard work in simulation and ensures C++ == Python via shared test vectors. |
| Default sample rate unspecified | Start at 16 kHz, period 64; evaluate 32/48 kHz and smaller periods by measurement | Conservative; I2S/ALSA latency decides the achievable causality margin. |
| AI tuning layer | Not started | Brief: only after classical ANC works. |
