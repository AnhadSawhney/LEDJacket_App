// Baseline real-time analyzer: docs/04 layers L1 (DSP features), L2 (rhythm) and a
// first, experimental pass at L4 (energy, tension, release).
//
// Per hop (about 10 ms) it runs three FFTs over the most recent audio:
//   1024 samples  - onset detection in the mid and high bands (time precision)
//   2048 samples  - bands, display spectrum, spectral shape, kick onsets
//   4096 samples  - chroma (frequency precision for pitch classes)

#include "ledjacket/music/analyzer.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <complex>
#include <vector>

#include "bar_tracker.h"
#include "beat_agents.h"
#include "grid_lock.h"
#include "beat_tracker.h"
#include "dsp_util.h"
#include "fft.h"
#include "music_net.h"
#include "slow_net.h"
#include "tension.h"

namespace lj::music {

using namespace detail;

namespace {

constexpr int kRingSize = 4096;  // power of two, at least the largest FFT
constexpr int kFftShort = 1024;
constexpr int kFftMid = 2048;
constexpr int kFftLong = 4096;

constexpr std::array<float, kNumBands + 1> kBandEdgesHz = {20, 60, 250, 500, 2000, 4000, 6000, 20000};

// Krumhansl-Kessler key profiles, C = 0.
constexpr std::array<float, 12> kMajorProfile = {6.35f, 2.23f, 3.48f, 2.33f, 4.38f, 4.09f,
                                                 2.52f, 5.19f, 2.39f, 3.66f, 2.29f, 2.88f};
constexpr std::array<float, 12> kMinorProfile = {6.33f, 2.68f, 3.52f, 5.38f, 2.60f, 3.53f,
                                                 2.54f, 4.75f, 3.98f, 2.69f, 3.34f, 3.17f};

std::vector<float> hann(int n) {
    std::vector<float> w(n);
    for (int i = 0; i < n; ++i) w[i] = 0.5f - 0.5f * std::cos(2.0f * 3.14159265358979f * i / n);
    return w;
}

float pearson(const std::array<float, 12>& a, const std::array<float, 12>& b, int rot) {
    float ma = 0, mb = 0;
    for (int i = 0; i < 12; ++i) {
        ma += a[i];
        mb += b[i];
    }
    ma /= 12;
    mb /= 12;
    float num = 0, da = 0, db = 0;
    for (int i = 0; i < 12; ++i) {
        float x = a[(i + rot) % 12] - ma;  // chroma rotated so the candidate root is at 0
        float y = b[i] - mb;
        num += x * y;
        da += x * x;
        db += y * y;
    }
    return num / std::sqrt(da * db + 1e-12f);
}

// One FFT size with its window, scratch buffers and amplitude normalisation.
struct SpectrumFrame {
    RealFFT fft;
    std::vector<float> window;
    std::vector<float> input;
    std::vector<std::complex<float>> bins;
    std::vector<float> power;  // amplitude-normalised: a full-scale sine reads about 1.0
    float scale = 1.f;

    explicit SpectrumFrame(int n) : fft(n), window(hann(n)), input(n), bins(n / 2 + 1), power(n / 2 + 1) {
        float sum = 0;
        for (float w : window) sum += w;
        scale = 2.f / sum;
    }
    int n() const { return fft.size(); }
    void compute(const std::vector<float>& ring, size_t write_pos) {
        const int N = n();
        const size_t mask = ring.size() - 1;
        for (int i = 0; i < N; ++i) input[i] = ring[(write_pos - N + i) & mask] * window[i];
        fft.forward(input.data(), bins.data());
        for (size_t k = 0; k < bins.size(); ++k) {
            float re = bins[k].real() * scale, im = bins[k].imag() * scale;
            power[k] = re * re + im * im;
        }
    }
};

// Spectral flux over a bin range, with a +-1 bin maximum filter on the reference frame
// (reduces false onsets from vibrato and slides, as in SuperFlux).
float band_flux(const std::vector<float>& cur, const std::vector<float>& ref, int k0, int k1) {
    float s = 0.f;
    const int last = static_cast<int>(cur.size()) - 1;
    for (int k = k0; k <= k1; ++k) {
        float r = ref[k];
        if (k > 0) r = std::max(r, ref[k - 1]);
        if (k < last) r = std::max(r, ref[k + 1]);
        float d = cur[k] - r;
        if (d > 0) s += d;
    }
    return s / std::max(1, k1 - k0 + 1);
}

}  // namespace

struct Analyzer::Impl {
    AnalyzerConfig cfg;
    detail::MusicNet net;
    detail::MusicNet beat_net;  // optional dedicated beat model (beat, downbeat)
    detail::BarTracker bar;
    detail::GridLock grid;
    detail::BeatAgents agents;
    int agent_bib = 0;
    uint64_t grid_beats = 0, grid_bars = 0;
    double beat_act_offset = 0.0;  // the beat model's label shift, in seconds
    double sr = 48000;
    int hop = 480;
    float dt = 0.01f;

    // Input.
    std::vector<float> ring = std::vector<float>(kRingSize, 0.f);
    size_t write_pos = 0;
    int hop_fill = 0;
    uint64_t total_frames = 0;

    // Per-hop accumulators.
    double acc_mono2 = 0, acc_mid2 = 0, acc_side2 = 0, acc_k2 = 0;
    float acc_peak = 0;
    int acc_channels = 1;
    Biquad k_shelf[2], k_hp[2];
    History<float> k_ms{40};  // 400 ms of K-weighted mean squares
    int present_hold = 0;

    // Spectra.
    SpectrumFrame f_short{kFftShort}, f_mid{kFftMid}, f_long{kFftLong};
    std::vector<float> logmag_short, logmag_mid;
    History<std::vector<float>> prev_short{3}, prev_mid{3};

    // Bin ranges (FFT bin indices, inclusive).
    std::array<int, kNumBands> band_k0{}, band_k1{};
    std::array<float, kSpectrumBins> disp_lo{}, disp_hi{};  // fractional bins in f_mid
    int full_k0 = 1, full_k1 = 1, snare_k0 = 1, snare_k1 = 1, hat_k0 = 1, hat_k1 = 1;
    int kick_k0 = 1, kick_k1 = 1;
    std::vector<int> chroma_pc;    // per f_long bin, -1 if not used
    std::vector<int> bass_pc;      // per f_long bin, -1 if not used
    float spec_ref_db = -20.f;

    // Onsets.
    OnsetPicker pick_full, pick_kick, pick_snare, pick_hat;
    History<uint8_t> onset_hist{200};
    int onset_count_2s = 0;

    // Normalisers.
    std::array<SongNormalizer, kNumBands> norm_band;
    SongNormalizer norm_loud, norm_centroid;

    // Harmony.
    std::array<float, 12> chroma_slow{};
    History<std::array<float, 12>> chroma_hist{24}, bass_hist{24};
    int key_countdown = 0;

    // Rhythm. In dance music the kick marks the beat, so it dominates the beat envelope.
    SlowNet slow;
    double last_slow_drop = -1e9, last_slow_entry = -1e9, slow_beat_start = 0;
    SlowNet tension_net;
    Countdown cd_drop, cd_rel;
    int tn_beat = 0, tn_last_drop = -100, tn_last_rel = -100;
    double tn_beat_start = 0;
    // Where the last processed beat sits in its 32-beat phrase, as probabilities.
    std::array<float, 32> phrase_p{};
    int tracker_bib = 0;   // the beat tracker's own beat of the bar: what the nets were trained on
    int bib_shift = 0;     // learned correction to it
    int phrase_bar = -1;   // learned bar of the phrase of the beat now playing, -1 = unknown
    BeatTracker beat;
    float beat_odf_full = 0.5f, beat_odf_kick = 1.0f;
    uint64_t phrase_anchor_bar = 0;

    // Structure.
    History<float> centroid_10hz{60}, loud_10hz{60};
    int ten_hz_countdown = 0;
    History<std::array<float, kNumBands>> band_hist{200};
    float lows_fast = 0, lows_slow = 0, highs_slow = 0;
    float rate_fast = 0, rate_slow = 0;
    float energy = 0, tension = 0, release = 0;
    int release_cooldown = 0;
    float beat_pulse = 0;

    MusicState st;

    explicit Impl(const AnalyzerConfig& c) : cfg(c) {
        sr = c.sample_rate > 0 ? c.sample_rate : 48000.0;
        hop = c.hop_size > 0 ? c.hop_size : static_cast<int>(std::lround(sr * 0.01));
        dt = static_cast<float>(hop / sr);
        setup();
        reset();
    }

    int bin_of(double hz, int n) const {
        return std::clamp(static_cast<int>(std::lround(hz * n / sr)), 1, n / 2);
    }

    void setup() {
        make_k_weighting(sr, k_shelf[0], k_hp[0]);
        k_shelf[1] = k_shelf[0];
        k_hp[1] = k_hp[0];

        for (int b = 0; b < kNumBands; ++b) {
            band_k0[b] = bin_of(kBandEdgesHz[b], kFftMid);
            band_k1[b] = std::max(band_k0[b], bin_of(kBandEdgesHz[b + 1], kFftMid) - 1);
        }
        const double f_lo = 30.0, f_hi = 16000.0;
        for (int j = 0; j < kSpectrumBins; ++j) {
            double a = f_lo * std::pow(f_hi / f_lo, double(j) / kSpectrumBins);
            double b = f_lo * std::pow(f_hi / f_lo, double(j + 1) / kSpectrumBins);
            disp_lo[j] = static_cast<float>(a * kFftMid / sr);
            disp_hi[j] = static_cast<float>(b * kFftMid / sr);
        }
        full_k0 = bin_of(30, kFftShort);
        full_k1 = bin_of(16000, kFftShort);
        snare_k0 = bin_of(1200, kFftShort);
        snare_k1 = bin_of(5000, kFftShort);
        hat_k0 = bin_of(7000, kFftShort);
        hat_k1 = bin_of(16000, kFftShort);
        kick_k0 = bin_of(40, kFftMid);
        kick_k1 = bin_of(140, kFftMid);

        chroma_pc.assign(kFftLong / 2 + 1, -1);
        bass_pc.assign(kFftLong / 2 + 1, -1);
        for (int k = 1; k <= kFftLong / 2; ++k) {
            double f = k * sr / kFftLong;
            int midi = static_cast<int>(std::lround(12.0 * std::log2(f / 440.0) + 69.0));
            int pc = ((midi % 12) + 12) % 12;
            if (f >= 80 && f <= 5000) chroma_pc[k] = pc;
            if (f >= 40 && f <= 250) bass_pc[k] = pc;
        }

        logmag_short.assign(kFftShort / 2 + 1, 0.f);
        logmag_mid.assign(kFftMid / 2 + 1, 0.f);

        pick_full.init(dt, 0.05f, 0.5f, 1.3f, 0.10f);
        pick_kick.init(dt, 0.12f, 0.5f, 1.3f, 0.18f);
        pick_snare.init(dt, 0.09f, 0.5f, 1.3f, 0.15f);
        pick_hat.init(dt, 0.05f, 0.5f, 1.3f, 0.12f);

        for (auto& n : norm_band) n.init(-100.f, 10.f, dt, 30.f, 12.f);
        norm_loud.init(-80.f, 10.f, dt, 30.f, 10.f);
        norm_centroid.init(5.f, 14.5f, dt, 30.f, 1.0f);  // log2 Hz

        beat.init(1.0 / dt);
        beat.set_lead(cfg.beat_lead_s);
        bar.init(1.0 / dt, 60.0, 200.0, cfg.bar_tempo_lambda);
        init_grid();
        bar.set_lead(cfg.nn_beat_lead_s);
    }

    void reset() {
        if (net.loaded()) net.reset();
        if (beat_net.loaded()) beat_net.reset();
        if (slow.loaded()) slow.reset();
        if (tension_net.loaded()) tension_net.reset();
        cd_drop.reset();
        cd_rel.reset();
        tn_beat = 0;
        tn_last_drop = tn_last_rel = -100;
        tn_beat_start = 0;
        st.anticipation = {};
        phrase_p.fill(1.f / 32);
        tracker_bib = bib_shift = 0;
        phrase_bar = -1;
        last_slow_drop = last_slow_entry = -1e9;
        slow_beat_start = 0;
        st.neural = MusicState::Neural{};
        nn_trig = {};
        kick_slot = {};
        kick_last_bar_slot = -1;
        key_acc = {};
        std::fill(ring.begin(), ring.end(), 0.f);
        write_pos = 0;
        hop_fill = 0;
        total_frames = 0;
        clear_accumulators();
        for (int c = 0; c < 2; ++c) {
            k_shelf[c].reset();
            k_hp[c].reset();
        }
        k_ms.clear();
        present_hold = 0;
        prev_short.clear();
        prev_mid.clear();
        for (int i = 0; i < 3; ++i) {
            prev_short.push(std::vector<float>(kFftShort / 2 + 1, 0.f));
            prev_mid.push(std::vector<float>(kFftMid / 2 + 1, 0.f));
        }
        spec_ref_db = -20.f;
        pick_full.reset();
        pick_kick.reset();
        pick_snare.reset();
        pick_hat.reset();
        onset_hist.clear();
        onset_count_2s = 0;
        for (auto& n : norm_band) n.reset();
        norm_loud.reset();
        norm_centroid.reset();
        chroma_slow.fill(0.f);
        chroma_hist.clear();
        bass_hist.clear();
        key_countdown = 0;
        beat.reset();
        bar.reset();
        grid.reset();
        agents.reset();
        grid_beats = grid_bars = 0;
        phrase_anchor_bar = 0;
        centroid_10hz.clear();
        loud_10hz.clear();
        ten_hz_countdown = 0;
        band_hist.clear();
        lows_fast = lows_slow = highs_slow = 0;
        rate_fast = rate_slow = 0;
        energy = tension = release = 0;
        release_cooldown = 0;
        beat_pulse = 0;
        st = MusicState{};
        st.hop_seconds = dt;
    }

    void clear_accumulators() {
        acc_mono2 = acc_mid2 = acc_side2 = acc_k2 = 0;
        acc_peak = 0;
    }

    void process(const float* in, size_t frames, int channels, const HopCallback& cb) {
        if (channels < 1) return;
        const size_t mask = ring.size() - 1;
        acc_channels = channels >= 2 ? 2 : 1;
        for (size_t f = 0; f < frames; ++f) {
            float l = in[f * channels];
            float r = channels >= 2 ? in[f * channels + 1] : l;
            float m = 0.5f * (l + r);
            float s = 0.5f * (l - r);
            ring[write_pos] = m;
            write_pos = (write_pos + 1) & mask;
            acc_mono2 += double(m) * m;
            acc_mid2 += double(m) * m;
            acc_side2 += double(s) * s;
            acc_peak = std::max(acc_peak, std::max(std::abs(l), std::abs(r)));
            double kl = k_hp[0].process(k_shelf[0].process(l));
            acc_k2 += kl * kl;
            if (channels >= 2) {
                double kr = k_hp[1].process(k_shelf[1].process(r));
                acc_k2 += kr * kr;
            }
            ++total_frames;
            if (++hop_fill >= hop) {
                analyze_hop();
                if (cb) cb(st);
                hop_fill = 0;
                clear_accumulators();
            }
        }
    }

    // ---------------------------------------------------------------------------------

    void analyze_hop() {
        st.version = kMusicStateVersion;
        st.hop_index++;
        st.time = total_frames / sr;
        st.hop_seconds = dt;

        // ---- Levels ----
        st.rms = static_cast<float>(std::sqrt(acc_mono2 / hop));
        st.peak = acc_peak;
        st.stereo_width = static_cast<float>(acc_side2 / (acc_mid2 + acc_side2 + 1e-12));
        k_ms.push(static_cast<float>(acc_k2 / hop));
        double ms = 0;
        for (size_t i = 0; i < k_ms.size(); ++i) ms += k_ms.at(i);
        ms /= std::max<size_t>(1, k_ms.size());
        st.loudness_lufs = static_cast<float>(std::max(-120.0, -0.691 + 10.0 * std::log10(ms + 1e-14)));
        if (st.loudness_lufs > -60.f) {
            present_hold = static_cast<int>(0.5f / dt);
        } else if (present_hold > 0) {
            --present_hold;
        }
        const bool present = present_hold > 0;
        st.signal_present = present;
        st.loudness_norm = norm_loud.process(st.loudness_lufs, present);

        // ---- Spectra ----
        f_short.compute(ring, write_pos);
        f_mid.compute(ring, write_pos);
        f_long.compute(ring, write_pos);

        if (net.loaded()) neural();
        spectral_features(present);
        onsets(present);
        harmony(present);
        rhythm(present);
        if (net.loaded() && slow.loaded()) slow_structure();
        if (net.loaded() && tension_net.loaded()) anticipation();
        bars();
        structure(present);
    }

    // Rising-edge trigger on a model probability: fires on the hop it crosses the
    // threshold, re-arms below 60 % of it, and holds off for min_gap seconds.
    struct NeuralTrigger {
        bool armed = true;
        int since = 1 << 20;
        float env = 0.f;
    };
    std::array<NeuralTrigger, 3> nn_trig{};
    std::array<float, 24> key_acc{};
    void neural_trigger(NeuralTrigger& t, OnsetChannel& ch, float p, float min_gap, float thr_scale = 1.f) {
        const float thr = cfg.nn_onset_threshold * thr_scale;
        ++t.since;
        bool fire = t.armed && p >= thr && t.since * dt >= min_gap;
        if (fire) {
            t.armed = false;
            t.since = 0;
        } else if (p < 0.6f * thr) {
            t.armed = true;
        }
        t.env *= std::exp(-static_cast<float>(dt) / 0.12f);
        if (fire) t.env = 1.f;
        ch.odf = p;
        ch.strength = p;
        ch.envelope = t.env;
        if (ch.fired) --ch.count;  // replace the DSP decision
        ch.fired = fire;
        if (fire) ++ch.count;
    }

    // Kicks gated by the beat grid. With the grid locked, the position in the bar is known
    // to a 16th note. Each of the 16 slots keeps a running rate of kicks seen there, so a
    // repeating pattern (four-on-the-floor, a DnB two-step) is learned within a few bars.
    // The kick threshold is lowered in slots where kicks keep landing and raised off the
    // 16th grid and in slots that never have one.
    std::array<float, 16> kick_slot{};
    int kick_last_bar_slot = -1;
    double grid_pos16() const {
        // Position in 16ths within the bar at this hop, from last hop's grid.
        if (!(st.beat_period_s > 0) || st.beat_confidence < 0.3f) return -1;
        double ph = st.beat_phase + dt / st.beat_period_s;
        return std::fmod((st.beat_in_bar + ph) * 4.0, 16.0);
    }
    float kick_gate() {
        if (!cfg.kick_grid_gate) return 1.f;
        const double pos = grid_pos16();
        if (pos < 0) return 1.f;
        const int slot = static_cast<int>(std::lround(pos)) % 16;
        // Once per slot: decay the slot's rate as we pass it (it is raised again on a kick).
        if (slot != kick_last_bar_slot) {
            kick_last_bar_slot = slot;
            kick_slot[slot] *= 0.85f;
        }
        const double off = std::abs(pos - std::round(pos));  // 0 .. 0.5 of a 16th
        const float offgrid = static_cast<float>(std::clamp((off - 0.2) / 0.2, 0.0, 1.0));
        const float rate = std::clamp(kick_slot[slot] / 0.6f, 0.f, 1.f);  // ~1 after several bars of kicks
        return std::clamp(1.f + cfg.kick_offgrid_raise * offgrid - cfg.kick_slot_lower * rate +
                              cfg.kick_empty_raise * (1.f - rate), 0.4f, 2.f);
    }
    void kick_learn() {
        const double pos = grid_pos16();
        if (pos < 0) return;
        kick_slot[static_cast<int>(std::lround(pos)) % 16] += 0.15f;
    }

    // Level in dB of the 2048 samples the current mel frame covers (build_dataset.frame_energy_db).
    float frame_level_db() const {
        const size_t mask = ring.size() - 1;
        double ms = 0;
        for (int i = 0; i < kFftMid; ++i) {
            float v = ring[(write_pos - kFftMid + i) & mask];
            ms += double(v) * v;
        }
        return static_cast<float>(10.0 * std::log10(ms / kFftMid + 1e-10));
    }

    // Follow the place in the phrase: move one beat on, allow a small chance of a jump, weigh by the net's opinion.
    void track_phrase(const float* o) {
        auto& s = st.anticipation;
        auto log_softmax = [](const float* x, int n, float* y) {
            float m = *std::max_element(x, x + n), z = 0.f;
            for (int i = 0; i < n; ++i) z += std::exp(x[i] - m);
            for (int i = 0; i < n; ++i) y[i] = x[i] - m - std::log(z);
        };
        float bar8[8], beat4[4];
        log_softmax(o, 8, bar8);
        log_softmax(o + 8, 4, beat4);
        constexpr float kStay = 0.98f;
        std::array<float, 32> q{};
        float sum = 0.f;
        for (int i = 0; i < 32; ++i) {
            q[i] = (phrase_p[(i + 31) % 32] * kStay + (1.f - kStay) / 32) * std::exp(0.5f * (bar8[i / 4] + beat4[i % 4]));
            sum += q[i];
        }
        int best = 0;
        for (int i = 0; i < 32; ++i) {
            phrase_p[i] = sum > 0.f ? q[i] / sum : 1.f / 32;
            if (phrase_p[i] > phrase_p[best]) best = i;
        }
        s.phrase_active = true;
        s.phrase_beat = best;
        s.phrase_confidence = phrase_p[best];
        s.build_progress = 1.f / (1.f + std::exp(-o[12]));
        s.gap = 1.f / (1.f + std::exp(-o[13]));
        const int next = (best + 1) % 32;  // the beat that starts now
        if (s.phrase_confidence > 0.6f) {
            bib_shift = (next % 4 - tracker_bib + 8) % 4;
            phrase_bar = next / 4;
        } else if (phrase_bar >= 0 && (tracker_bib + bib_shift) % 4 == 0) {
            phrase_bar = (phrase_bar + 1) % 8;
        }
    }

    // Bar and phrase counters, after the nets have had their say on this beat.
    void bars() {
        st.beat_in_bar = (tracker_bib + bib_shift) % 4;
        if (st.anticipation.phrase_active) st.downbeat_fired = st.beat_fired && st.beat_in_bar == 0;
        if (st.downbeat_fired) ++grid_bars;
        st.bar_count = grid_bars;
        st.bar_phase = (st.beat_in_bar + st.beat_phase) / 4.f;
        st.bar_in_phrase = phrase_bar >= 0 ? phrase_bar : static_cast<int>((st.bar_count - phrase_anchor_bar) % 8);
        st.phrase_phase = (st.bar_in_phrase + st.bar_phase) / 8.f;
    }

    // Tension-and-release net: one step per beat, then the countdown trackers.
    void anticipation() {
        auto& s = st.anticipation;
        s.active = true;
        s.updated = s.drop_fired = s.release_fired = false;
        if (st.beat_fired && tension_net.beat(tracker_bib)) {
            const float* o = tension_net.outputs();
            const int nc = cd_drop.classes();
            auto sig = [](float x) { return 1.f / (1.f + std::exp(-x)); };
            auto now = [&](const float* l) {  // the most likely class is "this beat"
                for (int c = 1; c < nc; ++c)
                    if (l[c] > l[0]) return false;
                return true;
            };
            const float* ld = o + 9;
            const float* lr = o + 9 + nc;
            s.updated = true;
            s.beat_time = tn_beat_start;
            s.drop = sig(o[6]);
            s.release = sig(o[7]);
            s.build = sig(o[8]);
            s.beats_to_drop = cd_drop.step(ld);
            s.drop_confidence = cd_drop.confidence();
            s.beats_to_release = cd_rel.step(lr);
            s.release_confidence = cd_rel.confidence();
            s.tension = cd_drop.closeness(64);
            if (s.drop >= tension_net.drop_threshold() && now(ld) && tn_beat - tn_last_drop >= 4) {
                s.drop_fired = true;
                tn_last_drop = tn_beat;
            }
            if (s.release >= tension_net.release_threshold() && now(lr) && tn_beat - tn_last_rel >= 4) {
                s.release_fired = true;
                tn_last_rel = tn_beat;
            }
            if (tension_net.aux_offset() >= 0) track_phrase(o + tension_net.aux_offset());
            ++tn_beat;
        }
        if (st.beat_fired) tn_beat_start = st.time;
        tension_net.frame(net.features(), frame_level_db());
    }

    // Slow structure net: one step per beat on the fast net's mel frames.
    void slow_structure() {
        auto& s = st.structure;
        s.active = true;
        s.updated = s.drop_fired = s.entry_fired = false;
        if (st.beat_fired && slow.beat(tracker_bib)) {
            const float* o = slow.outputs();
            auto sig = [](float x) { return 1.f / (1.f + std::exp(-x)); };
            s.updated = true;
            s.beat_time = slow_beat_start;
            float mx = o[0], sum = 0;
            for (int i = 1; i < 6; ++i) mx = std::max(mx, o[i]);
            for (int i = 0; i < 6; ++i) sum += s.section_prob[i] = std::exp(o[i] - mx);
            s.section = 0;
            for (int i = 0; i < 6; ++i) {
                s.section_prob[i] /= sum;
                if (s.section_prob[i] > s.section_prob[s.section]) s.section = i;
            }
            s.drop = sig(o[SlowNet::kDrop]);
            s.entry = sig(o[SlowNet::kEntry]);
            s.bars_to_drop = 16.f * sig(o[SlowNet::kBarsToDrop]);
            s.hype = sig(o[SlowNet::kHype]);
            if (s.drop >= slow.drop_threshold() && st.time - last_slow_drop > 8.0) {
                s.drop_fired = true;
                last_slow_drop = st.time;
            }
            if (s.entry >= cfg.entry_threshold && st.time - last_slow_entry > 8.0) {
                s.entry_fired = true;
                last_slow_entry = st.time;
            }
        }
        if (st.beat_fired) slow_beat_start = st.time;
        // Level of the 2048 samples this frame covers (build_dataset.frame_energy_db).
        const size_t mask = ring.size() - 1;
        double ms = 0;
        for (int i = 0; i < kFftMid; ++i) {
            float v = ring[(write_pos - kFftMid + i) & mask];
            ms += double(v) * v;
        }
        slow.frame(net.features(), static_cast<float>(10.0 * std::log10(ms / kFftMid + 1e-10)));
    }

    void neural() {
        const float* o = net.step(f_mid.power.data());
        auto sig = [](float x) { return 1.f / (1.f + std::exp(-x)); };
        auto& n = st.neural;
        n.active = true;
        n.kick = sig(o[detail::MusicNet::kKick]);
        n.snare = sig(o[detail::MusicNet::kSnare]);
        n.hat = sig(o[detail::MusicNet::kHat]);
        n.beat = sig(o[detail::MusicNet::kBeat]);
        n.downbeat = sig(o[detail::MusicNet::kDownbeat]);
        if (beat_net.loaded()) {
            const float* b = beat_net.step(f_mid.power.data());
            n.beat = sig(b[0]);
            n.downbeat = sig(b[1]);
        }
        for (int i = 0; i < 4; ++i) {
            n.stem[i] = o[detail::MusicNet::kStemNow + i];
            n.stem_level[i] = clamp01((n.stem[i] + 3.f) / 3.5f);  // -30 dB .. +5 dB
        }
        for (int s = 0; s < 3; ++s)
            for (int h = 0; h < 5; ++h) n.future[s][h] = o[detail::MusicNet::kFuture + s * 5 + h];
        auto pc = [&](int base, int& out, float& conf) {
            float mx = o[base];
            for (int i = 1; i < 13; ++i) mx = std::max(mx, o[base + i]);
            float sum = 0;
            int best = 0;
            for (int i = 0; i < 13; ++i) {
                sum += std::exp(o[base + i] - mx);
                if (o[base + i] > o[base + best]) best = i;
            }
            conf = 1.f / sum;  // softmax probability of the best class
            out = best == 12 ? -1 : best;
        };
        pc(detail::MusicNet::kBassPc, n.bass_pc, n.bass_conf);
        pc(detail::MusicNet::kLeadPc, n.lead_pc, n.lead_conf);
        {
            const float* l = o + detail::MusicNet::kSection;
            float mx = *std::max_element(l, l + 6), sum = 0;
            for (int i = 0; i < 6; ++i) sum += n.section_prob[i] = std::exp(l[i] - mx);
            for (int i = 0; i < 6; ++i) n.section_prob[i] /= sum;
            n.section = static_cast<int>(std::max_element(l, l + 6) - l);
        }
        n.drop = sig(o[detail::MusicNet::kDrop]);
        n.time_to_drop = std::clamp(o[detail::MusicNet::kTimeToDrop], 0.f, 1.f) * 32.f;
        n.hype = std::max(0.f, o[detail::MusicNet::kHype]);
        {
            const float* l = o + detail::MusicNet::kKey;
            int best = static_cast<int>(std::max_element(l, l + 24) - l);
            float sum = 0;
            for (int i = 0; i < 24; ++i) sum += std::exp(l[i] - l[best]);
            n.key_root = best / 2;
            n.key_minor = best % 2 == 1;
            n.key_conf = 1.f / sum;
            // Song key: probabilities averaged over ~15 s.
            const float a = smoothing_coef(dt, 15.f);
            for (int i = 0; i < 24; ++i) key_acc[i] += a * (std::exp(l[i] - l[best]) / sum - key_acc[i]);
        }
    }

    void spectral_features(bool present) {
        const auto& p = f_mid.power;
        const double bin_hz = sr / kFftMid;

        for (int b = 0; b < kNumBands; ++b) {
            double s = 0;
            for (int k = band_k0[b]; k <= band_k1[b]; ++k) s += p[k];
            st.band_db[b] = static_cast<float>(10.0 * std::log10(s + 1e-12));
            st.band[b] = norm_band[b].process(st.band_db[b], present);
        }

        // Display spectrum: mean power over each log-spaced range, interpolated where the
        // range is narrower than one FFT bin.
        float max_db = -200.f;
        std::array<float, kSpectrumBins> db{};
        for (int j = 0; j < kSpectrumBins; ++j) {
            float lo = disp_lo[j], hi = disp_hi[j];
            double pw;
            if (hi - lo < 1.0f) {
                float c = 0.5f * (lo + hi);
                int k = static_cast<int>(c);
                float f = c - k;
                pw = p[k] * (1 - f) + p[std::min<int>(k + 1, int(p.size()) - 1)] * f;
            } else {
                int k0 = static_cast<int>(std::ceil(lo)), k1 = static_cast<int>(std::floor(hi));
                double s = 0;
                for (int k = k0; k <= k1; ++k) s += p[k];
                pw = s / std::max(1, k1 - k0 + 1);
            }
            db[j] = static_cast<float>(10.0 * std::log10(pw + 1e-14));
            max_db = std::max(max_db, db[j]);
        }
        if (present) {
            if (max_db > spec_ref_db) spec_ref_db += 0.5f * (max_db - spec_ref_db);
            else spec_ref_db += smoothing_coef(dt, 8.f) * (max_db - spec_ref_db);
        }
        for (int j = 0; j < kSpectrumBins; ++j)
            st.spectrum[j] = clamp01((db[j] - (spec_ref_db - 60.f)) / 60.f);

        // Spectral shape.
        double total = 0, weighted = 0, log_sum = 0;
        int n_flat = 0;
        double flat_sum = 0;
        const int k_lo = std::max(1, static_cast<int>(20 / bin_hz));
        const int k_hi = std::min<int>(static_cast<int>(p.size()) - 1, static_cast<int>(20000 / bin_hz));
        for (int k = k_lo; k <= k_hi; ++k) {
            total += p[k];
            weighted += p[k] * k * bin_hz;
            if (k * bin_hz >= 100 && k * bin_hz <= 16000) {
                log_sum += std::log(p[k] + 1e-14);
                flat_sum += p[k] + 1e-14;
                ++n_flat;
            }
        }
        st.centroid_hz = total > 1e-12 ? static_cast<float>(weighted / total) : 0.f;
        double acc = 0;
        st.rolloff_hz = 0;
        for (int k = k_lo; k <= k_hi; ++k) {
            acc += p[k];
            if (acc >= 0.85 * total) {
                st.rolloff_hz = static_cast<float>(k * bin_hz);
                break;
            }
        }
        st.flatness = n_flat > 0 ? static_cast<float>(std::exp(log_sum / n_flat) / (flat_sum / n_flat)) : 0.f;
        float lc = st.centroid_hz > 1 ? std::log2(st.centroid_hz) : 5.f;
        st.brightness = norm_centroid.process(lc, present && total > 1e-10);
    }

    void onsets(bool present) {
        for (size_t k = 0; k < logmag_short.size(); ++k)
            logmag_short[k] = std::log1p(1000.f * std::sqrt(f_short.power[k]));
        for (size_t k = 0; k < logmag_mid.size(); ++k)
            logmag_mid[k] = std::log1p(1000.f * std::sqrt(f_mid.power[k]));

        const auto& ref_s = prev_short.ref(1);  // two hops back
        const auto& ref_m = prev_mid.ref(1);
        float full = band_flux(logmag_short, ref_s, full_k0, full_k1);
        float snare = band_flux(logmag_short, ref_s, snare_k0, snare_k1);
        float hat = band_flux(logmag_short, ref_s, hat_k0, hat_k1);
        float kick = band_flux(logmag_mid, ref_m, kick_k0, kick_k1);
        prev_short.push(logmag_short);
        prev_mid.push(logmag_mid);

        if (!present) full = snare = hat = kick = 0.f;

        auto run = [](OnsetPicker& pk, OnsetChannel& ch, float odf) {
            float strength = 0, normalized = 0;
            ch.odf = odf;
            ch.fired = pk.process(odf, strength, normalized);
            ch.strength = normalized;
            ch.envelope = pk.envelope();
            if (ch.fired) ++ch.count;
        };
        run(pick_full, st.onset, full);
        run(pick_kick, st.kick, kick);
        run(pick_snare, st.snare, snare);
        run(pick_hat, st.hat, hat);
        if (net.loaded() && cfg.neural_drums) {
            neural_trigger(nn_trig[0], st.kick, st.neural.kick, 0.06f, kick_gate());
            if (st.kick.fired) kick_learn();
            neural_trigger(nn_trig[1], st.snare, st.neural.snare, 0.06f);
            neural_trigger(nn_trig[2], st.hat, st.neural.hat, 0.04f);
        }

        uint8_t leaving = onset_hist.size() == onset_hist.capacity() ? onset_hist.at(onset_hist.capacity() - 1) : 0;
        onset_hist.push(st.onset.fired ? 1 : 0);
        onset_count_2s += (st.onset.fired ? 1 : 0) - leaving;
        st.onset_rate = onset_count_2s / 2.0f;
    }

    void harmony(bool present) {
        std::array<float, 12> c{}, bc{};
        const auto& p = f_long.power;
        for (size_t k = 1; k < p.size(); ++k) {
            if (chroma_pc[k] >= 0) c[chroma_pc[k]] += std::sqrt(p[k]);
            if (bass_pc[k] >= 0) bc[bass_pc[k]] += std::sqrt(p[k]);
        }
        float cmax = *std::max_element(c.begin(), c.end());
        float csum = 0, bsum = 0;
        for (int i = 0; i < 12; ++i) {
            st.chroma[i] = cmax > 1e-9f ? c[i] / cmax : 0.f;
            csum += c[i];
            bsum += bc[i];
        }
        std::array<float, 12> cn{}, bn{};
        for (int i = 0; i < 12; ++i) {
            cn[i] = csum > 1e-9f ? c[i] / csum : 0.f;
            bn[i] = bsum > 1e-9f ? bc[i] / bsum : 0.f;
        }
        chroma_hist.push(cn);
        bass_hist.push(bn);

        if (present) {
            float a = smoothing_coef(dt, 15.f);
            for (int i = 0; i < 12; ++i) chroma_slow[i] += a * (cn[i] - chroma_slow[i]);
        }
        if (--key_countdown <= 0) {
            key_countdown = static_cast<int>(0.5f / dt);
            float best = -2, second = -2;
            int best_root = -1;
            bool best_minor = false;
            for (int root = 0; root < 12; ++root) {
                for (int minor = 0; minor < 2; ++minor) {
                    float r = pearson(chroma_slow, minor ? kMinorProfile : kMajorProfile, root);
                    if (r > best) {
                        second = best;
                        best = r;
                        best_root = root;
                        best_minor = minor;
                    } else if (r > second) {
                        second = r;
                    }
                }
            }
            float sum = 0;
            for (float v : chroma_slow) sum += v;
            if (sum > 0.5f) {
                st.key_root = best_root;
                st.key_minor = best_minor;
                st.key_confidence = clamp01((best - second) * 6.f) * clamp01(best * 1.5f);
            }
        }
        if (st.neural.active && cfg.neural_key) {
            int b = static_cast<int>(std::max_element(key_acc.begin(), key_acc.end()) - key_acc.begin());
            float tot = 0;
            for (float v : key_acc) tot += v;
            if (tot > 0.3f) {
                st.key_root = b / 2;
                st.key_minor = b % 2 == 1;
                st.key_confidence = key_acc[b] / tot;
            }
        }
    }

    // Half the L1 distance between two distributions: 0 = same, 1 = disjoint.
    static float dist(const std::array<float, 12>& a, const std::array<float, 12>& b) {
        float s = 0;
        for (int i = 0; i < 12; ++i) s += std::abs(a[i] - b[i]);
        return 0.5f * s;
    }

    void init_grid() {
        detail::GridLockConfig g;
        g.lead_s = cfg.grid_lead_s;
        g.switch_margin = cfg.grid_switch_margin;
        g.act_offset_s = beat_act_offset;
        g.age_margin = cfg.grid_age_margin;
        g.healthy_margin = cfg.grid_healthy_margin;
        g.level_check = cfg.grid_level_check;
        g.level_margin = cfg.grid_level_margin;
        grid.init(1.0 / dt, g);
        detail::BeatAgentsConfig a;
        a.lead_s = cfg.agents_lead_s;
        // The activation peaks ~7 ms after the beat; a beat model trained with a label shift
        // peaks that much earlier (a few ms later than the shift itself).
        a.delay = beat_act_offset > 0 ? 0.004 - beat_act_offset : 0.007;
        agents.init(1.0 / dt, a);
    }

    void rhythm(bool present) {
        float odf = beat_odf_full * st.onset.strength + beat_odf_kick * st.kick.strength;
        if (st.neural.active) odf = cfg.nn_beat_weight * st.neural.beat + cfg.dsp_beat_weight * odf;
        float bass_change = 0, chroma_change = 0;
        if (bass_hist.size() > 20) {
            bass_change = dist(bass_hist.at(0), bass_hist.at(20));
            chroma_change = dist(chroma_hist.at(0), chroma_hist.at(20));
        }
        float evidence = 0.5f * st.kick.strength + bass_change + 0.5f * chroma_change;
        if (st.neural.active) evidence += cfg.nn_downbeat_weight * st.neural.downbeat;
        const bool use_bar = st.neural.active && cfg.neural_beats;
        const BeatOutput& b = use_bar ? bar.process(st.neural.beat, st.neural.downbeat, present)
                                      : beat.process(odf, present ? evidence : 0.f, present);

        st.bpm = b.bpm;
        st.tempo_confidence = b.tempo_confidence;
        st.beat_confidence = b.beat_confidence;
        st.beat_phase = b.phase;
        st.beat_in_bar = b.beat_in_bar;
        st.beat_fired = b.beat_fired;
        st.downbeat_fired = b.downbeat_fired;
        st.beat_period_s = static_cast<float>(b.period_hops * dt);
        st.next_beat_time = b.period_hops > 0 ? st.time + (1.0 - b.phase) * b.period_hops * dt : 0.0;
        if (st.neural.active && cfg.beat_agents) {
            const auto& g = agents.process(st.time, st.neural.beat, st.neural.kick, st.neural.downbeat);
            if (g.locked) {
                st.bpm = static_cast<float>(60.0 / g.period_s);
                st.beat_phase = g.phase;
                if (g.beat_fired) agent_bib = g.beat_in_bar;
                st.beat_in_bar = agent_bib;
                st.beat_fired = g.beat_fired;
                st.downbeat_fired = g.downbeat_fired;
                st.beat_period_s = static_cast<float>(g.period_s);
                st.next_beat_time = g.next_beat_time;
                st.beat_confidence = std::max(st.beat_confidence, g.confidence);
            } else {
                st.beat_fired = st.downbeat_fired = false;
            }
        } else if (use_bar && cfg.grid_lock) {
            const auto& g = grid.process(st.time, st.neural.beat, st.neural.downbeat, b.beat_fired, b.downbeat_fired);
            if (g.locked) {
                st.bpm = static_cast<float>(60.0 / g.period_s);
                st.beat_phase = g.phase;
                st.beat_in_bar = g.beat_in_bar;
                st.beat_fired = g.beat_fired;
                st.downbeat_fired = g.downbeat_fired;
                st.beat_period_s = static_cast<float>(g.period_s);
                st.next_beat_time = g.next_beat_time;
                st.beat_confidence = std::max(st.beat_confidence, g.confidence);
            }
        }
        if (st.beat_fired) ++grid_beats;
        st.beat_count = grid_beats;
        tracker_bib = st.beat_in_bar;

        beat_pulse *= std::exp(-dt / 0.15f);
        if (b.beat_fired) beat_pulse = 1.f;
        st.beat_pulse = beat_pulse;
    }

    void structure(bool present) {
        float lows = std::max(st.band[kSub], st.band[kBass]);
        float highs = (st.band[kHighMid] + st.band[kPresence] + st.band[kAir]) / 3.f;
        lows_fast += smoothing_coef(dt, 0.05f) * (lows - lows_fast);
        lows_slow += smoothing_coef(dt, 2.0f) * (lows - lows_slow);
        highs_slow += smoothing_coef(dt, 0.5f) * (highs - highs_slow);
        rate_fast += smoothing_coef(dt, 1.0f) * (st.onset_rate - rate_fast);
        rate_slow += smoothing_coef(dt, 8.0f) * (st.onset_rate - rate_slow);

        float target = 0.5f * st.loudness_norm + 0.3f * lows + 0.2f * clamp01(st.onset_rate / 8.f);
        if (!present) target = 0.f;
        energy += smoothing_coef(dt, 1.5f) * (target - energy);
        st.energy = energy;

        if (--ten_hz_countdown <= 0) {
            ten_hz_countdown = std::max(1, static_cast<int>(0.1f / dt));
            centroid_10hz.push(st.centroid_hz > 1 ? std::log2(st.centroid_hz) : 0.f);
            loud_10hz.push(st.loudness_lufs);
        }
        // Slopes over the last 4 s, per second.
        float centroid_slope = history_slope(centroid_10hz, 40) * 10.f;  // octaves / s
        float loud_slope = history_slope(loud_10hz, 40) * 10.f;          // dB / s

        st.cue_riser = present ? clamp01(centroid_slope / 0.25f) : 0.f;
        st.cue_crescendo = present ? clamp01(loud_slope / 1.5f) : 0.f;
        st.cue_bass_drop = present ? clamp01((highs_slow - 0.3f) * 2.f) * clamp01((0.35f - lows_slow) / 0.35f) : 0.f;
        st.cue_density = present ? clamp01((rate_fast - rate_slow) / 3.f) : 0.f;

        float drive = 0.35f * st.cue_riser + 0.25f * st.cue_crescendo + 0.30f * st.cue_bass_drop +
                      0.20f * st.cue_density;
        tension += dt * (0.12f * drive - 0.05f * tension);
        tension = clamp01(tension);

        st.release_fired = false;
        if (release_cooldown > 0) --release_cooldown;
        if (tension > 0.25f && lows_fast > 0.6f && lows_fast - lows_slow > 0.3f && release_cooldown == 0) {
            st.release_fired = true;
            release = std::max(release, tension);
            tension *= 0.2f;
            release_cooldown = static_cast<int>(4.f / dt);
            // A drop usually starts a phrase: align the phrase counter to this bar.
            phrase_anchor_bar = st.beat_in_bar <= 1 ? st.bar_count : st.bar_count + 1;
        }
        release *= std::exp(-dt / 2.0f);
        st.tension = tension;
        st.release = release;

        // Novelty: last second against the second before it.
        std::array<float, kNumBands> bv{};
        for (int b = 0; b < kNumBands; ++b) bv[b] = st.band[b];
        band_hist.push(bv);
        if (band_hist.size() >= 200) {
            std::array<float, kNumBands> a{}, c{};
            for (size_t i = 0; i < 100; ++i) {
                auto x = band_hist.at(i), y = band_hist.at(i + 100);
                for (int b = 0; b < kNumBands; ++b) {
                    a[b] += x[b];
                    c[b] += y[b];
                }
            }
            float d = 0;
            for (int b = 0; b < kNumBands; ++b) {
                float e = (a[b] - c[b]) / 100.f;
                d += e * e;
            }
            st.novelty = clamp01(std::sqrt(d / static_cast<float>(kNumBands)) * 3.f);
        }
    }
};

Analyzer::Analyzer(const AnalyzerConfig& config) : impl_(std::make_unique<Impl>(config)) {}
Analyzer::~Analyzer() = default;

void Analyzer::process(const float* interleaved, size_t frames, int channels, const HopCallback& on_hop) {
    impl_->process(interleaved, frames, channels, on_hop);
}
const MusicState& Analyzer::state() const { return impl_->st; }
void Analyzer::reset() { impl_->reset(); }
void Analyzer::nudge_tempo(double factor) {
    impl_->beat.nudge_tempo(factor);
    impl_->bar.nudge_tempo(factor);
    impl_->grid.nudge_tempo(factor);
    impl_->agents.nudge_tempo(factor);
}
double Analyzer::sample_rate() const { return impl_->sr; }
int Analyzer::hop_size() const { return impl_->hop; }
bool Analyzer::load_model(const std::string& path, std::string& error) {
    if (!impl_->net.load(path, error)) return false;
    impl_->net.configure(impl_->sr, kFftMid, impl_->dt);
    impl_->beat.set_lead(impl_->cfg.nn_beat_lead_s);
    return true;
}
bool Analyzer::load_beat_model(const std::string& path, std::string& error) {
    if (!impl_->beat_net.load(path, error, 2)) return false;
    impl_->beat_net.configure(impl_->sr, kFftMid, impl_->dt);
    // The model fires label_shift frames early; the bar tracker shows beats that much later.
    impl_->bar.set_lead(impl_->cfg.nn_beat_lead_s - impl_->beat_net.label_shift() * impl_->dt);
    impl_->beat_act_offset = impl_->beat_net.label_shift() * impl_->dt;
    impl_->init_grid();
    return true;
}
const float* Analyzer::structure_features() const {
    return impl_->slow.loaded() ? impl_->slow.features() : nullptr;
}
bool Analyzer::load_structure_model(const std::string& path, std::string& error) {
    if (!impl_->slow.load(path, error)) return false;
    if (impl_->slow.is_tension()) {
        error = "this is a tension model, not a structure model";
        impl_->slow = {};
        return false;
    }
    impl_->slow.reset();
    return true;
}
bool Analyzer::load_tension_model(const std::string& path, std::string& error) {
    auto& t = impl_->tension_net;
    if (!t.load(path, error)) return false;
    if (!t.is_tension()) {
        error = "not a tension model";
        t = {};
        return false;
    }
    impl_->cd_drop.configure(t.tt_edges(), t.prior_drop(), t.temper());
    impl_->cd_rel.configure(t.tt_edges(), t.prior_release(), t.temper());
    t.reset();
    return true;
}
const float* Analyzer::tension_features(int* n) const {
    if (n) *n = impl_->tension_net.loaded() ? impl_->tension_net.n_feat() : 0;
    return impl_->tension_net.loaded() ? impl_->tension_net.features() : nullptr;
}
const float* Analyzer::tension_outputs(int* n) const {
    if (n) *n = impl_->tension_net.loaded() ? impl_->tension_net.n_out() : 0;
    return impl_->tension_net.loaded() ? impl_->tension_net.outputs() : nullptr;
}

}  // namespace lj::music
