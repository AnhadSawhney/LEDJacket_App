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

    // Load a learned model (.ljnet from tools/music_model/export.py). Optional: without
    // one the DSP analysis runs alone and state().neural.active stays false. Allocates;
    // call before streaming starts. Returns false and sets `error` on failure.
    bool load_model(const std::string& path, std::string& error);

    double sample_rate() const;
    int hop_size() const;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace lj::music
