#include <android/native_window_jni.h>
#include <jni.h>

#include <string>

#include "engine/compositor.h"
#include "music_jni.h"

namespace {

bool read_music_trampoline(void* user_data, lj::music::MusicState& out) {
    auto handle = reinterpret_cast<jlong>(user_data);
    if (handle == 0) return false;
    return lj_music_read_latest_state(handle, out);
}

lj::engine::Compositor* as_comp(jlong h) {
    return reinterpret_cast<lj::engine::Compositor*>(h);
}

std::string jstr_to_std(JNIEnv* env, jstring js) {
    if (!js) return {};
    const char* c = env->GetStringUTFChars(js, nullptr);
    std::string out(c ? c : "");
    env->ReleaseStringUTFChars(js, c);
    return out;
}

}  // namespace

extern "C" {

JNIEXPORT jlong JNICALL
Java_com_ledjacket_app_engine_CompositorBridge_nativeCreate(JNIEnv*, jobject) {
    return reinterpret_cast<jlong>(new lj::engine::Compositor());
}

JNIEXPORT void JNICALL
Java_com_ledjacket_app_engine_CompositorBridge_nativeDestroy(JNIEnv*, jobject, jlong handle) {
    delete as_comp(handle);
}

JNIEXPORT void JNICALL
Java_com_ledjacket_app_engine_CompositorBridge_nativeAttachAnalyzer(
    JNIEnv*, jobject, jlong handle, jlong analyzer_handle) {
    auto* c = as_comp(handle);
    if (!c) return;
    c->set_music_reader(read_music_trampoline, reinterpret_cast<void*>(analyzer_handle));
}

JNIEXPORT void JNICALL
Java_com_ledjacket_app_engine_CompositorBridge_nativeSetSurface(
    JNIEnv* env, jobject, jlong handle, jobject surface) {
    auto* c = as_comp(handle);
    if (!c) return;
    ANativeWindow* win = surface ? ANativeWindow_fromSurface(env, surface) : nullptr;
    c->set_window(win);
}

JNIEXPORT jstring JNICALL
Java_com_ledjacket_app_engine_CompositorBridge_nativeRegisterClip(
    JNIEnv* env, jobject, jlong handle, jstring id_j, jstring path_j) {
    auto* c = as_comp(handle);
    if (!c) return env->NewStringUTF("{\"ok\":false,\"error\":\"null compositor\"}");
    std::string res = c->register_clip(jstr_to_std(env, id_j), jstr_to_std(env, path_j));
    return env->NewStringUTF(res.c_str());
}

JNIEXPORT jstring JNICALL
Java_com_ledjacket_app_engine_CompositorBridge_nativeRegisterIsf(
    JNIEnv* env, jobject, jlong handle, jstring id_j, jstring source_j) {
    auto* c = as_comp(handle);
    if (!c) return env->NewStringUTF("{\"ok\":false,\"error\":\"null compositor\"}");
    std::string res = c->register_isf(jstr_to_std(env, id_j), jstr_to_std(env, source_j));
    return env->NewStringUTF(res.c_str());
}

JNIEXPORT void JNICALL
Java_com_ledjacket_app_engine_CompositorBridge_nativeSetScene(
    JNIEnv* env, jobject, jlong handle, jstring scene_json_j) {
    auto* c = as_comp(handle);
    if (!c) return;
    c->set_scene_json(jstr_to_std(env, scene_json_j));
}

JNIEXPORT void JNICALL
Java_com_ledjacket_app_engine_CompositorBridge_nativeGetStats(
    JNIEnv* env, jobject, jlong handle, jfloatArray out_j) {
    auto* c = as_comp(handle);
    if (!c || !out_j || env->GetArrayLength(out_j) < 4) return;
    float s[4]{};
    c->get_stats(s);
    env->SetFloatArrayRegion(out_j, 0, 4, s);
}

}  // extern "C"
