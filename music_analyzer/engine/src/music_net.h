// Inference for LJMusicNet, the small causal multi-task model trained in
// music_analyzer/model (see model.py there for the architecture and its outputs).
//
// Hand-written so the core needs no ML runtime: two causal convolutions, one GRU step
// and a linear layer per 10 ms frame, about 0.3 MFLOP. Weights come from a .ljnet file
// written by music_analyzer/model/export.py.
#pragma once

#include <string>
#include <vector>

namespace lj::music::detail {

class MusicNet {
public:
    // Output layout, in the order of model.py HEADS.
    enum Out : int {
        kKick = 0, kSnare, kHat, kBeat, kDownbeat,
        kStemNow = 5,      // 4 values: drums, bass, vocals, other
        kFuture = 9,       // 15 values: drums, bass, mix x horizons 0.5, 1, 2, 4, 8 s
        kBassPc = 24,      // 13 logits
        kLeadPc = 37,      // 13 logits
        kSection = 50,     // 6 logits: silence, intro, build, drop, break, outro
        kDrop = 56,        // drop-start logit
        kTimeToDrop = 57,  // seconds to the next drop / 32
        kHype = 58,        // listener excitement 0..1.5
        kKey = 59,         // 24 logits: tonic * 2 + minor
        kNumOut = 83
    };

    // expect_out: the output count the caller needs (kNumOut for the multi-task model,
    // 2 for the beat model: beat, downbeat logits).
    bool load(const std::string& path, std::string& error, int expect_out = kNumOut);
    int num_outputs() const { return n_out_; }
    // Frames the model's beat labels were shifted earlier in training (0 = none): the
    // beat output at frame t is about a beat starting at frame t + label_shift.
    int label_shift() const { return label_shift_; }
    bool loaded() const { return loaded_; }

    // Prepare the mel filterbank for this analysis FFT (power spectrum with n_fft/2+1 bins).
    void configure(double sample_rate, int n_fft, double hop_seconds);
    void reset();

    // One frame: `power` is the 2048-point power spectrum the analyzer already computed
    // (amplitude-normalised the same way as music_analyzer/model/features.py).
    // Returns the raw outputs (logits / regressions), kNumOut values.
    const float* step(const float* power);

    // The gain-normalised log-mel frame the last step() fed to the network (n_mel values).
    const float* features() const { return last_x_; }

private:
    bool loaded_ = false;
    int n_mel_ = 64, channels_ = 96, hidden_ = 128, n_out_ = kNumOut, layers_ = 1, label_shift_ = 0;
    float gain_tau_ = 4.f, silent_mean_ = -17.f, gain_init_ = -8.f, fmin_ = 30.f, fmax_ = 16000.f;

    std::vector<float> fb_;      // n_mel x n_bins
    std::vector<int> fb_lo_, fb_hi_;  // non-zero bin range per band
    int n_bins_ = 0;
    float gain_coef_ = 0.f;
    float gain_ = -8.f;
    bool gain_started_ = false;

    // Weights (PyTorch layouts).
    std::vector<float> c1w_, c1b_, c2w_, c2b_;  // conv: [out][in][k]
    std::vector<float> wih_, whh_, bih_, bhh_;  // GRU: [3H][in], gates r, z, n
    std::vector<float> wih2_, whh2_, bih2_, bhh2_, h2_;  // optional second GRU layer
    std::vector<float> ow_, ob_;
    int k1_ = 5, k2_ = 3, d2_ = 2;

    // State.
    std::vector<float> x_hist_;   // last k1 input frames, n_mel each (ring)
    std::vector<float> y1_hist_;  // last (k2-1)*d2+1 conv1 outputs (ring)
    int x_pos_ = 0, y1_pos_ = 0;
    std::vector<float> h_, gi_, gh_, y2_, out_, mel_;
    const float* last_x_ = nullptr;
};

}  // namespace lj::music::detail
