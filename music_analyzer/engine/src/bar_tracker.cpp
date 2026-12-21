#include "bar_tracker.h"

#include <algorithm>
#include <cmath>

namespace lj::music::detail {

namespace {
constexpr float kObsLambda = 16.f;  // beat region = first 1/16 of a beat
constexpr float kEps = 1e-4f;
}  // namespace

void BarTracker::init(double hop_rate, double min_bpm, double max_bpm, double tempo_lambda) {
    fr_ = hop_rate;
    lambda_ = tempo_lambda;
    tempi_.clear();
    const int pmin = static_cast<int>(std::floor(60.0 * fr_ / max_bpm));
    const int pmax = static_cast<int>(std::ceil(60.0 * fr_ / min_bpm));
    int offset = 0;
    for (int p = std::max(2, pmin); p <= pmax; ++p) {
        Tempo t;
        t.period = p;
        t.len = 4 * p;
        t.offset = offset;
        t.region = std::max(1, static_cast<int>(std::lround(p / kObsLambda)));
        offset += t.len;
        tempi_.push_back(t);
    }
    alpha_.assign(offset, 0.f);
    const size_t n = tempi_.size();
    trans_.assign(n * n, 0.f);
    for (size_t j = 0; j < n; ++j) {
        double sum = 0;
        for (size_t i = 0; i < n; ++i) {
            double r = double(tempi_[i].period) / tempi_[j].period;
            // Tempo prior: log-normal around 140 BPM (bass music), applied on entry.
            double bpm_i = 60.0 * fr_ / tempi_[i].period;
            double z = std::log2(bpm_i / 140.0) / 0.6;
            double v = std::exp(-lambda_ * std::abs(r - 1.0)) * std::exp(-0.5 * z * z * prior_strength_);
            if (v < 1e-6) v = 0;
            trans_[j * n + i] = static_cast<float>(v);
            sum += v;
        }
        for (size_t i = 0; i < n; ++i) trans_[j * n + i] = static_cast<float>(trans_[j * n + i] / sum);
    }
    ends_.assign(4 * n, 0.f);
    tempo_mass_.assign(n, 0.f);
    reset();
}

void BarTracker::reset() {
    const float u = alpha_.empty() ? 0.f : 1.f / alpha_.size();
    std::fill(alpha_.begin(), alpha_.end(), u);
    for (auto& t : tempi_) t.head = 0;
    out_ = BeatOutput{};
    hop_ = last_beat_hop_ = 0;
    shown_phase_ = 0.0;
    last_beat_in_bar_ = -1;
    conf_ = 0.f;
    bpm_smooth_ = 0.0;
}

const BeatOutput& BarTracker::process(float p_beat, float p_down, bool present) {
    ++hop_;
    const size_t n = tempi_.size();
    out_.beat_fired = out_.downbeat_fired = false;

    // Mass at the last hop of each beat (k = 1..4; k = 4 is the end of the bar).
    for (size_t j = 0; j < n; ++j) {
        Tempo& t = tempi_[j];
        for (int k = 1; k <= 4; ++k) ends_[(k - 1) * n + j] = at(t, k * t.period - 1);
    }
    // Advance every position by one hop.
    for (auto& t : tempi_) t.head = (t.head - 1 + t.len) % t.len;
    // Beat boundaries: mix tempi.
    for (int k = 1; k <= 4; ++k) {
        const float* e = &ends_[(k - 1) * n];
        for (size_t i = 0; i < n; ++i) {
            float s = 0;
            for (size_t j = 0; j < n; ++j) s += e[j] * trans_[j * n + i];
            at(tempi_[i], (k % 4) * tempi_[i].period) = s;
        }
    }
    // Observations.
    if (present) {
        float none = std::max(1.f - p_beat, kEps) / (kObsLambda - 1.f);
        float r_down = std::max(p_down, kEps) / none;
        float r_beat = std::max(p_beat - p_down, kEps) / none;
        for (auto& t : tempi_) {
            for (int k = 0; k < 4; ++k) {
                float r = k == 0 ? r_down : r_beat;
                for (int q = 0; q < t.region; ++q) at(t, k * t.period + q) *= r;
            }
        }
    }
    // Normalise, find the best state.
    double sum = 0;
    float best = -1;
    size_t bi = 0;
    int bp = 0;
    for (size_t i = 0; i < n; ++i) {
        Tempo& t = tempi_[i];
        double m = 0;
        for (int q = 0; q < t.len; ++q) {
            float v = alpha_[t.offset + q];
            m += v;
            if (v > best) {
                best = v;
                bi = i;
                bp = (q - t.head + t.len) % t.len;
            }
        }
        tempo_mass_[i] = static_cast<float>(m);
        sum += m;
    }
    if (sum <= 0 || !std::isfinite(sum)) {
        reset();
        return out_;
    }
    const float inv = static_cast<float>(1.0 / sum);
    for (auto& v : alpha_) v *= inv;
    for (auto& m : tempo_mass_) m *= inv;

    const Tempo& bt = tempi_[bi];
    // Tempo: mass-weighted mean of the tempi within 6 % of the best one.
    double wsum = 0, bsum = 0;
    for (size_t i = 0; i < n; ++i) {
        double r = double(tempi_[i].period) / bt.period;
        if (std::abs(r - 1.0) <= 0.06) {
            wsum += tempo_mass_[i];
            bsum += tempo_mass_[i] * (60.0 * fr_ / tempi_[i].period);
        }
    }
    double bpm = wsum > 0 ? bsum / wsum : 60.0 * fr_ / bt.period;
    bpm_smooth_ = bpm_smooth_ <= 0 ? bpm : bpm_smooth_ + 0.1 * (bpm - bpm_smooth_);
    // Grid confidence: mass near the best bar position across all tempi.
    const double bar_pos = double(bp) / bt.len;
    double near = 0;
    for (auto& t : tempi_) {
        int c = static_cast<int>(std::lround(bar_pos * t.len));
        int w = std::max(1, t.period / 8);
        for (int q = -w; q <= w; ++q) near += at(t, ((c + q) % t.len + t.len) % t.len) * inv;
    }
    conf_ += 0.05f * (static_cast<float>(std::min(1.0, near * 2.0)) - conf_);

    const double P = bt.period;
    const double lead = lead_s_ * fr_;
    double pos = bp + lead;  // hops into the bar, as shown
    int beat_in_bar = static_cast<int>(std::floor(pos / P)) % 4;
    if (beat_in_bar < 0) beat_in_bar += 4;
    double shown = pos / P - std::floor(pos / P);
    bool wrapped = shown < shown_phase_ - 0.5;
    shown_phase_ = shown;
    if (wrapped && present && double(hop_ - last_beat_hop_) >= 0.6 * P) {
        last_beat_hop_ = hop_;
        out_.beat_fired = true;
        ++out_.beat_count;
        if (beat_in_bar == 0) {
            out_.downbeat_fired = true;
            ++out_.bar_count;
        }
    }
    out_.bpm = static_cast<float>(bpm_smooth_);
    out_.period_hops = 60.0 * fr_ / bpm_smooth_;
    out_.phase = static_cast<float>(shown);
    out_.beat_in_bar = beat_in_bar;
    out_.tempo_confidence = std::min(1.f, static_cast<float>(wsum) * 1.5f);
    out_.beat_confidence = conf_;
    return out_;
}

void BarTracker::nudge_tempo(double factor) {
    // Move each tempo's mass to the tempo nearest period / factor, keeping bar position.
    std::vector<float> next(alpha_.size(), 0.f);
    for (auto& t : tempi_) {
        double want = t.period / factor;
        size_t best = 0;
        for (size_t i = 1; i < tempi_.size(); ++i)
            if (std::abs(tempi_[i].period - want) < std::abs(tempi_[best].period - want)) best = i;
        Tempo& d = tempi_[best];
        for (int p = 0; p < t.len; ++p) {
            int q = std::min(d.len - 1, static_cast<int>(double(p) / t.len * d.len));
            next[d.offset + (d.head + q) % d.len] += at(t, p);
        }
    }
    alpha_ = std::move(next);
}

}  // namespace lj::music::detail
