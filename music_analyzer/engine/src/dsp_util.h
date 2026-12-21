// Small DSP building blocks used by the analyzer.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <vector>

namespace lj::music::detail {

inline float clamp01(float x) { return x < 0.f ? 0.f : (x > 1.f ? 1.f : x); }

// Coefficient for a one-pole smoother with time constant `tau` seconds stepped every `dt`.
inline float smoothing_coef(float dt, float tau) {
    return tau <= 0.f ? 1.f : 1.f - std::exp(-dt / tau);
}

// Direct form II transposed biquad.
struct Biquad {
    double b0 = 1, b1 = 0, b2 = 0, a1 = 0, a2 = 0;
    double z1 = 0, z2 = 0;
    double process(double x) {
        double y = b0 * x + z1;
        z1 = b1 * x - a1 * y + z2;
        z2 = b2 * x - a2 * y;
        return y;
    }
    void reset() { z1 = z2 = 0; }
};

// ITU-R BS.1770 K-weighting, computed for any sample rate.
inline void make_k_weighting(double fs, Biquad& shelf, Biquad& highpass) {
    {
        const double f0 = 1681.974450955533, G = 3.999843853973347, Q = 0.7071752369554196;
        const double K = std::tan(3.14159265358979323846 * f0 / fs);
        const double Vh = std::pow(10.0, G / 20.0);
        const double Vb = std::pow(Vh, 0.4996667741545416);
        const double a0 = 1.0 + K / Q + K * K;
        shelf.b0 = (Vh + Vb * K / Q + K * K) / a0;
        shelf.b1 = 2.0 * (K * K - Vh) / a0;
        shelf.b2 = (Vh - Vb * K / Q + K * K) / a0;
        shelf.a1 = 2.0 * (K * K - 1.0) / a0;
        shelf.a2 = (1.0 - K / Q + K * K) / a0;
    }
    {
        const double f0 = 38.13547087602444, Q = 0.5003270373238773;
        const double K = std::tan(3.14159265358979323846 * f0 / fs);
        const double a0 = 1.0 + K / Q + K * K;
        highpass.b0 = 1.0;
        highpass.b1 = -2.0;
        highpass.b2 = 1.0;
        highpass.a1 = 2.0 * (K * K - 1.0) / a0;
        highpass.a2 = (1.0 - K / Q + K * K) / a0;
    }
}

// Fixed-capacity history. at(0) is the newest value.
template <class T>
class History {
public:
    explicit History(size_t capacity = 1) : data_(capacity) {}
    void resize(size_t capacity) {
        data_.assign(capacity, T{});
        head_ = 0;
        size_ = 0;
    }
    void clear() {
        std::fill(data_.begin(), data_.end(), T{});
        head_ = 0;
        size_ = 0;
    }
    void push(const T& v) {
        head_ = (head_ + 1) % data_.size();
        data_[head_] = v;
        if (size_ < data_.size()) ++size_;
    }
    size_t size() const { return size_; }
    size_t capacity() const { return data_.size(); }
    // age 0 = newest. Ages beyond size() return a default value.
    T at(size_t age) const {
        if (age >= size_) return T{};
        return data_[(head_ + data_.size() - age) % data_.size()];
    }
    // Reference access without a copy. `age` must be below size().
    const T& ref(size_t age) const { return data_[(head_ + data_.size() - age) % data_.size()]; }

private:
    std::vector<T> data_;
    size_t head_ = 0;
    size_t size_ = 0;
};

// Running percentiles of a value over the last ~tau seconds, using a histogram with
// exponential forgetting. Used to normalise features "for this song".
class RunningPercentile {
public:
    void init(float lo, float hi, int bins, float dt, float tau) {
        lo_ = lo;
        hi_ = hi;
        hist_.assign(bins, 0.f);
        decay_ = std::exp(-dt / tau);
        total_ = 0.f;
        weight_ = 1.f;
    }
    void reset() {
        std::fill(hist_.begin(), hist_.end(), 0.f);
        total_ = 0.f;
        weight_ = 1.f;
    }
    void add(float x) {
        // Forget lazily: grow the weight of new samples instead of shrinking old ones,
        // and renormalise when the numbers get large.
        weight_ /= decay_;
        if (weight_ > 1e6f) {
            for (float& h : hist_) h /= weight_;
            total_ /= weight_;
            weight_ = 1.f;
        }
        int b = bin_of(x);
        hist_[b] += weight_;
        total_ += weight_;
    }
    bool empty() const { return total_ <= 0.f; }
    float percentile(float p) const {
        if (total_ <= 0.f) return lo_;
        float target = p * total_;
        float acc = 0.f;
        for (size_t i = 0; i < hist_.size(); ++i) {
            acc += hist_[i];
            if (acc >= target) return value_of(static_cast<int>(i));
        }
        return hi_;
    }

private:
    int bin_of(float x) const {
        float t = (x - lo_) / (hi_ - lo_);
        int b = static_cast<int>(t * hist_.size());
        return std::clamp(b, 0, static_cast<int>(hist_.size()) - 1);
    }
    float value_of(int b) const { return lo_ + (b + 0.5f) * (hi_ - lo_) / hist_.size(); }

    float lo_ = 0.f, hi_ = 1.f;
    std::vector<float> hist_;
    float decay_ = 0.999f;
    float weight_ = 1.f;
    float total_ = 0.f;
};

// Maps a value to 0..1 between low and high running percentiles.
class SongNormalizer {
public:
    void init(float lo, float hi, float dt, float tau, float min_span, float p_lo = 0.10f,
              float p_hi = 0.97f) {
        pct_.init(lo, hi, 256, dt, tau);
        min_span_ = min_span;
        p_lo_ = p_lo;
        p_hi_ = p_hi;
        update_counter_ = 0;
    }
    void reset() {
        pct_.reset();
        update_counter_ = 0;
    }
    // `learn` = false keeps silence out of the statistics.
    float process(float x, bool learn) {
        if (learn) pct_.add(x);
        // Percentile queries cost a histogram scan; refresh them every few hops.
        if (update_counter_-- <= 0) {
            floor_ = pct_.percentile(p_lo_);
            ceil_ = pct_.percentile(p_hi_);
            update_counter_ = 4;
        }
        if (pct_.empty()) return 0.f;
        float span = std::max(ceil_ - floor_, min_span_);
        return clamp01((x - floor_) / span);
    }
    float floor() const { return floor_; }
    float ceil() const { return ceil_; }

private:
    RunningPercentile pct_;
    float min_span_ = 1.f;
    float p_lo_ = 0.1f, p_hi_ = 0.97f;
    float floor_ = 0.f, ceil_ = 1.f;
    int update_counter_ = 0;
};

// Peak picker for onset detection functions. Fires one hop after a local maximum
// that clears an adaptive threshold (running median plus a fraction of recent peaks).
class OnsetPicker {
public:
    void init(float dt, float min_interval_s, float median_window_s, float multiplier,
              float delta_fraction) {
        dt_ = dt;
        min_interval_hops_ = std::max(1, static_cast<int>(min_interval_s / dt + 0.5f));
        window_.resize(std::max<size_t>(3, static_cast<size_t>(median_window_s / dt)));
        scratch_.resize(window_.capacity());
        multiplier_ = multiplier;
        delta_fraction_ = delta_fraction;
        peak_decay_ = std::exp(-dt / 8.0f);
        env_decay_ = std::exp(-dt / 0.12f);
        reset();
    }
    void reset() {
        window_.clear();
        prev_ = prev2_ = 0.f;
        peak_ = 1e-6f;
        since_last_ = 1 << 20;
        envelope_ = 0.f;
    }
    // Returns true when an onset fired. `strength` gets the normalised size of it.
    bool process(float odf, float& strength, float& normalized) {
        window_.push(odf);
        peak_ = std::max(peak_ * peak_decay_, odf);
        peak_ = std::max(peak_, 1e-6f);
        ++since_last_;

        size_t n = window_.size();
        for (size_t i = 0; i < n; ++i) scratch_[i] = window_.at(i);
        auto mid = scratch_.begin() + n / 2;
        std::nth_element(scratch_.begin(), mid, scratch_.begin() + n);
        float median = *mid;
        float threshold = median * multiplier_ + delta_fraction_ * peak_;

        bool fired = false;
        strength = 0.f;
        // prev_ is a candidate peak if it beats both neighbours.
        if (prev_ > prev2_ && prev_ >= odf && prev_ > threshold && since_last_ >= min_interval_hops_) {
            fired = true;
            since_last_ = 0;
            strength = clamp01((prev_ - threshold) / (peak_ - threshold + 1e-9f) * 0.7f + 0.3f);
            envelope_ = std::max(envelope_, strength);
        }
        envelope_ *= env_decay_;
        if (fired) envelope_ = std::max(envelope_, strength);
        normalized = clamp01(odf / peak_);
        prev2_ = prev_;
        prev_ = odf;
        return fired;
    }
    float envelope() const { return envelope_; }

private:
    float dt_ = 0.01f;
    int min_interval_hops_ = 5;
    History<float> window_{3};
    std::vector<float> scratch_;
    float multiplier_ = 1.5f;
    float delta_fraction_ = 0.1f;
    float peak_decay_ = 0.999f;
    float env_decay_ = 0.9f;
    float prev_ = 0.f, prev2_ = 0.f;
    float peak_ = 1e-6f;
    int since_last_ = 0;
    float envelope_ = 0.f;
};

// Least-squares slope of the last `n` values of a history, in units per sample.
inline float history_slope(const History<float>& h, size_t n) {
    n = std::min(n, h.size());
    if (n < 3) return 0.f;
    double sx = 0, sy = 0, sxx = 0, sxy = 0;
    for (size_t i = 0; i < n; ++i) {
        double x = -static_cast<double>(i);  // older samples have more negative x
        double y = h.at(i);
        sx += x;
        sy += y;
        sxx += x * x;
        sxy += x * y;
    }
    double denom = n * sxx - sx * sx;
    if (std::abs(denom) < 1e-12) return 0.f;
    return static_cast<float>((n * sxy - sx * sy) / denom);
}

}  // namespace lj::music::detail
