// music_offline: run the analyzer over a WAV file as fast as possible.
//
//   music_offline <file.wav> [--csv out.csv] [--beats beats.txt] [--model m.ljnet]
//                 [--structure s.ljslow [--structure-csv beats.csv]]
//   music_offline --selftest
//
// Prints a summary every 10 s of audio (tempo, confidence, key, onset counts) and the
// speed relative to real time. --csv writes one row per hop for plotting. --beats writes
// one beat time per line (seconds), usable as a click track or for scoring.

#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "ledjacket/music/analyzer.h"
#include "ledjacket/music/wav_reader.h"

using namespace lj::music;

static const char* kKeyNames[12] = {"C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"};

static AnalyzerConfig g_cfg;

// --set name=value for tuning experiments.
static bool set_option(const char* kv) {
    std::string s(kv);
    auto eq = s.find('=');
    if (eq == std::string::npos) return false;
    std::string k = s.substr(0, eq);
    float v = std::stof(s.substr(eq + 1));
    if (k == "neural_drums") g_cfg.neural_drums = v != 0;
    else if (k == "nn_beat_weight") g_cfg.nn_beat_weight = v;
    else if (k == "dsp_beat_weight") g_cfg.dsp_beat_weight = v;
    else if (k == "nn_downbeat_weight") g_cfg.nn_downbeat_weight = v;
    else if (k == "nn_onset_threshold") g_cfg.nn_onset_threshold = v;
    else if (k == "beat_lead_s") g_cfg.beat_lead_s = v;
    else if (k == "neural_beats") g_cfg.neural_beats = v != 0;
    else if (k == "neural_key") g_cfg.neural_key = v != 0;
    else if (k == "bar_tempo_lambda") g_cfg.bar_tempo_lambda = v;
    else if (k == "nn_beat_lead_s") g_cfg.nn_beat_lead_s = v;
    else if (k == "entry_threshold") g_cfg.entry_threshold = v;
    else if (k == "grid_lock") g_cfg.grid_lock = v != 0;
    else if (k == "beat_agents") g_cfg.beat_agents = v != 0;
    else if (k == "agents_lead_s") g_cfg.agents_lead_s = v;
    else if (k == "kick_grid_gate") g_cfg.kick_grid_gate = v != 0;
    else if (k == "kick_offgrid_raise") g_cfg.kick_offgrid_raise = v;
    else if (k == "kick_slot_lower") g_cfg.kick_slot_lower = v;
    else if (k == "kick_empty_raise") g_cfg.kick_empty_raise = v;
    else if (k == "grid_lead_s") g_cfg.grid_lead_s = v;
    else if (k == "grid_switch_margin") g_cfg.grid_switch_margin = v;
    else if (k == "grid_age_margin") g_cfg.grid_age_margin = v;
    else if (k == "grid_level_check") g_cfg.grid_level_check = v != 0;
    else if (k == "grid_level_margin") g_cfg.grid_level_margin = v;
    else if (k == "grid_healthy_margin") g_cfg.grid_healthy_margin = v;
    else return false;
    return true;
}

static int run(const WavData& wav, const char* csv_path, const char* beats_path, bool quiet, const char* model,
               const char* structure, const char* structure_csv, const char* beat_model, const char* tension = nullptr,
               const char* tension_csv = nullptr) {
    AnalyzerConfig cfg = g_cfg;
    cfg.sample_rate = wav.sample_rate;
    Analyzer analyzer(cfg);
    if (model) {
        std::string err;
        if (!analyzer.load_model(model, err)) {
            std::fprintf(stderr, "model: %s\n", err.c_str());
            return 1;
        }
    }
    if (beat_model) {
        std::string err;
        if (!model || !analyzer.load_beat_model(beat_model, err)) {
            std::fprintf(stderr, "beat model: %s\n", model ? err.c_str() : "needs --model too");
            return 1;
        }
    }
    if (structure) {
        std::string err;
        if (!model || !analyzer.load_structure_model(structure, err)) {
            std::fprintf(stderr, "structure model: %s\n", model ? err.c_str() : "needs --model too");
            return 1;
        }
    }
    if (tension) {
        std::string err;
        if (!model || !analyzer.load_tension_model(tension, err)) {
            std::fprintf(stderr, "tension model: %s\n", model ? err.c_str() : "needs --model too");
            return 1;
        }
    }
    // One row per processed beat: the tracked countdowns, then the raw outputs and the input features.
    FILE* tcsv = tension_csv ? std::fopen(tension_csv, "w") : nullptr;
    bool tcsv_head = false;
    // One row per processed beat: when it started, the outputs, then the 95 input features.
    FILE* scsv = structure_csv ? std::fopen(structure_csv, "w") : nullptr;
    if (scsv) {
        std::fprintf(scsv, "beat_time,time,section,p_silence,p_intro,p_build,p_drop,p_break,p_outro,drop,entry,bars_to_drop,hype,drop_fired,entry_fired");
        for (int i = 0; i < 95; ++i) std::fprintf(scsv, ",f%d", i);
        std::fputc('\n', scsv);
    }
    static const char* kSecName[6] = {"silence", "intro", "build", "drop", "break", "outro"};
    int last_section = -1;

    FILE* csv = csv_path ? std::fopen(csv_path, "w") : nullptr;
    FILE* beats = beats_path ? std::fopen(beats_path, "w") : nullptr;
    if (csv) {
        std::fprintf(csv,
                     "time,lufs,loud_norm,sub,bass,lowmid,mid,highmid,presence,air,centroid,flatness,width,"
                     "onset,onset_fired,kick,kick_fired,snare,snare_fired,hat,hat_fired,"
                     "bpm,tempo_conf,beat_conf,beat_phase,beat_fired,downbeat_fired,beat_in_bar,"
                     "energy,tension,release,release_fired,novelty,riser,crescendo,bass_drop,density,key_root,key_minor%s\n",
                     model ? ",nn_kick,nn_snare,nn_hat,nn_beat,nn_downbeat,nn_drums,nn_bass,nn_vocals,nn_other,"
                             "nn_fut_drums4,nn_fut_bass4,nn_fut_mix4,nn_bass_pc,nn_lead_pc,nn_section,nn_drop,nn_ttd,nn_hype"
                           : "");
    }

    double next_report = 10.0;
    uint64_t kicks = 0, snares = 0, hats = 0, onsets = 0, beat_count = 0;
    auto on_hop = [&](const MusicState& s) {
        if (csv) {
            std::fprintf(csv,
                         "%.3f,%.2f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.1f,%.3f,%.3f,"
                         "%.4f,%d,%.4f,%d,%.4f,%d,%.4f,%d,"
                         "%.2f,%.3f,%.3f,%.3f,%d,%d,%d,"
                         "%.3f,%.3f,%.3f,%d,%.3f,%.3f,%.3f,%.3f,%.3f,%d,%d",
                         s.time, s.loudness_lufs, s.loudness_norm, s.band[0], s.band[1], s.band[2], s.band[3],
                         s.band[4], s.band[5], s.band[6], s.centroid_hz, s.flatness, s.stereo_width,
                         s.onset.strength, s.onset.fired, s.kick.strength, s.kick.fired, s.snare.strength,
                         s.snare.fired, s.hat.strength, s.hat.fired, s.bpm, s.tempo_confidence, s.beat_confidence,
                         s.beat_phase, s.beat_fired, s.downbeat_fired, s.beat_in_bar, s.energy, s.tension,
                         s.release, s.release_fired, s.novelty, s.cue_riser, s.cue_crescendo, s.cue_bass_drop,
                         s.cue_density, s.key_root, s.key_minor ? 1 : 0);
            if (model) {
                const auto& n = s.neural;
                std::fprintf(csv, ",%.4f,%.4f,%.4f,%.4f,%.4f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%d,%d,%d,%.4f,%.2f,%.3f", n.kick, n.snare,
                             n.hat, n.beat, n.downbeat, n.stem[0], n.stem[1], n.stem[2], n.stem[3], n.future[0][3],
                             n.future[1][3], n.future[2][3], n.bass_pc, n.lead_pc, n.section, n.drop,
                             n.time_to_drop, n.hype);
            }
            std::fputc('\n', csv);
        }
        if (beats && s.beat_fired) std::fprintf(beats, "%.3f %d\n", s.time, s.beat_in_bar);
        if (s.structure.updated) {
            const auto& g = s.structure;
            if (scsv) {
                std::fprintf(scsv, "%.3f,%.3f,%d", g.beat_time, s.time, g.section);
                for (float v : g.section_prob) std::fprintf(scsv, ",%.4f", v);
                std::fprintf(scsv, ",%.4f,%.4f,%.3f,%.4f,%d,%d", g.drop, g.entry, g.bars_to_drop, g.hype, g.drop_fired,
                             g.entry_fired);
                if (const float* f = analyzer.structure_features())
                    for (int i = 0; i < 95; ++i) std::fprintf(scsv, ",%.6g", f[i]);
                std::fputc('\n', scsv);
            }
            if (!quiet && g.section != last_section)
                std::printf("  %7.2f s  section -> %s (%.2f)\n", g.beat_time, kSecName[g.section], g.section_prob[g.section]);
            last_section = g.section;
            if (!quiet && g.drop_fired) std::printf("  %7.2f s  DROP (structure net, p %.2f)\n", g.beat_time, g.drop);
        }
        if (s.anticipation.updated) {
            const auto& a = s.anticipation;
            if (tcsv) {
                int no = 0, nf = 0;
                const float* o = analyzer.tension_outputs(&no);
                const float* f = analyzer.tension_features(&nf);
                if (!tcsv_head) {
                    std::fprintf(tcsv, "beat_time,time,beats_to_drop,drop_conf,beats_to_release,release_conf,tension,build,drop,release,drop_fired,release_fired,phrase_beat,phrase_conf,build_progress,gap,bar_in_phrase,beat_in_bar");
                    for (int i = 0; i < no; ++i) std::fprintf(tcsv, ",o%d", i);
                    for (int i = 0; i < nf; ++i) std::fprintf(tcsv, ",f%d", i);
                    std::fputc('\n', tcsv);
                    tcsv_head = true;
                }
                std::fprintf(tcsv, "%.3f,%.3f,%d,%.4f,%d,%.4f,%.4f,%.4f,%.4f,%.4f,%d,%d,%d,%.4f,%.4f,%.4f,%d,%d", a.beat_time, s.time, a.beats_to_drop,
                             a.drop_confidence, a.beats_to_release, a.release_confidence, a.tension, a.build, a.drop, a.release,
                             a.drop_fired, a.release_fired, a.phrase_active ? a.phrase_beat : -1, a.phrase_confidence, a.build_progress, a.gap,
                             s.bar_in_phrase, s.beat_in_bar);
                for (int i = 0; i < no; ++i) std::fprintf(tcsv, ",%.6g", o[i]);
                for (int i = 0; i < nf; ++i) std::fprintf(tcsv, ",%.6g", f[i]);
                std::fputc('\n', tcsv);
            }
            if (!quiet && a.drop_fired) std::printf("  %7.2f s  DROP (tension net, p %.2f)\n", a.beat_time, a.drop);
        }
        if (s.release_fired && !quiet) std::printf("  %7.2f s  RELEASE (drop) size %.2f\n", s.time, s.release);
        kicks += s.kick.fired;
        snares += s.snare.fired;
        hats += s.hat.fired;
        onsets += s.onset.fired;
        beat_count += s.beat_fired;
        if (s.time >= next_report && !quiet) {
            next_report += 10.0;
            std::printf("%7.1f s  %6.1f BPM (tempo %.2f, grid %.2f)  bar %4llu.%d  %-3s %s (%.2f)  %5.1f LUFS  "
                        "energy %.2f tension %.2f  onsets/kick/snare/hat %llu/%llu/%llu/%llu\n",
                        s.time, s.bpm, s.tempo_confidence, s.beat_confidence,
                        static_cast<unsigned long long>(s.bar_count), s.beat_in_bar + 1,
                        s.key_root >= 0 ? kKeyNames[s.key_root] : "?", s.key_minor ? "min" : "maj",
                        s.key_confidence, s.loudness_lufs, s.energy, s.tension,
                        static_cast<unsigned long long>(onsets), static_cast<unsigned long long>(kicks),
                        static_cast<unsigned long long>(snares), static_cast<unsigned long long>(hats));
        }
    };

    auto t0 = std::chrono::steady_clock::now();
    const size_t block = 512;  // feed in small blocks, like a capture callback would
    for (size_t f = 0; f < wav.frames(); f += block) {
        size_t n = std::min(block, wav.frames() - f);
        analyzer.process(wav.samples.data() + f * wav.channels, n, wav.channels, on_hop);
    }
    double secs = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    double audio_secs = double(wav.frames()) / wav.sample_rate;
    const MusicState& s = analyzer.state();
    std::printf("done: %.1f s of audio in %.2f s (%.0fx real time, %.2f%% of one core). final %.1f BPM, %llu beats\n",
                audio_secs, secs, audio_secs / secs, 100.0 * secs / audio_secs, s.bpm,
                static_cast<unsigned long long>(beat_count));
    if (csv) std::fclose(csv);
    if (beats) std::fclose(beats);
    if (scsv) std::fclose(scsv);
    if (tcsv) std::fclose(tcsv);
    return 0;
}

// Synthetic check: a click track at a known tempo must come out at that tempo.
static int selftest() {
    int failures = 0;
    for (double bpm : {90.0, 128.0, 150.0, 174.0}) {
        WavData w;
        w.sample_rate = 48000;
        w.channels = 2;
        const double secs = 30;
        const size_t frames = static_cast<size_t>(secs * w.sample_rate);
        w.samples.assign(frames * 2, 0.f);
        const double period = 60.0 / bpm;
        uint32_t noise = 12345;
        for (double t = 0.5; t < secs; t += period) {
            size_t start = static_cast<size_t>(t * w.sample_rate);
            for (size_t i = 0; i < 2400 && start + i < frames; ++i) {
                double env = std::exp(-double(i) / 300.0);
                noise = noise * 1664525u + 1013904223u;
                float n = ((noise >> 8) / 16777216.f - 0.5f) * 0.6f;
                float kick = static_cast<float>(0.8 * std::sin(2 * 3.14159265 * 60.0 * i / 48000.0) * env);
                float v = static_cast<float>((kick + n * env));
                w.samples[(start + i) * 2] += v;
                w.samples[(start + i) * 2 + 1] += v;
            }
        }
        AnalyzerConfig cfg;
        cfg.sample_rate = w.sample_rate;
        Analyzer a(cfg);
        a.process(w.samples.data(), w.frames(), 2, {});
        double got = a.state().bpm;
        // Accept the tempo or an octave of it; report which.
        bool exact = std::abs(got / bpm - 1) < 0.02;
        bool octave = std::abs(got / bpm - 2) < 0.04 || std::abs(got / bpm - 0.5) < 0.01;
        std::printf("click track %.0f BPM -> %.2f BPM (tempo conf %.2f, grid conf %.2f) %s\n", bpm, got,
                    a.state().tempo_confidence, a.state().beat_confidence,
                    exact ? "OK" : (octave ? "OCTAVE" : "FAIL"));
        if (!exact && !octave) ++failures;
    }
    return failures ? 1 : 0;
}

int main(int argc, char** argv) {
    if (argc >= 2 && !std::strcmp(argv[1], "--selftest")) return selftest();
    if (argc < 2) {
        std::fprintf(stderr, "usage: music_offline <file.wav> [--csv out.csv] [--beats beats.txt] [--quiet] [--model m.ljnet]\n"
                             "                     [--structure s.ljslow] [--structure-csv beats.csv] [--beat-model b.ljnet]\n"
                             "                     [--tension t.ljslow] [--tension-csv beats.csv]\n"
                             "       music_offline --selftest\n");
        return 2;
    }
    const char* csv = nullptr;
    const char* beats = nullptr;
    bool quiet = false;
    const char* model = nullptr;
    const char* structure = nullptr;
    const char* beat_model = nullptr;
    const char* structure_csv = nullptr;
    const char* tension = nullptr;
    const char* tension_csv = nullptr;
    for (int i = 2; i < argc; ++i) {
        if (!std::strcmp(argv[i], "--csv") && i + 1 < argc) csv = argv[++i];
        else if (!std::strcmp(argv[i], "--beats") && i + 1 < argc) beats = argv[++i];
        else if (!std::strcmp(argv[i], "--quiet")) quiet = true;
        else if (!std::strcmp(argv[i], "--model") && i + 1 < argc) model = argv[++i];
        else if (!std::strcmp(argv[i], "--structure") && i + 1 < argc) structure = argv[++i];
        else if (!std::strcmp(argv[i], "--beat-model") && i + 1 < argc) beat_model = argv[++i];
        else if (!std::strcmp(argv[i], "--structure-csv") && i + 1 < argc) structure_csv = argv[++i];
        else if (!std::strcmp(argv[i], "--tension") && i + 1 < argc) tension = argv[++i];
        else if (!std::strcmp(argv[i], "--tension-csv") && i + 1 < argc) tension_csv = argv[++i];
        else if (!std::strcmp(argv[i], "--set") && i + 1 < argc) {
            if (!set_option(argv[++i])) {
                std::fprintf(stderr, "unknown option %s\n", argv[i]);
                return 2;
            }
        }
    }
    WavData wav;
    std::string err;
    if (!read_wav(argv[1], wav, err)) {
        std::fprintf(stderr, "error: %s\n", err.c_str());
        return 1;
    }
    std::printf("%s: %d Hz, %d ch, %.1f s\n", argv[1], wav.sample_rate, wav.channels,
                double(wav.frames()) / wav.sample_rate);
    return run(wav, csv, beats, quiet, model, structure, structure_csv, beat_model, tension, tension_csv);
}
