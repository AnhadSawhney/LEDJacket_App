#include "audio_sources.h"

#include <windows.h>
#include <initguid.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <mmreg.h>
#include <propkeydef.h>
#include <functiondiscoverykeys_devpkey.h>

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>

#include "ledjacket/music/wav_reader.h"

namespace {

std::string narrow(const wchar_t* w) {
    if (!w) return {};
    int n = WideCharToMultiByte(CP_UTF8, 0, w, -1, nullptr, 0, nullptr, nullptr);
    std::string s(n > 0 ? n - 1 : 0, '\0');
    if (n > 0) WideCharToMultiByte(CP_UTF8, 0, w, -1, s.data(), n, nullptr, nullptr);
    return s;
}

template <class T>
void safe_release(T*& p) {
    if (p) {
        p->Release();
        p = nullptr;
    }
}

double now_seconds() {
    using namespace std::chrono;
    return duration<double>(steady_clock::now().time_since_epoch()).count();
}

// ------------------------------------------------------------------------------------

class LoopbackSource final : public AudioSource {
public:
    ~LoopbackSource() override { stop(); }

    bool start(std::string&) override {
        running_ = true;
        set_description("Loopback: opening default output device...");
        thread_ = std::thread([this] { thread_main(); });
        return true;
    }
    void stop() override {
        running_ = false;
        if (thread_.joinable()) thread_.join();
    }

private:
    void thread_main() {
        CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        while (running_) {
            std::string err;
            if (!run_device(err)) {
                set_description("Loopback: " + err + " (retrying)");
                for (int i = 0; i < 10 && running_; ++i) Sleep(100);
            }
        }
        CoUninitialize();
    }

    static std::wstring default_device_id(IMMDeviceEnumerator* en) {
        IMMDevice* dev = nullptr;
        std::wstring id;
        if (SUCCEEDED(en->GetDefaultAudioEndpoint(eRender, eConsole, &dev))) {
            LPWSTR s = nullptr;
            if (SUCCEEDED(dev->GetId(&s))) {
                id = s;
                CoTaskMemFree(s);
            }
        }
        safe_release(dev);
        return id;
    }

    // Opens the current default output device and captures until it fails, the default
    // device changes, or stop() is called. Returns false on error.
    bool run_device(std::string& err) {
        IMMDeviceEnumerator* en = nullptr;
        IMMDevice* dev = nullptr;
        IAudioClient* client = nullptr;
        IAudioCaptureClient* cap = nullptr;
        WAVEFORMATEX* wf = nullptr;
        bool ok = false;
        std::wstring dev_id;
        std::string dev_name = "default output";

        HRESULT hr = CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                                      __uuidof(IMMDeviceEnumerator), reinterpret_cast<void**>(&en));
        if (FAILED(hr)) { err = "no device enumerator"; goto done; }
        hr = en->GetDefaultAudioEndpoint(eRender, eConsole, &dev);
        if (FAILED(hr)) { err = "no default output device"; goto done; }
        {
            LPWSTR s = nullptr;
            if (SUCCEEDED(dev->GetId(&s))) {
                dev_id = s;
                CoTaskMemFree(s);
            }
            IPropertyStore* props = nullptr;
            if (SUCCEEDED(dev->OpenPropertyStore(STGM_READ, &props))) {
                PROPVARIANT v;
                PropVariantInit(&v);
                if (SUCCEEDED(props->GetValue(PKEY_Device_FriendlyName, &v)) && v.vt == VT_LPWSTR)
                    dev_name = narrow(v.pwszVal);
                PropVariantClear(&v);
                props->Release();
            }
        }
        hr = dev->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr, reinterpret_cast<void**>(&client));
        if (FAILED(hr)) { err = "cannot activate audio client"; goto done; }
        hr = client->GetMixFormat(&wf);
        if (FAILED(hr)) { err = "no mix format"; goto done; }
        hr = client->Initialize(AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_LOOPBACK, 1000000 /* 100 ms */, 0, wf,
                                nullptr);
        if (FAILED(hr)) { err = "loopback initialise failed"; goto done; }
        hr = client->GetService(__uuidof(IAudioCaptureClient), reinterpret_cast<void**>(&cap));
        if (FAILED(hr)) { err = "no capture client"; goto done; }

        {
            const int channels = wf->nChannels;
            const int rate = static_cast<int>(wf->nSamplesPerSec);
            const int bits = wf->wBitsPerSample;
            bool is_float = wf->wFormatTag == WAVE_FORMAT_IEEE_FLOAT;
            if (wf->wFormatTag == WAVE_FORMAT_EXTENSIBLE) {
                auto* ext = reinterpret_cast<WAVEFORMATEXTENSIBLE*>(wf);
                is_float = ext->SubFormat.Data1 == WAVE_FORMAT_IEEE_FLOAT;  // subformat GUIDs share this layout
            }
            sample_rate = rate;
            ring.drain();
            ++generation;
            char buf[256];
            snprintf(buf, sizeof buf, "Loopback: %s (%d Hz, %d ch, %s %d-bit)", dev_name.c_str(), rate, channels,
                     is_float ? "float" : "int", bits);
            set_description(buf);

            hr = client->Start();
            if (FAILED(hr)) { err = "start failed"; goto done; }

            std::vector<float> stereo;
            double last_audio = now_seconds();
            double silence_written = 0;  // seconds of synthetic silence since last real audio
            double last_device_check = last_audio;
            while (running_) {
                Sleep(5);
                UINT32 packet = 0;
                hr = cap->GetNextPacketSize(&packet);
                if (FAILED(hr)) { err = "device lost"; goto stopped; }
                bool got = false;
                while (packet > 0) {
                    BYTE* data = nullptr;
                    UINT32 frames = 0;
                    DWORD flags = 0;
                    hr = cap->GetBuffer(&data, &frames, &flags, nullptr, nullptr);
                    if (FAILED(hr)) { err = "device lost"; goto stopped; }
                    stereo.resize(size_t(frames) * 2);
                    if (flags & AUDCLNT_BUFFERFLAGS_SILENT) {
                        std::fill(stereo.begin(), stereo.end(), 0.f);
                    } else {
                        for (UINT32 f = 0; f < frames; ++f) {
                            for (int c = 0; c < 2; ++c) {
                                int src = std::min(c, channels - 1);
                                float v = 0.f;
                                if (is_float && bits == 32) {
                                    v = reinterpret_cast<const float*>(data)[size_t(f) * channels + src];
                                } else if (bits == 16) {
                                    v = reinterpret_cast<const int16_t*>(data)[size_t(f) * channels + src] / 32768.f;
                                } else if (bits == 32) {
                                    v = reinterpret_cast<const int32_t*>(data)[size_t(f) * channels + src] / 2147483648.f;
                                }
                                stereo[size_t(f) * 2 + c] = v;
                            }
                        }
                    }
                    ring.write(stereo.data(), stereo.size());
                    cap->ReleaseBuffer(frames);
                    got = true;
                    hr = cap->GetNextPacketSize(&packet);
                    if (FAILED(hr)) { err = "device lost"; goto stopped; }
                }
                double t = now_seconds();
                if (got) {
                    last_audio = t;
                    silence_written = 0;
                } else if (t - last_audio > 0.03) {
                    // Windows sends no loopback packets while nothing plays. Feed silence so
                    // the analysis clock (and the scrolling graphs) keep moving.
                    double due = (t - last_audio) - silence_written;
                    size_t frames = static_cast<size_t>(due * rate);
                    if (frames > 0) {
                        stereo.assign(frames * 2, 0.f);
                        ring.write(stereo.data(), stereo.size());
                        silence_written += double(frames) / rate;
                    }
                }
                if (t - last_device_check > 1.0) {
                    last_device_check = t;
                    if (default_device_id(en) != dev_id) {
                        ok = true;  // reopen on the new default device
                        goto stopped;
                    }
                }
            }
            ok = true;
        stopped:
            client->Stop();
        }
    done:
        if (wf) CoTaskMemFree(wf);
        safe_release(cap);
        safe_release(client);
        safe_release(dev);
        safe_release(en);
        return ok;
    }

    std::atomic<bool> running_{false};
    std::thread thread_;
};

// ------------------------------------------------------------------------------------

class FileSource final : public AudioSource {
public:
    FileSource(std::string path, double start) : path_(std::move(path)), start_(start) {}
    ~FileSource() override { stop(); }

    bool start(std::string& error) override {
        if (!lj::music::read_wav(path_, wav_, error)) return false;
        sample_rate = wav_.sample_rate;
        ++generation;
        std::string name = path_;
        size_t slash = name.find_last_of("/\\");
        if (slash != std::string::npos) name = name.substr(slash + 1);
        char buf[512];
        snprintf(buf, sizeof buf, "File (silent, real-time): %s (%d Hz, %d ch, %.0f s)", name.c_str(),
                 wav_.sample_rate, wav_.channels, double(wav_.frames()) / wav_.sample_rate);
        set_description(buf);
        running_ = true;
        thread_ = std::thread([this] { thread_main(); });
        return true;
    }
    void stop() override {
        running_ = false;
        if (thread_.joinable()) thread_.join();
    }

private:
    void thread_main() {
        const size_t frames = wav_.frames();
        const int ch = wav_.channels;
        size_t pos = std::min(frames, static_cast<size_t>(start_ * wav_.sample_rate));
        const double t0 = now_seconds();
        uint64_t sent = 0;
        std::vector<float> stereo;
        while (running_) {
            Sleep(5);
            uint64_t due = static_cast<uint64_t>((now_seconds() - t0) * wav_.sample_rate);
            if (due <= sent) continue;
            size_t n = static_cast<size_t>(due - sent);
            stereo.resize(n * 2);
            for (size_t i = 0; i < n; ++i) {
                if (pos >= frames) pos = 0;  // loop
                const float* s = &wav_.samples[pos * ch];
                stereo[i * 2] = s[0];
                stereo[i * 2 + 1] = ch > 1 ? s[1] : s[0];
                ++pos;
            }
            ring.write(stereo.data(), stereo.size());
            sent = due;
        }
    }

    std::string path_;
    double start_;
    lj::music::WavData wav_;
    std::atomic<bool> running_{false};
    std::thread thread_;
};

}  // namespace

std::unique_ptr<AudioSource> make_loopback_source() { return std::make_unique<LoopbackSource>(); }

std::unique_ptr<AudioSource> make_file_source(const std::string& path, double start_seconds) {
    return std::make_unique<FileSource>(path, start_seconds);
}
