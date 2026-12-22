#include <android/log.h>
#include <jni.h>

#include <algorithm>
#include <atomic>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

#include "ledjacket/music/analyzer.h"
#include "ledjacket/music/music_state.h"
#include "music_jni.h"

namespace {

constexpr const char* kLogTag = "LEDJacketMusicJNI";
constexpr int kScalarCount = 58;

struct AnalyzerHandle {
    std::unique_ptr<lj::music::Analyzer> analyzer;
    std::mutex analyzer_mutex;

    std::mutex state_mutex;
    lj::music::MusicState latest_state{};
    std::atomic<uint64_t> hops_completed{0};

    std::vector<float> scratch;
};

inline void pack_scalars(const lj::music::MusicState& s, float* out) {
    int i = 0;
    // Clock & signal (0..3)
    out[i++] = static_cast<float>(s.hop_index);
    out[i++] = static_cast<float>(s.time);
    out[i++] = s.hop_seconds;
    out[i++] = s.signal_present ? 1.0f : 0.0f;

    // Levels (4..8)
    out[i++] = s.rms;
    out[i++] = s.peak;
    out[i++] = s.loudness_lufs;
    out[i++] = s.loudness_norm;
    out[i++] = s.stereo_width;

    // Spectral shape (9..12)
    out[i++] = s.centroid_hz;
    out[i++] = s.rolloff_hz;
    out[i++] = s.flatness;
    out[i++] = s.brightness;

    // Onsets (13..21)
    out[i++] = s.onset.strength;
    out[i++] = s.onset.envelope;
    out[i++] = s.kick.envelope;
    out[i++] = s.kick.fired ? 1.0f : 0.0f;
    out[i++] = s.snare.envelope;
    out[i++] = s.snare.fired ? 1.0f : 0.0f;
    out[i++] = s.hat.envelope;
    out[i++] = s.hat.fired ? 1.0f : 0.0f;
    out[i++] = s.onset_rate;

    // Rhythm (22..34)
    out[i++] = s.bpm;
    out[i++] = s.tempo_confidence;
    out[i++] = s.beat_confidence;
    out[i++] = s.beat_phase;
    out[i++] = s.bar_phase;
    out[i++] = s.phrase_phase;
    out[i++] = s.beat_pulse;
    out[i++] = static_cast<float>(s.beat_in_bar);
    out[i++] = static_cast<float>(s.bar_in_phrase);
    out[i++] = static_cast<float>(s.beat_count);
    out[i++] = static_cast<float>(s.bar_count);
    out[i++] = s.beat_fired ? 1.0f : 0.0f;
    out[i++] = s.downbeat_fired ? 1.0f : 0.0f;

    // Harmony (35..37)
    out[i++] = static_cast<float>(s.key_root);
    out[i++] = s.key_minor ? 1.0f : 0.0f;
    out[i++] = s.key_confidence;

    // Structure (38..46)
    out[i++] = s.energy;
    out[i++] = s.tension;
    out[i++] = s.release;
    out[i++] = s.release_fired ? 1.0f : 0.0f;
    out[i++] = s.novelty;
    out[i++] = s.cue_riser;
    out[i++] = s.cue_crescendo;
    out[i++] = s.cue_bass_drop;
    out[i++] = s.cue_density;

    // Neural summary (47..51)
    out[i++] = s.neural.active ? 1.0f : 0.0f;
    out[i++] = static_cast<float>(s.neural.section);
    out[i++] = s.neural.drop;
    // With the tension model loaded its countdown replaces the main model's guess (32 = none in sight).
    const float eta = s.drop_eta();
    out[i++] = !s.anticipation.active ? s.neural.time_to_drop : eta >= 0.0f ? eta : 32.0f;
    out[i++] = s.neural.hype;

    // Tension and release (52..57)
    out[i++] = s.anticipation.active ? 1.0f : 0.0f;
    out[i++] = s.beats_left(s.anticipation.beats_to_drop);
    out[i++] = s.anticipation.drop_confidence;
    out[i++] = s.beats_left(s.anticipation.beats_to_release);
    out[i++] = s.anticipation.release_confidence;
    out[i++] = s.anticipation.tension;
}

AnalyzerHandle* from_handle(jlong handle) {
    return reinterpret_cast<AnalyzerHandle*>(handle);
}

}  // namespace

bool lj_music_read_latest_state(jlong analyzer_handle, lj::music::MusicState& out) {
    auto* ctx = from_handle(analyzer_handle);
    if (!ctx) return false;
    std::lock_guard<std::mutex> slock(ctx->state_mutex);
    out = ctx->latest_state;
    return true;
}

extern "C" {

JNIEXPORT jlong JNICALL
Java_com_ledjacket_app_audio_MusicAnalyzerBridge_nativeCreate(
    JNIEnv* /*env*/,
    jobject /*thiz*/,
    jdouble sample_rate) {
    auto* ctx = new AnalyzerHandle();
    lj::music::AnalyzerConfig cfg{};
    cfg.sample_rate = sample_rate > 8000.0 ? sample_rate : 48000.0;
    cfg.neural_drums = true;
    cfg.neural_beats = true;
    cfg.neural_key = false;
    ctx->analyzer = std::make_unique<lj::music::Analyzer>(cfg);
    ctx->latest_state = ctx->analyzer->state();
    __android_log_print(ANDROID_LOG_INFO, kLogTag, "Created lj::music::Analyzer at %.0f Hz", cfg.sample_rate);
    return reinterpret_cast<jlong>(ctx);
}

JNIEXPORT void JNICALL
Java_com_ledjacket_app_audio_MusicAnalyzerBridge_nativeDestroy(
    JNIEnv* /*env*/,
    jobject /*thiz*/,
    jlong handle) {
    auto* ctx = from_handle(handle);
    if (!ctx) return;
    delete ctx;
    __android_log_print(ANDROID_LOG_INFO, kLogTag, "Destroyed lj::music::Analyzer");
}

JNIEXPORT jstring JNICALL
Java_com_ledjacket_app_audio_MusicAnalyzerBridge_nativeLoadModel(
    JNIEnv* env,
    jobject /*thiz*/,
    jlong handle,
    jstring path_j) {
    auto* ctx = from_handle(handle);
    if (!ctx || !path_j) return env->NewStringUTF("invalid handle or path");

    const char* path_c = env->GetStringUTFChars(path_j, nullptr);
    std::string path(path_c ? path_c : "");
    env->ReleaseStringUTFChars(path_j, path_c);

    std::string error;
    bool ok = false;
    {
        std::lock_guard<std::mutex> lock(ctx->analyzer_mutex);
        ok = ctx->analyzer->load_model(path, error);
        if (ok) {
            std::lock_guard<std::mutex> slock(ctx->state_mutex);
            ctx->latest_state = ctx->analyzer->state();
        }
    }

    if (ok) {
        __android_log_print(ANDROID_LOG_INFO, kLogTag, "Loaded .ljnet model: %s", path.c_str());
        return env->NewStringUTF("");
    }
    __android_log_print(ANDROID_LOG_ERROR, kLogTag, "Failed to load .ljnet model (%s): %s",
                        path.c_str(), error.c_str());
    return env->NewStringUTF(error.c_str());
}

// Dedicated beat model (beat.ljnet). Load after the main model; beats then come from it and the beat-agents tracker.
JNIEXPORT jstring JNICALL
Java_com_ledjacket_app_audio_MusicAnalyzerBridge_nativeLoadBeatModel(
    JNIEnv* env,
    jobject /*thiz*/,
    jlong handle,
    jstring path_j) {
    auto* ctx = from_handle(handle);
    if (!ctx || !path_j) return env->NewStringUTF("invalid handle or path");

    const char* path_c = env->GetStringUTFChars(path_j, nullptr);
    std::string path(path_c ? path_c : "");
    env->ReleaseStringUTFChars(path_j, path_c);

    std::string error;
    bool ok = false;
    {
        std::lock_guard<std::mutex> lock(ctx->analyzer_mutex);
        ok = ctx->analyzer->load_beat_model(path, error);
    }
    if (ok) {
        __android_log_print(ANDROID_LOG_INFO, kLogTag, "Loaded beat model: %s", path.c_str());
        return env->NewStringUTF("");
    }
    __android_log_print(ANDROID_LOG_ERROR, kLogTag, "Failed to load beat model (%s): %s",
                        path.c_str(), error.c_str());
    return env->NewStringUTF(error.c_str());
}

// Tension-and-release model (tension.ljslow): beats until the next drop and section change. Load after the main model.
JNIEXPORT jstring JNICALL
Java_com_ledjacket_app_audio_MusicAnalyzerBridge_nativeLoadTensionModel(
    JNIEnv* env,
    jobject /*thiz*/,
    jlong handle,
    jstring path_j) {
    auto* ctx = from_handle(handle);
    if (!ctx || !path_j) return env->NewStringUTF("invalid handle or path");

    const char* path_c = env->GetStringUTFChars(path_j, nullptr);
    std::string path(path_c ? path_c : "");
    env->ReleaseStringUTFChars(path_j, path_c);

    std::string error;
    bool ok = false;
    {
        std::lock_guard<std::mutex> lock(ctx->analyzer_mutex);
        ok = ctx->analyzer->load_tension_model(path, error);
    }
    if (ok) {
        __android_log_print(ANDROID_LOG_INFO, kLogTag, "Loaded tension model: %s", path.c_str());
        return env->NewStringUTF("");
    }
    __android_log_print(ANDROID_LOG_ERROR, kLogTag, "Failed to load tension model (%s): %s",
                        path.c_str(), error.c_str());
    return env->NewStringUTF(error.c_str());
}

JNIEXPORT jboolean JNICALL
Java_com_ledjacket_app_audio_MusicAnalyzerBridge_nativeProcessAudio(
    JNIEnv* env,
    jobject /*thiz*/,
    jlong handle,
    jfloatArray samples_j,
    jint frames,
    jint channels) {
    auto* ctx = from_handle(handle);
    if (!ctx || !samples_j || frames <= 0 || (channels != 1 && channels != 2)) {
        return JNI_FALSE;
    }

    const size_t total_samples = static_cast<size_t>(frames) * static_cast<size_t>(channels);
    if (env->GetArrayLength(samples_j) < static_cast<jsize>(total_samples)) {
        return JNI_FALSE;
    }

    bool any_hop = false;
    {
        std::lock_guard<std::mutex> lock(ctx->analyzer_mutex);
        if (ctx->scratch.size() < total_samples) {
            ctx->scratch.resize(total_samples);
        }
        env->GetFloatArrayRegion(samples_j, 0, static_cast<jsize>(total_samples), ctx->scratch.data());

        lj::music::MusicState hop_state;
        ctx->analyzer->process(
            ctx->scratch.data(),
            static_cast<size_t>(frames),
            channels,
            [&](const lj::music::MusicState& s) {
                any_hop = true;
                hop_state = s;
                ctx->hops_completed.fetch_add(1, std::memory_order_relaxed);
            });

        if (any_hop) {
            std::lock_guard<std::mutex> slock(ctx->state_mutex);
            ctx->latest_state = hop_state;
        }
    }

    return any_hop ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT void JNICALL
Java_com_ledjacket_app_audio_MusicAnalyzerBridge_nativeReadState(
    JNIEnv* env,
    jobject /*thiz*/,
    jlong handle,
    jfloatArray scalars_out,
    jfloatArray spectrum_out,
    jfloatArray chroma_out,
    jfloatArray bands_out,
    jfloatArray stems_out,
    jfloatArray section_probs_out,
    jfloatArray future_out) {
    auto* ctx = from_handle(handle);
    if (!ctx) return;

    lj::music::MusicState s;
    {
        std::lock_guard<std::mutex> slock(ctx->state_mutex);
        s = ctx->latest_state;
    }

    if (scalars_out && env->GetArrayLength(scalars_out) >= kScalarCount) {
        float scalars[kScalarCount];
        pack_scalars(s, scalars);
        env->SetFloatArrayRegion(scalars_out, 0, kScalarCount, scalars);
    }
    if (spectrum_out && env->GetArrayLength(spectrum_out) >= lj::music::kSpectrumBins) {
        env->SetFloatArrayRegion(spectrum_out, 0, lj::music::kSpectrumBins, s.spectrum.data());
    }
    if (chroma_out && env->GetArrayLength(chroma_out) >= lj::music::kChromaBins) {
        env->SetFloatArrayRegion(chroma_out, 0, lj::music::kChromaBins, s.chroma.data());
    }
    if (bands_out && env->GetArrayLength(bands_out) >= lj::music::kNumBands) {
        env->SetFloatArrayRegion(bands_out, 0, lj::music::kNumBands, s.band.data());
    }
    if (stems_out && env->GetArrayLength(stems_out) >= 4) {
        env->SetFloatArrayRegion(stems_out, 0, 4, s.neural.stem_level.data());
    }
    if (section_probs_out && env->GetArrayLength(section_probs_out) >= 6) {
        env->SetFloatArrayRegion(section_probs_out, 0, 6, s.neural.section_prob.data());
    }
    if (future_out && env->GetArrayLength(future_out) >= 15) {
        float flat[15];
        for (int r = 0; r < 3; ++r) {
            for (int c = 0; c < 5; ++c) {
                flat[r * 5 + c] = s.neural.future[r][c];
            }
        }
        env->SetFloatArrayRegion(future_out, 0, 15, flat);
    }
}

JNIEXPORT void JNICALL
Java_com_ledjacket_app_audio_MusicAnalyzerBridge_nativeReset(
    JNIEnv* /*env*/,
    jobject /*thiz*/,
    jlong handle) {
    auto* ctx = from_handle(handle);
    if (!ctx) return;
    std::lock_guard<std::mutex> lock(ctx->analyzer_mutex);
    ctx->analyzer->reset();
    std::lock_guard<std::mutex> slock(ctx->state_mutex);
    ctx->latest_state = ctx->analyzer->state();
}

JNIEXPORT void JNICALL
Java_com_ledjacket_app_audio_MusicAnalyzerBridge_nativeNudgeTempo(
    JNIEnv* /*env*/,
    jobject /*thiz*/,
    jlong handle,
    jdouble factor) {
    auto* ctx = from_handle(handle);
    if (!ctx) return;
    std::lock_guard<std::mutex> lock(ctx->analyzer_mutex);
    ctx->analyzer->nudge_tempo(factor);
}

JNIEXPORT jlong JNICALL
Java_com_ledjacket_app_audio_MusicAnalyzerBridge_nativeGetHopCount(
    JNIEnv* /*env*/,
    jobject /*thiz*/,
    jlong handle) {
    auto* ctx = from_handle(handle);
    if (!ctx) return 0;
    return static_cast<jlong>(ctx->hops_completed.load(std::memory_order_relaxed));
}

}  // extern "C"
