# Hardware setup and integration plan

**Status of every item below: UNTESTED.** No hardware has been connected to this project yet. Pin assignments are the standard Raspberry Pi I2S pins and the manufacturer roles of each module; they must be re-checked against the exact breakouts you have. Record results in the "Verification log" at the bottom.

## 1. Parts
| Part | Qty | Notes |
|---|---|---|
| Raspberry Pi | 1 | Model TBC (proposal: Pi 5 8 GB). |
| INMP441 I2S MEMS mic | 2 | Reference + error. |
| 50 mm 4 Ω 5 W speaker | 2 | Cancellation + noise source. |
| MAX98357A I2S amp | 1 owned | A **second** one (or a USB audio dongle) is needed for the noise source. |
| Power | – | Pi PSU; amp from 5 V rail (speaker current spikes: keep wires short, add 100–470 µF near the amp). |

## 2. Key constraints (facts that drive the design)
1. A MAX98357A converts **one** I2S stream to **one** mono speaker output: it selects left, right or (L+R)/2 depending on the SD_MODE pin level. Two different signals therefore need two amps (each strapped to a different channel of the same stereo stream) or a second audio device.
2. Raspberry Pi exposes **one** I2S bus: BCLK, LRCLK, one data-in, one data-out. All devices on it share the sample rate. The Pi is clock master.
3. Two INMP441 can share BCLK/LRCLK and the same data line if one has L/R = GND (data in left slot) and the other L/R = VDD (data in right slot). Per the datasheet the SD output is high-impedance in the other slot. This yields one stereo capture stream.
4. Therefore, on one bus: capture = stereo (ref = left, err = right), playback = stereo (left = anti-noise amp, right = noise-source amp). **Whether the Linux driver exposes this as a full-duplex 2-in/2-out card must be tested** (R1).
5. Never drive a speaker directly from GPIO. All speaker current comes from the amp modules.

## 3. Proposed wiring (standard Pi header, BCM numbering)
| Signal | Pi pin | BCM | INMP441 #1 (ref) | INMP441 #2 (err) | MAX98357A (cancel) | MAX98357A #2 (noise) |
|---|---|---|---|---|---|---|
| BCLK | 12 | GPIO18 | SCK | SCK | BCLK | BCLK |
| LRCLK / WS | 35 | GPIO19 | WS | WS | LRC | LRC |
| Data in (mics → Pi) | 38 | GPIO20 | SD | SD | – | – |
| Data out (Pi → amps) | 40 | GPIO21 | – | – | DIN | DIN |
| 3.3 V | 1 | – | VDD | VDD | – | – |
| 5 V | 2/4 | – | – | – | VIN | VIN |
| GND | 6 etc. | – | GND | GND | GND | GND |
| Channel select | – | – | L/R → GND | L/R → 3.3 V | SD_MODE → *left* level | SD_MODE → *right* level |

Notes:
- Both mics' SD pins join on GPIO20. Keep BCLK/LRCLK wires short, equal length where possible, and away from speaker wires.
- INMP441 supply is 3.3 V (do **not** use 5 V). MAX98357A logic is 3.3 V-compatible.
- Verify the SD_MODE/GAIN behaviour on your breakout's documentation before wiring (resistor-dependent levels vary by board), then confirm by measurement: play a tone on left only, then right only (`speaker_test.py`).
- Set amp gain to the **minimum** initially.
- A full WIRING.md with photos/diagram is written after Phase 2 confirms the wiring works.

## 4. Driver/overlay candidates (to evaluate in Phase 2)
| Option | Idea | Risk |
|---|---|---|
| A | `dtoverlay=googlevoicehat-soundcard` – stock overlay for an I2S mic + MAX98357A-style amp on the same bus | Designed for one mic/mono; stereo capture, 16 vs 32-bit format, and Pi 5 behaviour unknown |
| B | Custom overlay: `simple-audio-card` + dummy codec(s) on the Pi's I2S controller | Needs writing/compiling a dtbo; most flexible |
| C | Mics on I2S (capture-only) and speakers via a USB audio dongle | Two clock domains; dongle latency; still valid for the research goal |
| D | Single USB audio interface for everything | Easiest; deviates from the proposal's low-cost I2S concept |

The HAL takes ALSA device names/format/channel map from config so A–D are interchangeable without code changes.

## 5. Phase 2 pass/fail checklist
1. `arecord -l`, `aplay -l` list the card. (pass/fail)
2. Capture 2 channels, S32_LE, at 16 000 and 48 000 Hz. (pass/fail)
3. Each mic alone (cover/blow on one): the correct channel responds, the other doesn't. (pass/fail)
4. Playback L only → only cancel speaker sounds; R only → only noise speaker. (pass/fail)
5. Simultaneous capture + playback for ≥ 10 min at the chosen period size: 0 xruns. (pass/fail + count)
6. Measured round-trip latency (DAC→speaker→air→error mic) from cross-correlation. (value, ms)
7. Level/headroom: noise-source at working level doesn't clip the ref mic; anti-noise at limit doesn't distort. (pass/fail)

## 6. Verification log
| Date | Pi model / OS / kernel | Overlay | Check | Result |
|---|---|---|---|---|
| – | – | – | *nothing tested yet* | – |
