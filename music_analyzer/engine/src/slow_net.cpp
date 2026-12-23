#include "slow_net.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>

namespace lj::music::detail {

namespace {

float sigmoid(float x) { return 1.f / (1.f + std::exp(-x)); }

// Same container as .ljnet (music_net.cpp) with magic "LJSN".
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

// numpy's round(): half to even (the default floating-point rounding mode).
int round_even(double v) { return static_cast<int>(std::nearbyint(v)); }

}  // namespace

bool SlowNet::load(const std::string& path, std::string& error) {
    loaded_ = false;
    Reader r;
    r.f.open(std::filesystem::path(reinterpret_cast<const char8_t*>(path.c_str())), std::ios::binary);
    if (!r.f) {
        error = "cannot open " + path;
        return false;
    }
    if (r.str(4) != "LJSN" || r.u32() != 1) {
        error = "not an LJSN v1 model";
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
    n_feat_ = static_cast<int>(num("n_feat", kFeat));
    proj_ = static_cast<int>(num("proj", 96));
    hidden_ = static_cast<int>(num("hidden", 128));
    drop_thr_ = static_cast<float>(num("drop_threshold", 0.7));
    rel_thr_ = static_cast<float>(num("release_threshold", 0.7));
    temper_ = static_cast<float>(num("temper", 1.0));
    n_out_ = static_cast<int>(num("n_out", kNumOut));
    tension_ = hdr.count("kind") && hdr["kind"] == "tension";
    auto list = [&](const char* k) {
        std::vector<double> v;
        if (!hdr.count(k)) return v;
        std::istringstream in(hdr[k]);
        std::string tok;
        while (std::getline(in, tok, ',')) v.push_back(std::stod(tok));
        return v;
    };
    clock_.clear();
    for (double v : list("clock")) clock_.push_back(static_cast<int>(v));
    tt_edges_.clear();
    for (double v : list("tt_edges")) tt_edges_.push_back(static_cast<int>(v));
    prior_ttd_.clear();
    for (double v : list("prior_ttd")) prior_ttd_.push_back(static_cast<float>(v));
    prior_ttr_.clear();
    for (double v : list("prior_ttr")) prior_ttr_.push_back(static_cast<float>(v));
    aux_ = tension_ && num("n_aux", 0) == kNumAux;
    const int want_out = (aux_ ? static_cast<int>(kNumAux) : 0) + (tension_ ? 9 + 2 * static_cast<int>(tt_edges_.size()) : static_cast<int>(kNumOut));
    if (n_feat_ != kFeat + 2 * static_cast<int>(clock_.size()) || n_out_ != want_out || (tension_ && tt_edges_.empty()) ||
        num("n_slot", 4) != 4 || num("n_build", 12) != 12 || (hdr.count("bands") && hdr["bands"] != "0:10,10:36,36:64")) {
        error = "slow model feature layout does not match this build";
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
    const size_t F = n_feat_, P = proj_, H = hidden_;
    if (!take("inp.weight", P * F, iw_) || !take("inp.bias", P, ib_) ||
        !take("gru.weight_ih_l0", 3 * H * P, wih_) || !take("gru.weight_hh_l0", 3 * H * H, whh_) ||
        !take("gru.bias_ih_l0", 3 * H, bih_) || !take("gru.bias_hh_l0", 3 * H, bhh_) ||
        !take("out.weight", static_cast<size_t>(n_out_) * H, ow_) || !take("out.bias", n_out_, ob_))
        return false;
    p_.assign(P, 0.f);
    h_.assign(H, 0.f);
    gi_.assign(3 * H, 0.f);
    gh_.assign(3 * H, 0.f);
    out_.assign(n_out_, 0.f);
    f_.assign(F, 0.f);
    xs_.assign(kMel, 0.f);
    flux_.assign(static_cast<size_t>(kMaxBeatFrames) * 3, 0.f);
    lv_.assign(kMaxBeatFrames, 0.f);
    prev_x_.assign(kMel, 0.f);
    loaded_ = true;
    reset();
    return true;
}

void SlowNet::reset() {
    std::fill(h_.begin(), h_.end(), 0.f);
    std::fill(out_.begin(), out_.end(), 0.f);
    std::fill(xs_.begin(), xs_.end(), 0.f);
    n_frames_ = 0;
    in_beat_ = false;
    have_prev_ = false;
    beat_index_ = 0;
    ref_ = -120.f;
    abs_frame_ = 0;
    beat_start_ = 0;
}

void SlowNet::frame(const float* x, float level_db) {
    if (!loaded_) return;
    float fb[3] = {0, 0, 0};
    for (int b = 0; b < 3; ++b) {
        double s = 0;
        for (int i = bands_[b].first; i < bands_[b].second; ++i)
            s += have_prev_ ? std::max(0.f, x[i] - prev_x_[i]) : 0.f;
        fb[b] = static_cast<float>(s);
    }
    std::copy(x, x + kMel, prev_x_.begin());
    have_prev_ = true;
    ++abs_frame_;
    if (!in_beat_ || n_frames_ >= kMaxBeatFrames) return;
    for (int i = 0; i < kMel; ++i) xs_[i] += x[i];
    for (int b = 0; b < 3; ++b) flux_[static_cast<size_t>(n_frames_) * 3 + b] = fb[b];
    lv_[n_frames_] = level_db;
    ++n_frames_;
}

bool SlowNet::beat(int bar_pos) {
    if (!loaded_) return false;
    const int L = n_frames_;
    const int a = beat_start_;
    const bool had = in_beat_ && L >= 2;
    // Start the next beat (this hop's frame belongs to it).
    auto restart = [&] {
        in_beat_ = true;
        n_frames_ = 0;
        beat_start_ = abs_frame_;
        std::fill(xs_.begin(), xs_.end(), 0.f);
    };
    if (!had) {
        restart();
        cur_bar_ = bar_pos;
        return false;
    }

    float* f = f_.data();
    std::fill(f_.begin(), f_.end(), 0.f);
    // Beat-mean log-mel.
    for (int i = 0; i < kMel; ++i) f[i] = xs_[i] / L;
    // Level against a causal running peak that falls 0.05 dB per beat, and absolute level.
    double lsum = 0;
    for (int j = 0; j < L; ++j) lsum += lv_[j];
    const float lvl = static_cast<float>(lsum / L);
    ref_ = std::max(lvl, ref_ - 0.05f);
    f[64] = std::clamp((lvl - ref_) / 20.f, -3.f, 0.f);
    f[65] = std::clamp((lvl + 40.f) / 40.f, -1.f, 1.f);
    // Sub-beat flux pattern: max over each quarter of the band's flux per bin.
    int edges[5];
    for (int s = 0; s <= 4; ++s) edges[s] = round_even(a + L * s / 4.0) - a;
    int k = 66;
    for (int b = 0; b < 3; ++b) {
        const float w = static_cast<float>(bands_[b].second - bands_[b].first);
        for (int s = 0; s < 4; ++s) {
            int e0 = std::clamp(edges[s], 0, L), e1 = std::clamp(std::max(edges[s + 1], edges[s] + 1), 0, L);
            float mx = 0.f;
            bool any = false;
            for (int j = e0; j < e1; ++j) {
                float v = flux_[static_cast<size_t>(j) * 3 + b];
                mx = any ? std::max(mx, v) : v;
                any = true;
            }
            f[k++] = any ? mx / w : 0.f;
        }
    }
    // Bar position one-hot and tempo.
    f[k + (cur_bar_ & 3)] = 1.f;
    f[k + 4] = (60.f * 100.f / static_cast<float>(L)) / 200.f;
    // Onset counts within the beat in the mid and high bands (rolls).
    for (int b = 1; b < 3; ++b) {
        const float w = static_cast<float>(bands_[b].second - bands_[b].first);
        int cnt = 0;
        for (int j = 1; j + 1 < L; ++j) {
            float o0 = flux_[static_cast<size_t>(j - 1) * 3 + b] / w, o1 = flux_[static_cast<size_t>(j) * 3 + b] / w,
                  o2 = flux_[static_cast<size_t>(j + 1) * 3 + b] / w;
            if (o1 > o0 && o1 >= o2 && o1 > 0.25f) ++cnt;
        }
        f[k + 5 + (b - 1)] = std::min(cnt, 8) / 8.f;
    }
    // Brightness: centroid of exp(mel) over the 64 bands.
    {
        float mx = f[0];
        for (int i = 1; i < kMel; ++i) mx = std::max(mx, f[i]);
        double ps = 0, pw = 0;
        for (int i = 0; i < kMel; ++i) {
            double p = std::exp(double(f[i]) - mx);
            ps += p;
            pw += p * i;
        }
        f[k + 7] = static_cast<float>(pw / ps / 64.0);
    }
    // Build-up descriptors from the per-beat history.
    const int kb = kFeat - 12;  // 83
    const int i = beat_index_;
    std::array<float, 3> m3{};
    for (int b = 0; b < 3; ++b) {
        double s = 0;
        for (int q = bands_[b].first; q < bands_[b].second; ++q) s += f[q];
        m3[b] = static_cast<float>(s / (bands_[b].second - bands_[b].first));
    }
    m3_[i % kHist] = m3;
    cen_[i % kHist] = f[kb + 2];
    oc_[i % kHist] = f[kb];
    auto past = [&](int lag) { return std::max(i - lag, 0) % kHist; };
    for (int j = 0; j < 2; ++j) {
        const int lag = j == 0 ? 8 : 32;
        const auto& pm = m3_[past(lag)];
        for (int b = 0; b < 3; ++b) f[kb + 3 + 3 * j + b] = std::clamp(m3[b] - pm[b], -3.f, 3.f);
    }
    f[kb + 9] = f[kb + 2] - cen_[past(8)];
    f[kb + 10] = f[kb] - oc_[past(4)];
    {
        const int n = std::min(i + 1, kHist);
        double s = 0;
        for (int q = 0; q < n; ++q) s += m3_[(i - q) % kHist][0];
        f[kb + 11] = std::clamp(m3[0] - static_cast<float>(s / n), -3.f, 3.f);
    }

    // Phrase clock (tension models): a free-running beat counter as sin/cos per phrase length.
    for (size_t c = 0; c < clock_.size(); ++c) {
        const double ph = 2.0 * 3.14159265358979323846 * i / clock_[c];
        f[kFeat + 2 * c] = static_cast<float>(std::sin(ph));
        f[kFeat + 2 * c + 1] = static_cast<float>(std::cos(ph));
    }

    step(f);
    ++beat_index_;
    restart();
    cur_bar_ = bar_pos;
    return true;
}

const float* SlowNet::step(const float* feat) {
    const int F = n_feat_, P = proj_, H = hidden_;
    for (int o = 0; o < P; ++o) {
        float s = ib_[o];
        const float* w = &iw_[static_cast<size_t>(o) * F];
        for (int i = 0; i < F; ++i) s += w[i] * feat[i];
        p_[o] = s > 0 ? s : 0;
    }
    for (int g = 0; g < 3 * H; ++g) {
        float a = bih_[g], b = bhh_[g];
        const float* wi = &wih_[static_cast<size_t>(g) * P];
        const float* wh = &whh_[static_cast<size_t>(g) * H];
        for (int i = 0; i < P; ++i) a += wi[i] * p_[i];
        for (int i = 0; i < H; ++i) b += wh[i] * h_[i];
        gi_[g] = a;
        gh_[g] = b;
    }
    for (int j = 0; j < H; ++j) {
        float r = sigmoid(gi_[j] + gh_[j]);
        float z = sigmoid(gi_[H + j] + gh_[H + j]);
        float n = std::tanh(gi_[2 * H + j] + r * gh_[2 * H + j]);
        h_[j] = (1.f - z) * n + z * h_[j];
    }
    for (int o = 0; o < n_out_; ++o) {
        float s = ob_[o];
        const float* w = &ow_[static_cast<size_t>(o) * H];
        for (int j = 0; j < H; ++j) s += w[j] * h_[j];
        out_[o] = s;
    }
    return out_.data();
}

}  // namespace lj::music::detail
