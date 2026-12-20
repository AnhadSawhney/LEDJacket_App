// Baseline DSP beat tracker (docs/04 section L2, "Baseline" column).
//
//  * Tempo: autocorrelation of the onset envelope over the last 6 s, with harmonic
//    enhancement and a log-tempo prior centred near 130 BPM. Re-estimated 4 times a
//    second. A new tempo must persist before it replaces the current one.
//  * Phase: every hop, a comb of past beat positions at the current period is slid over
//    the onset envelope to measure where the last beat was. A phase-locked loop advances
//    the beat phase at the tempo and is nudged towards that measurement, so the grid is
//    smooth, extrapolates through breakdowns, and can be evaluated in the future.
//  * Downbeat: each of the 4 beat slots in a bar collects evidence (kick strength and
//    harmonic change around the beat). The strongest slot is the downbeat.
#pragma once

#include <array>
#include <cstdint>
#include <vector>

#include "dsp_util.h"

namespace lj::music::detail {

struct BeatOutput {
    float bpm = 0.f;
    float tempo_confidence = 0.f;
    float beat_confidence = 0.f;
    float phase = 0.f;        // 0..1 within the beat
    int beat_in_bar = 0;      // 0 = downbeat
    uint64_t beat_count = 0;
    uint64_t bar_count = 0;
    bool beat_fired = false;
    bool downbeat_fired = false;
    double period_hops = 0.0;
};

class BeatTracker {
public:
    void init(double hop_rate);
    void reset();

    // One call per hop. `odf` is the beat-tracking onset envelope (>= 0).
    // `downbeat_evidence` is larger when the hop sounds like the start of a bar.
    // `signal_present` = false lets confidence decay while the phase free-runs.
    const BeatOutput& process(float odf, float downbeat_evidence, bool signal_present);

    void nudge_tempo(double factor);
    // Detection latency of the onset envelope, compensated in the beat output.
    void set_lead(double seconds) { lead_s_ = seconds; }
    const BeatOutput& output() const { return out_; }

private:
    float odf_at(double age) const;  // linear interpolation, age in hops (0 = newest)
    void estimate_tempo();
    void track_phase();
    void update_downbeat();

    double fr_ = 100.0;  // hops per second
    double lead_s_ = 0.020;
    History<float> odf_{1};
    History<float> evidence_{1};
    uint64_t hop_ = 0;
    int tempo_countdown_ = 0;

    // Tempo state, in hops per beat.
    double period_ = 0.0;
    double candidate_period_ = 0.0;
    int candidate_votes_ = 0;
    float tempo_conf_ = 0.f;
    std::vector<float> acf_;
    std::vector<float> score_;
    std::vector<float> window_;

    // Phase-locked loop.
    double phase_ = 0.0;        // beats since the last beat, onset-envelope time
    double shown_phase_ = 0.0;  // phase_ advanced by the detection latency
    int big_error_hops_ = 0;
    float beat_conf_ = 0.f;
    uint64_t last_beat_hop_ = 0;

    // Downbeat.
    std::array<float, 4> slot_score_{};
    int downbeat_slot_ = 0;
    std::vector<uint64_t> pending_beats_;  // beat hops waiting for evidence after them
    std::vector<uint64_t> pending_index_;

    BeatOutput out_;
};

}  // namespace lj::music::detail
