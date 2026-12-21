// Audio sources for the desktop music viewer. Each source runs its own thread and
// writes interleaved stereo float samples into a lock-free ring buffer that the
// analysis thread reads. The audio side never waits on the analysis side.
#pragma once

#include <atomic>
#include <cstddef>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

// Single-producer, single-consumer ring of floats.
class SampleRing {
public:
    explicit SampleRing(size_t capacity_pow2) : buf_(capacity_pow2), mask_(capacity_pow2 - 1) {}
    size_t write(const float* data, size_t n) {
        size_t w = w_.load(std::memory_order_relaxed);
        size_t r = r_.load(std::memory_order_acquire);
        size_t space = buf_.size() - (w - r);
        if (n > space) n = space;  // drop what does not fit (reader stalled)
        for (size_t i = 0; i < n; ++i) buf_[(w + i) & mask_] = data[i];
        w_.store(w + n, std::memory_order_release);
        return n;
    }
    size_t read(float* data, size_t n) {
        size_t r = r_.load(std::memory_order_relaxed);
        size_t w = w_.load(std::memory_order_acquire);
        size_t avail = w - r;
        if (n > avail) n = avail;
        for (size_t i = 0; i < n; ++i) data[i] = buf_[(r + i) & mask_];
        r_.store(r + n, std::memory_order_release);
        return n;
    }
    // Reader side: throw away everything buffered.
    void drain() { r_.store(w_.load(std::memory_order_acquire), std::memory_order_release); }

private:
    std::vector<float> buf_;
    size_t mask_;
    std::atomic<size_t> w_{0}, r_{0};
};

class AudioSource {
public:
    virtual ~AudioSource() = default;
    virtual bool start(std::string& error) = 0;
    virtual void stop() = 0;

    // Stereo float frames. Format may change when a device is reopened; `generation`
    // increments each time, so the reader knows to reset its analysis.
    SampleRing ring{1 << 19};
    std::atomic<int> sample_rate{48000};
    std::atomic<int> generation{0};

    std::string description() const {
        std::lock_guard<std::mutex> lock(desc_mutex_);
        return description_;
    }

protected:
    void set_description(const std::string& d) {
        std::lock_guard<std::mutex> lock(desc_mutex_);
        description_ = d;
    }

private:
    mutable std::mutex desc_mutex_;
    std::string description_;
};

// WASAPI loopback of the default output device: whatever the computer is playing.
std::unique_ptr<AudioSource> make_loopback_source();

// A WAV file streamed in real time (silently) and looped, as if it were playing.
std::unique_ptr<AudioSource> make_file_source(const std::string& path, double start_seconds);
