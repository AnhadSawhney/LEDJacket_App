// Real-time music analyzer: audio samples in, one MusicState per hop out.
//
// Portable C++20. No platform headers, no allocation after construction, no locks.
// Call it from one thread (the analysis thread). The platform shell owns capture and
// hands samples over through its own ring buffer.
#pragma once

#include <cstddef>
#include <functional>
#include <memory>
#include <string>

#include "ledjacket/music/music_state.h"

namespace lj::music {

struct AnalyzerConfig {
    double sample_rate = 48000.0;
    // Hop length in samples. 0 picks about 10 ms for the sample rate.
    int hop_size = 0;

    // How the learned model (if loaded) is used. With neural_drums the kick / snare / hat
    // channels come from the model instead of band flux. The beat tracker's onset
    // envelope becomes nn_beat_weight * beat probability + dsp_beat_weight * DSP envelope,
    // and the downbeat evidence gets nn_downbeat_weight * downbeat probability added.
    bool neural_drums = true;
    bool neural_beats = true;        // beat grid from the bar-pointer HMM on model output
    bool neural_key = false;         // song key from the model's key head (off until it beats the DSP key)
    float bar_tempo_lambda = 100.f;  // HMM tempo-change stiffness
    float nn_beat_weight = 1.0f;
    float dsp_beat_weight = 0.3f;
    float nn_downbeat_weight = 2.0f;
    float nn_onset_threshold = 0.5f;  // probability that fires a drum hit
    float beat_lead_s = 0.020f;       // beat output lead with the DSP onset envelope
    float nn_beat_lead_s = 0.0f;      // ... and with a model loaded
    float entry_threshold = 0.9f;     // structure net: probability that fires entry_fired
    // Tempo-locked grid (grid_lock.h) on top of the HMM: steadier phase, fractional tempo.
    bool grid_lock = true;
    // Competing beat-grid hypotheses (beat_agents.h) instead of HMM + grid, when the model runs.
    bool beat_agents = true;
    float agents_lead_s = 0.004f;  // fire this much before the predicted beat (measured: offset ~0)
    float grid_lead_s = 0.016f;       // fire grid beats this much early (calibrated on eval sets)
    float grid_switch_margin = 0.0f;  // how much better the HMM's grid must fit to take over
    float grid_age_margin = 0.0f;     // ... plus this once the grid is established (64 beats)
    float grid_healthy_margin = 0.0f; // ... plus this while its own beats keep finding peaks
    bool grid_level_check = false;    // grid re-tests double / half tempo and the off-beat every bar
    float grid_level_margin = 0.05f;
    // Kicks gated by the grid (model kick trigger): threshold multipliers.
    bool kick_grid_gate = true;
    float kick_offgrid_raise = 0.6f;  // between 16th notes
    float kick_slot_lower = 0.3f;     // in a slot where kicks keep landing
    float kick_empty_raise = 0.2f;    // in a slot that has had none lately
};

class Analyzer {
public:
    explicit Analyzer(const AnalyzerConfig& config = {});
    ~Analyzer();
    Analyzer(const Analyzer&) = delete;
    Analyzer& operator=(const Analyzer&) = delete;

    using HopCallback = std::function<void(const MusicState&)>;

    // Feed interleaved float samples in [-1, 1]. `channels` is 1 or 2 (extra channels
    // beyond 2 are ignored). Calls `on_hop` once for every completed analysis hop, in
    // order. `on_hop` may be empty.
    void process(const float* interleaved, size_t frames, int channels, const HopCallback& on_hop);

    // The most recent snapshot.
    const MusicState& state() const;

    // Clear all history (new song, new source).
    void reset();

    // Manual tempo correction from the user: multiply the current tempo by 2 or 0.5.
    void nudge_tempo(double factor);

    // Load a learned model (.ljnet from music_analyzer/model/export.py). Optional: without
    // one the DSP analysis runs alone and state().neural.active stays false. Allocates;
    // call before streaming starts. Returns false and sets `error` on failure.
    bool load_model(const std::string& path, std::string& error);

    // Load the slow structure model (.ljslow from music_analyzer/model/export_slow.py).
    // Needs the fast model too (it reads the fast model's mel frames). Fills
    // state().structure once per beat.
    bool load_structure_model(const std::string& path, std::string& error);
    // Dedicated beat model (music_analyzer/model/beat_train.py); replaces the multi-task
    // model's beat and downbeat outputs. Needs load_model() first.
    bool load_beat_model(const std::string& path, std::string& error);

    // Load the tension-and-release model (.ljslow from music_analyzer/model/export_tension.py).
    // Needs the fast model too. Fills state().anticipation once per beat.
    bool load_tension_model(const std::string& path, std::string& error);
    // The tension model's last feature row and raw outputs, with their lengths, or nullptr.
    // For checking the C++ side against music_analyzer/model/check_tension.py.
    const float* tension_features(int* n = nullptr) const;
    const float* tension_outputs(int* n = nullptr) const;

    // The feature row the structure model saw on its last step (95 values), or nullptr.
    // For checking the C++ features against music_analyzer/model/slow_dataset.py.
    const float* structure_features() const;

    double sample_rate() const;
    int hop_size() const;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace lj::music
