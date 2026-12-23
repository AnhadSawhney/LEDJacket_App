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

    // A tension-and-release model (music_analyzer/model/export_tension.py) uses the same
    // per-beat features plus a free-running phrase clock, and has its own output layout:
    // section (6), drop, release, build, then two blocks of beats-to-go classes.
    bool is_tension() const { return tension_; }
    int n_out() const { return n_out_; }
    // Newer tension models end with kNumAux more outputs: bar of the 8-bar phrase (8 classes), beat of the bar (4),
    // progress through the build-up and "the drums stop next beat" (logits). -1 when the model has none.
    static constexpr int kNumAux = 14;
    int aux_offset() const { return aux_ ? n_out_ - kNumAux : -1; }
    int n_feat() const { return n_feat_; }
    float release_threshold() const { return rel_thr_; }
    float temper() const { return temper_; }
    const std::vector<int>& tt_edges() const { return tt_edges_; }
    const std::vector<float>& prior_drop() const { return prior_ttd_; }
    const std::vector<float>& prior_release() const { return prior_ttr_; }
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
    int n_feat_ = kFeat, proj_ = 96, hidden_ = 128, n_out_ = kNumOut;
    float drop_thr_ = 0.7f, rel_thr_ = 0.7f, temper_ = 1.f;
    bool tension_ = false, aux_ = false;
    std::vector<int> clock_, tt_edges_;
    std::vector<float> prior_ttd_, prior_ttr_;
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
