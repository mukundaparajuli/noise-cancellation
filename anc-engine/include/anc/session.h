// Live session: RT loop + command mailbox + telemetry ring. Used by `anc_engine --serve`.
// Real-time rules: the RT thread never touches sockets or the dashboard. It
//  * reads at most one pending command per period (mutex is held only by the control thread for
//    a few instructions while it posts; RT uses try_lock and simply retries next period),
//  * writes telemetry frames into a preallocated SPSC ring (drops oldest/newest when full, counts drops).
// Reconfiguration that allocates (algorithm/length change, calibration) is done only while ANC is off.
#pragma once
#include <atomic>
#include <condition_variable>
#include <cstring>
#include <map>
#include <mutex>
#include <sstream>
#include <unistd.h>
#include "anc/engine.h"

namespace anc {

enum class State : uint8_t { Idle = 0, Baseline = 1, AncOn = 2, Calibrating = 3 };
inline const char* state_name(State s) { static const char* n[] = {"idle", "measuring_baseline", "anc_on", "calibrating"}; return n[(int)s]; }

#pragma pack(push, 1)
struct FrameHdr {                       // 64 bytes, little endian, followed by 3*block float32: ref, err, out
    uint32_t magic = 0x31434E41;       // "ANC1"
    uint32_t seq = 0, block = 0, fs = 0;
    uint8_t source = 0, state = 0, tripped = 0, muted = 0;     // source: 0 sim, 1 hardware, 2 file
    float ref_rms = 0, err_rms = 0, out_rms = 0, proc_us = 0, nr_db = 0, base_rms = 0;
    uint32_t xruns = 0, periods = 0;
    float period_us = 0;
    uint32_t dropped = 0, pad = 0;
};
#pragma pack(pop)
static_assert(sizeof(FrameHdr) == 64, "FrameHdr must be 64 bytes");

struct Params {
    Algo algo = Algo::FxNLMS; int L = 128; float mu = 0.008f, eps = -1.f, out_limit = 0.5f, slew = -1.f;
    // simulation-only knobs (ignored on hardware)
    Noise noise = Noise::Tone; double f0 = 500, amp = 0.5, mic_noise = 0.001; int p_delay = 40;
};

class Session {
public:
    static constexpr int RING = 512, MAXB = 512;
    Session(std::unique_ptr<AudioDevice> dev, SimDevice* sim, Params p)
        : dev_(std::move(dev)), sim_(sim), P_(p), B_(dev_->block_size()), fs_(dev_->sample_rate()),
          lim_(p.out_limit, slew_of(p)), gate_(std::max(1, 20 * dev_->sample_rate() / 1000)), guard_(4.0, 50),
          ring_(RING), play_(B_, 0.f), nxt_(B_, 0.f), ref_(B_), err_(B_) {
        if (B_ > MAXB) throw std::invalid_argument("block too large");
        for (auto& f : ring_) f.data.assign(3 * (size_t)B_, 0.f);
        rebuild();
    }

    // ---- RT thread ----
    void run() {
        while (!quit_.load()) {
            poll_command();
            if (state_ == State::AncOn && gate_.muted()) { state_ = State::Idle; if (ctrl_) ctrl_->reset(); }   // mute (manual or guard) ends ANC
            if (state_ == State::Calibrating) { do_calibrate(); continue; }
            dev_->readwrite(play_.data(), ref_.data(), err_.data(), B_);
            auto t0 = std::chrono::steady_clock::now();
            double sq_out = 0;
            for (int n = 0; n < B_; ++n) {
                float y = 0.f;
                if (state_ == State::AncOn && ctrl_) { y = ctrl_->output(ref_[n]); if (!tripped_) ctrl_->adapt(err_[n]); }
                nxt_[n] = gate_.process(lim_.process(y));
                sq_out += (double)nxt_[n] * nxt_[n];
            }
            double pe = block_power(err_.data(), B_), pr = block_power(ref_.data(), B_);
            bool fin = std::isfinite(pe);
            ema_ += (pe - ema_) * (1.0 - std::exp(-(double)B_ / fs_ / 0.5));            // ~0.5 s smoothing
            if (state_ == State::Baseline) {
                bsum_ += pe; if (++bn_ >= bneed_) { base_pow_ = bsum_ / bn_; guard_.set_baseline(base_pow_); state_ = State::Idle; base_ok_ = true; }
            } else if (state_ == State::AncOn && !tripped_ && guard_.update(pe, fin)) {
                tripped_ = true; gate_.mute(); ctrl_->zero_weights();
            }
            double us = std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - t0).count();
            push_frame(pr, pe, sq_out / B_, us);
            play_ = nxt_;
        }
    }
    void stop() { quit_.store(true); }

    // ---- control thread ----
    std::string command(const std::map<std::string, std::string>& q);
    std::string status_json();
    bool pop_frame(FrameHdr& h, std::vector<float>& data) {
        size_t r = rd_.load(std::memory_order_relaxed);
        if (r == wr_.load(std::memory_order_acquire)) return false;
        const Slot& s = ring_[r % RING]; h = s.hdr; data = s.data;
        rd_.store(r + 1, std::memory_order_release); return true;
    }
    State state() const { return state_; }

private:
    struct Slot { FrameHdr hdr; std::vector<float> data; };
    static float slew_of(const Params& p) { return p.slew >= 0 ? p.slew : 2.f * p.out_limit; }

    void rebuild() {   // allocates: only called while ANC is off
        std::vector<float> s = uses_secondary(P_.algo) ? s_hat_ : std::vector<float>{};
        if (uses_secondary(P_.algo) && s.empty()) { ctrl_.reset(); return; }
        float eps = P_.eps >= 0 ? P_.eps : 1e-3f * (float)P_.L;
        ctrl_ = std::make_unique<Controller<float>>(P_.algo, P_.L, P_.mu, eps, s, 0.f);
    }
    void apply_sim() { if (sim_) { sim_->set_signal(P_.noise, P_.f0, P_.amp); sim_->set_mic_noise(P_.mic_noise); sim_->set_primary_delay(P_.p_delay); } }

    void poll_command() {
        std::unique_lock<std::mutex> lk(m_, std::try_to_lock);
        if (!lk.owns_lock() || !has_cmd_) return;
        std::map<std::string, std::string> q = cmd_; has_cmd_ = false;
        reply_ = exec(q); done_ = true; lk.unlock(); cv_.notify_all();
    }
    std::string exec(const std::map<std::string, std::string>& q);
    void do_calibrate() {
        Calibration c = calibrate(*dev_, cal_Ls_);
        s_hat_ = c.s_hat; cal_train_ = c.train_fit_db; cal_hold_ = c.holdout_fit_db; cal_ok_ = true; cal_source_ = dev_->source();
        std::fill(play_.begin(), play_.end(), 0.f); rebuild(); state_ = State::Idle; dev_->set_noise_enabled(true);
    }
    void push_frame(double pr, double pe, double po, double proc_us) {
        size_t w = wr_.load(std::memory_order_relaxed);
        if (w - rd_.load(std::memory_order_acquire) >= (size_t)RING) { dropped_++; return; }   // never wait: drop
        Slot& s = ring_[w % RING]; FrameHdr& h = s.hdr;
        h.seq = (uint32_t)w; h.block = B_; h.fs = fs_;
        h.source = std::strcmp(dev_->source(), "hardware") == 0 ? 1 : (std::strcmp(dev_->source(), "file") == 0 ? 2 : 0);
        h.state = (uint8_t)state_; h.tripped = tripped_; h.muted = gate_.muted();
        h.ref_rms = (float)std::sqrt(pr); h.err_rms = (float)std::sqrt(pe); h.out_rms = (float)std::sqrt(po); h.proc_us = (float)proc_us;
        h.base_rms = (float)std::sqrt(base_pow_);
        h.nr_db = (base_ok_ && ema_ > 0 && state_ == State::AncOn) ? (float)(10 * std::log10(base_pow_ / ema_)) : 0.f;
        h.xruns = (uint32_t)dev_->stats().xruns; h.periods = (uint32_t)dev_->stats().periods; h.period_us = (float)(1e6 * B_ / fs_); h.dropped = dropped_;
        std::memcpy(s.data.data(), ref_.data(), B_ * 4); std::memcpy(s.data.data() + B_, err_.data(), B_ * 4); std::memcpy(s.data.data() + 2 * B_, nxt_.data(), B_ * 4);
        wr_.store(w + 1, std::memory_order_release);
        // snapshot for status (RT writes plain fields; reads are tolerant of tearing: display only)
        last_proc_ = (float)proc_us; last_nr_ = h.nr_db; last_err_ = h.err_rms;
    }

    std::unique_ptr<AudioDevice> dev_; SimDevice* sim_; Params P_; int B_, fs_;
    Limiter lim_; MuteGate gate_; DivergenceGuard guard_;
    std::unique_ptr<Controller<float>> ctrl_; std::vector<float> s_hat_;
    std::vector<Slot> ring_; std::atomic<size_t> wr_{0}, rd_{0}; std::atomic<uint32_t> dropped_{0};
    std::vector<float> play_, nxt_, ref_, err_;
    State state_ = State::Idle; bool tripped_ = false, base_ok_ = false, cal_ok_ = false; const char* cal_source_ = "";
    double ema_ = 0, base_pow_ = 0, bsum_ = 0; int bn_ = 0, bneed_ = 0, cal_Ls_ = 192; double cal_train_ = 0, cal_hold_ = 0;
    float last_proc_ = 0, last_nr_ = 0, last_err_ = 0;
    std::atomic<bool> quit_{false};
    std::mutex m_; std::condition_variable cv_; bool has_cmd_ = false, done_ = false; std::map<std::string, std::string> cmd_; std::string reply_;
};

inline std::string jstr(const std::string& s) { std::string o = "\""; for (char c : s) { if (c == '"' || c == '\\') o += '\\'; o += c; } return o + "\""; }
inline std::string jnum(double v) { if (!std::isfinite(v)) return "null"; std::ostringstream o; o.precision(7); o << v; return o.str(); }
inline std::string jerr(const std::string& m) { return "{\"ok\":false,\"error\":" + jstr(m) + "}"; }

inline std::string Session::command(const std::map<std::string, std::string>& q) {
    auto it = q.find("cmd");
    if (it != q.end() && it->second == "status") return status_json();
    if (it != q.end() && it->second == "mute") { gate_.mute(); return "{\"ok\":true}"; }   // emergency mute: atomic, bypasses the mailbox
    std::unique_lock<std::mutex> lk(m_);
    cmd_ = q; has_cmd_ = true; done_ = false;
    if (!cv_.wait_for(lk, std::chrono::seconds(15), [&] { return done_; })) { has_cmd_ = false; return jerr("engine did not respond (busy?)"); }
    return reply_;
}

inline std::string Session::status_json() {
    std::ostringstream o; o.precision(7);
    o << "{\"ok\":true,\"pid\":" << getpid() << ",\"source\":" << jstr(dev_->source()) << ",\"state\":" << jstr(state_name(state_)) << ",\"fs\":" << fs_ << ",\"block\":" << B_
      << ",\"algo\":" << jstr(algo_name(P_.algo)) << ",\"L\":" << P_.L << ",\"mu\":" << P_.mu << ",\"eps\":" << (P_.eps >= 0 ? P_.eps : 1e-3f * P_.L)
      << ",\"out_limit\":" << P_.out_limit << ",\"muted\":" << (gate_.muted() ? "true" : "false") << ",\"tripped\":" << (tripped_ ? "true" : "false")
      << ",\"baseline_ok\":" << (base_ok_ ? "true" : "false") << ",\"baseline_rms\":" << std::sqrt(base_pow_)
      << ",\"calibrated\":" << (cal_ok_ ? "true" : "false") << ",\"cal_Ls\":" << s_hat_.size() << ",\"cal_train_fit_db\":" << jnum(cal_train_) << ",\"cal_holdout_fit_db\":" << jnum(cal_hold_)
      << ",\"cal_source\":" << jstr(cal_source_) << ",\"xruns\":" << dev_->stats().xruns << ",\"dropped_frames\":" << dropped_.load()
      << ",\"noise\":" << jstr(P_.noise == Noise::Tone ? "tone" : P_.noise == Noise::Multitone ? "multitone" : P_.noise == Noise::Broadband ? "broadband" : "off")
      << ",\"f0\":" << P_.f0 << ",\"amp\":" << P_.amp << ",\"p_delay\":" << P_.p_delay << ",\"mic_noise\":" << P_.mic_noise << "}";
    return o.str();
}

inline std::string Session::exec(const std::map<std::string, std::string>& q) {
    const std::string& c = q.at("cmd");
    auto num = [&](const char* k, double& v) { auto i = q.find(k); if (i != q.end()) v = std::stod(i->second); return i != q.end(); };
    try {
        if (c == "mute") { gate_.mute(); return "{\"ok\":true}"; }
        if (c == "set") {
            Params n = P_; double v; bool rebuild_needed = false;
            auto a = q.find("algo"); if (a != q.end()) { if (state_ == State::AncOn) return jerr("stop ANC before changing algorithm"); n.algo = algo_from_string(a->second); rebuild_needed = true; }
            if (num("L", v)) { if (state_ == State::AncOn) return jerr("stop ANC before changing L"); if (v < 1 || v > 4096) return jerr("L out of range"); n.L = (int)v; rebuild_needed = true; }
            if (num("mu", v)) { if (!(v > 0) || !std::isfinite(v) || v > (is_normalized(n.algo) ? 2.0 : 10.0)) return jerr("mu out of range"); n.mu = (float)v; }
            if (num("eps", v)) { n.eps = (float)v; rebuild_needed = true; }
            if (num("out_limit", v)) { if (!(v > 0 && v <= 1.0)) return jerr("out_limit must be in (0,1]"); n.out_limit = (float)v; }
            if (num("f0", v)) n.f0 = v;
            if (num("amp", v)) n.amp = v;
            if (num("mic_noise", v)) n.mic_noise = v;
            if (num("p_delay", v)) n.p_delay = (int)v;
            auto nz = q.find("noise"); if (nz != q.end()) n.noise = nz->second == "tone" ? Noise::Tone : nz->second == "multitone" ? Noise::Multitone : nz->second == "broadband" ? Noise::Broadband : nz->second == "off" ? Noise::Off : throw std::invalid_argument("bad noise");
            P_ = n; lim_.set_limit(P_.out_limit); lim_.set_slew(slew_of(P_)); apply_sim();
            if (rebuild_needed) rebuild(); else if (ctrl_) ctrl_->set_mu(P_.mu);
            return "{\"ok\":true}";
        }
        if (c == "baseline") {
            if (state_ == State::AncOn) return jerr("stop ANC first");
            double sec = 2.0; num("seconds", sec); gate_.mute(); apply_sim(); dev_->set_noise_enabled(true);
            bsum_ = 0; bn_ = 0; bneed_ = std::max(1, (int)(sec * fs_ / B_)); state_ = State::Baseline; return "{\"ok\":true}";
        }
        if (c == "anc_on") {
            if (!base_ok_) return jerr("measure the ANC-off baseline first");
            if (!ctrl_) return jerr("FxLMS/FxNLMS need a secondary-path calibration first");
            if (state_ != State::Idle) return jerr("engine busy: " + std::string(state_name(state_)));
            ctrl_->reset(); lim_.reset(); tripped_ = false; guard_.reset(); guard_.set_baseline(base_pow_); state_ = State::AncOn; gate_.unmute(); return "{\"ok\":true}";
        }
        if (c == "anc_off") { gate_.mute(); state_ = State::Idle; if (ctrl_) ctrl_->reset(); tripped_ = false; return "{\"ok\":true}"; }
        if (c == "calibrate") {
            if (state_ == State::AncOn) return jerr("stop ANC first");
            double v; if (num("Ls", v)) cal_Ls_ = std::max(B_ + 32, (int)v);
            gate_.mute(); state_ = State::Calibrating; return "{\"ok\":true,\"note\":\"calibrating ~6 s\"}";
        }
        if (c == "save_profile") { if (!cal_ok_) return jerr("no calibration"); Calibration cc; cc.train_fit_db = cal_train_; cc.holdout_fit_db = cal_hold_; return save_profile(q.at("path"), s_hat_, fs_, B_, cal_source_, &cc) ? "{\"ok\":true}" : jerr("write failed"); }
        if (c == "load_profile") { s_hat_ = load_profile(q.at("path"), fs_, B_); cal_ok_ = true; cal_source_ = "profile"; cal_train_ = cal_hold_ = NAN; rebuild(); return "{\"ok\":true}"; }
        if (c == "secondary_path") { std::ostringstream o; o << "{\"ok\":true,\"taps\":["; for (size_t i = 0; i < s_hat_.size(); ++i) o << (i ? "," : "") << s_hat_[i]; o << "]}"; return o.str(); }
        return jerr("unknown command: " + c);
    } catch (const std::exception& e) { return jerr(e.what()); }
}

}  // namespace anc
