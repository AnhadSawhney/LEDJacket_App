#include "music_net.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>

namespace lj::music::detail {

namespace {

double hz_to_mel(double f) { return 2595.0 * std::log10(1.0 + f / 700.0); }
double mel_to_hz(double m) { return 700.0 * (std::pow(10.0, m / 2595.0) - 1.0); }
float sigmoid(float x) { return 1.f / (1.f + std::exp(-x)); }

// File layout (little endian):
//   "LJMN" u32 version, u32 header_len, header text (key=value lines),
//   u32 tensor_count, then per tensor: u32 name_len, name, u32 count, float32[count].
struct Reader {
    std::ifstream f;
    bool ok = true;
    uint32_t u32() {
        uint32_t v = 0;
        if (!f.read(reinterpret_cast<char*>(&v), 4)) ok = false;
        return v;
    }
    std::string str(uint32_t n) {
        std::string s(n, '\0');
        if (n && !f.read(s.data(), n)) ok = false;
        return s;
    }
};

}  // namespace

bool MusicNet::load(const std::string& path, std::string& error, int expect_out) {
    loaded_ = false;
    Reader r;
    r.f.open(std::filesystem::path(reinterpret_cast<const char8_t*>(path.c_str())), std::ios::binary);
    if (!r.f) {
        error = "cannot open " + path;
        return false;
    }
    if (r.str(4) != "LJMN" || r.u32() != 1) {
        error = "not an LJMN v1 model";
        return false;
    }
    std::map<std::string, std::string> hdr;
    {
        std::istringstream in(r.str(r.u32()));
        std::string line;
        while (std::getline(in, line)) {
            auto eq = line.find('=');
            if (eq != std::string::npos) hdr[line.substr(0, eq)] = line.substr(eq + 1);
        }
    }
    auto num = [&](const char* k, double def) { return hdr.count(k) ? std::stod(hdr[k]) : def; };
    n_mel_ = static_cast<int>(num("n_mel", 64));
    channels_ = static_cast<int>(num("channels", 96));
    hidden_ = static_cast<int>(num("hidden", 128));
    n_out_ = static_cast<int>(num("n_out", kNumOut));
    layers_ = static_cast<int>(num("layers", 1));
    label_shift_ = static_cast<int>(num("label_shift", 0));
    gain_tau_ = static_cast<float>(num("gain_tau", 4));
    silent_mean_ = static_cast<float>(num("silent_mean", -17));
    gain_init_ = static_cast<float>(num("gain_init", -8));
    fmin_ = static_cast<float>(num("fmin", 30));
    fmax_ = static_cast<float>(num("fmax", 16000));
    if (n_out_ != expect_out) {
        error = "model has " + std::to_string(n_out_) + " outputs, expected " + std::to_string(expect_out);
        return false;
    }
    std::map<std::string, std::vector<float>> t;
    uint32_t count = r.u32();
    for (uint32_t i = 0; i < count && r.ok; ++i) {
        std::string name = r.str(r.u32());
        uint32_t n = r.u32();
        std::vector<float> v(n);
        if (n && !r.f.read(reinterpret_cast<char*>(v.data()), n * 4)) r.ok = false;
        t[name] = std::move(v);
    }
    if (!r.ok) {
        error = "truncated model file";
        return false;
    }
    auto take = [&](const char* name, size_t expect, std::vector<float>& dst) {
        auto it = t.find(name);
        if (it == t.end() || it->second.size() != expect) {
            error = std::string("bad tensor ") + name;
            return false;
        }
        dst = it->second;
        return true;
    };
    const size_t C = channels_, H = hidden_, M = n_mel_, O = n_out_;
    if (layers_ == 2 && (!take("gru.weight_ih_l1", 3 * H * H, wih2_) || !take("gru.weight_hh_l1", 3 * H * H, whh2_) ||
                         !take("gru.bias_ih_l1", 3 * H, bih2_) || !take("gru.bias_hh_l1", 3 * H, bhh2_)))
        return false;
    if (layers_ < 1 || layers_ > 2) {
        error = "unsupported GRU layer count";
        return false;
    }
    if (!take("c1.conv.weight", C * M * k1_, c1w_) || !take("c1.conv.bias", C, c1b_) ||
        !take("c2.conv.weight", C * C * k2_, c2w_) || !take("c2.conv.bias", C, c2b_) ||
        !take("gru.weight_ih_l0", 3 * H * C, wih_) || !take("gru.weight_hh_l0", 3 * H * H, whh_) ||
        !take("gru.bias_ih_l0", 3 * H, bih_) || !take("gru.bias_hh_l0", 3 * H, bhh_) ||
        !take("out.weight", O * H, ow_) || !take("out.bias", O, ob_))
        return false;
    x_hist_.assign(M * k1_, 0.f);
    y1_hist_.assign(C * ((k2_ - 1) * d2_ + 1), 0.f);
    h_.assign(H, 0.f);
    h2_.assign(layers_ == 2 ? H : 0, 0.f);
    gi_.assign(3 * H, 0.f);
    gh_.assign(3 * H, 0.f);
    y2_.assign(C, 0.f);
    out_.assign(O, 0.f);
    mel_.assign(M, 0.f);
    loaded_ = true;
    reset();
    return true;
}

void MusicNet::configure(double sr, int n_fft, double hop_seconds) {
    n_bins_ = n_fft / 2 + 1;
    fb_.assign(static_cast<size_t>(n_mel_) * n_bins_, 0.f);
    fb_lo_.assign(n_mel_, 0);
    fb_hi_.assign(n_mel_, -1);
    const double m0 = hz_to_mel(fmin_), m1 = hz_to_mel(fmax_);
    for (int i = 0; i < n_mel_; ++i) {
        double lo = mel_to_hz(m0 + (m1 - m0) * i / (n_mel_ + 1));
        double c = mel_to_hz(m0 + (m1 - m0) * (i + 1) / (n_mel_ + 1));
        double hi = mel_to_hz(m0 + (m1 - m0) * (i + 2) / (n_mel_ + 1));
        float* row = &fb_[static_cast<size_t>(i) * n_bins_];
        double sum = 0;
        for (int k = 0; k < n_bins_; ++k) {
            double f = k * sr / n_fft;
            double up = (f - lo) / std::max(c - lo, 1e-6), down = (hi - f) / std::max(hi - c, 1e-6);
            double v = std::max(0.0, std::min(up, down));
            row[k] = static_cast<float>(v);
            sum += v;
        }
        if (sum == 0) {
            int k = std::clamp(static_cast<int>(std::lround(c * n_fft / sr)), 0, n_bins_ - 1);
            row[k] = 1.f;
            sum = 1;
        }
        for (int k = 0; k < n_bins_; ++k) {
            row[k] = static_cast<float>(row[k] / sum);
            if (row[k] > 0) {
                if (fb_hi_[i] < 0) fb_lo_[i] = k;
                fb_hi_[i] = k;
            }
        }
    }
    gain_coef_ = static_cast<float>(1.0 - std::exp(-hop_seconds / gain_tau_));
}

void MusicNet::reset() {
    std::fill(x_hist_.begin(), x_hist_.end(), 0.f);
    std::fill(y1_hist_.begin(), y1_hist_.end(), 0.f);
    std::fill(h_.begin(), h_.end(), 0.f);
    std::fill(h2_.begin(), h2_.end(), 0.f);
    x_pos_ = y1_pos_ = 0;
    gain_ = gain_init_;
    gain_started_ = false;
}

const float* MusicNet::step(const float* power) {
    const int M = n_mel_, C = channels_, H = hidden_;

    // Features: log mel, causal gain normalisation (features.py).
    double mean = 0;
    for (int i = 0; i < M; ++i) {
        const float* row = &fb_[static_cast<size_t>(i) * n_bins_];
        double s = 0;
        for (int k = fb_lo_[i]; k <= fb_hi_[i]; ++k) s += double(row[k]) * power[k];
        mel_[i] = static_cast<float>(std::log(s + 1e-9));
        mean += mel_[i];
    }
    mean /= M;
    if (mean > silent_mean_) {
        if (!gain_started_) {
            gain_ = static_cast<float>(mean);
            gain_started_ = true;
        } else {
            gain_ += gain_coef_ * (static_cast<float>(mean) - gain_);
        }
    }
    float* xcur = &x_hist_[static_cast<size_t>(x_pos_) * M];
    for (int i = 0; i < M; ++i) xcur[i] = std::clamp(mel_[i] - gain_, -20.f, 20.f);
    last_x_ = xcur;

    // Conv 1: k1 taps over the last k1 frames. Tap j (0..k1-1) sees frame t-(k1-1-j).
    const int y1_len = (k2_ - 1) * d2_ + 1;
    float* y1cur = &y1_hist_[static_cast<size_t>(y1_pos_) * C];
    for (int o = 0; o < C; ++o) {
        float s = c1b_[o];
        const float* w = &c1w_[static_cast<size_t>(o) * M * k1_];
        for (int j = 0; j < k1_; ++j) {
            int fr = ((x_pos_ - (k1_ - 1 - j)) % k1_ + k1_) % k1_;
            const float* xf = &x_hist_[static_cast<size_t>(fr) * M];
            for (int i = 0; i < M; ++i) s += w[i * k1_ + j] * xf[i];
        }
        y1cur[o] = s > 0 ? s : 0;
    }
    // Conv 2: k2 taps, dilation d2, over conv-1 outputs.
    for (int o = 0; o < C; ++o) {
        float s = c2b_[o];
        const float* w = &c2w_[static_cast<size_t>(o) * C * k2_];
        for (int j = 0; j < k2_; ++j) {
            int back = (k2_ - 1 - j) * d2_;
            int fr = ((y1_pos_ - back) % y1_len + y1_len) % y1_len;
            const float* yf = &y1_hist_[static_cast<size_t>(fr) * C];
            for (int i = 0; i < C; ++i) s += w[i * k2_ + j] * yf[i];
        }
        y2_[o] = s > 0 ? s : 0;
    }
    x_pos_ = (x_pos_ + 1) % k1_;
    y1_pos_ = (y1_pos_ + 1) % y1_len;

    // GRU step (PyTorch gate order r, z, n).
    auto gru = [&](const std::vector<float>& wih, const std::vector<float>& whh, const std::vector<float>& bih,
                   const std::vector<float>& bhh, const float* in, int n_in, std::vector<float>& h) {
        for (int g = 0; g < 3 * H; ++g) {
            float a = bih[g], b = bhh[g];
            const float* wi = &wih[static_cast<size_t>(g) * n_in];
            const float* wh = &whh[static_cast<size_t>(g) * H];
            for (int i = 0; i < n_in; ++i) a += wi[i] * in[i];
            for (int i = 0; i < H; ++i) b += wh[i] * h[i];
            gi_[g] = a;
            gh_[g] = b;
        }
        for (int j = 0; j < H; ++j) {
            float r = sigmoid(gi_[j] + gh_[j]);
            float z = sigmoid(gi_[H + j] + gh_[H + j]);
            float n = std::tanh(gi_[2 * H + j] + r * gh_[2 * H + j]);
            h[j] = (1.f - z) * n + z * h[j];
        }
    };
    gru(wih_, whh_, bih_, bhh_, y2_.data(), C, h_);
    if (layers_ == 2) gru(wih2_, whh2_, bih2_, bhh2_, h_.data(), H, h2_);
    const std::vector<float>& top = layers_ == 2 ? h2_ : h_;
    for (int o = 0; o < n_out_; ++o) {
        float s = ob_[o];
        const float* w = &ow_[static_cast<size_t>(o) * H];
        for (int j = 0; j < H; ++j) s += w[j] * top[j];
        out_[o] = s;
    }
    return out_.data();
}

}  // namespace lj::music::detail
