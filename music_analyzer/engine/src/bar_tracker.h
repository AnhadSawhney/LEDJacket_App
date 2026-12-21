// Causal bar-pointer beat and downbeat tracker, driven by beat / downbeat probabilities
// from the learned model.
//
// A hidden Markov model over (tempo, position in the bar), in the style of the
// bar-pointer model (Whiteley et al. 2006; Krebs, Böck & Widmer 2015), run as a pure
// forward filter so it needs no lookahead:
//  * tempo states: every integer beat period from 60 to 200 BPM at the hop rate
//  * position: 0 .. 4 * period - 1 hops within a 4-beat bar, advancing one per hop
//  * tempo may change only at beat boundaries, with probability exp(-lambda |ratio - 1|)
//  * observations: the first 1/16 of each beat is a "beat" region scored by the beat
//    (or, for beat 1, downbeat) probability, everything else by the "no beat" probability
// The reported state is the most probable one. About 18 k states, ~60 k operations a hop.
#pragma once

#include <vector>

#include "beat_tracker.h"

namespace lj::music::detail {

class BarTracker {
public:
    void init(double hop_rate, double min_bpm = 60.0, double max_bpm = 200.0, double tempo_lambda = 100.0);
    void reset();
    void set_lead(double seconds) { lead_s_ = seconds; }

    // p_beat: probability of any beat (including downbeats) at this hop; p_down: of a downbeat.
    const BeatOutput& process(float p_beat, float p_down, bool signal_present);
    const BeatOutput& output() const { return out_; }
    void nudge_tempo(double factor);

private:
    struct Tempo {
        int period = 0;   // hops per beat
        int len = 0;      // 4 * period
        int offset = 0;   // start of this tempo's block in alpha_
        int head = 0;     // ring head: position p lives at alpha_[offset + (head + p) % len]
        int region = 1;   // beat-region length in hops
    };
    float& at(Tempo& t, int p) {  // 0 <= p < len
        int i = t.head + p;
        if (i >= t.len) i -= t.len;
        return alpha_[t.offset + i];
    }

    double fr_ = 100.0;
    double lead_s_ = 0.0;
    double lambda_ = 100.0;
    double prior_strength_ = 0.05;  // per beat boundary, so it accumulates over time
    std::vector<Tempo> tempi_;
    std::vector<float> alpha_;
    std::vector<float> trans_;   // [from * n + to]
    std::vector<float> ends_;    // scratch: mass leaving each tempo at a boundary
    std::vector<float> tempo_mass_;

    BeatOutput out_;
    uint64_t hop_ = 0;
    uint64_t last_beat_hop_ = 0;
    double shown_phase_ = 0.0;
    int last_beat_in_bar_ = -1;
    float conf_ = 0.f;
    double bpm_smooth_ = 0.0;
};

}  // namespace lj::music::detail
