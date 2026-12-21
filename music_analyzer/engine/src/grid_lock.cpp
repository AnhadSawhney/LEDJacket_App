#include "grid_lock.h"

#include <algorithm>
#include <cmath>

namespace lj::music::detail {

void GridLock::init(double hop_rate, const GridLockConfig& cfg) {
    fr_ = hop_rate;
    cfg_ = cfg;
    reset();
}

void GridLock::reset() {
    act_.assign(kHist, 0.f);
    hop_ = -1;
    hmm_beats_.clear();
    out_ = GridOutput{};
    T_ = P_ = 0;
    k_ = 0;
    fired_k_ = -1;
    disagree_ = 0;
    bar_offset_ = 0;
    bar_vote_ = -1;
    bar_votes_ = 0;
    hits_ = 0.5;
}

float GridLock::act_at(int64_t h) const {
    if (h < 0 || h > hop_ || hop_ - h >= kHist) return 0.f;
    return act_[static_cast<size_t>(h % kHist)];
}

bool GridLock::measure(double T, double P, double& when, double& height) const {
    const double w = cfg_.window * P;
    const int64_t h0 = hop_ - static_cast<int64_t>(std::floor((now_ - (T - w)) * fr_));
    const int64_t h1 = hop_ - static_cast<int64_t>(std::ceil((now_ - (T + w)) * fr_));
    double best = -1;
    int64_t bh = -1;
    const double s = 0.5 * w;
    for (int64_t h = std::max<int64_t>(h0, hop_ - kHist + 1); h <= std::min(h1, hop_); ++h) {
        double t = now_ - double(hop_ - h) / fr_;
        double v = act_at(h) * std::exp(-0.5 * (t - T) * (t - T) / (s * s));
        if (v > best) {
            best = v;
            bh = h;
        }
    }
    if (bh < 0) return false;
    height = act_at(bh);
    if (height < cfg_.min_peak) return false;
    double o = 0;
    if (bh - 1 >= 0 && bh + 1 <= hop_) {
        double y0 = act_at(bh - 1), y1 = act_at(bh), y2 = act_at(bh + 1);
        double d = y0 - 2 * y1 + y2;
        if (d < 0) o = std::clamp(0.5 * (y0 - y2) / d, -0.5, 0.5);
    }
    when = now_ - double(hop_ - bh) / fr_ + o / fr_ + cfg_.act_offset_s;
    return true;
}

double GridLock::fit(double t_last, double P, double span) const {
    const int n = static_cast<int>(span / P);
    auto peak = [&](double t, double& v) {
        int64_t h = hop_ - static_cast<int64_t>(std::llround((now_ - t) * fr_));
        if (h - 2 < 0 || h > hop_ || hop_ - h + 2 >= kHist) return false;
        v = 0;
        for (int64_t j = h - 2; j <= std::min(h + 2, hop_); ++j) v = std::max<double>(v, act_at(j));
        return true;
    };
    double on = 0, mid = 0;
    int non = 0, nmid = 0;
    for (int k = 0; k < n; ++k) {
        double v;
        if (peak(t_last - k * P, v)) on += v, ++non;
        if (peak(t_last - (k + 0.5) * P, v)) mid += v, ++nmid;
    }
    return non && nmid ? on / non - mid / nmid : 0.0;
}

void GridLock::seed(double t) {
    // Least-squares line through the last 9 HMM beats: time = t0 + k * Pf.
    double sk = 0, st = 0, skk = 0, skt = 0;
    for (int k = 0; k < 9; ++k) {
        sk += k;
        st += hmm_beats_[k];
        skk += k * k;
        skt += k * hmm_beats_[k];
    }
    const double Pf = (9 * skt - sk * st) / (9 * skk - sk * sk);
    const double t0 = (st - Pf * sk) / 9;
    T_ = t0 + 9 * Pf;
    while (T_ < t) T_ += Pf;
    P_ = Pf;
    c00_ = 0.015 * 0.015;
    c01_ = 0;
    c11_ = (0.004 * Pf) * (0.004 * Pf);
    out_.locked = true;
    disagree_ = 0;
    k_ = 0;
    fired_k_ = -1;
    bar_vote_ = -1;
    bar_votes_ = 0;
    hits_ = 0.5;
    level_vote_ = 0;
}

void GridLock::check_level() {
    // Our grid against simple re-readings of itself over the last level_span seconds:
    // double tempo, half tempo (either phase) and the off-beat. Switch on a clearly better
    // fit seen twice in a row; the grid keeps its continuity otherwise.
    const double last = T_;  // the beat just measured (T_ not yet advanced)
    const double span = cfg_.level_span_s;
    const double cur = fit(last, P_, span);
    struct Alt { double t_last, P; int kind; };
    const Alt alts[] = {{last, P_ / 2, 1}, {last, 2 * P_, 2}, {last - P_, 2 * P_, 3}, {last - P_ / 2, P_, 4}};
    double best = cur + cfg_.level_margin;
    int kind = 0;
    Alt pick{};
    for (const Alt& a : alts) {
        if (60.0 / a.P < cfg_.min_bpm || 60.0 / a.P > cfg_.max_bpm) continue;
        const double f = fit(a.t_last, a.P, span);
        if (f > best) {
            best = f;
            kind = a.kind;
            pick = a;
        }
    }
    if (kind == 0) {
        level_vote_ = 0;
        return;
    }
    if (kind != level_vote_) {
        level_vote_ = kind;
        return;
    }
    level_vote_ = 0;
    // Re-anchor: the next beat after `last` on the chosen grid.
    T_ = pick.t_last;
    P_ = pick.P;
    c00_ = std::max(c00_, 0.01 * 0.01);
    c11_ = std::max(c11_, (0.003 * P_) * (0.003 * P_));
    c01_ = 0;
    bar_vote_ = -1;
    bar_votes_ = 0;
}

void GridLock::on_hmm_beat(double t) {
    hmm_beats_.push_back(t);
    if (hmm_beats_.size() > 9) hmm_beats_.erase(hmm_beats_.begin());
    if (hmm_beats_.size() < 9) return;
    double ioi[8];
    for (int i = 0; i < 8; ++i) ioi[i] = hmm_beats_[i + 1] - hmm_beats_[i];
    double sorted[8];
    std::copy(ioi, ioi + 8, sorted);
    std::nth_element(sorted, sorted + 4, sorted + 8);
    const double P = sorted[4];
    double mean = 0, var = 0;
    for (double v : ioi) mean += v / 8;
    for (double v : ioi) var += (v - mean) * (v - mean) / 8;
    const bool steady = std::sqrt(var) < 0.04 * P;
    if (!out_.locked) {
        if (steady) seed(t);
        return;
    }
    double ph = std::fmod((t - T_) / P_, 1.0);
    if (ph < 0) ph += 1;
    ph = std::min(ph, 1 - ph);
    if (steady && (std::abs(P / P_ - 1) > 0.04 || ph > 0.2))
        ++disagree_;
    else
        disagree_ = std::max(0, disagree_ - 1);
    if (disagree_ >= cfg_.relock_after) {
        // The longer the grid has held with good hits, the more the HMM must prove.
        // A grid whose own beats keep finding peaks yields only to a clearly better fit.
        const double mine = fit(T_ - P_, P_), theirs = fit(hmm_beats_.back(), P);
        const double age = std::min(1.0, double(k_) / cfg_.settle_beats);
        double margin = cfg_.switch_margin + cfg_.age_margin * age;
        if (hits_ > cfg_.healthy_hits) margin += cfg_.healthy_margin * age;
        if (theirs > mine + margin) {
            seed(t);
        } else {
            disagree_ = 0;
        }
    }
}

const GridOutput& GridLock::process(double t, float p_beat, float p_down, bool hmm_beat, bool hmm_down) {
    now_ = t;
    ++hop_;
    act_[static_cast<size_t>(hop_ % kHist)] = p_beat;
    (void)p_down;
    out_.beat_fired = out_.downbeat_fired = false;
    if (hmm_beat) on_hmm_beat(t);
    if (!out_.locked) return out_;

    if (hmm_down) {
        // Vote: which grid beat index is this downbeat closest to?
        const int64_t k = k_ - 1 + static_cast<int64_t>(std::llround((t - (T_ - P_)) / P_));
        const int off = static_cast<int>(((k % 4) + 4) % 4);
        if (off == bar_vote_) {
            if (++bar_votes_ >= 2) bar_offset_ = off;
        } else {
            bar_vote_ = off;
            bar_votes_ = 1;
        }
    }

    if (t + cfg_.lead_s >= T_ && fired_k_ < k_) {
        fired_k_ = k_;
        out_.beat_fired = true;
        out_.downbeat_fired = ((k_ % 4) + 4) % 4 == bar_offset_;
    }
    if (t >= T_ + cfg_.window * P_) {
        double when, height;
        const bool m = measure(T_, P_, when, height);
        if (m) {
            const double e = when - T_;
            const double r = cfg_.meas_sigma_s / std::max(height, 0.3);
            const double S = c00_ + r * r;
            if (e * e <= cfg_.gate * cfg_.gate * S || std::abs(e) < 0.02) {
                const double k0 = c00_ / S, k1 = c01_ / S;
                T_ += k0 * e;
                P_ += k1 * e;
                const double n00 = c00_ - k0 * c00_, n01 = c01_ - k0 * c01_, n11 = c11_ - k1 * c01_;
                c00_ = n00;
                c01_ = n01;
                c11_ = n11;
            }
        }
        hits_ += 0.05 * ((m ? 1.0 : 0.0) - hits_);
        if (cfg_.level_check && k_ % 4 == 3) check_level();
        // Predict the next beat: T += P.
        T_ += P_;
        const double n00 = c00_ + 2 * c01_ + c11_ + cfg_.q_phase_s * cfg_.q_phase_s;
        const double n01 = c01_ + c11_;
        const double n11 = c11_ + cfg_.q_period * cfg_.q_period;
        c00_ = n00;
        c01_ = n01;
        c11_ = n11;
        ++k_;
    }
    out_.period_s = P_;
    out_.next_beat_time = fired_k_ < k_ ? T_ : T_ + P_;
    double ph = 1.0 - (out_.next_beat_time - t) / P_;
    out_.phase = static_cast<float>(std::clamp(ph, 0.0, 0.999));
    const int64_t cur = fired_k_ < k_ ? k_ - 1 : k_;
    out_.beat_in_bar = static_cast<int>((((cur - bar_offset_) % 4) + 4) % 4);
    const double sd_ms = std::sqrt(std::max(0.0, c00_)) * 1000;
    out_.confidence = static_cast<float>(std::clamp(hits_, 0.0, 1.0) * std::clamp(1.0 - sd_ms / 30.0, 0.0, 1.0));
    return out_;
}

void GridLock::nudge_tempo(double factor) {
    if (!out_.locked) return;
    P_ /= factor;
    c11_ = (0.01 * P_) * (0.01 * P_);
}

}  // namespace lj::music::detail
