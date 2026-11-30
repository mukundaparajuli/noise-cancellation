# DSP algorithms

Implementation: `dsp-python/ancdsp/algorithms/`. Tests: `dsp-python/tests/`. Everything validated so far is **simulation / generated signals**; no hardware result exists.

## Conventions (physical, not copied from the textbook)
| Symbol | Meaning |
|---|---|
| `x(n)` | reference mic sample |
| `y(n) = wᵀ x_vec(n)` | controller output sent to the speaker DAC (`x_vec` newest-first) |
| `d(n)` | primary noise at the error mic (ANC off) |
| `e(n) = d(n) + (s∗y)(n)` | error mic: acoustic pressures **add**; `s` is the measured speaker→mic path with its own sign |
| `x′(n) = (ŝ∗x)(n)` | filtered reference |

| Algorithm | Update | Uses S(z)? |
|---|---|---|
| LMS | `w ← w − μ e x_vec` | no |
| NLMS | `w ← w − μ e x_vec / (ε + ‖x_vec‖²)` | no |
| FxLMS | `w ← w − μ e x′_vec` | yes (ŝ) |
| FxNLMS | `w ← w − μ e x′_vec / (ε + ‖x′_vec‖²)` | yes (ŝ) |

The proposal writes `e = d − y′`, `w ← w + μ e x′`. That is the same algorithm when `y′ = −s∗y` (anti-noise defined as subtracted). `test_textbook_proposal_convention_equivalent` verifies the weights are identical (1e-9) between the two forms. Using the proposal's `+` with our physical `e` would climb the gradient: `test_wrong_sign_update_diverges`.

Per-sample order: `y = output(x_n)` → plant produces `e_n` → `adapt(e_n)`. Weights initialise to zero (silent start). History buffers are zeroed; first samples are not used for metrics.

## Why LMS/NLMS are only baselines
The gradient of `e²` wrt `w` is `e·(s∗x)`, not `e·x`. LMS/NLMS use `x`, i.e. a gradient rotated by the phase of `S(jω)` at the signal frequency. If that phase is within ±90° the update still descends and the baseline works (slower, less robust); beyond ±90° it climbs and diverges. Tested explicitly with the simulated path: phase −177° at 250 Hz (baselines fail) and +6° at 500 Hz (baselines happen to work) — `test_unfiltered_lms_*`. On real hardware the phase depends on speaker/mic/duct delay, so baseline performance will vary by frequency; this is a result to report.

## Step size and stability
- Broadband: `μ < 1 / (P_x′ (L + Δ))` (Kuo & Morgan), `Δ` = secondary-path delay in samples.
- Narrowband (tones): the autocorrelation is rank 2 with `λ ≈ L·P/2`, and the delay limits the gain: `μ < 2 sin(π/(4Δ+2)) / λ_max` (Elliott). For FxNLMS the normalised bound is `4 sin(π/(4Δ+2))`; with `Δ≈32` that is ≈ 0.1.
- `ancdsp.algorithms.max_stable_mu(...)` implements both. The first draft of this function used only the broadband bound; tests showed FxNLMS with μ = 0.3 diverged on a tone, so the narrowband bound was added. They are rules of thumb: stability is verified empirically (`test_step_size_bound`: 0.5× bound stable, 6× diverges).
- Protections in the controller: non-finite inputs are ignored/skipped (counted), non-finite weights → controller zeroes itself and latches `diverged`, optional hard `output_limit`, optional leakage. The real-time engine adds a divergence guard, slew limiter and mute (see ARCHITECTURE.md).

## Secondary-path identification
`ancdsp/calibration/secondary_path.py`: white-noise probe → NLMS (primary, as in the proposal) with a least-squares cross-check, trained on the first 75 % and **validated on the held-out 25 %** (normalised residual in dB; the achievable value is bounded by the noise floor, so the test compares against it). Profiles are JSON with `source` (`hardware|simulation|file`), rate, block size, fit report; loading with a different rate or block size raises, because the path includes I/O latency.

## Test inventory (30 tests, all passing)
LMS/NLMS vs an independent naive reference (exact to 1e-12) · NLMS vs least-squares/Wiener solution · sign-convention equivalence and wrong-sign failure · FxLMS/FxNLMS cancellation on tones 250–2000 Hz, multitone, broadband · baseline failure/success vs path phase · small ŝ error tolerated, 180° delay error fails · re-adaptation after primary-path change · amplitude step · step-size bound · zero init · NaN containment · output limit · constructor validation · **chunked == whole run bit-exact (buffer boundaries)** · determinism with seeds · secondary-path ID accuracy, NLMS-vs-LS agreement, ANC with the estimated ŝ, profile round-trip and mismatch refusal.

## Known limits of this phase
- Simulated paths are idealised FIRs; no speaker nonlinearity, no feedback from speaker to reference mic, no clock drift, no quantisation.
- Single trial per cell in the comparison table; variance over repeated trials comes with the experiment runner (Phase 7).
- Python timing is not representative of the C++ path.

## C++ engine (anc-engine) — findings from the simulated-device runs
Engine code: `anc-engine/include/anc/` (`dsp.h`, `safety.h`, `hal.h`, `engine.h`), tests `anc-engine/tests/test_main.cpp` (34 checks) and `dsp-python/tests/test_engine_interop.py`. **Everything below is SIMULATION; the ALSA device compiles but has never touched hardware.**

- **Oracle cross-check:** the C++ controllers reproduce the Python reference to ~1e-15 in double and ~1e-6 (relative 4e-7) in float32 on five fixtures (all four algorithms). Fixtures: `scripts/gen_crosscheck_fixtures.py`.
- **The engine loop adds one block of latency to the secondary path.** Output computed from sample *n* is played one period later. Calibration therefore runs through the same loop, so `ŝ` has ≈ `block` leading near-zero taps (tested). `Ls` must exceed block + physical path length. Using `ŝ` without the block latency fails (tested at 400 Hz: ≈ 0 dB / guard trip).
- **Step size shrinks with block size.** Narrowband bound `4·sin(π/(4Δ+2))` with Δ ≈ block + path delay (≈ 96 samples at block 64) ≈ 0.033. Broadband needs a much larger μ (~0.1) to converge in reasonable time. Tone default μ = 0.008.
- **NLMS regulariser:** ε = 1e-6 made the first normalised updates explode (‖x′‖ ≈ 0 at turn-on): +8 dB error spike regardless of μ. Engine default is now ε = 1e-3·L (`--eps` to override). The Python reference keeps ε = 1e-6 (its fixtures and tests are unaffected, but the same start-up spike exists there).
- **Causality is real:** broadband with primary-path delay 40 samples vs loop latency ≈ 96 → ≈ 0 dB; with 120 or 200 samples (L = 256, μ = 0.1) → ≈ 19 dB. Tones are unaffected. This sets the minimum reference-to-error-mic spacing; reduce block size and/or lengthen the duct.
- **Output limit as actuator limit:** a 250 Hz tone needs |y| > 1.0 here; with limit 1.0 NR stalls at 4.5 dB, with limit 2 it reaches > 100 dB. A real small speaker will behave like a low limit at low frequency (risk R3). The controller is not told about clipping (no anti-windup yet).
- **Slew limiter distorts broadband anti-noise** (default 0.2/sample gave ≈ 0 dB while the Python oracle gave 40 dB). Slew is now off by default (`--slew` to enable); the hard clamp + soft mute gate + divergence guard remain.
- **Divergence guard:** trips when error power > 4× ANC-off baseline power for 50 blocks (≈ 200 ms at 16 kHz/64), or on non-finite error; it mutes and zeroes the weights. It compares against the baseline measured with ANC off, so after a large *increase* in noise level the baseline must be re-measured (not yet automatic). Tested with μ = 3 (NLMS needs μ < 2): trips, error returns to baseline.
- **Timing (laptop x86_64, not the Pi):** block 64 / L 128 / Ls 192: mean ≈ 49 µs per 4 ms period (≈ 1 %), p99 ≈ 68 µs. Block 16: mean 17 µs per 1 ms. Raspberry Pi numbers must be measured.

## Live stack findings (service + dashboard, SIMULATION)
- Integration tests (`control-service/tests/test_integration.py`) drive the real engine process through the API: baseline-before-ANC and unsafe-parameter rejection, calibration (fit < −20 dB), NR > 15 dB live, WebSocket stream, profile save/load, emergency mute (output → 0), and a 2-condition × 2-algorithm × 2-trial experiment with CSV export where every row carries `source=simulation`.
- Experiment demo (2 trials, 5 s runs): tone 1000 Hz → all four ≈ 51 dB; multitone → LMS/NLMS guard-tripped, FxLMS/FxNLMS ≈ 46 dB (≈ 1.3 s); tone 250 Hz at amp 0.3 → LMS/NLMS guard-tripped, FxLMS/FxNLMS 11.4 dB (limited by the 1.0 output limit). At 500 Hz the baselines also reach ≈ 51 dB because 96 samples of loop delay is exactly 3 periods there (phase ≈ 0°), the same phase coincidence seen offline.
- Limits: trials in simulation barely vary (std ≈ 0), so the ± values only become informative with real hardware noise; `end_to_end_latency_ms` is deliberately `null` until a hardware loopback exists; hardware-mode noise-source control is not implemented (the engine only generates simulated noise).
