# Algorithm comparison — SIMULATION ONLY (no hardware)

Simulated duct, fs=16000 Hz, L=128, mic noise 0.003. NR = 20 log10(RMS_off/RMS_on) over the last 1 s.
`unstable` = diverged or error grew >10x. Single trial per cell (no variance yet; repeated trials come with the experiment runner).

| condition | LMS | NLMS | FxLMS | FxNLMS |
|---|---|---|---|---|
| tone 250 Hz | -19.4 dB (0.00 s) | -19.4 dB (0.00 s) | 47.0 dB (0.10 s) | 47.0 dB (0.10 s) |
| tone 500 Hz | 47.3 dB (0.10 s) | 47.3 dB (0.10 s) | 47.1 dB (0.10 s) | 47.1 dB (0.10 s) |
| tone 1000 Hz | 47.2 dB (0.10 s) | 47.2 dB (0.10 s) | 47.2 dB (0.10 s) | 47.2 dB (0.10 s) |
| multitone 250+500+1000 | -23.6 dB (0.10 s) | -23.7 dB (0.10 s) | 42.5 dB (0.10 s) | 42.5 dB (0.10 s) |
| broadband 200-3000 Hz | -17.6 dB (0.10 s) | -17.6 dB (0.10 s) | 42.5 dB (3.20 s) | 43.0 dB (3.20 s) |
| amplitude x5 at 3 s (500 Hz) | 60.6 dB (3.10 s) | 61.2 dB (3.10 s) | unstable | 61.1 dB (3.10 s) |
| freq 500->1000 Hz at 3 s | 47.2 dB (3.10 s) | 47.2 dB (3.10 s) | 47.1 dB (3.10 s) | 47.2 dB (3.10 s) |
| primary path change at 3 s (broadband) | -20.7 dB (0.10 s) | -20.7 dB (0.10 s) | 41.6 dB (4.20 s) | 42.1 dB (4.20 s) |

Cell = NR in dB (convergence time).
Python per-sample timings are in the CSV but are NOT representative of the C++ real-time path.
