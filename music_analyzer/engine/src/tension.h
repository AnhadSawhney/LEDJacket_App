// Countdown tracker for the tension-and-release net (music_analyzer/model/tension_train.py).
//
// Each beat the net gives a probability for every beats-to-go class ("the next drop is 5
// to 8 beats away"). On its own that flickers. A countdown has simple physics: if the event
// is k beats away now, it is k-1 away on the next beat. This filter keeps a probability for
// every k in 0..kMax plus "nothing in sight", moves it one step down each beat and reweights
// it by what the net says. It must stay in step with music_analyzer/model/tension_decode.py.
#pragma once

#include <vector>

namespace lj::music::detail {

class Countdown {
public:
    static constexpr int kMax = 128;          // furthest event tracked, in beats
    static constexpr int kNone = kMax + 1;    // state index of "nothing in sight"
    static constexpr int kStates = kMax + 2;

    // `edges`: first beats-to-go value of each class (tension_data.TT_EDGES). `prior`: how
    // often the net saw each class in training; `temper` softens the division by it.
    void configure(const std::vector<int>& edges, const std::vector<float>& prior, float temper);
    void reset();

    // One beat: `logits` holds one value per class. Returns the most likely beats to go,
    // or -1 while nothing is in sight.
    int step(const float* logits);

    int beats_to_go() const { return best_ == kNone ? -1 : best_; }
    float confidence() const { return static_cast<float>(a_.empty() ? 0.0 : a_[best_]); }
    // 0..1: how close the event is, 1 at the event and 0 from `horizon` beats out.
    float closeness(int horizon) const;
    int classes() const { return static_cast<int>(inv_prior_.size()); }

private:
    std::vector<int> cls_;            // class of each state
    std::vector<double> inv_prior_;   // 1 / prior^temper per class
    std::vector<double> a_, n_, p_;
    int best_ = kNone;
};

}  // namespace lj::music::detail
