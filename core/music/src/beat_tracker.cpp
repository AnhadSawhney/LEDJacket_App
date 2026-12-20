#include "beat_tracker.h"

#include <algorithm>
#include <cmath>

namespace lj::music::detail {

namespace {
constexpr double kMinBpm = 60.0;
constexpr double kMaxBpm = 200.0;
constexpr double kPriorCenterBpm = 130.0;
constexpr double kPriorOctaves = 0.55;  // standard deviation of the log2-tempo prior
constexpr double kTempoWindowS = 6.0;
constexpr double kPhaseWindowS = 4.0;
constexpr double kPhaseJumpS = 1.5;   // a phase jump must persist this long
constexpr double kBeatLeadS = 0.020;  // onset detection latency compensated in the beat output

double wrap_half(double x) {
    x -= std::floor(x + 0.5);
    return x;  // [-0.5, 0.5)
}

bool near_ratio(double r, double target, double tol) { return std::abs(r / target - 1.0) < tol; }
}  // namespace

void BeatTracker::init(double hop_rate) {
    fr_ = hop_rate;
    size_t cap = static_cast<size_t>(std::ceil(8.0 * fr_));
    odf_.resize(cap);
    evidence_.resize(cap);
    acf_.assign(cap, 0.f);
    score_.assign(cap, 0.f);
    window_.assign(cap, 0.f);
    reset();
}

void BeatTracker::reset() {
    odf_.clear();
    evidence_.clear();
    hop_ = 0;
    tempo_countdown_ = 0;
    period_ = 0.0;
    candidate_period_ = 0.0;
    candidate_votes_ = 0;
    tempo_conf_ = 0.f;
    phase_ = 0.0;
    shown_phase_ = 0.0;
    big_error_hops_ = 0;
    beat_conf_ = 0.f;
    last_beat_hop_ = 0;
    slot_score_.fill(0.f);
    downbeat_slot_ = 0;
    pending_beats_.clear();
    pending_index_.clear();
    out_ = BeatOutput{};
}

float BeatTracker::odf_at(double age) const {
    if (age < 0) age = 0;
    size_t i = static_cast<size_t>(age);
    float f = static_cast<float>(age - i);
    return odf_.at(i) * (1.f - f) + odf_.at(i + 1) * f;
}

void BeatTracker::nudge_tempo(double factor) {
    if (period_ <= 0 || factor <= 0) return;
    double p = period_ / factor;
    double pmin = 60.0 * fr_ / kMaxBpm * 0.5, pmax = 60.0 * fr_ / kMinBpm * 2.0;
    period_ = std::clamp(p, pmin, pmax);
    candidate_votes_ = 0;
    phase_ = std::fmod(phase_ * factor, 1.0);
}

const BeatOutput& BeatTracker::process(float odf, float downbeat_evidence, bool signal_present) {
    odf_.push(odf);
    evidence_.push(downbeat_evidence);
    ++hop_;
    out_.beat_fired = false;
    out_.downbeat_fired = false;

    if (--tempo_countdown_ <= 0) {
        tempo_countdown_ = std::max(1, static_cast<int>(fr_ / 4.0));
        if (odf_.size() > static_cast<size_t>(3.0 * fr_) && signal_present) estimate_tempo();
    }
    if (!signal_present) {
        tempo_conf_ *= 0.995f;
        beat_conf_ *= 0.995f;
    }
    if (period_ > 0) {
        track_phase();
        update_downbeat();
    }

    out_.bpm = period_ > 0 ? static_cast<float>(60.0 * fr_ / period_) : 0.f;
    out_.tempo_confidence = tempo_conf_;
    out_.beat_confidence = beat_conf_;
    out_.phase = static_cast<float>(shown_phase_);
    out_.period_hops = period_;
    return out_;
}

void BeatTracker::estimate_tempo() {
    const size_t W = std::min(odf_.size(), static_cast<size_t>(kTempoWindowS * fr_));
    double mean = 0;
    for (size_t i = 0; i < W; ++i) {
        window_[i] = odf_.at(W - 1 - i);  // oldest first
        mean += window_[i];
    }
    mean /= W;
    for (size_t i = 0; i < W; ++i) window_[i] -= static_cast<float>(mean);

    const int lmin = std::max(2, static_cast<int>(std::floor(60.0 * fr_ / kMaxBpm)));
    const int lmax = static_cast<int>(std::ceil(60.0 * fr_ / kMinBpm));
    const int lacf = std::min<int>(4 * lmax + 1, static_cast<int>(W) - 1);

    for (int l = 0; l <= lacf; ++l) {
        double s = 0;
        for (size_t i = l; i < W; ++i) s += window_[i] * window_[i - l];
        acf_[l] = static_cast<float>(s / (W - l));
    }
    const float acf0 = std::max(acf_[0], 1e-12f);

    int best = -1;
    float best_score = 0.f;
    double sum = 0;
    int count = 0;
    for (int l = lmin; l <= lmax && l <= lacf; ++l) {
        // A +-1 lag tolerance keeps fast tempos (short, fractional lags) from losing out
        // to their half tempo just because the integer lag misses the true peak.
        auto peak_near = [&](int lag) {
            float v = acf_[lag];
            if (lag > 0) v = std::max(v, acf_[lag - 1]);
            if (lag < lacf) v = std::max(v, acf_[lag + 1]);
            return v;
        };
        // Harmonics 2..4 reward lags whose multiples are also periodic. The 3rd and 4th
        // terms reject dotted-rhythm lags (1.5 beats), whose 3rd multiple falls off-beat.
        float s = peak_near(l);
        if (2 * l + 1 <= lacf) s += 0.6f * peak_near(2 * l);
        if (3 * l + 1 <= lacf) s += 0.5f * peak_near(3 * l);
        if (4 * l + 1 <= lacf) s += 0.4f * peak_near(4 * l);
        double bpm = 60.0 * fr_ / l;
        double z = std::log2(bpm / kPriorCenterBpm) / kPriorOctaves;
        float prior = static_cast<float>(std::exp(-0.5 * z * z));
        score_[l] = std::max(0.f, s) * prior;
        sum += score_[l];
        ++count;
        if (score_[l] > best_score) {
            best_score = score_[l];
            best = l;
        }
    }
    if (best < 0 || best_score <= 0.f) {
        tempo_conf_ *= 0.9f;
        return;
    }

    // Parabolic refinement of the peak lag.
    double lag = best;
    if (best > lmin && best < lmax) {
        double a = score_[best - 1], b = score_[best], c = score_[best + 1];
        double d = a - 2 * b + c;
        if (d < 0) lag = best + 0.5 * (a - c) / d;
    }

    // Confidence: how periodic the envelope is at this lag, and how much the peak
    // stands out from the other candidates.
    float periodicity = std::clamp(acf_[best] / acf0, 0.f, 1.f);
    float mean_score = static_cast<float>(sum / std::max(1, count));
    float prominence = std::clamp((best_score - mean_score) / (best_score + 1e-12f), 0.f, 1.f);
    float conf = std::clamp(periodicity * 1.6f, 0.f, 1.f) * prominence;

    if (period_ <= 0) {
        if (conf > 0.1f) {
            period_ = lag;
            phase_ = 0.0;
        }
    } else {
        double ratio = lag / period_;
        if (near_ratio(ratio, 1.0, 0.04)) {
            period_ += 0.15 * (lag - period_);
            candidate_votes_ = 0;
        } else {
            if (candidate_period_ > 0 && near_ratio(lag / candidate_period_, 1.0, 0.04)) {
                ++candidate_votes_;
                candidate_period_ += 0.3 * (lag - candidate_period_);
            } else {
                candidate_period_ = lag;
                candidate_votes_ = 1;
            }
            // Songs rarely change tempo by an octave or by 3:2, but trackers confuse those
            // ratios often (half-time sections, dotted rhythms), so they need much more
            // persistent evidence than an ordinary tempo change. Estimates are 0.25 s apart.
            bool octave = near_ratio(ratio, 2.0, 0.06) || near_ratio(ratio, 0.5, 0.06);
            bool triple = near_ratio(ratio, 1.5, 0.05) || near_ratio(ratio, 2.0 / 3.0, 0.05);
            int needed = triple ? 48 : (octave ? 32 : 8);
            if (candidate_votes_ >= needed) {
                period_ = candidate_period_;
                candidate_votes_ = 0;
            }
            conf *= 0.7f;  // disagreement with the current tempo
        }
    }
    tempo_conf_ += 0.2f * (conf - tempo_conf_);
}

void BeatTracker::track_phase() {
    const double P = period_;
    phase_ += 1.0 / P;

    const double max_age = std::min<double>(static_cast<double>(odf_.size()) - 2.0, kPhaseWindowS * fr_);
    const int n_off = std::max(2, static_cast<int>(std::ceil(P)));
    float comb[512];
    const int n = std::min(n_off, 512);
    float best = -1.f;
    int best_o = 0;
    double sum = 0;
    for (int o = 0; o < n; ++o) {
        float s = 0.f, w = 1.f;
        for (double age = o; age < max_age; age += P) {
            s += w * odf_at(age);
            w *= 0.8f;
        }
        comb[o] = s;
        sum += s;
        if (s > best) {
            best = s;
            best_o = o;
        }
    }
    if (best <= 0.f) return;
    double mean = sum / n;

    double o_ref = best_o;
    {
        float a = comb[(best_o + n - 1) % n], b = comb[best_o], c = comb[(best_o + 1) % n];
        float d = a - 2 * b + c;
        if (d < 0) o_ref = best_o + 0.5 * (a - c) / d;
    }
    double measured = o_ref / P;  // beats since the last beat, according to the onsets
    double err = wrap_half(measured - phase_);

    float contrast = static_cast<float>(std::clamp((best - mean) / (best + 1e-9), 0.0, 1.0));
    beat_conf_ += 0.03f * (contrast - beat_conf_);
    double gain = 0.02 + 0.10 * contrast;
    // Small errors are corrected continuously. A large error (the onsets now favour a
    // different phase, often the off-beat) is ignored until it has persisted, so a few
    // syncopated bars do not drag the grid around.
    if (std::abs(err) > 0.2 && beat_conf_ > 0.25f) {
        if (++big_error_hops_ < static_cast<int>(kPhaseJumpS * fr_)) err = 0.0;
    } else {
        big_error_hops_ = std::max(0, big_error_hops_ - 2);
    }
    phase_ += gain * err;
    if (phase_ >= 1.0) phase_ -= 1.0;
    if (phase_ < 0.0) phase_ += 1.0;

    // The onset envelope lags the sound by the detection latency. Report the phase
    // shifted forward by that much, so beats fire when the beat is actually heard.
    double shown = phase_ + kBeatLeadS * fr_ / P;
    shown -= std::floor(shown);
    bool wrapped = shown < shown_phase_ - 0.5;
    shown_phase_ = shown;
    if (wrapped && static_cast<double>(hop_ - last_beat_hop_) >= 0.6 * P) {
        last_beat_hop_ = hop_;
        ++out_.beat_count;
        out_.beat_fired = true;
        pending_beats_.push_back(hop_);
        pending_index_.push_back(out_.beat_count);
        out_.beat_in_bar = static_cast<int>((out_.beat_count + 4 - downbeat_slot_) % 4);
        if (out_.beat_in_bar == 0) {
            ++out_.bar_count;
            out_.downbeat_fired = true;
        }
    }
}

void BeatTracker::update_downbeat() {
    const double P = period_;
    size_t w = 0;
    for (size_t i = 0; i < pending_beats_.size(); ++i) {
        uint64_t h = pending_beats_[i];
        double since = static_cast<double>(hop_ - h);
        if (since < 0.3 * P) {
            pending_beats_[w] = h;
            pending_index_[w] = pending_index_[i];
            ++w;
            continue;
        }
        // Evidence from slightly before to 0.3 beats after the beat.
        float ev = 0.f;
        double a_lo = since - 0.3 * P, a_hi = since + 0.15 * P;
        for (double a = std::max(0.0, a_lo); a <= a_hi; a += 1.0)
            ev = std::max(ev, evidence_.at(static_cast<size_t>(a)));
        int slot = static_cast<int>(pending_index_[i] % 4);
        for (int s = 0; s < 4; ++s) slot_score_[s] *= 0.97f;
        slot_score_[slot] += ev;
        int best = downbeat_slot_;
        for (int s = 0; s < 4; ++s)
            if (slot_score_[s] > slot_score_[best] * 1.15f) best = s;
        downbeat_slot_ = best;
    }
    pending_beats_.resize(w);
    pending_index_.resize(w);
}

}  // namespace lj::music::detail
