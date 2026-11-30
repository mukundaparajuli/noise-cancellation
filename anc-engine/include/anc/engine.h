// Engine: baseline (ANC off) -> optional calibration -> ANC on, with safety chain, timing and metrics.
// Per period:  readwrite(prev output) -> per-sample {y = ctrl.output(x); ctrl.adapt(e)} -> limiter -> gate -> next output.
// => output computed from x[n] is played one period later; that latency belongs to the secondary path
//    and is therefore included when calibration is run through this same loop structure.
#pragma once
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <random>
#include <sstream>
#include <string>
#include <vector>
#include "anc/dsp.h"
#include "anc/hal.h"
#include "anc/safety.h"

namespace anc {

struct Calibration {
    std::vector<float> s_hat;
    double train_fit_db = 0, holdout_fit_db = 0;
};

// Secondary-path identification through the HAL (noise source off, probe at low level).
// Same period structure as the ANC loop, so block latency is included in s_hat.
inline Calibration calibrate(AudioDevice& dev, int Ls, double seconds = 6.0, float amp = 0.2f, float mu = 0.5f) {
    const int B = dev.block_size();
    dev.set_noise_enabled(false);
    const int periods = (int)(seconds * dev.sample_rate() / B);
    std::vector<float> probe, rec, play(B, 0.f), cur(B), ref(B), err(B);
    std::mt19937 rng(12345); std::normal_distribution<float> g(0.f, 1.f);
    for (int k = 0; k < periods; ++k) {
        for (int n = 0; n < B; ++n) cur[n] = std::max(-1.f, std::min(1.f, amp * g(rng) * 0.5f));
        dev.readwrite(play.data(), ref.data(), err.data(), B);       // plays previous block
        probe.insert(probe.end(), cur.begin(), cur.end());           // probe[n] <-> rec[n]: delay of one block is in s_hat
        rec.insert(rec.end(), err.begin(), err.end());
        play = cur;
    }
    dev.set_noise_enabled(true);
    size_t k = (size_t)(probe.size() * 0.75);
    std::vector<float> pt(probe.begin(), probe.begin() + k), rt(rec.begin(), rec.begin() + k);
    Calibration c;
    c.s_hat = identify_nlms<float>(pt, rt, Ls, mu, 3);
    c.train_fit_db = fit_db(c.s_hat, pt, rt, Ls);
    c.holdout_fit_db = fit_db(c.s_hat, probe, rec, k + Ls);
    return c;
}

struct EngineConfig {
    Algo algo = Algo::FxNLMS;
    int L = 128; float mu = 0.008f;
    float eps = -1.f;                              // regulariser; <0 = auto 1e-3*L (a tiny eps makes the first normalised updates explode while ||x'|| is still ~0)
    float out_limit = 0.5f, slew = 0.2f;          // |y| <= out_limit (full scale = 1), per-sample slew
    double baseline_s = 2.0, run_s = 6.0, eval_s = 1.0;
    double guard_ratio = 4.0; int guard_blocks = 50;    // trip if err power > 4x ANC-off baseline power (6 dB worse) for 50 blocks (~200 ms @16k/64)
    int ramp_ms = 20;
};

struct RunResult {
    std::string source, algorithm;
    double baseline_rms = 0, final_rms = 0, nr_db = 0, conv_time_s = NAN;
    bool tripped = false, diverged = false;
    long xruns = 0, periods = 0;
    double proc_mean_us = 0, proc_p99_us = 0, proc_max_us = 0, period_us = 0;
    std::vector<float> env_db;     // per-block error power (dB) in ANC-on phase
    std::vector<float> weights;
};

inline double block_power(const float* e, int n) { double a = 0; for (int i = 0; i < n; ++i) a += (double)e[i] * e[i]; return a / n; }

inline RunResult run_engine(AudioDevice& dev, const EngineConfig& c, const std::vector<float>& s_hat) {
    const int B = dev.block_size(), fs = dev.sample_rate();
    RunResult r; r.source = dev.source(); r.algorithm = algo_name(c.algo); r.period_us = 1e6 * B / fs;
    std::vector<float> ref(B), err(B), play(B, 0.f), nxt(B);
    const float eps = c.eps >= 0 ? c.eps : 1e-3f * (float)c.L;
    Controller<float> ctrl(c.algo, c.L, c.mu, eps, uses_secondary(c.algo) ? s_hat : std::vector<float>{}, 0.f);
    Limiter lim(c.out_limit, c.slew); MuteGate gate(std::max(1, c.ramp_ms * fs / 1000));
    DivergenceGuard guard(c.guard_ratio, c.guard_blocks);
    dev.set_noise_enabled(true);

    // --- baseline: ANC off (gate muted, no adaptation) ---
    int nb = (int)(c.baseline_s * fs / B), ne = std::max(1, (int)(c.eval_s * fs / B));
    std::vector<double> bp;
    for (int k = 0; k < nb; ++k) { dev.readwrite(play.data(), ref.data(), err.data(), B); bp.push_back(block_power(err.data(), B)); }
    double bsum = 0; int cnt = 0; for (int k = std::max(0, nb - ne); k < nb; ++k) { bsum += bp[k]; ++cnt; }
    double bpow = cnt ? bsum / cnt : 0; r.baseline_rms = std::sqrt(bpow); guard.set_baseline(bpow);

    // --- ANC on ---
    gate.unmute();
    int nr = (int)(c.run_s * fs / B);
    std::vector<double> t_us; t_us.reserve(nr); r.env_db.reserve(nr);
    std::vector<double> pw; pw.reserve(nr);
    bool tripped = false;
    for (int k = 0; k < nr; ++k) {
        dev.readwrite(play.data(), ref.data(), err.data(), B);
        auto t0 = std::chrono::steady_clock::now();
        for (int n = 0; n < B; ++n) {
            float y = ctrl.output(ref[n]);
            if (!tripped) ctrl.adapt(err[n]);
            nxt[n] = gate.process(lim.process(y));
        }
        double p = block_power(err.data(), B); bool fin = std::isfinite(p);
        if (!tripped && guard.update(p, fin)) { tripped = true; gate.mute(); ctrl.zero_weights(); }
        auto t1 = std::chrono::steady_clock::now();
        t_us.push_back(std::chrono::duration<double, std::micro>(t1 - t0).count());
        pw.push_back(p); r.env_db.push_back((float)(10 * std::log10(p + 1e-30)));
        play = nxt;
    }
    // metrics
    double fsum = 0; int fc = 0; for (int k = std::max(0, nr - ne); k < nr; ++k) { fsum += pw[k]; ++fc; }
    r.final_rms = fc ? std::sqrt(fsum / fc) : 0;
    r.nr_db = (r.final_rms > 0) ? 20 * std::log10(r.baseline_rms / r.final_rms) : INFINITY;
    // convergence: smoothed (~100 ms) power stays within 3 dB of final level
    int w = std::max(1, (int)(0.1 * fs / B)); int nw = nr / w; std::vector<double> env(nw);
    for (int i = 0; i < nw; ++i) { double s = 0; for (int j = 0; j < w; ++j) s += pw[i * w + j]; env[i] = 10 * std::log10(s / w + 1e-30); }
    if (nw > 0) {
        int nf = std::max(1, (int)(1.0 * fs / B / w)); double fl = 0; for (int i = nw - nf; i < nw; ++i) fl += std::pow(10.0, env[i] / 10); fl = 10 * std::log10(fl / nf);
        int last_bad = -1; for (int i = 0; i < nw; ++i) if (std::fabs(env[i] - fl) > 3.0) last_bad = i;
        if (std::fabs(env[nw - 1] - fl) <= 3.0) r.conv_time_s = (last_bad + 1) * (double)w * B / fs;
    }
    std::sort(t_us.begin(), t_us.end());
    if (!t_us.empty()) { double s = 0; for (double v : t_us) s += v; r.proc_mean_us = s / t_us.size(); r.proc_p99_us = t_us[(size_t)(0.99 * (t_us.size() - 1))]; r.proc_max_us = t_us.back(); }
    r.tripped = tripped; r.diverged = ctrl.diverged(); r.xruns = dev.stats().xruns; r.periods = dev.stats().periods; r.weights = ctrl.weights();
    return r;
}

// ---- profile I/O (JSON compatible with dsp-python ancdsp.calibration.load_profile) ----
inline bool save_profile(const std::string& path, const std::vector<float>& s, int fs, int block, const char* source, const Calibration* cal = nullptr) {
    std::ofstream f(path); if (!f) return false;
    f.precision(9);
    f << "{\n \"format\": \"anc-secondary-path/1\",\n \"source\": \"" << source << "\",\n \"sample_rate\": " << fs << ",\n \"block_size\": " << block
      << ",\n \"taps\": " << s.size() << ",\n \"fit\": {\"method\": \"nlms-engine\"";
    if (cal) f << ", \"train_fit_db\": " << cal->train_fit_db << ", \"holdout_fit_db\": " << cal->holdout_fit_db;
    f << "},\n \"note\": \"includes one-block I/O latency of the engine loop\",\n \"impulse_response\": [";
    for (size_t i = 0; i < s.size(); ++i) f << (i ? ", " : "") << s[i];
    f << "]\n}\n"; return (bool)f;
}
inline double json_num(const std::string& t, const std::string& key) {
    auto p = t.find("\"" + key + "\""); if (p == std::string::npos) throw std::runtime_error("profile missing " + key);
    return std::stod(t.substr(t.find(':', p) + 1));
}
inline std::vector<float> load_profile(const std::string& path, int fs, int block) {
    std::ifstream f(path); if (!f) throw std::runtime_error("cannot open " + path);
    std::stringstream ss; ss << f.rdbuf(); std::string t = ss.str();
    if ((int)json_num(t, "sample_rate") != fs) throw std::runtime_error("profile sample_rate mismatch: recalibrate");
    if ((int)json_num(t, "block_size") != block) throw std::runtime_error("profile block_size mismatch: recalibrate");
    auto p = t.find('[', t.find("\"impulse_response\"")), q = t.find(']', p);
    std::vector<float> s; std::stringstream v(t.substr(p + 1, q - p - 1)); std::string tok;
    while (std::getline(v, tok, ',')) s.push_back(std::stof(tok));
    return s;
}

}  // namespace anc
