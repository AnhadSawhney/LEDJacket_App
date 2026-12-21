#include "beat_agents.h"

#include <algorithm>
#include <cmath>

namespace lj::music::detail {

void BeatAgents::init(double hop_rate, const BeatAgentsConfig& cfg) {
    fps_ = hop_rate;
    cfg_ = cfg;
    reset();
}

void BeatAgents::reset() {
    rb_.assign(kN, 0.f);
    rk_.assign(kN, 0.f);
    rd_.assign(kN, 0.f);
    agents_.clear();
    agents_.reserve(cfg_.pool + 16);
    peaks_.clear();
    next_id_ = 1;
    leader_ = chal_ = 0;
    lead_since_ = chal_since_ = 0;
    last_ann_ = -1e9;
    hop_ = 0;
    fired_n_ = -1;
    fired_id_ = 0;
    out_ = {};
}

BeatAgents::Agent* BeatAgents::find(int id) {
    if (!id) return nullptr;
    for (auto& a : agents_)
        if (a.id == id) return &a;
    return nullptr;
}

void BeatAgents::add(double P, double B, double t) {
    Agent a;
    a.id = next_id_++;
    a.P = P;
    a.B = B;
    a.E = B + P;
    a.tlast = t;
    a.born = t;
    while (a.E < t - 0.5) a.E += a.P;
    agents_.push_back(a);
}

bool BeatAgents::same(const Agent& a, double P, double ph) const {
    if (std::abs(a.P - P) > 0.012 * P) return false;
    double d = std::fmod(ph - a.E, a.P);
    if (d < 0) d += a.P;
    d = std::min(d, a.P - d);
    return d < 0.03;
}

void BeatAgents::evaluate(Agent& a) {
    const double W = cfg_.window, E = a.E;
    const int64_t lo = std::llround((E - W) * fps_), hi = std::llround((E + W) * fps_);
    double best = -1.0, bd = 0.0;
    int64_t bj = lo;
    for (int64_t j = lo; j <= hi; ++j) {
        const double v = ring(rb_, j);
        if (v > best) {
            best = v;
            bj = j;
        }
        bd = std::max(bd, double(ring(rd_, j)));
    }
    if (bj == lo || bj == hi) best = 0.0;  // a monotone tail, not a beat in this window
    double B = E, P = a.P, tp = 0;
    const bool hit = best >= cfg_.peak_min;
    if (hit) {
        tp = double(bj) / fps_ - cfg_.delay;
        const double e = std::clamp(tp - E, -W, W);
        B = E + cfg_.gain_phase * e;
        P = std::clamp(a.P + cfg_.gain_period * e, cfg_.pmin, cfg_.pmax);
    }
    const double ev = std::clamp((best - cfg_.theta) / cfg_.sc, -1.0, 1.0);
    a.S = a.S * std::exp(-(E - a.tlast) / cfg_.tau) + ev;
    a.tlast = E;
    for (auto& d : a.db) d *= 0.98;
    a.db[static_cast<size_t>(a.n % 4)] += bd;
    const int K = std::min<int>(cfg_.lsq, static_cast<int>(a.hist.size()));
    if (K > 0 && hit) {
        a.hist[static_cast<size_t>(a.hn % K)] = {double(a.n), tp};
        ++a.hn;
        const int m = std::min(a.hn, K);
        if (m >= 3) {
            double mn = 0, mt = 0;
            for (int i = 0; i < m; ++i) {
                mn += a.hist[i].first;
                mt += a.hist[i].second;
            }
            mn /= m;
            mt /= m;
            double sxx = 0, sxy = 0;
            for (int i = 0; i < m; ++i) {
                sxx += (a.hist[i].first - mn) * (a.hist[i].first - mn);
                sxy += (a.hist[i].first - mn) * (a.hist[i].second - mt);
            }
            if (sxx > 0) {
                const double sl = sxy / sxx;
                if (std::abs(sl - a.P) < cfg_.lsq_maxd * a.P && sl >= cfg_.pmin && sl <= cfg_.pmax) {
                    P = sl;
                    B = mt + sl * (double(a.n) - mn);
                }
            }
        }
    }
    ++a.n;
    a.B = B;
    a.P = P;
    a.E = B + P;
}

void BeatAgents::maintain(double t) {
    // 1) spawn from pairs of recent strong peaks
    std::vector<std::pair<double, float>> recent;
    for (const auto& q : peaks_)
        if (q.first >= t - cfg_.pk_win) recent.push_back(q);
    std::sort(recent.begin(), recent.end(), [](auto& x, auto& y) { return x.second > y.second; });
    if (static_cast<int>(recent.size()) > cfg_.pk_top) recent.resize(static_cast<size_t>(cfg_.pk_top));
    std::sort(recent.begin(), recent.end());
    struct Cand { double s, P, ph; };
    std::vector<Cand> cands;
    for (size_t x = 0; x < recent.size(); ++x)
        for (size_t y = x + 1; y < recent.size(); ++y) {
            const double d = recent[y].first - recent[x].first;
            for (int m = 1; m <= 4; ++m) {
                const double P = d / m;
                if (P >= cfg_.pmin && P <= 1.1) cands.push_back({recent[x].second + recent[y].second, P, recent[y].first});
            }
        }
    std::sort(cands.begin(), cands.end(), [](const Cand& a, const Cand& b) {
        if (a.s != b.s) return a.s > b.s;
        if (a.P != b.P) return a.P > b.P;
        return a.ph > b.ph;
    });
    int spawned = 0;
    for (const auto& c : cands) {
        if (spawned >= 4) break;
        bool dup = false;
        for (const auto& a : agents_)
            if (same(a, c.P, c.ph)) { dup = true; break; }
        if (dup) continue;
        add(c.P, c.ph, t);
        ++spawned;
    }
    // 2) octave / ratio / off-beat variants of the leader
    if (Agent* L = find(leader_)) {
        const double LP = L->P, LB = L->B;
        const double vars[5][2] = {{2 * LP, LB}, {LP / 2, LB}, {1.5 * LP, LB}, {2.0 / 3 * LP, LB}, {LP, LB + LP / 2}};
        for (const auto& v : vars) {
            if (v[0] < cfg_.pmin || v[0] > cfg_.pmax) continue;
            bool dup = false;
            for (const auto& a : agents_)
                if (same(a, v[0], v[1])) { dup = true; break; }
            if (!dup) add(v[0], v[1], t);
        }
    }
    // 3) kill losers, then duplicates (higher score wins; the leader is protected), then cap
    if (agents_.empty()) return;
    double best = -1e18;
    for (const auto& a : agents_) best = std::max(best, a.S);
    std::vector<Agent> keep;
    keep.reserve(agents_.size());
    for (const auto& a : agents_) {
        if (a.id != leader_ && t - a.born > cfg_.kill_age && (a.S < cfg_.kill_frac * best || a.S < 0)) continue;
        keep.push_back(a);
    }
    std::stable_sort(keep.begin(), keep.end(), [&](const Agent& a, const Agent& b) {
        const bool la = a.id == leader_, lb = b.id == leader_;
        if (la != lb) return la;
        return a.S > b.S;
    });
    agents_.clear();
    for (const auto& a : keep) {
        bool dup = false;
        for (const auto& b : agents_)
            if (same(b, a.P, a.E)) { dup = true; break; }
        if (!dup) agents_.push_back(a);
    }
    if (static_cast<int>(agents_.size()) > cfg_.pool) agents_.resize(static_cast<size_t>(cfg_.pool));
}

void BeatAgents::choose_leader(double t) {
    Agent* best = nullptr;
    for (auto& a : agents_)
        if (a.P >= cfg_.lead_plo && a.P <= cfg_.lead_phi && (!best || a.S > best->S)) best = &a;
    if (!best) return;
    Agent* L = find(leader_);
    if (!L || L->P < cfg_.lead_plo || L->P > cfg_.lead_phi) {
        leader_ = best->id;
        lead_since_ = t;
        chal_ = 0;
        return;
    }
    if (best == L) {
        chal_ = 0;
        return;
    }
    const double age = std::min((t - lead_since_) / cfg_.age_s, cfg_.age_max);
    const double margin = (cfg_.m0 + cfg_.rel * std::max(L->S, 0.0)) * (1.0 + age);
    if (best->S - L->S > margin) {
        if (chal_ != best->id) {
            chal_ = best->id;
            chal_since_ = t;
        } else if (t - chal_since_ >= cfg_.hold) {
            leader_ = best->id;
            lead_since_ = t;
            chal_ = 0;
        }
    } else {
        chal_ = 0;
    }
}

const BeatAgentsOutput& BeatAgents::process(double t, float p_beat, float p_kick, float p_down) {
    const int64_t k = std::llround(t * fps_);
    rb_[static_cast<size_t>(((k % kN) + kN) % kN)] = p_beat;
    rk_[static_cast<size_t>(((k % kN) + kN) % kN)] = p_kick;
    rd_[static_cast<size_t>(((k % kN) + kN) % kN)] = p_down;
    // causal peak detection for hop k-1 on the beat and kick activations
    for (auto* r : {&rb_, &rk_}) {
        const float x0 = ring(*r, k - 2), x1 = ring(*r, k - 1), x2 = ring(*r, k);
        if (x1 >= cfg_.pk_thr && x1 > x0 && x1 >= x2) peaks_.push_back({double(k - 1) / fps_, x1});
    }
    if (peaks_.size() > 64) {
        const double lim = t - 2 * cfg_.pk_win;
        peaks_.erase(std::remove_if(peaks_.begin(), peaks_.end(), [&](auto& q) { return q.first < lim; }), peaks_.end());
    }
    for (auto& a : agents_) {
        if (a.E < t - 1.0) {  // stale: skip ahead without evidence
            while (a.E < t - 0.5) {
                a.E += a.P;
                ++a.n;
                a.B = a.E - a.P;
            }
        }
        while (a.E + cfg_.window <= t) evaluate(a);
    }
    if (hop_ % cfg_.spawn_every == 0) maintain(t);
    choose_leader(t);
    ++hop_;

    out_.beat_fired = out_.downbeat_fired = false;
    Agent* L = find(leader_);
    if (!L) {
        out_.locked = false;
        return out_;
    }
    // Bar slot with the most downbeat activation.
    int down_slot = 0;
    for (int z = 1; z < 4; ++z)
        if (L->db[z] > L->db[down_slot]) down_slot = z;
    if (t + cfg_.lead_s >= L->E && L->E > last_ann_ + 0.05) {
        last_ann_ = L->E;
        out_.beat_fired = true;
        out_.downbeat_fired = (L->n % 4) == down_slot;
        out_.beat_in_bar = static_cast<int>(((L->n - down_slot) % 4 + 4) % 4);
    }
    out_.locked = true;
    out_.period_s = L->P;
    // The next beat still to fire: E if not yet announced, else E + P.
    out_.next_beat_time = L->E > last_ann_ ? L->E : L->E + L->P;
    const double ph = 1.0 - (out_.next_beat_time - t - cfg_.lead_s) / L->P;
    out_.phase = static_cast<float>(std::clamp(ph, 0.0, 0.999));
    out_.confidence = static_cast<float>(std::clamp(L->S / 8.0, 0.0, 1.0));
    return out_;
}

void BeatAgents::nudge_tempo(double factor) {
    if (Agent* L = find(leader_)) {
        L->P *= factor;
        L->E = L->B + L->P;
    }
}

}  // namespace lj::music::detail
