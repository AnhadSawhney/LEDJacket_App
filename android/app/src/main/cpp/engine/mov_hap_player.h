#pragma once

#include <GLES3/gl3.h>
#include <cstdint>
#include <string>
#include <vector>

namespace lj::engine {

struct ClipInfo {
    bool valid = false;
    int width = 0;
    int height = 0;
    double fps = 30.0;
    int frame_count = 0;
    std::string fourcc;
    std::string error;
};

/**
 * Lightweight QuickTime (.mov) + Vidvox/hap random-access player.
 * Uses GL_EXT_texture_compression_s3tc when supported, and automatically falls back
 * to iOrange/bcdec CPU block decompression (RGBA8) on GPUs without S3TC (e.g. Mali / SwiftShader).
 */
class MovHapPlayer {
public:
    MovHapPlayer() = default;
    ~MovHapPlayer();

    MovHapPlayer(const MovHapPlayer&) = delete;
    MovHapPlayer& operator=(const MovHapPlayer&) = delete;

    ClipInfo open(const std::string& path);
    void close();

    void release_gl();

    /**
     * Decodes (if frame changed) and uploads the frame corresponding to playback time_sec.
     * Supports negative speed / arbitrary seek via loop wrapping.
     * Returns the GL_TEXTURE_2D handle, or 0 on failure.
     */
    GLuint get_texture_for_time(double time_sec, bool supports_s3tc);

    const ClipInfo& info() const { return info_; }
    bool is_open() const { return info_.valid; }

private:
    struct SampleEntry {
        uint64_t offset = 0;
        uint32_t size = 0;
    };

    bool parse_mov_index(const std::string& path, std::string& error);
    bool decode_and_upload(int frame_idx, bool supports_s3tc);

    ClipInfo info_{};
    std::string path_;
    int fd_ = -1;
    std::vector<SampleEntry> samples_;

    int last_frame_idx_ = -1;
    GLuint tex_ = 0;
    int tex_w_ = 0;
    int tex_h_ = 0;
    unsigned int tex_hap_fmt_ = 0;
    bool tex_compressed_ = false;

    std::vector<uint8_t> file_buf_;
    std::vector<uint8_t> hap_buf_;
    std::vector<uint8_t> rgba_buf_;
};

}  // namespace lj::engine
