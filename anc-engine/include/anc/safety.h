// Output safety chain: y -> Limiter -> MuteGate.  Plus DivergenceGuard.
// All real-time safe (no allocation, no locks). `mute` is an atomic set from any thread / signal handler.
#pragma once
#include <atomic>
#include <cmath>

namespace anc {

// Hard clamp + slew-rate limit (max change per sample).
class Limiter {
public:
    Limiter(float limit, float max_slew) : limit_(limit), slew_(max_slew) {}
    float process(float y) {
        if (!std::isfinite(y)) y = 0;
        y = y > limit_ ? limit_ : (y < -limit_ ? -limit_ : y);
        float d = y - last_;
        if (d > slew_) y = last_ + slew_; else if (d < -slew_) y = last_ - slew_;
        last_ = y;
        return y;
    }
    void set_limit(float l) { limit_ = l; }
    void set_slew(float s) { slew_ = s; }
    void reset() { last_ = 0; }
private:
    float limit_, slew_, last_ = 0;
};

// Smooth gain ramp to/from zero (soft start, soft mute) controlled by an atomic flag.
class MuteGate {
public:
    explicit MuteGate(int ramp_samples) : step_(1.0f / (float)ramp_samples) {}
    float process(float y) {
        float target = muted_.load(std::memory_order_relaxed) ? 0.f : 1.f;
        if (gain_ < target) { gain_ += step_; if (gain_ > target) gain_ = target; }
        else if (gain_ > target) { gain_ -= step_; if (gain_ < target) gain_ = target; }
        return y * gain_;
    }
    void mute() { muted_.store(true, std::memory_order_relaxed); }
    void unmute() { muted_.store(false, std::memory_order_relaxed); }
    bool muted() const { return muted_.load(std::memory_order_relaxed); }
    float gain() const { return gain_; }
private:
    std::atomic<bool> muted_{true};   // start muted: engine unmutes explicitly after baseline
    float gain_ = 0, step_;
};

// Trips when block error power exceeds `ratio` x baseline power for `blocks` consecutive blocks, or on non-finite error.
class DivergenceGuard {
public:
    DivergenceGuard(double ratio, int blocks) : ratio_(ratio), n_(blocks) {}
    void set_baseline(double power) { base_ = power; }
    // returns true if tripped (latched until reset)
    bool update(double block_power, bool finite) {
        if (tripped_) return true;
        if (!finite || !std::isfinite(block_power)) { tripped_ = true; return true; }
        if (base_ > 0 && block_power > ratio_ * base_) ++cnt_; else cnt_ = 0;
        if (cnt_ >= n_) tripped_ = true;
        return tripped_;
    }
    bool tripped() const { return tripped_; }
    void reset() { tripped_ = false; cnt_ = 0; }
private:
    double ratio_, base_ = 0; int n_, cnt_ = 0; bool tripped_ = false;
};

}  // namespace anc
