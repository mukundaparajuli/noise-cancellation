// Adaptive controllers: LMS, NLMS, FxLMS, FxNLMS.  Conventions identical to
// dsp-python/ancdsp/algorithms/base.py (see docs/ARCHITECTURE.md section 3):
//   y = w.x ; e = d + s*y (measured) ; w <- w - mu * e * u [/ (eps + |u|^2)]
// u = x (LMS/NLMS) or x' = s_hat*x (FxLMS/FxNLMS).
// Per sample: y = output(x_n);  ... plant ... ; adapt(e_n).  No allocation after construction.
#pragma once
#include <cmath>
#include <stdexcept>
#include <string>
#include <vector>

namespace anc {

enum class Algo { LMS, NLMS, FxLMS, FxNLMS };

inline const char* algo_name(Algo a) {
    switch (a) { case Algo::LMS: return "LMS"; case Algo::NLMS: return "NLMS";
                 case Algo::FxLMS: return "FxLMS"; default: return "FxNLMS"; }
}
inline Algo algo_from_string(const std::string& s) {
    if (s == "lms") return Algo::LMS;
    if (s == "nlms") return Algo::NLMS;
    if (s == "fxlms") return Algo::FxLMS;
    if (s == "fxnlms") return Algo::FxNLMS;
    throw std::invalid_argument("unknown algorithm: " + s);
}
inline bool uses_secondary(Algo a) { return a == Algo::FxLMS || a == Algo::FxNLMS; }
inline bool is_normalized(Algo a) { return a == Algo::NLMS || a == Algo::FxNLMS; }

// Newest-first history, O(1) push, contiguous view (double-length buffer).
template <class T> class Hist {
public:
    explicit Hist(int n = 1) : n_(n), p_(0), buf_(2 * (size_t)n, T(0)) {}
    void push(T v) { p_ = (p_ == 0) ? n_ - 1 : p_ - 1; buf_[p_] = v; buf_[p_ + n_] = v; }
    const T* view() const { return &buf_[p_]; }
    int size() const { return n_; }
    void reset() { std::fill(buf_.begin(), buf_.end(), T(0)); p_ = 0; }
private:
    int n_, p_;
    std::vector<T> buf_;
};

template <class T> inline T dot(const T* a, const T* b, int n) {
    T acc = 0;
    for (int i = 0; i < n; ++i) acc += a[i] * b[i];
    return acc;
}

template <class T> class Controller {
public:
    Controller(Algo algo, int L, T mu, T eps = T(1e-6), std::vector<T> s_hat = {}, T output_limit = T(0), T leak = T(0))
        : algo_(algo), L_(L), mu_(mu), eps_(eps), leak_(leak), limit_(output_limit),
          s_hat_(std::move(s_hat)), w_(L, T(0)), x_(L) {
        if (L < 1) throw std::invalid_argument("L must be >= 1");
        if (!(mu > 0) || !std::isfinite(mu)) throw std::invalid_argument("mu must be positive and finite");
        if (uses_secondary(algo)) {
            if (s_hat_.empty()) throw std::invalid_argument("FxLMS/FxNLMS require a secondary-path estimate");
            xs_ = Hist<T>((int)s_hat_.size());
            xf_ = Hist<T>(L);
        }
    }
    T output(T x) {
        if (!std::isfinite(x)) x = 0;
        x_.push(x);
        if (uses_secondary(algo_)) {
            xs_.push(x);
            xf_.push(dot(s_hat_.data(), xs_.view(), (int)s_hat_.size()));
        }
        if (diverged_) return 0;
        T y = dot(w_.data(), x_.view(), L_);
        if (limit_ > 0) y = y > limit_ ? limit_ : (y < -limit_ ? -limit_ : y);
        return y;
    }
    void adapt(T e) {
        if (diverged_) return;
        if (!std::isfinite(e)) { ++skipped_; return; }
        const T* u = uses_secondary(algo_) ? xf_.view() : x_.view();
        T step = mu_ * e;
        if (is_normalized(algo_)) step /= (eps_ + dot(u, u, L_));
        if (leak_ != 0) { T k = T(1) - mu_ * leak_; for (int i = 0; i < L_; ++i) w_[i] *= k; }
        bool ok = true;
        for (int i = 0; i < L_; ++i) { w_[i] -= step * u[i]; ok = ok && std::isfinite(w_[i]); }
        if (!ok) { diverged_ = true; std::fill(w_.begin(), w_.end(), T(0)); }
    }
    void reset() { std::fill(w_.begin(), w_.end(), T(0)); x_.reset(); if (uses_secondary(algo_)) { xs_.reset(); xf_.reset(); } diverged_ = false; skipped_ = 0; }
    void zero_weights() { std::fill(w_.begin(), w_.end(), T(0)); }
    Algo algo() const { return algo_; }
    const std::vector<T>& weights() const { return w_; }
    bool diverged() const { return diverged_; }
    long skipped() const { return skipped_; }
    void set_mu(T mu) { if (!(mu > 0) || !std::isfinite(mu)) throw std::invalid_argument("bad mu"); mu_ = mu; }
private:
    Algo algo_; int L_; T mu_, eps_, leak_, limit_;
    std::vector<T> s_hat_, w_;
    Hist<T> x_, xs_{1}, xf_{1};
    bool diverged_ = false; long skipped_ = 0;
};

// NLMS system identification (descent form: w += mu e x / (eps+|x|^2)); used for secondary-path ID.
template <class T> std::vector<T> identify_nlms(const std::vector<T>& x, const std::vector<T>& d, int L,
                                                T mu = T(0.5), int passes = 3, T eps = T(1e-6)) {
    std::vector<T> w(L, T(0));
    for (int p = 0; p < passes; ++p) {
        Hist<T> h(L);
        for (size_t n = 0; n < x.size(); ++n) {
            h.push(x[n]);
            const T* u = h.view();
            T e = d[n] - dot(w.data(), u, L);
            T g = mu * e / (eps + dot(u, u, L));
            for (int i = 0; i < L; ++i) w[i] += g * u[i];
        }
    }
    return w;
}

// Held-out fit: 10 log10( |rec - s*probe|^2 / |rec|^2 ) over [from, end).
template <class T> double fit_db(const std::vector<T>& s, const std::vector<T>& probe, const std::vector<T>& rec, size_t from) {
    double num = 0, den = 0;
    for (size_t n = from; n < rec.size(); ++n) {
        double pred = 0;
        for (size_t k = 0; k < s.size() && k <= n; ++k) pred += (double)s[k] * probe[n - k];
        num += (rec[n] - pred) * (rec[n] - pred); den += (double)rec[n] * rec[n];
    }
    return 10 * std::log10(num / den);
}

}  // namespace anc
