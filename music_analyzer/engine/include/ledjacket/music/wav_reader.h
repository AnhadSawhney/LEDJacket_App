// Minimal WAV file reader for tests and file playback.
// Reads PCM 16/24/32-bit integer and 32-bit float, mono or multichannel.
#pragma once

#include <string>
#include <vector>

namespace lj::music {

struct WavData {
    int sample_rate = 0;
    int channels = 0;
    std::vector<float> samples;  // interleaved, [-1, 1]
    size_t frames() const { return channels ? samples.size() / channels : 0; }
};

// Returns false and fills `error` on failure.
bool read_wav(const std::string& path, WavData& out, std::string& error);

}  // namespace lj::music
