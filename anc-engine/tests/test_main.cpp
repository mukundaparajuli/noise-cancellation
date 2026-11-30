#include <cassert>
#include <cstdio>
#include <dirent.h>
#include <fstream>
#include <map>
#include <sstream>
#include "anc/engine.h"
using namespace anc;

static int g_fail = 0, g_pass = 0;
#define CHECK(c, ...) do { if (c) ++g_pass; else { ++g_fail; std::printf("FAIL %s:%d  %s  ", __FILE__, __LINE__, #c); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

struct Fixture { std::string algo; int L; double mu, eps; std::map<std::string, std::vector<double>> v; };
static Fixture load(const std::string& path) {
    std::ifstream f(path); Fixture fx; f >> fx.algo >> fx.L >> fx.mu >> fx.eps;
    std::string key; size_t n;
    while (f >> key >> n) { auto& a = fx.v[key]; a.resize(n); for (auto& x : a) f >> x; }
    return fx;
}

// Closed loop with the same plant model as the Python Duct (e = d + s*y).
template <class T> static std::pair<std::vector<T>, std::vector<T>> run_loop(const Fixture& fx) {
    Algo a = algo_from_string([&] { std::string s = fx.algo; for (auto& c : s) c = (char)tolower(c); return s; }());
    std::vector<T> s_hat(fx.v.at("s").begin(), fx.v.at("s").end());
    Controller<T> c(a, fx.L, (T)fx.mu, (T)fx.eps, uses_secondary(a) ? s_hat : std::vector<T>{});
    const auto &x = fx.v.at("x"), &d = fx.v.at("d"), &s = fx.v.at("s");
    std::vector<double> yh(s.size(), 0.0); std::vector<T> e(x.size());
    for (size_t n = 0; n < x.size(); ++n) {
        T y = c.output((T)x[n]);
        yh.insert(yh.begin(), (double)y); yh.pop_back();
        double acc = d[n]; for (size_t k = 0; k < s.size(); ++k) acc += s[k] * yh[k];
        e[n] = (T)acc; c.adapt(e[n]);
    }
    return {e, c.weights()};
}

static void test_crosscheck() {
    const char* names[] = {"fxnlms_broadband", "fxlms_tone500", "nlms_tone500", "lms_tone500", "fxnlms_tone1000_L16"};
    for (auto nm : names) {
        Fixture fx = load(std::string(FIXTURE_DIR) + "/" + nm + ".txt");
        auto [ed, wd] = run_loop<double>(fx);
        double me = 0, mw = 0, scale = 0;
        for (size_t i = 0; i < ed.size(); ++i) { me = std::max(me, std::fabs(ed[i] - fx.v["e"][i])); scale = std::max(scale, std::fabs(fx.v["d"][i])); }
        for (size_t i = 0; i < wd.size(); ++i) mw = std::max(mw, std::fabs(wd[i] - fx.v["w"][i]));
        CHECK(me < 1e-9 && mw < 1e-9, "%s double: max|de|=%g max|dw|=%g", nm, me, mw);
        auto [ef, wf] = run_loop<float>(fx);
        double mf = 0; for (size_t i = 0; i < ef.size(); ++i) mf = std::max(mf, std::fabs((double)ef[i] - fx.v["e"][i]));
        CHECK(mf < 2e-3 * scale, "%s float32: max|de|=%g (scale %g)", nm, mf, scale);
        std::printf("  xcheck %-22s double err %.2e  float32 err %.2e (rel %.1e)\n", nm, me, mf, mf / scale);
    }
}

static void test_safety() {
    Limiter l(0.5f, 0.1f);
    float prev = 0; bool ok = true;
    for (int i = 0; i < 100; ++i) { float y = l.process(i % 2 ? 10.f : -10.f); ok = ok && std::fabs(y) <= 0.5f && std::fabs(y - prev) <= 0.1f + 1e-6f; prev = y; }
    CHECK(ok, "limiter clamp+slew");
    CHECK(l.process(NAN) == prev || std::isfinite(l.process(NAN)), "limiter NaN");
    MuteGate g(10); CHECK(g.process(1.f) == 0.f, "starts muted");
    g.unmute(); float last = 0; for (int i = 0; i < 12; ++i) last = g.process(1.f); CHECK(last == 1.f, "ramps to full (%g)", last);
    g.mute(); float m = g.process(1.f); CHECK(m < 1.f && m > 0.f, "soft mute (%g)", m);
    for (int i = 0; i < 12; ++i) m = g.process(1.f); CHECK(m == 0.f, "fully muted");
    DivergenceGuard dg(10.0, 3); dg.set_baseline(1.0);
    CHECK(!dg.update(5, true), "no trip below ratio"); dg.update(20, true); dg.update(20, true); CHECK(dg.update(20, true), "trip after 3 high blocks");
    DivergenceGuard dn(10.0, 3); CHECK(dn.update(NAN, true), "trip on NaN");
    Controller<float> c(Algo::NLMS, 8, 0.1f); CHECK(c.output(0.f) == 0.f, "silent start");
    bool thrown = false; try { Controller<float> bad(Algo::FxLMS, 8, 0.1f); } catch (const std::invalid_argument&) { thrown = true; } CHECK(thrown, "Fx requires s_hat");
}

static SimConfig tone_cfg(double f, int block = 64) { SimConfig c; c.block = block; c.f0 = f; c.mic_noise = 0.001; return c; }

static void test_end_to_end_sim() {
    // Calibrate through the HAL, then run FxNLMS. Everything here is SIMULATION.
    SimDevice dev(tone_cfg(500));
    Calibration cal = calibrate(dev, 192);
    CHECK(cal.holdout_fit_db < -20, "calibration held-out fit %.1f dB", cal.holdout_fit_db);
    // block latency must show up as leading ~zero taps (>= block samples of delay)
    double lead = 0; for (int i = 0; i < 64; ++i) lead += std::fabs(cal.s_hat[i]);
    double tot = 0; for (float v : cal.s_hat) tot += std::fabs(v);
    CHECK(lead < 0.1 * tot, "first 64 taps carry %.1f%% of energy: block latency not captured", 100 * lead / tot);
    EngineConfig c; c.algo = Algo::FxNLMS; c.L = 128; c.mu = 0.008f; c.out_limit = 1.0f; c.slew = 1.0f;
    RunResult r = run_engine(dev, c, cal.s_hat);
    std::printf("  sim FxNLMS 500 Hz: NR %.1f dB conv %.2fs [%s]\n", r.nr_db, r.conv_time_s, r.source.c_str());
    CHECK(r.source == "simulation", "source tag");
    CHECK(r.nr_db > 20 && !r.tripped && !r.diverged, "NR %.1f", r.nr_db);
    CHECK(r.proc_max_us > 0, "timing recorded");
}

static void test_wrong_alignment_fails() {
    // s_hat WITHOUT the block latency (identified with zero-delay alignment) must not work well: documents the alignment pitfall.
    SimConfig sc = tone_cfg(400); SimDevice dev(sc);   // 400 Hz: 64-sample block delay = 1.6 cycles -> ~144 deg phase error
    std::vector<float> s_plain; for (double v : dev.config().s) s_plain.push_back((float)v);   // true S, no block delay
    EngineConfig c; c.algo = Algo::FxNLMS; c.L = 128; c.mu = 0.008f; c.out_limit = 1.0f; c.slew = 1.0f;
    RunResult r = run_engine(dev, c, s_plain);
    std::printf("  misaligned s_hat (no block latency): NR %.1f dB tripped=%d\n", r.nr_db, (int)r.tripped);
    CHECK(r.nr_db < 10 || r.tripped, "misaligned path unexpectedly worked: %.1f dB", r.nr_db);
}

static void test_guard_stops_instability() {
    SimDevice dev(tone_cfg(500)); Calibration cal = calibrate(dev, 192);
    EngineConfig c; c.algo = Algo::FxNLMS; c.L = 128; c.mu = 3.0f; c.out_limit = 5.0f; c.slew = 5.0f; c.run_s = 4;   // NLMS needs mu < 2: unstable; limit high so only the guard can stop it
    RunResult r = run_engine(dev, c, cal.s_hat);
    std::printf("  unstable mu=3: tripped=%d final RMS %.4f (baseline %.4f)\n", (int)r.tripped, r.final_rms, r.baseline_rms);
    CHECK(r.tripped, "guard should trip");
    CHECK(r.final_rms < 2 * r.baseline_rms, "after mute error returns to ~baseline (%.4f vs %.4f)", r.final_rms, r.baseline_rms);
    // output never exceeded the limit: re-run capturing play via a device wrapper
    struct Spy : AudioDevice { AudioDevice& d; float peak = 0; explicit Spy(AudioDevice& x) : d(x) {}
        bool readwrite(const float* p, float* r, float* e, int n) override { for (int i = 0; i < n; ++i) peak = std::max(peak, std::fabs(p[i])); return d.readwrite(p, r, e, n); }
        const char* source() const override { return d.source(); } int sample_rate() const override { return d.sample_rate(); } int block_size() const override { return d.block_size(); }
        void set_noise_enabled(bool b) override { d.set_noise_enabled(b); } };
        c.out_limit = 0.5f; c.slew = 1.0f;
    SimDevice d3(tone_cfg(500)); Spy spy2(d3); run_engine(spy2, c, cal.s_hat);
    CHECK(spy2.peak <= 0.5f + 1e-6f, "output peak %.3f exceeds limit", spy2.peak);
}

static void test_profile_roundtrip() {
    std::vector<float> s = {0.f, 0.25f, -0.125f, 1e-7f}; std::string p = "/tmp/anc_profile_test.json";
    CHECK(save_profile(p, s, 16000, 64, "simulation"), "save");
    auto t = load_profile(p, 16000, 64); CHECK(t == s, "roundtrip");
    bool th = false; try { load_profile(p, 48000, 64); } catch (const std::runtime_error&) { th = true; } CHECK(th, "rate mismatch refused");
    th = false; try { load_profile(p, 16000, 32); } catch (const std::runtime_error&) { th = true; } CHECK(th, "block mismatch refused");
}

int main() {
    std::puts("cross-check vs Python oracle"); test_crosscheck();
    std::puts("safety"); test_safety();
    std::puts("end-to-end (SIMULATION)"); test_end_to_end_sim(); test_wrong_alignment_fails(); test_guard_stops_instability();
    std::puts("profile"); test_profile_roundtrip();
    std::printf("\n%d checks passed, %d failed\n", g_pass, g_fail);
    return g_fail ? 1 : 0;
}
