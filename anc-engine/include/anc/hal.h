// Hardware abstraction.  One blocking full-duplex call per audio period:
//   play : block to be played during this period (anti-noise, already limited)
//   ref  : reference-mic block captured during this period
//   err  : error-mic block captured during this period
// Capture of sample n and playback of sample n happen at the same time index, so the
// path "controller output y[n] -> err" contains >= 1 period of I/O latency. That latency
// is part of the secondary path and is captured by calibration through the same HAL.
#pragma once
#include <cmath>
#include <cstdint>
#include <memory>
#include <random>
#include <string>
#include <chrono>
#include <thread>
#include <vector>

namespace anc {

struct DeviceStats { long xruns = 0; long periods = 0; };

class AudioDevice {
public:
    virtual ~AudioDevice() = default;
    virtual bool readwrite(const float* play, float* ref, float* err, int frames) = 0;
    virtual const char* source() const = 0;          // "hardware" | "simulation" | "file"
    virtual int sample_rate() const = 0;
    virtual int block_size() const = 0;
    virtual DeviceStats stats() const { return {}; }
    // Simulation-only hooks for experiment control (no-ops on hardware).
    virtual void set_noise_enabled(bool) {}
};

// ------------------------------------------------------------------------------------
// SIMULATED duct. Never reports itself as hardware.
// ------------------------------------------------------------------------------------
enum class Noise { Tone, Multitone, Broadband, Off };

struct SimConfig {
    int fs = 16000, block = 64;
    Noise noise = Noise::Tone;
    double f0 = 500.0, amp = 0.5;
    unsigned seed = 1;
    double mic_noise = 0.0;            // std of additive error-mic noise
    int p_delay = 40, s_delay = 8;     // samples
    double s_gain = 0.8;
    double amp_step_gain = 1.0; long amp_step_at = -1;   // optional amplitude change
    std::vector<double> p, s;          // filled by make_default_paths() if empty
};

inline std::vector<double> sinc_lowpass(int taps, double fc, double fs) {
    std::vector<double> h(taps); double m = (taps - 1) / 2.0, sum = 0;
    for (int i = 0; i < taps; ++i) {
        double t = i - m, a = 2 * M_PI * fc / fs * t;
        double v = (t == 0) ? 2 * fc / fs : std::sin(a) / (M_PI * t);
        double w = 0.54 - 0.46 * std::cos(2 * M_PI * i / (taps - 1));
        h[i] = v * w; sum += h[i];
    }
    for (auto& v : h) v /= sum;
    return h;
}
inline std::vector<double> sinc_bandpass(int taps, double flo, double fhi, double fs) {
    auto hi = sinc_lowpass(taps, fhi, fs), lo = sinc_lowpass(taps, flo, fs);
    std::vector<double> h(taps);
    for (int i = 0; i < taps; ++i) h[i] = hi[i] - lo[i];
    return h;
}
inline void make_default_paths(SimConfig& c) {
    if (c.p.empty()) { c.p.assign(c.p_delay, 0.0); auto h = sinc_lowpass(64, 4000, c.fs); c.p.insert(c.p.end(), h.begin(), h.end()); }
    if (c.s.empty()) { c.s.assign(c.s_delay, 0.0); auto h = sinc_bandpass(48, 150, 5000, c.fs); for (auto& v : h) v *= c.s_gain; c.s.insert(c.s.end(), h.begin(), h.end()); }
}

class SimDevice : public AudioDevice {
public:
    explicit SimDevice(SimConfig c) : c_(std::move(c)), rng_(c_.seed), gauss_(0.0, 1.0) {
        make_default_paths(c_);
        xh_.assign(c_.p.size(), 0.0); yh_.assign(c_.s.size(), 0.0);
        // broadband: white -> RBJ bandpass 200..3000 (single biquad, centre ~775 Hz, Q~0.3)
        double f0 = std::sqrt(200.0 * 3000.0), Q = f0 / (3000.0 - 200.0), w0 = 2 * M_PI * f0 / c_.fs, al = std::sin(w0) / (2 * Q);
        double a0 = 1 + al; b0_ = al / a0; b2_ = -al / a0; a1_ = -2 * std::cos(w0) / a0; a2_ = (1 - al) / a0;
    }
    bool readwrite(const float* play, float* ref, float* err, int frames) override {
        for (int n = 0; n < frames; ++n) {
            double x = noise_enabled_ ? gen() : 0.0;
            ref[n] = (float)x;
            // primary path (ring-free: shift register; short filters, fine for simulation)
            xh_.insert(xh_.begin(), x); xh_.pop_back();
            double d = 0; for (size_t k = 0; k < c_.p.size(); ++k) d += c_.p[k] * xh_[k];
            yh_.insert(yh_.begin(), (double)play[n]); yh_.pop_back();
            double e = d; for (size_t k = 0; k < c_.s.size(); ++k) e += c_.s[k] * yh_[k];
            if (c_.mic_noise > 0) e += c_.mic_noise * gauss_(rng_);
            err[n] = (float)e;
            ++t_;
        }
        ++st_.periods;
        if (realtime_) {   // pace to wall-clock so a live dashboard sees real-time data
            auto period = std::chrono::nanoseconds((long long)1e9 * frames / c_.fs);
            if (next_ == std::chrono::steady_clock::time_point{}) next_ = std::chrono::steady_clock::now();
            next_ += period;
            if (std::chrono::steady_clock::now() > next_ + 50 * period) next_ = std::chrono::steady_clock::now();  // fell far behind
            std::this_thread::sleep_until(next_);
        }
        return true;
    }
    void set_realtime(bool on) { realtime_ = on; next_ = {}; }
    // Runtime reconfiguration (control thread -> applied by the RT thread between periods).
    void set_signal(Noise n, double f0, double amp) { c_.noise = n; c_.f0 = f0; c_.amp = amp; }
    void set_mic_noise(double s) { c_.mic_noise = s; }
    void set_primary_delay(int d) {   // "modified acoustic path": rebuild P with a new delay, keep shape
        c_.p_delay = d; c_.p.clear(); make_default_paths(c_); xh_.assign(c_.p.size(), 0.0);
    }
    const char* source() const override { return "simulation"; }
    int sample_rate() const override { return c_.fs; }
    int block_size() const override { return c_.block; }
    DeviceStats stats() const override { return st_; }
    void set_noise_enabled(bool on) override { noise_enabled_ = on; }
    const SimConfig& config() const { return c_; }
private:
    double gen() {
        double g = (c_.amp_step_at >= 0 && t_ >= c_.amp_step_at) ? c_.amp_step_gain : 1.0, t = (double)t_ / c_.fs, v = 0;
        switch (c_.noise) {
            case Noise::Tone: v = std::sin(2 * M_PI * c_.f0 * t); break;
            case Noise::Multitone: v = (std::sin(2*M_PI*250*t) + std::sin(2*M_PI*500*t + .7) + std::sin(2*M_PI*1000*t + 1.4)) / 3; break;
            case Noise::Broadband: { double u = gauss_(rng_); double y = b0_ * u + b2_ * z2_ - a1_ * z1y_ - a2_ * z2y_;
                                     z2_ = z1_; z1_ = u; z2y_ = z1y_; z1y_ = y; v = y * 3.0; break; }   // gain ~ unit-ish RMS
            case Noise::Off: break;
        }
        // note: bandpass biquad uses b1 = 0 form: y = b0 u + b2 u[n-2] - a1 y[n-1] - a2 y[n-2]; z2_ holds u[n-2]
        return c_.amp * g * v;
    }
    SimConfig c_; std::mt19937_64 rng_; std::normal_distribution<double> gauss_;
    std::vector<double> xh_, yh_; long t_ = 0; bool noise_enabled_ = true; DeviceStats st_;
    bool realtime_ = false; std::chrono::steady_clock::time_point next_{};
    double b0_, b2_, a1_, a2_, z1_ = 0, z2_ = 0, z1y_ = 0, z2y_ = 0;
};

// ------------------------------------------------------------------------------------
// ALSA (real hardware). UNTESTED on real I2S hardware as of this phase.
// ------------------------------------------------------------------------------------
struct AlsaConfig {
    std::string capture_dev = "default", playback_dev = "default";
    int fs = 16000, block = 64, periods = 2;
    int cap_channels = 2, play_channels = 2;     // card channel counts
    int ref_ch = 0, err_ch = 1;                  // capture channel indices
    int out_ch = 0;                              // playback channel carrying anti-noise (others silent)
    float in_scale = 1.0f / 2147483648.0f;       // S32_LE -> float
    float out_scale = 2147483647.0f;
};
std::unique_ptr<AudioDevice> make_alsa_device(const AlsaConfig&, std::string* error);   // defined in src/AlsaDevice.cpp (null if built without ALSA)

}  // namespace anc
