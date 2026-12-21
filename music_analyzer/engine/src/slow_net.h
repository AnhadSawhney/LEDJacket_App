// The slow (per-beat) structure network trained in music_analyzer/model/slow_train.py.
//
// Once per beat it turns the beat's frames into the same 95 features as
// slow_dataset.beat_features (beat-mean log-mel, level against a running peak, sub-beat
// flux pattern, bar position, tempo, build-up descriptors) and steps a small GRU. Outputs
// describe the beat that just ended: section, drop-start and energy-entry logits, bars
// until the next drop and predicted listener hype. Weights come from a .ljslow file
// written by music_analyzer/model/export_slow.py.
#pragma once

#include <array>
#include <string>
#include <vector>

namespace lj::music::detail {

class SlowNet {
public:
    enum Out : int { kSection = 0, kDrop = 6, kBarsToDrop = 7, kHype = 8, kEntry = 9, kNumOut = 10 };
    static constexpr int kMel = 64;
    static constexpr int kFeat = 95;
    static constexpr int kMaxBeatFrames = 256;  // longest beat kept (30 BPM at 100 fps is 200)

    bool load(const std::string& path, std::string& error);
    bool loaded() const { return loaded_; }
    float drop_threshold() const { return drop_thr_; }
    void reset();

    // Every hop: the gain-normalised log-mel frame the fast net saw, and the level in dB
    // of the 2048 samples it covers.
    void frame(const float* x, float level_db);

    // On every beat, before frame() for that hop: closes the beat that started at the
    // previous beat and steps the network. `bar_pos` is the position in the bar (0..3)
    // of the beat that starts now.
    // Returns true and fills outputs() when a beat was processed.
    bool beat(int bar_pos);

    // Raw network outputs for the last processed beat (logits / sigmoid inputs).
    const float* outputs() const { return out_.data(); }
    const float* features() const { return f_.data(); }

    // Run the network on one precomputed feature row (for checking against PyTorch).
    const float* step(const float* feat);

private:
    bool loaded_ = false;
    int n_feat_ = kFeat, proj_ = 96, hidden_ = 128;
    float drop_thr_ = 0.7f;
    std::array<std::pair<int, int>, 3> bands_{{{0, 10}, {10, 36}, {36, 64}}};

    std::vector<float> iw_, ib_, wih_, whh_, bih_, bhh_, ow_, ob_;
    std::vector<float> p_, h_, gi_, gh_, out_, f_;

    // Frames of the current beat.
    std::vector<float> xs_, flux_, lv_;
    int n_frames_ = 0;
    bool in_beat_ = false;
    int abs_frame_ = 0;   // frames seen since reset (hop index)
    int beat_start_ = 0;  // absolute frame where the current beat started
    int cur_bar_ = 0;     // bar position of the current beat
    std::vector<float> prev_x_;
    bool have_prev_ = false;

    // Per-beat history for the build-up descriptors.
    int beat_index_ = 0;
    float ref_ = -120.f;
    static constexpr int kHist = 64;
    std::array<std::array<float, 3>, kHist> m3_{};
    std::array<float, kHist> cen_{}, oc_{};
};

}  // namespace lj::music::detail
