#include "ledjacket/music/wav_reader.h"

#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>

namespace lj::music {

namespace {
uint32_t u32(const uint8_t* p) { return p[0] | (p[1] << 8) | (p[2] << 16) | (uint32_t(p[3]) << 24); }
uint16_t u16(const uint8_t* p) { return static_cast<uint16_t>(p[0] | (p[1] << 8)); }
}  // namespace

bool read_wav(const std::string& path, WavData& out, std::string& error) {
    std::ifstream f(std::filesystem::path(reinterpret_cast<const char8_t*>(path.c_str())), std::ios::binary);
    if (!f) {
        error = "cannot open " + path;
        return false;
    }
    uint8_t hdr[12];
    if (!f.read(reinterpret_cast<char*>(hdr), 12) || std::memcmp(hdr, "RIFF", 4) || std::memcmp(hdr + 8, "WAVE", 4)) {
        error = "not a RIFF/WAVE file";
        return false;
    }
    int format = 0, channels = 0, rate = 0, bits = 0;
    bool have_fmt = false;
    while (true) {
        uint8_t ch[8];
        if (!f.read(reinterpret_cast<char*>(ch), 8)) break;
        uint32_t size = u32(ch + 4);
        if (!std::memcmp(ch, "fmt ", 4)) {
            std::vector<uint8_t> b(size);
            if (!f.read(reinterpret_cast<char*>(b.data()), size) || size < 16) {
                error = "bad fmt chunk";
                return false;
            }
            format = u16(&b[0]);
            channels = u16(&b[2]);
            rate = static_cast<int>(u32(&b[4]));
            bits = u16(&b[14]);
            if (format == 0xFFFE && size >= 26) format = u16(&b[24]);  // WAVE_FORMAT_EXTENSIBLE subformat
            have_fmt = true;
        } else if (!std::memcmp(ch, "data", 4)) {
            if (!have_fmt) {
                error = "data before fmt";
                return false;
            }
            const int bps = bits / 8;
            if (channels <= 0 || bps <= 0) {
                error = "bad format";
                return false;
            }
            std::vector<uint8_t> raw(size);
            f.read(reinterpret_cast<char*>(raw.data()), size);
            size_t got = static_cast<size_t>(f.gcount());
            size_t n = got / bps;
            out.samples.resize(n);
            const uint8_t* p = raw.data();
            for (size_t i = 0; i < n; ++i, p += bps) {
                float v = 0;
                if (format == 1 && bits == 16) v = static_cast<int16_t>(u16(p)) / 32768.f;
                else if (format == 1 && bits == 24) {
                    int32_t x = (p[0] << 8) | (p[1] << 16) | (p[2] << 24);
                    v = (x >> 8) / 8388608.f;
                } else if (format == 1 && bits == 32) v = static_cast<int32_t>(u32(p)) / 2147483648.f;
                else if (format == 3 && bits == 32) {
                    uint32_t x = u32(p);
                    std::memcpy(&v, &x, 4);
                } else if (format == 1 && bits == 8) v = (p[0] - 128) / 128.f;
                else {
                    error = "unsupported sample format";
                    return false;
                }
                out.samples[i] = v;
            }
            out.channels = channels;
            out.sample_rate = rate;
            out.samples.resize(out.frames() * channels);
            return true;
        } else {
            f.seekg(size + (size & 1), std::ios::cur);
        }
    }
    error = "no data chunk";
    return false;
}

}  // namespace lj::music
