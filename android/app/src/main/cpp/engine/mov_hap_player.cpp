#include "mov_hap_player.h"

#include <android/log.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <cmath>
#include <cstring>

#include "hap.h"

#define BCDEC_IMPLEMENTATION
#include "bcdec.h"

#ifndef GL_COMPRESSED_RGB_S3TC_DXT1_EXT
#define GL_COMPRESSED_RGB_S3TC_DXT1_EXT 0x83F0
#endif
#ifndef GL_COMPRESSED_RGBA_S3TC_DXT5_EXT
#define GL_COMPRESSED_RGBA_S3TC_DXT5_EXT 0x83F3
#endif

namespace lj::engine {

namespace {

constexpr const char* kTag = "MovHapPlayer";

uint32_t read_u32_be(const uint8_t* p) {
    return (uint32_t(p[0]) << 24) | (uint32_t(p[1]) << 16) |
           (uint32_t(p[2]) << 8) | uint32_t(p[3]);
}

uint64_t read_u64_be(const uint8_t* p) {
    return (uint64_t(read_u32_be(p)) << 32) | uint64_t(read_u32_be(p + 4));
}

uint16_t read_u16_be(const uint8_t* p) {
    return uint16_t((uint16_t(p[0]) << 8) | uint16_t(p[1]));
}

std::string fourcc_str(uint32_t f) {
    char s[5] = {
        char((f >> 24) & 0xFF),
        char((f >> 16) & 0xFF),
        char((f >> 8) & 0xFF),
        char(f & 0xFF),
        0,
    };
    return std::string(s);
}

constexpr uint32_t make_fcc(const char s[5]) {
    return (uint32_t(uint8_t(s[0])) << 24) | (uint32_t(uint8_t(s[1])) << 16) |
           (uint32_t(uint8_t(s[2])) << 8) | uint32_t(uint8_t(s[3]));
}

bool read_at(int fd, uint64_t off, void* dst, size_t len) {
    auto* out = static_cast<uint8_t*>(dst);
    size_t done = 0;
    while (done < len) {
        ssize_t n = pread(fd, out + done, len - done, static_cast<off_t>(off + done));
        if (n <= 0) return false;
        done += static_cast<size_t>(n);
    }
    return true;
}

struct ChunkRun {
    uint32_t first_chunk = 1;
    uint32_t samples_per_chunk = 1;
};

struct TrackParse {
    bool is_video = false;
    bool is_hap = false;
    int width = 0;
    int height = 0;
    std::string fourcc;
    uint32_t timescale = 30;
    uint64_t total_delta = 0;
    uint32_t default_sample_size = 0;
    std::vector<uint32_t> sample_sizes;
    std::vector<ChunkRun> stsc;
    std::vector<uint64_t> chunk_offsets;
};

void parse_stbl(const uint8_t* data, size_t size, TrackParse& tp) {
    size_t pos = 0;
    while (pos + 8 <= size) {
        uint64_t atom_size = read_u32_be(data + pos);
        uint32_t type = read_u32_be(data + pos + 4);
        size_t hdr = 8;
        if (atom_size == 1) {
            if (pos + 16 > size) break;
            atom_size = read_u64_be(data + pos + 8);
            hdr = 16;
        } else if (atom_size == 0) {
            atom_size = size - pos;
        }
        if (atom_size < hdr || pos + atom_size > size) break;
        const uint8_t* body = data + pos + hdr;
        size_t bsize = static_cast<size_t>(atom_size - hdr);

        if (type == make_fcc("stsd") && bsize >= 8) {
            uint32_t count = read_u32_be(body + 4);
            size_t epos = 8;
            for (uint32_t i = 0; i < count && epos + 8 <= bsize; ++i) {
                uint32_t esize = read_u32_be(body + epos);
                uint32_t efcc = read_u32_be(body + epos + 4);
                if (esize < 8 || epos + esize > bsize) break;
                if (efcc == make_fcc("Hap1") || efcc == make_fcc("Hap5") ||
                    efcc == make_fcc("HapY") || efcc == make_fcc("HapM") ||
                    efcc == make_fcc("HapA")) {
                    tp.is_hap = true;
                    tp.fourcc = fourcc_str(efcc);
                    if (esize >= 36) {
                        tp.width = read_u16_be(body + epos + 32);
                        tp.height = read_u16_be(body + epos + 34);
                    }
                }
                epos += esize;
            }
        } else if (type == make_fcc("stts") && bsize >= 8) {
            uint32_t count = read_u32_be(body + 4);
            tp.total_delta = 0;
            for (uint32_t i = 0; i < count && 8 + (i + 1) * 8 <= bsize; ++i) {
                uint32_t sc = read_u32_be(body + 8 + i * 8);
                uint32_t sd = read_u32_be(body + 8 + i * 8 + 4);
                tp.total_delta += uint64_t(sc) * uint64_t(sd);
            }
        } else if (type == make_fcc("stsz") && bsize >= 12) {
            tp.default_sample_size = read_u32_be(body + 4);
            uint32_t count = read_u32_be(body + 8);
            tp.sample_sizes.clear();
            tp.sample_sizes.reserve(count);
            if (tp.default_sample_size == 0) {
                for (uint32_t i = 0; i < count && 12 + (i + 1) * 4 <= bsize; ++i) {
                    tp.sample_sizes.push_back(read_u32_be(body + 12 + i * 4));
                }
            } else {
                tp.sample_sizes.assign(count, tp.default_sample_size);
            }
        } else if (type == make_fcc("stsc") && bsize >= 8) {
            uint32_t count = read_u32_be(body + 4);
            tp.stsc.clear();
            tp.stsc.reserve(count);
            for (uint32_t i = 0; i < count && 8 + (i + 1) * 12 <= bsize; ++i) {
                ChunkRun cr;
                cr.first_chunk = read_u32_be(body + 8 + i * 12);
                cr.samples_per_chunk = read_u32_be(body + 8 + i * 12 + 4);
                tp.stsc.push_back(cr);
            }
        } else if (type == make_fcc("stco") && bsize >= 8) {
            uint32_t count = read_u32_be(body + 4);
            tp.chunk_offsets.clear();
            tp.chunk_offsets.reserve(count);
            for (uint32_t i = 0; i < count && 8 + (i + 1) * 4 <= bsize; ++i) {
                tp.chunk_offsets.push_back(read_u32_be(body + 8 + i * 4));
            }
        } else if (type == make_fcc("co64") && bsize >= 8) {
            uint32_t count = read_u32_be(body + 4);
            tp.chunk_offsets.clear();
            tp.chunk_offsets.reserve(count);
            for (uint32_t i = 0; i < count && 8 + (i + 1) * 8 <= bsize; ++i) {
                tp.chunk_offsets.push_back(read_u64_be(body + 8 + i * 8));
            }
        }

        pos += static_cast<size_t>(atom_size);
    }
}

void parse_container(const uint8_t* data, size_t size, TrackParse& tp) {
    size_t pos = 0;
    while (pos + 8 <= size) {
        uint64_t atom_size = read_u32_be(data + pos);
        uint32_t type = read_u32_be(data + pos + 4);
        size_t hdr = 8;
        if (atom_size == 1) {
            if (pos + 16 > size) break;
            atom_size = read_u64_be(data + pos + 8);
            hdr = 16;
        } else if (atom_size == 0) {
            atom_size = size - pos;
        }
        if (atom_size < hdr || pos + atom_size > size) break;
        const uint8_t* body = data + pos + hdr;
        size_t bsize = static_cast<size_t>(atom_size - hdr);

        if (type == make_fcc("mdhd") && bsize >= 20) {
            uint8_t ver = body[0];
            if (ver == 0 && bsize >= 16) {
                tp.timescale = read_u32_be(body + 12);
            } else if (ver == 1 && bsize >= 24) {
                tp.timescale = read_u32_be(body + 20);
            }
        } else if (type == make_fcc("hdlr") && bsize >= 12) {
            uint32_t sub = read_u32_be(body + 8);
            if (sub == make_fcc("vide")) tp.is_video = true;
        } else if (type == make_fcc("stbl")) {
            parse_stbl(body, bsize, tp);
        } else if (type == make_fcc("mdia") || type == make_fcc("minf")) {
            parse_container(body, bsize, tp);
        }

        pos += static_cast<size_t>(atom_size);
    }
}

void decode_dxt1_to_rgba(const uint8_t* src, int w, int h, uint8_t* rgba) {
    const int blocks_x = (w + 3) / 4;
    const int blocks_y = (h + 3) / 4;
    for (int by = 0; by < blocks_y; ++by) {
        for (int bx = 0; bx < blocks_x; ++bx) {
            const uint8_t* block = src + (by * blocks_x + bx) * BCDEC_BC1_BLOCK_SIZE;
            uint8_t* dst = rgba + (by * 4 * w + bx * 4) * 4;
            bcdec_bc1(block, dst, w * 4);
        }
    }
}

void decode_dxt5_to_rgba(const uint8_t* src, int w, int h, uint8_t* rgba) {
    const int blocks_x = (w + 3) / 4;
    const int blocks_y = (h + 3) / 4;
    for (int by = 0; by < blocks_y; ++by) {
        for (int bx = 0; bx < blocks_x; ++bx) {
            const uint8_t* block = src + (by * blocks_x + bx) * BCDEC_BC3_BLOCK_SIZE;
            uint8_t* dst = rgba + (by * 4 * w + bx * 4) * 4;
            bcdec_bc3(block, dst, w * 4);
        }
    }
}

void decode_dxt5_ycocg_to_rgba(const uint8_t* dxt5, int w, int h, uint8_t* rgba) {
    decode_dxt5_to_rgba(dxt5, w, h, rgba);
    const int count = w * h;
    for (int i = 0; i < count; ++i) {
        uint8_t* px = rgba + i * 4;
        const float co_r = px[0] / 255.0f;
        const float cg_g = px[1] / 255.0f;
        const float scale_b = px[2] / 255.0f;
        const float y = px[3] / 255.0f;
        const float scale = (scale_b * (255.0f / 8.0f)) + 1.0f;
        const float co = (co_r - 0.50196078f) / scale;
        const float cg = (cg_g - 0.50196078f) / scale;
        const float r = std::clamp(y + co - cg, 0.0f, 1.0f);
        const float g = std::clamp(y + cg, 0.0f, 1.0f);
        const float b = std::clamp(y - co - cg, 0.0f, 1.0f);
        px[0] = uint8_t(r * 255.0f + 0.5f);
        px[1] = uint8_t(g * 255.0f + 0.5f);
        px[2] = uint8_t(b * 255.0f + 0.5f);
        px[3] = 255;
    }
}

}  // namespace

MovHapPlayer::~MovHapPlayer() {
    release_gl();
    close();
}

ClipInfo MovHapPlayer::open(const std::string& path) {
    close();
    path_ = path;
    std::string err;
    if (!parse_mov_index(path, err)) {
        info_ = {};
        info_.valid = false;
        info_.error = err;
        __android_log_print(ANDROID_LOG_ERROR, kTag, "Failed opening %s: %s", path.c_str(), err.c_str());
        return info_;
    }
    __android_log_print(ANDROID_LOG_INFO, kTag, "Opened HAP clip %s: %dx%d @ %.1f fps, %d frames (%s)",
                        path.c_str(), info_.width, info_.height, info_.fps,
                        info_.frame_count, info_.fourcc.c_str());
    return info_;
}

void MovHapPlayer::close() {
    if (fd_ >= 0) {
        ::close(fd_);
        fd_ = -1;
    }
    samples_.clear();
    last_frame_idx_ = -1;
    info_ = {};
}

void MovHapPlayer::release_gl() {
    if (tex_ != 0) {
        glDeleteTextures(1, &tex_);
        tex_ = 0;
    }
    tex_w_ = 0;
    tex_h_ = 0;
    tex_hap_fmt_ = 0;
    tex_compressed_ = false;
    last_frame_idx_ = -1;
}

bool MovHapPlayer::parse_mov_index(const std::string& path, std::string& error) {
    fd_ = ::open(path.c_str(), O_RDONLY);
    if (fd_ < 0) {
        error = "cannot open file";
        return false;
    }
    struct stat st{};
    if (fstat(fd_, &st) != 0 || st.st_size <= 8) {
        error = "invalid file size";
        return false;
    }
    const uint64_t file_size = static_cast<uint64_t>(st.st_size);

    uint64_t pos = 0;
    std::vector<uint8_t> moov;
    while (pos + 8 <= file_size) {
        uint8_t hdr_buf[16];
        if (!read_at(fd_, pos, hdr_buf, 8)) break;
        uint64_t atom_size = read_u32_be(hdr_buf);
        uint32_t type = read_u32_be(hdr_buf + 4);
        uint64_t hdr_len = 8;
        if (atom_size == 1) {
            if (!read_at(fd_, pos + 8, hdr_buf + 8, 8)) break;
            atom_size = read_u64_be(hdr_buf + 8);
            hdr_len = 16;
        } else if (atom_size == 0) {
            atom_size = file_size - pos;
        }
        if (atom_size < hdr_len || pos + atom_size > file_size) break;

        if (type == make_fcc("moov")) {
            const size_t body_len = static_cast<size_t>(atom_size - hdr_len);
            if (body_len > 32 * 1024 * 1024) {
                error = "moov atom too large";
                return false;
            }
            moov.resize(body_len);
            if (!read_at(fd_, pos + hdr_len, moov.data(), body_len)) {
                error = "failed reading moov";
                return false;
            }
            break;
        }
        pos += atom_size;
    }

    if (moov.empty()) {
        error = "no moov atom found";
        return false;
    }

    // Walk trak atoms inside moov
    size_t mpos = 0;
    TrackParse chosen;
    while (mpos + 8 <= moov.size()) {
        uint64_t atom_size = read_u32_be(moov.data() + mpos);
        uint32_t type = read_u32_be(moov.data() + mpos + 4);
        size_t hdr = 8;
        if (atom_size == 1 && mpos + 16 <= moov.size()) {
            atom_size = read_u64_be(moov.data() + mpos + 8);
            hdr = 16;
        } else if (atom_size == 0) {
            atom_size = moov.size() - mpos;
        }
        if (atom_size < hdr || mpos + atom_size > moov.size()) break;
        if (type == make_fcc("trak")) {
            TrackParse tp;
            parse_container(moov.data() + mpos + hdr, static_cast<size_t>(atom_size - hdr), tp);
            if (tp.is_video && tp.is_hap && !tp.sample_sizes.empty() && !tp.chunk_offsets.empty()) {
                chosen = std::move(tp);
                break;
            }
        }
        mpos += static_cast<size_t>(atom_size);
    }

    if (!chosen.is_hap) {
        error = "no HAP video track found";
        return false;
    }

    // Build flat frame offset table
    samples_.clear();
    samples_.reserve(chosen.sample_sizes.size());
    size_t sample_idx = 0;
    size_t stsc_idx = 0;
    for (size_t c = 0; c < chosen.chunk_offsets.size() && sample_idx < chosen.sample_sizes.size(); ++c) {
        uint32_t chunk_num = static_cast<uint32_t>(c + 1);
        while (stsc_idx + 1 < chosen.stsc.size() && chosen.stsc[stsc_idx + 1].first_chunk <= chunk_num) {
            ++stsc_idx;
        }
        uint32_t spc = chosen.stsc.empty() ? 1 : chosen.stsc[stsc_idx].samples_per_chunk;
        uint64_t off = chosen.chunk_offsets[c];
        for (uint32_t s = 0; s < spc && sample_idx < chosen.sample_sizes.size(); ++s) {
            uint32_t sz = chosen.sample_sizes[sample_idx++];
            samples_.push_back({off, sz});
            off += sz;
        }
    }

    if (samples_.empty() || chosen.width <= 0 || chosen.height <= 0) {
        error = "empty sample table or invalid dimensions";
        return false;
    }

    info_.valid = true;
    info_.width = chosen.width;
    info_.height = chosen.height;
    info_.fourcc = chosen.fourcc;
    info_.frame_count = static_cast<int>(samples_.size());
    if (chosen.total_delta > 0 && chosen.timescale > 0) {
        double dur = double(chosen.total_delta) / double(chosen.timescale);
        info_.fps = std::clamp(double(info_.frame_count) / dur, 1.0, 120.0);
    } else {
        info_.fps = 30.0;
    }
    return true;
}

GLuint MovHapPlayer::get_texture_for_time(double time_sec, bool supports_s3tc) {
    if (!info_.valid || samples_.empty()) return 0;
    double raw_frame = time_sec * info_.fps;
    double wrapped = std::fmod(raw_frame, double(info_.frame_count));
    if (wrapped < 0.0) wrapped += double(info_.frame_count);
    int frame_idx = std::clamp(int(wrapped), 0, info_.frame_count - 1);

    if (frame_idx != last_frame_idx_ || tex_ == 0) {
        if (!decode_and_upload(frame_idx, supports_s3tc)) {
            return tex_;
        }
        last_frame_idx_ = frame_idx;
    }
    return tex_;
}

bool MovHapPlayer::decode_and_upload(int frame_idx, bool supports_s3tc) {
    const SampleEntry& se = samples_[frame_idx];
    if (se.size == 0) return false;
    if (file_buf_.size() < se.size) file_buf_.resize(se.size);
    if (!read_at(fd_, se.offset, file_buf_.data(), se.size)) return false;

    const int w = info_.width;
    const int h = info_.height;
    const int bx = (w + 3) / 4;
    const int by = (h + 3) / 4;

    unsigned int tex_fmt = 0;
    if (HapGetFrameTextureFormat(file_buf_.data(), se.size, 0, &tex_fmt) != HapResult_No_Error) {
        return false;
    }

    const size_t block_size = (tex_fmt == HapTextureFormat_RGB_DXT1) ? 8 : 16;
    const size_t dxt_bytes = static_cast<size_t>(bx) * static_cast<size_t>(by) * block_size;
    if (hap_buf_.size() < dxt_bytes) hap_buf_.resize(dxt_bytes);

    unsigned long out_used = 0;
    unsigned int res = HapDecode(
        file_buf_.data(), se.size, 0,
        [](HapDecodeWorkFunction fn, void* p, unsigned int count, void* /*info*/) {
            for (unsigned int i = 0; i < count; ++i) fn(p, i);
        },
        nullptr,
        hap_buf_.data(), static_cast<unsigned long>(hap_buf_.size()),
        &out_used, &tex_fmt);
    if (res != HapResult_No_Error) return false;

    const bool can_upload_compressed =
        supports_s3tc &&
        (tex_fmt == HapTextureFormat_RGB_DXT1 || tex_fmt == HapTextureFormat_RGBA_DXT5);

    if (tex_ == 0) {
        glGenTextures(1, &tex_);
        glBindTexture(GL_TEXTURE_2D, tex_);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    } else {
        glBindTexture(GL_TEXTURE_2D, tex_);
    }

    const bool need_alloc = (tex_w_ != w || tex_h_ != h || tex_hap_fmt_ != tex_fmt ||
                             tex_compressed_ != can_upload_compressed);

    if (can_upload_compressed) {
        const GLenum gl_fmt = (tex_fmt == HapTextureFormat_RGB_DXT1)
            ? GL_COMPRESSED_RGB_S3TC_DXT1_EXT
            : GL_COMPRESSED_RGBA_S3TC_DXT5_EXT;
        if (need_alloc) {
            glCompressedTexImage2D(GL_TEXTURE_2D, 0, gl_fmt, w, h, 0,
                                   static_cast<GLsizei>(out_used), hap_buf_.data());
        } else {
            glCompressedTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, w, h, gl_fmt,
                                      static_cast<GLsizei>(out_used), hap_buf_.data());
        }
    } else {
        const size_t rgba_bytes = static_cast<size_t>(w) * static_cast<size_t>(h) * 4;
        if (rgba_buf_.size() < rgba_bytes) rgba_buf_.resize(rgba_bytes);
        if (tex_fmt == HapTextureFormat_RGB_DXT1) {
            decode_dxt1_to_rgba(hap_buf_.data(), w, h, rgba_buf_.data());
        } else if (tex_fmt == HapTextureFormat_RGBA_DXT5) {
            decode_dxt5_to_rgba(hap_buf_.data(), w, h, rgba_buf_.data());
        } else if (tex_fmt == HapTextureFormat_YCoCg_DXT5) {
            decode_dxt5_ycocg_to_rgba(hap_buf_.data(), w, h, rgba_buf_.data());
        } else {
            return false;
        }
        if (need_alloc) {
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba_buf_.data());
        } else {
            glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, rgba_buf_.data());
        }
    }

    tex_w_ = w;
    tex_h_ = h;
    tex_hap_fmt_ = tex_fmt;
    tex_compressed_ = can_upload_compressed;
    return true;
}

}  // namespace lj::engine
