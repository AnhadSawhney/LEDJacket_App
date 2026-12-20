#include "fft.h"

#include <cassert>
#include <cmath>
#include <numbers>

namespace lj::music::detail {

// A real FFT of length n is computed as a complex FFT of length n/2 on the packed
// sequence z[k] = x[2k] + i x[2k+1], followed by a split step.

RealFFT::RealFFT(int n) : n_(n), half_(n / 2) {
    assert(n >= 4 && (n & (n - 1)) == 0);
    int bits = 0;
    while ((1 << bits) < half_) ++bits;
    bitrev_.resize(half_);
    for (int i = 0; i < half_; ++i) {
        int r = 0;
        for (int b = 0; b < bits; ++b) r |= ((i >> b) & 1) << (bits - 1 - b);
        bitrev_[i] = r;
    }
    twiddle_.resize(half_ / 2 > 0 ? half_ / 2 : 1);
    for (int k = 0; k < half_ / 2; ++k) {
        double a = -2.0 * std::numbers::pi * k / half_;
        twiddle_[k] = {static_cast<float>(std::cos(a)), static_cast<float>(std::sin(a))};
    }
    post_.resize(half_);
    for (int k = 0; k < half_; ++k) {
        double a = -2.0 * std::numbers::pi * k / n_;
        post_[k] = {static_cast<float>(std::cos(a)), static_cast<float>(std::sin(a))};
    }
    buf_.resize(half_);
}

void RealFFT::forward(const float* in, std::complex<float>* out) {
    const int m = half_;
    for (int i = 0; i < m; ++i) buf_[bitrev_[i]] = {in[2 * i], in[2 * i + 1]};

    for (int len = 2; len <= m; len <<= 1) {
        const int halfLen = len / 2;
        const int step = m / len;
        for (int start = 0; start < m; start += len) {
            for (int j = 0; j < halfLen; ++j) {
                std::complex<float> w = twiddle_[j * step];
                std::complex<float> u = buf_[start + j];
                std::complex<float> v = buf_[start + j + halfLen] * w;
                buf_[start + j] = u + v;
                buf_[start + j + halfLen] = u - v;
            }
        }
    }

    // Split: X[k] = (Z[k] + conj(Z[m-k]))/2 + W^k (Z[k] - conj(Z[m-k]))/(2i)
    out[0] = {buf_[0].real() + buf_[0].imag(), 0.f};
    out[m] = {buf_[0].real() - buf_[0].imag(), 0.f};
    for (int k = 1; k < m; ++k) {
        std::complex<float> zk = buf_[k];
        std::complex<float> zc = std::conj(buf_[m - k]);
        std::complex<float> even = 0.5f * (zk + zc);
        std::complex<float> odd = std::complex<float>(0.f, -0.5f) * (zk - zc);
        out[k] = even + post_[k] * odd;
    }
}

}  // namespace lj::music::detail
