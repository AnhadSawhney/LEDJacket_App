#include "tension.h"

#include <algorithm>
#include <cmath>

namespace lj::music::detail {

namespace {
// Same numbers as tension_decode.py.
constexpr double kCancel = 0.02;   // a countdown is abandoned
constexpr double kAppear = 0.03;   // from "nothing in sight", an event comes into range
// After an event the next one is a phrase away, or out of sight.
constexpr int kAfterK[4] = {15, 31, 63, 127};
constexpr double kAfterP[4] = {0.1, 0.25, 0.2, 0.1};
constexpr double kAfterNone = 0.35;
}  // namespace

void Countdown::configure(const std::vector<int>& edges, const std::vector<float>& prior, float temper) {
    const int nc = static_cast<int>(edges.size());
    cls_.assign(kStates, nc - 1);
    for (int k = 0; k <= kMax; ++k) {
        int c = 0;
        while (c + 1 < nc && edges[c + 1] <= k) ++c;
        cls_[k] = c;
    }
    inv_prior_.assign(nc, 1.0);
    for (int c = 0; c < nc && c < static_cast<int>(prior.size()); ++c)
        inv_prior_[c] = 1.0 / std::pow(std::max(1e-6, static_cast<double>(prior[c])), static_cast<double>(temper));
    a_.assign(kStates, 0.0);
    n_.assign(kStates, 0.0);
    p_.assign(nc, 0.0);
    reset();
}

void Countdown::reset() {
    std::fill(a_.begin(), a_.end(), 0.0);
    if (!a_.empty()) a_[kNone] = 1.0;
    best_ = kNone;
}

int Countdown::step(const float* logits) {
    if (a_.empty()) return -1;
    const int nc = classes();
    double active = 0;
    for (int k = 1; k <= kMax; ++k) active += a_[k];
    for (int k = 0; k < kMax; ++k) n_[k] = a_[k + 1] * (1.0 - kCancel);  // k -> k-1
    n_[kMax] = 0.0;
    n_[kNone] = active * kCancel + a_[kNone] * (1.0 - kAppear);
    // A new countdown starts mostly at the far end, sometimes anywhere (joined mid-build).
    const double any = a_[kNone] * kAppear * 0.5 / (kMax + 1);
    for (int k = 0; k <= kMax; ++k) n_[k] += any;
    n_[kMax] += a_[kNone] * kAppear * 0.5;
    for (int i = 0; i < 4; ++i) n_[kAfterK[i]] += a_[0] * kAfterP[i];        // the event has just happened
    n_[kNone] += a_[0] * kAfterNone;

    float mx = logits[0];
    for (int c = 1; c < nc; ++c) mx = std::max(mx, logits[c]);
    double ps = 0;
    for (int c = 0; c < nc; ++c) ps += p_[c] = std::exp(static_cast<double>(logits[c] - mx));
    for (int c = 0; c < nc; ++c) p_[c] = p_[c] / ps * inv_prior_[c];      // the net's posterior as a likelihood
    double sum = 0;
    for (int s = 0; s < kStates; ++s) sum += n_[s] *= p_[cls_[s]];
    if (sum > 0) {
        for (int s = 0; s < kStates; ++s) a_[s] = n_[s] / sum;
    } else {
        std::fill(a_.begin(), a_.end(), 0.0);
        a_[kNone] = 1.0;
    }
    best_ = 0;
    for (int s = 1; s < kStates; ++s)
        if (a_[s] > a_[best_]) best_ = s;
    return beats_to_go();
}

float Countdown::closeness(int horizon) const {
    if (a_.empty() || horizon <= 0) return 0.f;
    double v = 0;
    for (int k = 0; k <= kMax && k < horizon; ++k) v += a_[k] * (1.0 - static_cast<double>(k) / horizon);
    return static_cast<float>(std::clamp(v, 0.0, 1.0));
}

}  // namespace lj::music::detail
