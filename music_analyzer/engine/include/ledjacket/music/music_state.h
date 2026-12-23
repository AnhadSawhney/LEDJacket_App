// MusicState: the one description of the music that everything downstream reads.
//
// See docs/04_music_analysis.md, section 4.1. This is the first, baseline version:
// levels, spectrum, bands, onsets, tempo and beat grid, key, and an experimental
// energy / tension / release estimate. Stems, melody and prediction come later and
// will be added as new fields (bump kVersion when the layout changes).
//
// Conventions:
//  * Every snapshot carries `time`, the audio-clock time in seconds it describes.
//  * Values named *_norm or in [0, 1] are normalised against this song's own recent
//    history (running percentiles), so 0 means "quiet for this music" and 1 "loud for
//    this music", whatever the playback volume.
//  * Flags named *_fired are true only in the one snapshot where the event happened.
//
// Plain data only: no pointers, no allocation. Safe to copy between threads and to
// write to disk as-is.
#pragma once

#include <array>
#include <cstdint>

namespace lj::music {

constexpr uint32_t kMusicStateVersion = 2;

// Log-spaced bands of the mix.
enum Band : int {
    kSub = 0,      //   20 -   60 Hz
    kBass,         //   60 -  250 Hz
    kLowMid,       //  250 -  500 Hz
    kMid,          //  500 - 2000 Hz
    kHighMid,      // 2000 - 4000 Hz
    kPresence,     // 4000 - 6000 Hz
    kAir,          // 6000 - 20000 Hz
    kNumBands
};

constexpr int kSpectrumBins = 64;  // log-spaced display spectrum, 30 Hz to 16 kHz
constexpr int kChromaBins = 12;    // pitch classes, C = 0

// One onset (transient) detector.
struct OnsetChannel {
    float odf = 0.f;        // raw onset detection function (spectral flux), >= 0
    float strength = 0.f;   // odf normalised to this song's recent peaks, 0..1
    float envelope = 0.f;   // 1 at each onset, decaying; convenient for visuals
    bool fired = false;     // an onset was detected in this hop
    uint32_t count = 0;     // onsets since reset
};

struct MusicState {
    uint32_t version = kMusicStateVersion;

    // ---- Clock -------------------------------------------------------------------
    uint64_t hop_index = 0;     // analysis hops since reset
    double time = 0.0;          // audio time (s) of the end of this hop
    float hop_seconds = 0.f;    // length of one hop (about 10 ms)
    bool signal_present = false;

    // ---- Levels ------------------------------------------------------------------
    float rms = 0.f;            // linear RMS of the mono mix over this hop
    float peak = 0.f;           // linear sample peak over this hop (both channels)
    float loudness_lufs = -120.f;  // momentary loudness (BS.1770 K-weighted, 400 ms)
    float loudness_norm = 0.f;  // loudness relative to this song, 0..1
    float stereo_width = 0.f;   // side energy / (mid + side) energy, 0 = mono

    // ---- Spectrum ----------------------------------------------------------------
    std::array<float, kSpectrumBins> spectrum{};    // 0..1 display spectrum
    std::array<float, kNumBands> band_db{};         // band energy, dB
    std::array<float, kNumBands> band{};            // band energy relative to song, 0..1
    float centroid_hz = 0.f;    // spectral centroid
    float rolloff_hz = 0.f;     // 85 % energy rolloff
    float flatness = 0.f;       // 0 = tonal, 1 = noise-like
    float brightness = 0.f;     // centroid relative to song, 0..1

    // ---- Onsets ------------------------------------------------------------------
    OnsetChannel onset;         // full-band transients
    OnsetChannel kick;          // low band (DSP guess, ML drum model later)
    OnsetChannel snare;         // mid band, snare / clap
    OnsetChannel hat;           // high band, hats / cymbals
    float onset_rate = 0.f;     // full-band onsets per second over the last 2 s

    // ---- Rhythm ------------------------------------------------------------------
    float bpm = 0.f;                // 0 until a tempo is found
    float tempo_confidence = 0.f;   // 0..1
    float beat_confidence = 0.f;    // 0..1, how well the beat grid fits the onsets
    float beat_phase = 0.f;         // 0..1, 0 = on the beat
    float bar_phase = 0.f;          // 0..1 over a 4-beat bar, 0 = downbeat
    float phrase_phase = 0.f;       // 0..1 over an 8-bar phrase (alignment is a guess)
    float beat_pulse = 0.f;         // 1 on each beat, decaying
    int beat_in_bar = 0;            // 0..3, 0 = downbeat
    int bar_in_phrase = 0;          // 0..7
    uint64_t beat_count = 0;
    uint64_t bar_count = 0;
    bool beat_fired = false;
    bool downbeat_fired = false;
    double next_beat_time = 0.0;    // predicted audio time of the next beat
    float beat_period_s = 0.f;

    // ---- Harmony -----------------------------------------------------------------
    std::array<float, kChromaBins> chroma{};  // pitch-class energy, max = 1
    int key_root = -1;              // 0..11 (C..B), -1 unknown
    bool key_minor = false;
    float key_confidence = 0.f;

    // ---- Structure (experimental first pass) -------------------------------------
    float energy = 0.f;         // slow overall intensity, 0..1
    float tension = 0.f;        // builds while "something is coming" cues persist, 0..1
    float release = 0.f;        // jumps to the accumulated tension on a drop, decays
    bool release_fired = false;
    float novelty = 0.f;        // how different the last second sounds from the one before, 0..1

    // Individual tension cues, 0..1, shown on the dashboard for tuning.
    float cue_riser = 0.f;      // spectral centroid climbing
    float cue_crescendo = 0.f;  // loudness climbing
    float cue_bass_drop = 0.f;  // bass removed while highs remain
    float cue_density = 0.f;    // onset rate climbing

    // ---- Learned model (only when a .ljnet model is loaded) ------------------------
    // Outputs of the small causal network trained in music_analyzer/model on stems,
    // beats and notes from offline teacher models. All probabilities are 0..1.
    struct Neural {
        bool active = false;
        float kick = 0.f, snare = 0.f, hat = 0.f;  // onset probability this hop
        float beat = 0.f, downbeat = 0.f;          // beat / downbeat probability this hop
        std::array<float, 4> stem{};               // drums, bass, vocals, other: dB vs mix level / 10
        std::array<float, 4> stem_level{};         // same, mapped to 0..1 for display
        // Predicted level of drums, bass and mix at +0.5, 1, 2, 4, 8 s (dB vs mix level / 10).
        std::array<std::array<float, 5>, 3> future{};
        int bass_pc = -1, lead_pc = -1;            // 0..11 (C..B) or -1 when none
        float bass_conf = 0.f, lead_conf = 0.f;
        // Structure: section probabilities (silence, intro, build, drop, break, outro),
        // the most likely section, drop-start probability this hop, and the predicted
        // seconds until the next drop starts (32 = none expected soon).
        std::array<float, 6> section_prob{};
        int section = 0;
        float drop = 0.f;
        float time_to_drop = 32.f;
        // Predicted listener excitement (learned from where SoundCloud listeners comment), 0..~1.5.
        float hype = 0.f;
        int key_root = -1;        // 0..11
        bool key_minor = false;
        float key_conf = 0.f;     // softmax probability of that key
    } neural;

    // Song structure from the slow (per-beat) network, when one is loaded. Updated once
    // per beat, at the end of the beat it describes (about one beat after it started):
    // `beat_time` is when that beat started.
    struct Structure {
        bool active = false;
        bool updated = false;                      // a new beat was processed this hop
        double beat_time = 0.0;
        std::array<float, 6> section_prob{};       // silence, intro, build, drop, break, outro
        int section = 0;
        float drop = 0.f;                          // probability the beat starts a drop (after a build-up)
        float entry = 0.f;                         // probability it starts a main high-energy section
        float bars_to_drop = 16.f;                 // predicted bars until the next drop (16 = none soon)
        float hype = 0.f;                          // predicted listener excitement 0..1
        bool drop_fired = false;                   // drop passed its threshold this hop
        bool entry_fired = false;
    } structure;

    // Tension and release, from the tension net and its countdown tracker, when one is
    // loaded. A "release" is the beat where a new section starts; a "drop" is the strong
    // kind, the start of a main high-energy section. The point is anticipation: how many
    // beats until the next one, so visuals can finish their rise exactly on it.
    // Updated once per beat like `structure`; between beats the counts stand still, so
    // subtract the beats elapsed since `beat_time` (or use beat_phase) for a smooth ramp.
    struct Anticipation {
        bool active = false;
        bool updated = false;                 // a new beat was processed this hop
        double beat_time = 0.0;               // when the beat these numbers describe started
        int beats_to_drop = -1;               // beats until the next drop, -1 = none in sight (128 beats)
        float drop_confidence = 0.f;          // probability of that exact count, 0..1
        int beats_to_release = -1;            // beats until the next section change of any kind
        float release_confidence = 0.f;
        float tension = 0.f;                  // 0..1, rises as a drop gets closer (0 from 16 bars out)
        float build = 0.f;                    // probability the beat is inside a build-up
        float drop = 0.f;                     // probability a drop starts on this beat
        float release = 0.f;                  // probability any release starts on this beat
        bool drop_fired = false;              // a drop started on this beat
        bool release_fired = false;           // a section change started on this beat
        // Only from models with phrase outputs (phrase_active). While phrase_confidence is above 0.6 the learned
        // position also sets beat_in_bar, bar_in_phrase, bar_phase, phrase_phase and downbeat_fired.
        bool phrase_active = false;
        int phrase_beat = 0;                  // 0..31, place of this beat in its 8-bar phrase
        float phrase_confidence = 0.f;        // probability of that exact place
        float build_progress = 0.f;           // 0..1 through the current build-up; read it only while build is high
        float gap = 0.f;                      // probability the drums stop on the next beat, right before a drop
    } anticipation;

    // Beats left until a count given at anticipation.beat_time, running smoothly between
    // beats; negative when nothing is in sight.
    float beats_left(int count) const {
        if (!anticipation.active || count < 0) return -1.f;
        // A beat's numbers come out when it ends, so about one beat has gone by the time they arrive.
        const double left = count - (time - anticipation.beat_time) * bpm / 60.0;
        return left > 0.0 ? static_cast<float>(left) : 0.f;
    }
    // Seconds until the predicted drop; negative when none is predicted.
    float drop_eta() const {
        const float b = beats_left(anticipation.beats_to_drop);
        return b >= 0.f && bpm > 0.f ? b * 60.f / bpm : -1.f;
    }
};

}  // namespace lj::music
