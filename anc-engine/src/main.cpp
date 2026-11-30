// anc_engine: CLI front-end (Phase 4/5 software). Dashboard/control socket arrive in Phase 6.
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <fstream>
#include <memory>
#include "anc/session.h"
#ifdef __linux__
#include <pthread.h>
#include <sched.h>
#include <sys/mman.h>
#endif
using namespace anc;
namespace anc { int serve(std::unique_ptr<AudioDevice>, SimDevice*, const Params&, const std::string&); }

static void usage() {
    std::puts("anc_engine [--mode sim|alsa] [--algo lms|nlms|fxlms|fxnlms] [--L N] [--mu X] [--fs HZ] [--block N]\n"
              "  [--noise tone|multitone|broadband] [--f0 HZ] [--amp A] [--mic-noise S] [--limit A] [--baseline-s S] [--run-s S]\n"
              "  [--serve DIR [--realtime-sim]]  live mode for the control service/dashboard (control.sock + telemetry.sock)\n"
              "  [--Ls N] [--calibrate] [--profile-in F] [--profile-out F] [--csv F] [--rt] [--cpu N]\n"
              "  alsa: [--cap-dev D] [--play-dev D] [--cap-ch N] [--play-ch N] [--ref-ch I] [--err-ch I] [--out-ch I]\n"
              "  sim:  [--p-delay N] [--s-delay N]");
}

int main(int argc, char** argv) {
    std::map<std::string, std::string> a;
    for (int i = 1; i < argc; ++i) {
        std::string k = argv[i];
        if (k == "-h" || k == "--help") { usage(); return 0; }
        if (k.rfind("--", 0) != 0) { usage(); return 2; }
        k = k.substr(2);
        if (k == "calibrate" || k == "rt" || k == "realtime-sim") { a[k] = "1"; continue; }
        if (i + 1 >= argc) { usage(); return 2; }
        a[k] = argv[++i];
    }
    auto S = [&](const char* k, const char* d) { return a.count(k) ? a[k] : std::string(d); };
    auto D = [&](const char* k, double d) { return a.count(k) ? std::stod(a[k]) : d; };
    try {
        int fs = (int)D("fs", 16000), block = (int)D("block", 64);
        if (a.count("rt")) {
#ifdef __linux__
            if (mlockall(MCL_CURRENT | MCL_FUTURE) != 0) std::fprintf(stderr, "warn: mlockall failed\n");
            sched_param sp{}; sp.sched_priority = 80;
            if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp) != 0) std::fprintf(stderr, "warn: SCHED_FIFO not granted (need root/rtprio)\n");
            if (a.count("cpu")) { cpu_set_t cs; CPU_ZERO(&cs); CPU_SET((int)D("cpu", 0), &cs); if (sched_setaffinity(0, sizeof cs, &cs) != 0) std::fprintf(stderr, "warn: affinity failed\n"); }
#endif
        }
        std::unique_ptr<AudioDevice> dev;
        if (S("mode", "sim") == "sim") {
            SimConfig sc; sc.fs = fs; sc.block = block; sc.f0 = D("f0", 500); sc.amp = D("amp", 0.5); sc.mic_noise = D("mic-noise", 0.0);
            sc.p_delay = (int)D("p-delay", 40); sc.s_delay = (int)D("s-delay", 8);
            std::string n = S("noise", "tone");
            sc.noise = n == "tone" ? Noise::Tone : n == "multitone" ? Noise::Multitone : n == "broadband" ? Noise::Broadband : throw std::invalid_argument("bad --noise");
            dev = std::make_unique<SimDevice>(sc);
        } else {
            AlsaConfig ac; ac.fs = fs; ac.block = block; ac.capture_dev = S("cap-dev", "default"); ac.playback_dev = S("play-dev", "default");
            ac.cap_channels = (int)D("cap-ch", 2); ac.play_channels = (int)D("play-ch", 2);
            ac.ref_ch = (int)D("ref-ch", 0); ac.err_ch = (int)D("err-ch", 1); ac.out_ch = (int)D("out-ch", 0);
            std::string err; dev = make_alsa_device(ac, &err);
            if (!dev) { std::fprintf(stderr, "ALSA open failed: %s\n", err.c_str()); return 1; }
        }
        if (a.count("serve")) {
            Params p; p.algo = algo_from_string(S("algo", "fxnlms")); p.L = (int)D("L", 128); p.mu = (float)D("mu", 0.008); p.out_limit = (float)D("limit", 0.5);
            p.f0 = D("f0", 500); p.amp = D("amp", 0.5); p.mic_noise = D("mic-noise", 0.001); p.p_delay = (int)D("p-delay", 40);
            std::string n = S("noise", "tone"); p.noise = n == "tone" ? Noise::Tone : n == "multitone" ? Noise::Multitone : Noise::Broadband;
            SimDevice* sim = dynamic_cast<SimDevice*>(dev.get());
            if (sim && a.count("realtime-sim")) sim->set_realtime(true);
            if (sim && !a.count("realtime-sim")) std::fprintf(stderr, "note: simulator running unpaced (faster than real time)\n");
            return serve(std::move(dev), sim, p, a["serve"]);
        }
        EngineConfig c; c.algo = algo_from_string(S("algo", "fxnlms")); c.L = (int)D("L", 128); c.mu = (float)D("mu", 0.008);
        c.out_limit = (float)D("limit", 0.5); c.guard_ratio = D("guard-ratio", c.guard_ratio); c.eps = (float)D("eps", -1); c.slew = (float)D("slew", 2.0 * c.out_limit);   // default: effectively no slew limit (a tight one distorts broadband anti-noise) c.baseline_s = D("baseline-s", 2.0); c.run_s = D("run-s", 6.0);
        std::printf("=== anc_engine | SOURCE: %s | fs=%d block=%d algo=%s L=%d mu=%g limit=%g ===\n", dev->source(), fs, block, algo_name(c.algo), c.L, c.mu, c.out_limit);
        std::vector<float> s_hat;
        if (a.count("profile-in")) { s_hat = load_profile(a["profile-in"], fs, block); std::printf("loaded secondary path (%zu taps) from %s\n", s_hat.size(), a["profile-in"].c_str()); }
        else if (a.count("calibrate") || uses_secondary(c.algo)) {
            int Ls = (int)D("Ls", 160);
            if (Ls <= block) std::fprintf(stderr, "warn: Ls <= block size; the path includes one block of latency\n");
            Calibration cal = calibrate(*dev, Ls);
            s_hat = cal.s_hat;
            std::printf("calibration (%s): Ls=%d  train fit %.1f dB  held-out fit %.1f dB (lower is better; <-20 dB good)\n", dev->source(), Ls, cal.train_fit_db, cal.holdout_fit_db);
            if (a.count("profile-out")) { save_profile(a["profile-out"], s_hat, fs, block, dev->source(), &cal); std::printf("saved %s\n", a["profile-out"].c_str()); }
            if (cal.holdout_fit_db > -10) std::fprintf(stderr, "WARNING: poor secondary-path fit; ANC results will be unreliable\n");
        }
        RunResult r = run_engine(*dev, c, s_hat);
        std::printf("baseline RMS %.5f | final RMS %.5f | NR %.2f dB | conv %.2f s | %s%s\n", r.baseline_rms, r.final_rms, r.nr_db, r.conv_time_s,
                    r.tripped ? "GUARD TRIPPED (muted) " : "", r.diverged ? "DIVERGED" : "");
        std::printf("period %.0f us | proc mean %.1f us p99 %.1f us max %.1f us | xruns %ld / %ld periods  [%s]\n", r.period_us, r.proc_mean_us, r.proc_p99_us, r.proc_max_us, r.xruns, r.periods, r.source.c_str());
        if (a.count("csv")) { std::ofstream f(a["csv"]); f << "source,algorithm,block,time_s,err_power_db\n";
            for (size_t k = 0; k < r.env_db.size(); ++k) f << r.source << ',' << r.algorithm << ',' << k << ',' << (double)k * block / fs << ',' << r.env_db[k] << '\n'; }
        return (r.tripped || r.diverged) ? 3 : 0;
    } catch (const std::exception& e) { std::fprintf(stderr, "error: %s\n", e.what()); return 2; }
}
