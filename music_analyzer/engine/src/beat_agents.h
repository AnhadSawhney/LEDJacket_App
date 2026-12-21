// Competing beat-grid hypotheses (multi-agent beat tracker).
//
// A pool of agents, each a constant-tempo grid (anchor B, period P, next predicted beat
// E = B + P). When the window around an agent's predicted beat has passed, the peak of the
// beat activation inside it corrects the agent's phase and period (PLL style, then a
// least-squares line over its last 8 peaks), and scores the agent: clipped
// (activation - theta) / sc, so missing beats cost as much as hits earn, which separates
// octave and off-beat variants. Scores decay with tau. Agents are spawned from pairs of
// recent activation peaks and from octave / 3:2 / off-beat variants of the leader;
// duplicates and losers are removed. The leader (80-190 BPM) announces beats ahead of
// time; a challenger must beat it by a margin that grows with the leader's age, for HOLD s.
// Downbeats: the bar slot (beat index mod 4) with the most downbeat activation.
// Mirrors LEDJacket_music_data/experiments/multiagent/tracker.py (bench.py dev/test).
#pragma once
#include <array>
#include <cstdint>
#include <vector>

namespace lj::music::detail {

struct BeatAgentsConfig {
    double window = 0.06;      // +- s around a predicted beat for the peak search
    double delay = 0.007;      // activation peaks this long after the beat (negative: before)
    double gain_phase = 0.35;
    double gain_period = 0.01;
    double theta = 0.2;        // activation at a beat that scores zero
    double sc = 0.15;          // scale of the score: +-1 at theta +- sc
    int lsq = 8;               // least-squares fit over the last lsq peaks
    double lsq_maxd = 0.03;    // ... accepted if within 3 % of the PLL period
    double peak_min = 0.10;
    double tau = 4.0;          // score decay (s)
    int pool = 30;
    int spawn_every = 25;      // hops between pool maintenance
    double pk_thr = 0.30;
    double pk_win = 4.0;
    int pk_top = 8;
    double lead_plo = 0.316, lead_phi = 0.75;  // leader period range: 80-190 BPM
    double m0 = 0.5, rel = 0.1, age_s = 10.0, age_max = 3.0, hold = 1.0;
    double kill_frac = 0.2, kill_age = 3.0;
    double pmin = 0.2, pmax = 1.5;
    double lead_s = 0.0;       // fire this much before the predicted beat (output latency)
};

struct BeatAgentsOutput {
    bool locked = false;
    bool beat_fired = false;
    bool downbeat_fired = false;
    double period_s = 0.0;
    double next_beat_time = 0.0;
    float phase = 0.f;
    int beat_in_bar = 0;
    float confidence = 0.f;
};

class BeatAgents {
public:
    void init(double hop_rate, const BeatAgentsConfig& cfg = {});
    void reset();
    const BeatAgentsOutput& process(double t, float p_beat, float p_kick, float p_down);
    const BeatAgentsOutput& output() const { return out_; }
    void nudge_tempo(double factor);

private:
    struct Agent {
        int id = 0;
        double P = 0, B = 0, E = 0, S = 0, tlast = 0, born = 0;
        int64_t n = 0;
        std::array<double, 4> db{};
        std::array<std::pair<double, double>, 16> hist{};  // (n, t) ring of the last lsq peaks
        int hn = 0;
    };
    void evaluate(Agent& a);
    void maintain(double t);
    void choose_leader(double t);
    bool same(const Agent& a, double P, double ph) const;
    void add(double P, double B, double t);
    Agent* find(int id);
    float ring(std::vector<float>& r, int64_t k) const { return r[static_cast<size_t>(((k % kN) + kN) % kN)]; }

    static constexpr int kN = 1024;
    BeatAgentsConfig cfg_;
    double fps_ = 100.0;
    std::vector<float> rb_, rk_, rd_;
    std::vector<Agent> agents_;
    std::vector<std::pair<double, float>> peaks_;
    int next_id_ = 1;
    int leader_ = 0, chal_ = 0;
    double lead_since_ = 0, chal_since_ = 0, last_ann_ = -1e9;
    int64_t hop_ = 0;
    int64_t fired_n_ = -1;
    int fired_id_ = 0;
    BeatAgentsOutput out_;
};

}  // namespace lj::music::detail
