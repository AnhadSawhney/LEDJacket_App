// Small radix-2 FFT for real input. Precomputed tables, no allocation per call.
#pragma once

#include <complex>
#include <vector>

namespace lj::music::detail {

class RealFFT {
public:
    explicit RealFFT(int n);

    int size() const { return n_; }
    int bins() const { return n_ / 2 + 1; }

    // `in` has size() samples. `out` receives bins() complex values.
    void forward(const float* in, std::complex<float>* out);

private:
    int n_;
    int half_;
    std::vector<int> bitrev_;
    std::vector<std::complex<float>> twiddle_;   // for the half-size complex FFT
    std::vector<std::complex<float>> post_;      // for splitting the packed result
    std::vector<std::complex<float>> buf_;
};

}  // namespace lj::music::detail
