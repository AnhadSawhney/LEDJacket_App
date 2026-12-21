#pragma once

#include <jni.h>
#include "ledjacket/music/music_state.h"

/**
 * Lock-safe internal C++ helper allowing the GLES3 compositor to read MusicState
 * directly from an existing MusicAnalyzerBridge handle without JNI overhead.
 */
bool lj_music_read_latest_state(jlong analyzer_handle, lj::music::MusicState& out);
