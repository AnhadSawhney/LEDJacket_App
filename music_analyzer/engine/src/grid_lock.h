// Tempo-locked beat grid on top of the bar-pointer HMM.
//
// EDM keeps one tempo for minutes, so once the beat is found the grid should only get
// more certain. GridLock keeps a 2-state Kalman filter over (time of the next beat,
// beat period) with a fractional period:
//  * seed: a least-squares line through the HMM's last 9 beats, once they are steady.
//  * fire: each beat fires when its predicted time arrives (no lookahead; `lead` can
//    fire it slightly early to cover output latency).
//  * correct: when the window around a predicted beat has passed, the peak of the beat
//    activation inside it (sub-frame, parabolic) is the measurement. It moves phase and
//    period by the Kalman gain, which shrinks as the grid proves itself. Peaks far from
//    the prediction are ignored; weak or missing ones (breakdowns) let the grid coast.
//  * re-lock: only if the HMM steadily disagrees for several beats AND its grid explains
//    the recent activation better than ours (mean activation on the beats minus between
//    them, so half-tempo and off-beat grids lose).
//  * downbeats: the HMM's downbeats vote for the bar position of the grid's beats.
// Mirrors music_analyzer/eval/grid_proto.py.
#pragma once

#include <array>
#include <cstdint>
#include <vector>

namespace lj::music::detail {

struct GridLockConfig {
    double lead_s = 0.0;          // fire this much before the predicted beat
    double meas_sigma_s = 0.012;  // measurement noise of a peak of height 1
    double q_phase_s = 0.0015;    // phase random walk per beat
    double q_period = 2e-4;       // period random walk per beat (s)
    double gate = 3.5;            // innovation gate (sigmas)
    double window = 0.2;          // measurement window, +- fraction of a period
    double min_peak = 0.25;       // weaker peaks are not measurements
    int relock_after = 8;         // HMM beats of disagreement before re-lock is considered
    double switch_margin = 0.0;   // the HMM grid must fit this much better to take over
    double act_offset_s = 0.0;    // the activation peaks this much before the beat (label shift)
    double settle_beats = 64;     // beats until the grid counts as established
    double age_margin = 0.1;      // extra fit margin for an established grid
    double healthy_hits = 0.7;    // share of beats with a measurement that counts as healthy
    double healthy_margin = 0.2;  // extra margin while the grid is healthy
    bool level_check = true;      // test double / half tempo and the off-beat every bar
    double level_span_s = 12.0;
    double level_margin = 0.05;
    double min_bpm = 70, max_bpm = 200;
};

struct GridOutput {
    bool locked = false;
    bool beat_fired = false;
    bool downbeat_fired = false;
    double period_s = 0.0;
    double next_beat_time = 0.0;  // predicted time of the next beat
    float phase = 0.f;            // 0..1 within the current beat
    int beat_in_bar = 0;
    float confidence = 0.f;       // 0..1
};

class GridLock {
public:
    void init(double hop_rate, const GridLockConfig& cfg = {});
    void reset();
    // One hop at audio time t (s): beat / downbeat activation, and whether the HMM fired
    // a beat / downbeat on this hop.
    const GridOutput& process(double t, float p_beat, float p_down, bool hmm_beat, bool hmm_down);
    const GridOutput& output() const { return out_; }
    void nudge_tempo(double factor);

private:
    void on_hmm_beat(double t);
    void seed(double t);
    void check_level();
    bool measure(double T, double P, double& when, double& height) const;
    double fit(double t_last, double P, double span = 8.0) const;
    float act_at(int64_t hop) const;  // activation at an absolute hop index, 0 if out of range

    GridLockConfig cfg_;
    double fr_ = 100.0;
    static constexpr int kHist = 1600;  // 16 s of activation
    std::vector<float> act_;
    int64_t hop_ = -1;  // absolute index of the newest activation
    double now_ = 0.0;  // its time
    std::vector<double> hmm_beats_;

    // Kalman state: x = (T next beat, P period), covariance C.
    double T_ = 0, P_ = 0;
    double c00_ = 0, c01_ = 0, c11_ = 0;
    int64_t k_ = 0, fired_k_ = -1;  // index of the next beat; last fired index
    int disagree_ = 0;
    int level_vote_ = 0;
    int bar_offset_ = 0;            // beat index k with k % 4 == bar_offset_ is a downbeat
    int bar_vote_ = -1, bar_votes_ = 0;
    double hits_ = 0.5;             // running share of beats with a measurement
    GridOutput out_;
};

}  // namespace lj::music::detail
