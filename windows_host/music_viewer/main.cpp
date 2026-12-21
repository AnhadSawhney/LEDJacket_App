// LEDJacket music viewer: a Windows dev harness for the music analysis core.
//
// Captures whatever the computer is playing (WASAPI loopback of the default output
// device), runs lj::music::Analyzer on it, and draws the MusicState stream as meters
// and scrolling graphs with Direct2D.
//
//   music_viewer.exe                           live loopback capture
//   music_viewer.exe --file song.wav [--start 60]
//                                              stream a WAV silently in real time
//   options: --span 8            seconds of history on screen
//            --snapshot out.png --snapshot-at 20,40  save PNGs at those times (s)
//            --exit              quit after the last snapshot
//            --size 1600x1000    initial window size (DIPs)
//
// Keys: F12 snapshot, Space pause, Up / Down tempo x2 / /2, R reset analysis.

#include <windows.h>
#include <d2d1.h>
#include <dwrite.h>
#include <shellapi.h>
#include <wincodec.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "audio_sources.h"
#include "ledjacket/music/analyzer.h"

using lj::music::MusicState;

namespace {

// ---------------------------------------------------------------------------------------
// Options

struct Options {
    std::string file;
    double start = 0;
    double span = 8;
    std::string snapshot;
    std::vector<double> snapshot_at;
    bool exit_after = false;
    int width = 1600, height = 1000;
    std::string model;  // .ljnet; default: music.ljnet next to the exe, if present
    std::string structure;  // .ljslow; default: structure.ljslow next to the exe, if present
    std::string beat_model; // dedicated beat .ljnet; default: beat.ljnet next to the exe, if present
};

std::string g_model_path;  // read by the analysis thread
std::string g_structure_path;
std::string g_beat_model_path;

std::string narrow(const wchar_t* w) {
    int n = WideCharToMultiByte(CP_UTF8, 0, w, -1, nullptr, 0, nullptr, nullptr);
    std::string s(n > 0 ? n - 1 : 0, '\0');
    if (n > 0) WideCharToMultiByte(CP_UTF8, 0, w, -1, s.data(), n, nullptr, nullptr);
    return s;
}

std::wstring widen(const std::string& s) {
    int n = MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, nullptr, 0);
    std::wstring w(n > 0 ? n - 1 : 0, L'\0');
    if (n > 0) MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, w.data(), n);
    return w;
}

Options parse_options() {
    Options o;
    int argc = 0;
    LPWSTR* argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    for (int i = 1; i < argc; ++i) {
        std::string a = narrow(argv[i]);
        auto next = [&]() { return i + 1 < argc ? narrow(argv[++i]) : std::string(); };
        if (a == "--file") o.file = next();
        else if (a == "--start") o.start = atof(next().c_str());
        else if (a == "--span") o.span = std::clamp(atof(next().c_str()), 2.0, 60.0);
        else if (a == "--snapshot") o.snapshot = next();
        else if (a == "--exit") o.exit_after = true;
        else if (a == "--model") o.model = next();
        else if (a == "--structure") o.structure = next();
        else if (a == "--beat-model") o.beat_model = next();
        else if (a == "--size") sscanf(next().c_str(), "%dx%d", &o.width, &o.height);
        else if (a == "--snapshot-at") {
            std::string list = next();
            size_t p = 0;
            while (p < list.size()) {
                size_t q = list.find(',', p);
                if (q == std::string::npos) q = list.size();
                o.snapshot_at.push_back(atof(list.substr(p, q - p).c_str()));
                p = q + 1;
            }
        }
    }
    LocalFree(argv);
    if (o.model.empty()) {
        wchar_t exe[MAX_PATH];
        GetModuleFileNameW(nullptr, exe, MAX_PATH);
        std::wstring dir(exe);
        dir = dir.substr(0, dir.find_last_of(L"\\/") + 1);
        std::string cand = narrow((dir + L"music.ljnet").c_str());
        if (GetFileAttributesW((dir + L"music.ljnet").c_str()) != INVALID_FILE_ATTRIBUTES) o.model = cand;
    }
    if (o.structure.empty()) {
        wchar_t exe[MAX_PATH];
        GetModuleFileNameW(nullptr, exe, MAX_PATH);
        std::wstring dir(exe);
        dir = dir.substr(0, dir.find_last_of(L"\\/") + 1);
        if (GetFileAttributesW((dir + L"structure.ljslow").c_str()) != INVALID_FILE_ATTRIBUTES)
            o.structure = narrow((dir + L"structure.ljslow").c_str());
        if (o.beat_model.empty() && GetFileAttributesW((dir + L"beat.ljnet").c_str()) != INVALID_FILE_ATTRIBUTES)
            o.beat_model = narrow((dir + L"beat.ljnet").c_str());
    }
    std::sort(o.snapshot_at.begin(), o.snapshot_at.end());
    return o;
}

// ---------------------------------------------------------------------------------------
// Analysis thread and the history it shares with the UI

struct Shared {
    std::mutex m;
    std::vector<MusicState> ring;  // fixed capacity
    size_t head = 0, count = 0;
    float cpu_fraction = 0.f;      // analysis time / audio time
    std::atomic<int> nudge{0};     // +1 = tempo x2, -1 = tempo /2
    std::atomic<bool> reset{false};

    void clear() {
        std::lock_guard<std::mutex> lock(m);
        head = count = 0;
    }
    void push(const MusicState& s) {
        ring[head] = s;
        head = (head + 1) % ring.size();
        count = std::min(count + 1, ring.size());
    }
    // Copies states newer than `since` (audio time) into `out`, oldest first.
    void copy_since(double since, std::vector<MusicState>& out, float& cpu) {
        std::lock_guard<std::mutex> lock(m);
        out.clear();
        cpu = cpu_fraction;
        size_t n = 0;
        while (n < count) {
            const MusicState& s = ring[(head + ring.size() - 1 - n) % ring.size()];
            if (s.time < since) break;
            ++n;
        }
        out.reserve(n);
        for (size_t i = n; i-- > 0;) out.push_back(ring[(head + ring.size() - 1 - i) % ring.size()]);
    }
};

void analysis_main(AudioSource* src, Shared* sh, std::atomic<bool>* running) {
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_ABOVE_NORMAL);
    int gen = -1;
    std::unique_ptr<lj::music::Analyzer> analyzer;
    std::vector<float> buf(2048 * 2);
    double busy = 0, audio = 0;
    auto on_hop = [&](const MusicState& s) {
        std::lock_guard<std::mutex> lock(sh->m);
        sh->push(s);
    };
    while (*running) {
        if (src->generation.load() != gen || !analyzer) {
            gen = src->generation.load();
            lj::music::AnalyzerConfig cfg;
            cfg.sample_rate = src->sample_rate.load();
            analyzer = std::make_unique<lj::music::Analyzer>(cfg);
            if (!g_model_path.empty()) {
                std::string err;
                const bool model_ok = analyzer->load_model(g_model_path, err);
                if (!model_ok) OutputDebugStringA(("model: " + err + "\n").c_str());
                else if (!g_structure_path.empty() && !analyzer->load_structure_model(g_structure_path, err))
                    OutputDebugStringA(("structure model: " + err + "\n").c_str());
                if (model_ok && !g_beat_model_path.empty() && !analyzer->load_beat_model(g_beat_model_path, err))
                    OutputDebugStringA(("beat model: " + err + "\n").c_str());
            }
            sh->clear();
        }
        if (sh->reset.exchange(false)) {
            analyzer->reset();
            sh->clear();
        }
        int nudge = sh->nudge.exchange(0);
        if (nudge > 0) analyzer->nudge_tempo(2.0);
        if (nudge < 0) analyzer->nudge_tempo(0.5);

        size_t n = src->ring.read(buf.data(), buf.size());
        if (n == 0) {
            Sleep(2);
            continue;
        }
        auto t0 = std::chrono::steady_clock::now();
        analyzer->process(buf.data(), n / 2, 2, on_hop);
        busy += std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        audio += double(n / 2) / analyzer->sample_rate();
        if (audio > 1.0) {
            std::lock_guard<std::mutex> lock(sh->m);
            sh->cpu_fraction = static_cast<float>(busy / audio);
            busy = audio = 0;
        }
    }
}

// ---------------------------------------------------------------------------------------
// Drawing

D2D1_COLOR_F rgb(uint32_t hex, float a = 1.f) {
    return D2D1::ColorF(((hex >> 16) & 255) / 255.f, ((hex >> 8) & 255) / 255.f, (hex & 255) / 255.f, a);
}

const uint32_t kBg = 0x0d0f14, kPanel = 0x161a22, kGrid = 0x262c38, kText = 0xc9ced8, kDim = 0x7b8394;
const uint32_t kBandColors[7] = {0xe5484d, 0xf76b15, 0xffc53d, 0x7ed957, 0x29c5c9, 0x4f8cff, 0xb57cff};
const uint32_t kKick = 0xff6b3d, kSnare = 0xffd23d, kHat = 0x45d6e6, kBeat = 0xf2f4f8, kDown = 0xff4fb0;
const uint32_t kEnergy = 0x4ade80, kTension = 0xffa53d, kRelease = 0xff4d4d, kNovelty = 0xb57cff;
const wchar_t* kBandNames[7] = {L"Sub", L"Bass", L"Low mid", L"Mid", L"High mid", L"Presence", L"Air"};
const wchar_t* kKeyNames[12] = {L"C", L"C#", L"D", L"D#", L"E", L"F", L"F#", L"G", L"G#", L"A", L"A#", L"B"};

struct Fonts {
    IDWriteTextFormat* tiny = nullptr;
    IDWriteTextFormat* label = nullptr;
    IDWriteTextFormat* medium = nullptr;
    IDWriteTextFormat* big = nullptr;
};

struct Frame {
    std::vector<MusicState> states;  // oldest first
    std::string source;
    float cpu = 0;
    float fps = 0;
    bool paused = false;
    double span = 8;
    double future = 1.0;  // seconds of predicted beat grid drawn right of "now"
};

class Painter {
public:
    Painter(ID2D1Factory* f, ID2D1RenderTarget* rt, const Fonts& fonts) : f_(f), rt_(rt), fonts_(fonts) {
        rt_->CreateSolidColorBrush(rgb(0xffffff), &brush_);
    }
    ~Painter() {
        if (brush_) brush_->Release();
    }
    ID2D1SolidColorBrush* brush(uint32_t c, float a = 1.f) {
        brush_->SetColor(rgb(c, a));
        return brush_;
    }
    void fill(D2D1_RECT_F r, uint32_t c, float a = 1.f) { rt_->FillRectangle(r, brush(c, a)); }
    void line(float x0, float y0, float x1, float y1, uint32_t c, float a = 1.f, float w = 1.f) {
        rt_->DrawLine({x0, y0}, {x1, y1}, brush(c, a), w);
    }
    void text(const std::wstring& s, IDWriteTextFormat* fmt, D2D1_RECT_F r, uint32_t c, float a = 1.f,
              DWRITE_TEXT_ALIGNMENT align = DWRITE_TEXT_ALIGNMENT_LEADING) {
        fmt->SetTextAlignment(align);
        rt_->DrawText(s.c_str(), static_cast<UINT32>(s.size()), fmt, r, brush(c, a), D2D1_DRAW_TEXT_OPTIONS_CLIP);
        fmt->SetTextAlignment(DWRITE_TEXT_ALIGNMENT_LEADING);
    }
    void circle(float x, float y, float r, uint32_t c, float a = 1.f) {
        rt_->FillEllipse(D2D1::Ellipse({x, y}, r, r), brush(c, a));
    }
    void ring(float x, float y, float r, uint32_t c, float a = 1.f, float w = 1.f) {
        rt_->DrawEllipse(D2D1::Ellipse({x, y}, r, r), brush(c, a), w);
    }
    // Polyline; if `baseline` >= 0 the area down to it is filled as well.
    void polyline(const std::vector<D2D1_POINT_2F>& pts, uint32_t c, float a, float w, float baseline = -1.f,
                  float fill_alpha = 0.25f) {
        if (pts.size() < 2) return;
        if (baseline >= 0) {
            ID2D1PathGeometry* g = nullptr;
            if (SUCCEEDED(f_->CreatePathGeometry(&g))) {
                ID2D1GeometrySink* s = nullptr;
                g->Open(&s);
                s->BeginFigure({pts.front().x, baseline}, D2D1_FIGURE_BEGIN_FILLED);
                s->AddLines(pts.data(), static_cast<UINT32>(pts.size()));
                s->AddLine({pts.back().x, baseline});
                s->EndFigure(D2D1_FIGURE_END_CLOSED);
                s->Close();
                s->Release();
                rt_->FillGeometry(g, brush(c, fill_alpha));
                g->Release();
            }
        }
        ID2D1PathGeometry* g = nullptr;
        if (SUCCEEDED(f_->CreatePathGeometry(&g))) {
            ID2D1GeometrySink* s = nullptr;
            g->Open(&s);
            s->BeginFigure(pts.front(), D2D1_FIGURE_BEGIN_HOLLOW);
            s->AddLines(pts.data() + 1, static_cast<UINT32>(pts.size() - 1));
            s->EndFigure(D2D1_FIGURE_END_OPEN);
            s->Close();
            s->Release();
            rt_->DrawGeometry(g, brush(c, a), w);
            g->Release();
        }
    }
    ID2D1RenderTarget* rt() { return rt_; }
    const Fonts& fonts() const { return fonts_; }

private:
    ID2D1Factory* f_;
    ID2D1RenderTarget* rt_;
    Fonts fonts_;
    ID2D1SolidColorBrush* brush_ = nullptr;
};

// A plot area over the time axis [t0, t1].
struct TimeAxis {
    D2D1_RECT_F r;
    double t0, t1;
    float x(double t) const { return r.left + static_cast<float>((t - t0) / (t1 - t0)) * (r.right - r.left); }
};

// Magma-like colour map for heat strips.
uint32_t heat(float v) {
    static const float stops[][4] = {{0.00f, 0, 0, 4},       {0.25f, 59, 15, 112},   {0.50f, 140, 41, 129},
                                     {0.75f, 222, 73, 104},  {0.90f, 254, 159, 109}, {1.00f, 252, 253, 191}};
    v = std::clamp(v, 0.f, 1.f);
    for (int i = 1; i < 6; ++i) {
        if (v <= stops[i][0]) {
            float t = (v - stops[i - 1][0]) / (stops[i][0] - stops[i - 1][0]);
            auto mix = [&](int k) { return static_cast<uint32_t>(stops[i - 1][k] + t * (stops[i][k] - stops[i - 1][k])); };
            return (0xffu << 24) | (mix(1) << 16) | (mix(2) << 8) | mix(3);
        }
    }
    return 0xfffcfdbf;
}

void draw_heat(Painter& p, const TimeAxis& ax, D2D1_RECT_F r, const std::vector<MusicState>& st, int rows,
               const std::function<float(const MusicState&, int)>& get) {
    if (st.size() < 2) return;
    const UINT32 cols = static_cast<UINT32>(st.size());
    std::vector<uint32_t> px(size_t(cols) * rows);
    for (UINT32 c = 0; c < cols; ++c)
        for (int y = 0; y < rows; ++y) px[size_t(rows - 1 - y) * cols + c] = heat(get(st[c], y));
    ID2D1Bitmap* bmp = nullptr;
    D2D1_BITMAP_PROPERTIES props =
        D2D1::BitmapProperties(D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_IGNORE));
    if (SUCCEEDED(p.rt()->CreateBitmap(D2D1::SizeU(cols, rows), px.data(), cols * 4, props, &bmp))) {
        D2D1_RECT_F dst = {ax.x(st.front().time), r.top, ax.x(st.back().time), r.bottom};
        p.rt()->DrawBitmap(bmp, dst, 1.f, D2D1_BITMAP_INTERPOLATION_MODE_LINEAR);
        bmp->Release();
    }
}

std::vector<D2D1_POINT_2F> series(const TimeAxis& ax, D2D1_RECT_F r, const std::vector<MusicState>& st,
                                  const std::function<float(const MusicState&)>& get, float lo = 0.f, float hi = 1.f) {
    std::vector<D2D1_POINT_2F> pts;
    pts.reserve(st.size());
    float h = r.bottom - r.top;
    for (const auto& s : st) {
        float v = std::clamp((get(s) - lo) / (hi - lo), 0.f, 1.f);
        pts.push_back({ax.x(s.time), r.bottom - v * h});
    }
    return pts;
}

void event_ticks(Painter& p, const TimeAxis& ax, float y0, float y1, const std::vector<MusicState>& st,
                 const std::function<bool(const MusicState&)>& pred, uint32_t c, float a = 1.f, float w = 1.5f) {
    for (const auto& s : st)
        if (pred(s)) p.line(ax.x(s.time), y0, ax.x(s.time), y1, c, a, w);
}

// Lane frame with a title column; returns the plot area.
D2D1_RECT_F lane(Painter& p, D2D1_RECT_F r, const wchar_t* title, const TimeAxis& ax_template,
                 const std::vector<MusicState>& st, double now) {
    p.fill(r, kPanel);
    D2D1_RECT_F plot = {r.left + 118, r.top + 4, r.right - 6, r.bottom - 4};
    p.text(title, p.fonts().label, {r.left + 8, r.top + 4, r.left + 116, r.top + 22}, kText);
    TimeAxis ax = ax_template;
    ax.r = plot;
    // Future region.
    p.fill({ax.x(now), plot.top, plot.right, plot.bottom}, 0x000000, 0.35f);
    // One-second grid.
    for (double t = std::ceil(ax.t0); t <= ax.t1; t += 1.0) p.line(ax.x(t), plot.top, ax.x(t), plot.bottom, kGrid, 1.f);
    // Faint beat lines through every lane.
    for (const auto& s : st)
        if (s.beat_fired) {
            float x = ax.x(s.time);
            p.line(x, plot.top, x, plot.bottom, s.downbeat_fired ? kDown : kBeat, s.downbeat_fired ? 0.22f : 0.08f, 1.f);
        }
    p.line(ax.x(now), plot.top, ax.x(now), plot.bottom, kText, 0.5f, 1.f);
    return plot;
}

// Legend entries sit in a row along the top of the plot area.
void legend(Painter& p, D2D1_RECT_F lane_r, int index, const wchar_t* name, uint32_t c) {
    float x = lane_r.left + 124 + index * 112.f;
    float y = lane_r.top + 5;
    p.fill({x - 3, y, x + 108, y + 15}, kPanel, 0.75f);
    p.fill({x, y + 4, x + 8, y + 12}, c);
    p.text(name, p.fonts().tiny, {x + 12, y, x + 108, y + 15}, kText, 0.85f);
}

void draw_frame(Painter& p, float W, float H, const Frame& fr) {
    p.rt()->Clear(rgb(kBg));
    const Fonts& F = p.fonts();
    const float M = 10;
    const MusicState now_state = fr.states.empty() ? MusicState{} : fr.states.back();
    const MusicState& s = now_state;
    const double now = s.time;

    // ---------------- Header ----------------
    D2D1_RECT_F hdr = {M, M, W - M, M + 84};
    p.fill(hdr, kPanel);
    p.text(L"LEDJacket music analysis", F.medium, {hdr.left + 12, hdr.top + 8, hdr.left + 460, hdr.top + 36}, kText);
    p.text(widen(fr.source), F.tiny, {hdr.left + 12, hdr.top + 40, hdr.left + 520, hdr.top + 58}, kDim);
    wchar_t buf[256];
    swprintf(buf, 256, L"analysis %.2f%% of one core   ui %.0f fps   t = %.1f s%s", fr.cpu * 100.f, fr.fps, now,
             fr.paused ? L"   PAUSED" : L"");
    p.text(buf, F.tiny, {hdr.left + 12, hdr.top + 60, hdr.left + 520, hdr.top + 78}, kDim);

    // Tempo.
    float x = hdr.left + 540;
    swprintf(buf, 256, s.bpm > 0 ? L"%.1f" : L"---", s.bpm);
    p.text(buf, F.big, {x, hdr.top + 4, x + 150, hdr.top + 58}, kBeat, 1.f, DWRITE_TEXT_ALIGNMENT_TRAILING);
    p.text(L"BPM", F.label, {x + 156, hdr.top + 30, x + 200, hdr.top + 50}, kDim);
    auto conf_bar = [&](float y, const wchar_t* name, float v) {
        p.text(name, F.tiny, {x, y - 2, x + 50, y + 13}, kDim);
        p.fill({x + 52, y + 3, x + 192, y + 10}, kGrid);
        p.fill({x + 52, y + 3, x + 52 + 140 * std::clamp(v, 0.f, 1.f), y + 10}, v > 0.6f ? kEnergy : kTension);
    };
    conf_bar(hdr.top + 58, L"tempo", s.tempo_confidence);
    conf_bar(hdr.top + 70, L"grid", s.beat_confidence);

    // Beat clock: 4 beats in the bar, the current one lit, plus the beat phase.
    x = hdr.left + 760;
    for (int b = 0; b < 4; ++b) {
        D2D1_RECT_F cell = {x + b * 44.f, hdr.top + 10, x + b * 44.f + 38, hdr.top + 48};
        bool cur = b == s.beat_in_bar;
        p.fill(cell, kGrid);
        if (cur) p.fill(cell, b == 0 ? kDown : kBeat, 0.25f + 0.75f * s.beat_pulse);
    }
    p.fill({x, hdr.top + 54, x + 170, hdr.top + 60}, kGrid);
    p.fill({x, hdr.top + 54, x + 170 * s.beat_phase, hdr.top + 60}, kBeat, 0.8f);
    swprintf(buf, 256, L"bar %llu   phrase bar %d/8", static_cast<unsigned long long>(s.bar_count), s.bar_in_phrase + 1);
    p.text(buf, F.tiny, {x, hdr.top + 63, x + 200, hdr.top + 80}, kDim);

    // Lamps.
    x = hdr.left + 975;
    struct Lamp { const wchar_t* name; float v; uint32_t c; };
    Lamp lamps[] = {{L"BEAT", s.beat_pulse, kBeat},   {L"KICK", s.kick.envelope, kKick},
                    {L"SNARE", s.snare.envelope, kSnare}, {L"HAT", s.hat.envelope, kHat},
                    {L"ONSET", s.onset.envelope, 0x9aa3b5}, {L"DROP", std::clamp(s.release * 2.f, 0.f, 1.f), kRelease}};
    for (int i = 0; i < 6; ++i) {
        float cx = x + i * 56.f + 22, cy = hdr.top + 32;
        p.circle(cx, cy, 18, kGrid);
        p.circle(cx, cy, 18, lamps[i].c, std::clamp(lamps[i].v, 0.f, 1.f));
        p.ring(cx, cy, 18, lamps[i].c, 0.5f, 1.f);
        p.text(lamps[i].name, F.tiny, {cx - 28, hdr.top + 56, cx + 28, hdr.top + 72}, kDim, 1.f,
               DWRITE_TEXT_ALIGNMENT_CENTER);
    }

    // Key and loudness.
    x = hdr.left + 1320;
    if (s.key_root >= 0)
        swprintf(buf, 256, L"%s %s", kKeyNames[s.key_root], s.key_minor ? L"minor" : L"major");
    else
        swprintf(buf, 256, L"key ?");
    p.text(buf, F.medium, {x, hdr.top + 6, hdr.right - 10, hdr.top + 34}, kText);
    swprintf(buf, 256, L"key confidence %.2f", s.key_confidence);
    p.text(buf, F.tiny, {x, hdr.top + 34, hdr.right - 10, hdr.top + 50}, kDim);
    swprintf(buf, 256, L"%.1f LUFS   peak %.2f   %s", s.loudness_lufs, s.peak, s.signal_present ? L"signal" : L"silence");
    p.text(buf, F.tiny, {x, hdr.top + 52, hdr.right - 10, hdr.top + 68}, s.signal_present ? kText : kTension);

    // ---------------- Spectrum and meters ----------------
    float top2 = hdr.bottom + M, bot2 = top2 + 210;
    D2D1_RECT_F spec = {M, top2, W * 0.52f, bot2};
    p.fill(spec, kPanel);
    p.text(L"Spectrum  30 Hz - 16 kHz", F.label, {spec.left + 8, spec.top + 4, spec.right, spec.top + 22}, kText);
    {
        D2D1_RECT_F a = {spec.left + 10, spec.top + 26, spec.right - 10, spec.bottom - 18};
        float bw = (a.right - a.left) / lj::music::kSpectrumBins;
        for (int j = 0; j < lj::music::kSpectrumBins; ++j) {
            float v = s.spectrum[j];
            float t = float(j) / (lj::music::kSpectrumBins - 1);
            uint32_t c = kBandColors[std::min(6, static_cast<int>(t * 7))];
            p.fill({a.left + j * bw + 1, a.bottom - v * (a.bottom - a.top), a.left + (j + 1) * bw - 1, a.bottom}, c, 0.85f);
        }
        const float marks[] = {50, 100, 200, 500, 1000, 2000, 5000, 10000};
        const wchar_t* names[] = {L"50", L"100", L"200", L"500", L"1k", L"2k", L"5k", L"10k"};
        for (int i = 0; i < 8; ++i) {
            float t = std::log(marks[i] / 30.f) / std::log(16000.f / 30.f);
            float mx = a.left + t * (a.right - a.left);
            p.line(mx, a.top, mx, a.bottom, kGrid, 0.8f);
            p.text(names[i], F.tiny, {mx - 20, a.bottom + 1, mx + 20, a.bottom + 16}, kDim, 1.f,
                   DWRITE_TEXT_ALIGNMENT_CENTER);
        }
    }

    D2D1_RECT_F met = {spec.right + M, top2, W - M, bot2};
    p.fill(met, kPanel);
    p.text(L"Meters (0..1 relative to this song)", F.label, {met.left + 8, met.top + 4, met.right, met.top + 22}, kText);
    {
        struct Meter { const wchar_t* name; float v; uint32_t c; };
        std::vector<Meter> ms;
        for (int b = 0; b < 7; ++b) ms.push_back({kBandNames[b], s.band[b], kBandColors[b]});
        ms.push_back({L"Loudness", s.loudness_norm, kText});
        ms.push_back({L"Bright", s.brightness, 0xa0c4ff});
        ms.push_back({L"Width", std::clamp(s.stereo_width * 2.f, 0.f, 1.f), 0x8fa1b3});
        ms.push_back({L"Energy", s.energy, kEnergy});
        ms.push_back({L"Tension", s.tension, kTension});
        ms.push_back({L"Release", s.release, kRelease});
        ms.push_back({L"Novelty", s.novelty, kNovelty});
        D2D1_RECT_F a = {met.left + 10, met.top + 28, met.right - 10, met.bottom - 34};
        float cw = (a.right - a.left) / ms.size();
        for (size_t i = 0; i < ms.size(); ++i) {
            float l = a.left + i * cw + cw * 0.18f, rr = a.left + (i + 1) * cw - cw * 0.18f;
            p.fill({l, a.top, rr, a.bottom}, kGrid);
            float v = std::clamp(ms[i].v, 0.f, 1.f);
            p.fill({l, a.bottom - v * (a.bottom - a.top), rr, a.bottom}, ms[i].c, 0.9f);
            p.text(ms[i].name, F.tiny, {a.left + i * cw - 4, a.bottom + 2, a.left + (i + 1) * cw + 4, a.bottom + 17},
                   kDim, 1.f, DWRITE_TEXT_ALIGNMENT_CENTER);
            swprintf(buf, 256, L"%.2f", v);
            p.text(buf, F.tiny, {a.left + i * cw, a.bottom + 16, a.left + (i + 1) * cw, a.bottom + 31}, kText, 0.8f,
                   DWRITE_TEXT_ALIGNMENT_CENTER);
        }
    }

    // ---------------- Scrolling lanes ----------------
    const auto& st = fr.states;
    TimeAxis ax{{0, 0, 0, 0}, now - fr.span, now + fr.future};
    struct LaneDef { const wchar_t* title; float weight; };
    const LaneDef defs[] = {{L"Bands", 1.45f},     {L"Spectrogram", 1.15f}, {L"Onsets", 1.1f},
                            {L"Beat grid", 0.8f},  {L"Tempo", 0.7f},        {L"Structure", 1.0f},
                            {L"Tension cues", 0.85f}, {L"Chroma", 0.85f}};
    float y = bot2 + M;
    float total_w = 0;
    for (auto& d : defs) total_w += d.weight;
    const float avail = H - M - y - M * (std::size(defs) - 1);
    D2D1_RECT_F lr[std::size(defs)];
    for (size_t i = 0; i < std::size(defs); ++i) {
        float h = avail * defs[i].weight / total_w;
        lr[i] = {M, y, W - M, y + h};
        y += h + M;
    }

    // Bands: one filled strip per band.
    {
        D2D1_RECT_F pl = lane(p, lr[0], defs[0].title, ax, st, now);
        TimeAxis a = ax;
        a.r = pl;
        float sh = (pl.bottom - pl.top) / 7.f;
        for (int b = 0; b < 7; ++b) {
            D2D1_RECT_F strip = {pl.left, pl.top + (6 - b) * sh + 1, pl.right, pl.top + (7 - b) * sh - 1};
            auto pts = series(a, strip, st, [b](const MusicState& m) { return m.band[b]; });
            p.polyline(pts, kBandColors[b], 0.95f, 1.2f, strip.bottom, 0.3f);
            p.text(kBandNames[b], F.tiny, {lr[0].left + 54, strip.top, lr[0].left + 116, strip.bottom}, kBandColors[b],
                   0.9f);
        }
    }
    // Spectrogram.
    {
        D2D1_RECT_F pl = lane(p, lr[1], defs[1].title, ax, st, now);
        TimeAxis a = ax;
        a.r = pl;
        draw_heat(p, a, pl, st, lj::music::kSpectrumBins, [](const MusicState& m, int y) { return m.spectrum[y]; });
        p.text(L"16 kHz", F.tiny, {lr[1].left + 8, pl.top + 18, lr[1].left + 116, pl.top + 34}, kDim);
        p.text(L"30 Hz", F.tiny, {lr[1].left + 8, pl.bottom - 16, lr[1].left + 116, pl.bottom}, kDim);
    }
    // Onsets: kick / snare / hat strips with detected hits.
    {
        D2D1_RECT_F pl = lane(p, lr[2], defs[2].title, ax, st, now);
        TimeAxis a = ax;
        a.r = pl;
        float sh = (pl.bottom - pl.top) / 3.f;
        struct Ch { const wchar_t* n; uint32_t c; const lj::music::OnsetChannel MusicState::*m; };
        Ch chs[] = {{L"Kick", kKick, &MusicState::kick}, {L"Snare", kSnare, &MusicState::snare}, {L"Hat", kHat, &MusicState::hat}};
        for (int i = 0; i < 3; ++i) {
            D2D1_RECT_F strip = {pl.left, pl.top + i * sh + 1, pl.right, pl.top + (i + 1) * sh - 1};
            auto mp = chs[i].m;
            auto pts = series(a, strip, st, [mp](const MusicState& m) { return (m.*mp).strength; });
            p.polyline(pts, chs[i].c, 0.7f, 1.f, strip.bottom, 0.18f);
            event_ticks(p, a, strip.top, strip.bottom, st, [mp](const MusicState& m) { return (m.*mp).fired; }, chs[i].c,
                        0.95f, 2.f);
            p.text(chs[i].n, F.tiny, {lr[2].left + 54, strip.top, lr[2].left + 116, strip.bottom}, chs[i].c);
        }
    }
    // Beat grid: phase sawtooth, beats, downbeats, kicks for comparison, predicted beats.
    {
        D2D1_RECT_F pl = lane(p, lr[3], defs[3].title, ax, st, now);
        TimeAxis a = ax;
        a.r = pl;
        auto pts = series(a, pl, st, [](const MusicState& m) { return m.beat_phase; });
        // Break the sawtooth at each wrap so it does not draw a vertical retrace.
        std::vector<D2D1_POINT_2F> seg;
        for (size_t i = 0; i < pts.size(); ++i) {
            if (i > 0 && st[i].beat_phase < st[i - 1].beat_phase - 0.5f) {
                p.polyline(seg, kBeat, 0.55f, 1.f);
                seg.clear();
            }
            seg.push_back(pts[i]);
        }
        p.polyline(seg, kBeat, 0.55f, 1.f);
        float h = pl.bottom - pl.top;
        event_ticks(p, a, pl.bottom - h * 0.35f, pl.bottom, st, [](const MusicState& m) { return m.kick.fired; }, kKick, 0.9f, 2.f);
        event_ticks(p, a, pl.top, pl.bottom, st, [](const MusicState& m) { return m.beat_fired && !m.downbeat_fired; }, kBeat, 0.9f, 2.f);
        event_ticks(p, a, pl.top, pl.bottom, st, [](const MusicState& m) { return m.downbeat_fired; }, kDown, 1.f, 3.f);
        // Predicted beats (the phase-locked grid extrapolated into the future).
        if (s.beat_period_s > 0.2f && s.next_beat_time > 0) {
            int k = 0;
            for (double t = s.next_beat_time; t <= ax.t1; t += s.beat_period_s, ++k) {
                int bib = (s.beat_in_bar + 1 + k) % 4;
                float xx = a.x(t);
                for (float yy = pl.top; yy < pl.bottom; yy += 6) p.line(xx, yy, xx, std::min(yy + 3, pl.bottom), bib == 0 ? kDown : kBeat, 0.85f, 2.f);
            }
        }
        legend(p, lr[3], 0, L"beat / downbeat", kDown);
        legend(p, lr[3], 1, L"kick hits", kKick);
        legend(p, lr[3], 2, L"predicted", kBeat);
    }
    // Tempo.
    {
        D2D1_RECT_F pl = lane(p, lr[4], defs[4].title, ax, st, now);
        TimeAxis a = ax;
        a.r = pl;
        float lo = 1e9f, hi = -1e9f;
        for (const auto& m : st)
            if (m.bpm > 0) {
                lo = std::min(lo, m.bpm);
                hi = std::max(hi, m.bpm);
            }
        if (lo > hi) { lo = 60; hi = 200; }
        float mid = 0.5f * (lo + hi), half = std::max(10.f, 0.5f * (hi - lo) + 4.f);
        lo = mid - half;
        hi = mid + half;
        auto conf = series(a, pl, st, [](const MusicState& m) { return m.tempo_confidence; });
        p.polyline(conf, kEnergy, 0.35f, 1.f, pl.bottom, 0.08f);
        auto pts = series(a, pl, st, [](const MusicState& m) { return m.bpm; }, lo, hi);
        p.polyline(pts, kBeat, 0.95f, 1.6f);
        swprintf(buf, 256, L"%.0f", hi);
        p.text(buf, F.tiny, {lr[4].left + 60, pl.top, lr[4].left + 112, pl.top + 14}, kDim, 1.f, DWRITE_TEXT_ALIGNMENT_TRAILING);
        swprintf(buf, 256, L"%.0f", lo);
        p.text(buf, F.tiny, {lr[4].left + 60, pl.bottom - 14, lr[4].left + 112, pl.bottom}, kDim, 1.f, DWRITE_TEXT_ALIGNMENT_TRAILING);
        legend(p, lr[4], 0, L"BPM", kBeat);
        legend(p, lr[4], 1, L"confidence", kEnergy);
    }
    // Structure.
    {
        D2D1_RECT_F pl = lane(p, lr[5], defs[5].title, ax, st, now);
        TimeAxis a = ax;
        a.r = pl;
        p.polyline(series(a, pl, st, [](const MusicState& m) { return m.novelty; }), kNovelty, 0.6f, 1.f);
        p.polyline(series(a, pl, st, [](const MusicState& m) { return m.energy; }), kEnergy, 0.95f, 1.8f, pl.bottom, 0.12f);
        p.polyline(series(a, pl, st, [](const MusicState& m) { return m.tension; }), kTension, 0.95f, 1.8f);
        p.polyline(series(a, pl, st, [](const MusicState& m) { return m.release; }), kRelease, 0.95f, 1.8f);
        for (const auto& m : st)
            if (m.release_fired) {
                float xx = a.x(m.time);
                p.line(xx, pl.top, xx, pl.bottom, kRelease, 1.f, 2.5f);
                p.text(L"DROP", F.tiny, {xx + 4, pl.top + 2, xx + 60, pl.top + 16}, kRelease);
            }
        legend(p, lr[5], 0, L"energy", kEnergy);
        legend(p, lr[5], 1, L"tension", kTension);
        legend(p, lr[5], 2, L"release", kRelease);
        legend(p, lr[5], 3, L"novelty", kNovelty);
    }
    // Tension cues, or the learned model's view when one is loaded.
    if (!st.empty() && st.back().neural.active) {
        D2D1_RECT_F pl = lane(p, lr[6], L"Model", ax, st, now);
        TimeAxis a = ax;
        a.r = pl;
        // Section colour band along the bottom.
        static const uint32_t kSec[6] = {0x30343c, 0x4f8cff, 0xffc53d, 0xe5484d, 0x29c5c9, 0x8e6bd8};
        float band_top = pl.bottom - 10;
        for (size_t i = 1; i < st.size(); ++i) {
            float x0 = a.x(st[i - 1].time), x1 = a.x(st[i].time);
            if (x1 < pl.left || x0 > pl.right) continue;
            const int sec = st[i].structure.active ? st[i].structure.section : st[i].neural.section;
            p.fill({std::max(x0, pl.left), band_top, std::min(x1 + 0.5f, pl.right), pl.bottom}, kSec[sec], 0.9f);
        }
        D2D1_RECT_F up = {pl.left, pl.top, pl.right, band_top - 2};
        static const uint32_t kStem[4] = {0xff8a3d, 0xe5484d, 0x3ddc97, 0x4f8cff};
        for (int k = 0; k < 4; ++k)
            p.polyline(series(a, up, st, [k](const MusicState& m) { return m.neural.stem_level[k]; }), kStem[k], 0.8f, 1.1f);
        const bool slow = st.back().structure.active;
        p.polyline(series(a, up, st, [](const MusicState& m) {
                       return std::min(1.f, m.structure.active ? m.structure.hype : m.neural.hype);
                   }), 0xffffff, 0.95f, 1.8f, up.bottom, 0.10f);
        p.polyline(series(a, up, st, [](const MusicState& m) {
                       return m.structure.active ? 1.f - m.structure.bars_to_drop / 16.f : 1.f - m.neural.time_to_drop / 32.f;
                   }), 0xffc53d, 0.9f, 1.4f);
        if (slow) {
            // Structure-net events, drawn at the start of the beat they belong to.
            for (const auto& m : st) {
                if (!m.structure.drop_fired && !m.structure.entry_fired) continue;
                float xx = a.x(m.structure.beat_time);
                if (xx < up.left || xx > up.right) continue;
                const bool drop = m.structure.drop_fired;
                p.line(xx, up.top, xx, up.bottom, drop ? 0xe5484d : 0x29c5c9, 1.f, drop ? 2.5f : 1.5f);
                p.text(drop ? L"DROP" : L"ENTRY", F.tiny, {xx + 4, up.top + 2, xx + 60, up.top + 16}, drop ? 0xe5484d : 0x29c5c9);
            }
        } else {
            event_ticks(p, a, up.top, up.bottom, st, [](const MusicState& m) { return m.neural.drop > 0.5f; }, 0xe5484d, 1.f, 2.f);
        }
        legend(p, lr[6], 0, L"drums", kStem[0]);
        legend(p, lr[6], 1, L"bass", kStem[1]);
        legend(p, lr[6], 2, L"vocals", kStem[2]);
        legend(p, lr[6], 3, L"other", kStem[3]);
        legend(p, lr[6], 4, L"hype", 0xffffff);
        legend(p, lr[6], 5, L"drop coming", 0xffc53d);
    } else {
    {
        D2D1_RECT_F pl = lane(p, lr[6], defs[6].title, ax, st, now);
        TimeAxis a = ax;
        a.r = pl;
        p.polyline(series(a, pl, st, [](const MusicState& m) { return m.cue_riser; }), 0x4f8cff, 0.9f, 1.3f);
        p.polyline(series(a, pl, st, [](const MusicState& m) { return m.cue_crescendo; }), 0xffc53d, 0.9f, 1.3f);
        p.polyline(series(a, pl, st, [](const MusicState& m) { return m.cue_bass_drop; }), 0xe5484d, 0.9f, 1.3f);
        p.polyline(series(a, pl, st, [](const MusicState& m) { return m.cue_density; }), 0x29c5c9, 0.9f, 1.3f);
        legend(p, lr[6], 0, L"riser", 0x4f8cff);
        legend(p, lr[6], 1, L"crescendo", 0xffc53d);
        legend(p, lr[6], 2, L"bass removed", 0xe5484d);
        legend(p, lr[6], 3, L"denser hits", 0x29c5c9);
    }
    }
    // Chroma.
    {
        D2D1_RECT_F pl = lane(p, lr[7], defs[7].title, ax, st, now);
        TimeAxis a = ax;
        a.r = pl;
        draw_heat(p, a, pl, st, 12, [](const MusicState& m, int y) {
            float v = m.chroma[y];
            return v * v;  // emphasise the strongest pitch classes
        });
        float rh = (pl.bottom - pl.top) / 12.f;
        if (rh >= 9.f)
            for (int i = 0; i < 12; i += (rh >= 12.f ? 1 : 2))
                p.text(kKeyNames[i], F.tiny, {lr[7].left + 80, pl.bottom - (i + 1) * rh - 2, lr[7].left + 112, pl.bottom - i * rh + 2},
                       kDim, 1.f, DWRITE_TEXT_ALIGNMENT_TRAILING);
    }
    // Time labels along the bottom lane.
    {
        D2D1_RECT_F pl = {lr[7].left + 118, lr[7].top + 4, lr[7].right - 6, lr[7].bottom - 4};
        TimeAxis a = ax;
        a.r = pl;
        for (int k = -static_cast<int>(fr.span); k <= 0; k += 1) {
            swprintf(buf, 256, k == 0 ? L"now" : L"%ds", k);
            p.fill({a.x(now + k) - 14, pl.bottom - 14, a.x(now + k) + 14, pl.bottom}, kBg, 0.8f);
            p.text(buf, F.tiny, {a.x(now + k) - 20, pl.bottom - 14, a.x(now + k) + 20, pl.bottom}, kText, 0.7f,
                   DWRITE_TEXT_ALIGNMENT_CENTER);
        }
    }
}

// ---------------------------------------------------------------------------------------
// Window

struct App {
    Options opt;
    ID2D1Factory* d2d = nullptr;
    IDWriteFactory* dw = nullptr;
    IWICImagingFactory* wic = nullptr;
    ID2D1HwndRenderTarget* rt = nullptr;
    Fonts fonts;
    HWND hwnd = nullptr;
    float dpi = 96.f;

    std::unique_ptr<AudioSource> source;
    Shared shared;
    std::atomic<bool> running{true};
    std::thread analysis;

    Frame frame;
    bool paused = false;
    double started = 0;
    size_t next_snapshot = 0;
    int snapshot_counter = 0;
    double fps_t0 = 0;
    int fps_frames = 0;
};

App* g_app = nullptr;

double seconds_now() {
    using namespace std::chrono;
    return duration<double>(steady_clock::now().time_since_epoch()).count();
}

void create_fonts(App& a) {
    auto mk = [&](float size, DWRITE_FONT_WEIGHT w, IDWriteTextFormat** out) {
        a.dw->CreateTextFormat(L"Segoe UI", nullptr, w, DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, size, L"en-us",
                               out);
        (*out)->SetWordWrapping(DWRITE_WORD_WRAPPING_NO_WRAP);
    };
    mk(11.5f, DWRITE_FONT_WEIGHT_NORMAL, &a.fonts.tiny);
    mk(13.f, DWRITE_FONT_WEIGHT_SEMI_BOLD, &a.fonts.label);
    mk(19.f, DWRITE_FONT_WEIGHT_SEMI_BOLD, &a.fonts.medium);
    mk(44.f, DWRITE_FONT_WEIGHT_BOLD, &a.fonts.big);
}

void ensure_rt(App& a) {
    if (a.rt) return;
    RECT rc;
    GetClientRect(a.hwnd, &rc);
    D2D1_RENDER_TARGET_PROPERTIES props = D2D1::RenderTargetProperties();
    props.dpiX = props.dpiY = a.dpi;
    a.d2d->CreateHwndRenderTarget(props,
                                  D2D1::HwndRenderTargetProperties(a.hwnd, D2D1::SizeU(rc.right - rc.left, rc.bottom - rc.top)),
                                  &a.rt);
    if (a.rt) a.rt->SetTextAntialiasMode(D2D1_TEXT_ANTIALIAS_MODE_GRAYSCALE);
}

void update_frame(App& a) {
    if (a.paused) return;
    // Look up the newest state first so the window covers exactly the visible span.
    std::vector<MusicState>& st = a.frame.states;
    double newest = 0;
    {
        std::lock_guard<std::mutex> lock(a.shared.m);
        if (a.shared.count) newest = a.shared.ring[(a.shared.head + a.shared.ring.size() - 1) % a.shared.ring.size()].time;
    }
    a.shared.copy_since(newest - a.opt.span - 0.05, st, a.frame.cpu);
    a.frame.source = a.source ? a.source->description() : "";
    a.frame.span = a.opt.span;
}

bool save_png(App& a, const std::wstring& path) {
    D2D1_SIZE_F size = a.rt ? a.rt->GetSize() : D2D1::SizeF(float(a.opt.width), float(a.opt.height));
    UINT pw = static_cast<UINT>(size.width * a.dpi / 96.f + 0.5f), ph = static_cast<UINT>(size.height * a.dpi / 96.f + 0.5f);
    IWICBitmap* bmp = nullptr;
    if (FAILED(a.wic->CreateBitmap(pw, ph, GUID_WICPixelFormat32bppPBGRA, WICBitmapCacheOnLoad, &bmp))) return false;
    D2D1_RENDER_TARGET_PROPERTIES props = D2D1::RenderTargetProperties(
        D2D1_RENDER_TARGET_TYPE_DEFAULT, D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_PREMULTIPLIED), a.dpi,
        a.dpi);
    ID2D1RenderTarget* rt = nullptr;
    bool ok = false;
    if (SUCCEEDED(a.d2d->CreateWicBitmapRenderTarget(bmp, props, &rt))) {
        rt->SetTextAntialiasMode(D2D1_TEXT_ANTIALIAS_MODE_GRAYSCALE);
        rt->BeginDraw();
        {
            Painter p(a.d2d, rt, a.fonts);
            draw_frame(p, size.width, size.height, a.frame);
        }
        ok = SUCCEEDED(rt->EndDraw());
        rt->Release();
    }
    if (ok) {
        ok = false;
        IWICStream* stream = nullptr;
        IWICBitmapEncoder* enc = nullptr;
        IWICBitmapFrameEncode* fe = nullptr;
        if (SUCCEEDED(a.wic->CreateStream(&stream)) && SUCCEEDED(stream->InitializeFromFilename(path.c_str(), GENERIC_WRITE)) &&
            SUCCEEDED(a.wic->CreateEncoder(GUID_ContainerFormatPng, nullptr, &enc)) &&
            SUCCEEDED(enc->Initialize(stream, WICBitmapEncoderNoCache)) && SUCCEEDED(enc->CreateNewFrame(&fe, nullptr)) &&
            SUCCEEDED(fe->Initialize(nullptr)) && SUCCEEDED(fe->WriteSource(bmp, nullptr)) && SUCCEEDED(fe->Commit()) &&
            SUCCEEDED(enc->Commit()))
            ok = true;
        if (fe) fe->Release();
        if (enc) enc->Release();
        if (stream) stream->Release();
    }
    bmp->Release();
    return ok;
}

std::wstring snapshot_name(App& a) {
    std::string base = a.opt.snapshot.empty() ? "music_viewer.png" : a.opt.snapshot;
    if (a.opt.snapshot_at.size() <= 1 && a.snapshot_counter == 0 && !a.opt.snapshot.empty()) return widen(base);
    size_t dot = base.find_last_of('.');
    std::string stem = dot == std::string::npos ? base : base.substr(0, dot);
    std::string ext = dot == std::string::npos ? ".png" : base.substr(dot);
    char num[16];
    snprintf(num, sizeof num, "_%02d", a.snapshot_counter);
    return widen(stem + num + ext);
}

void render(App& a) {
    ensure_rt(a);
    if (!a.rt) return;
    update_frame(a);
    a.frame.paused = a.paused;

    double t = seconds_now();
    ++a.fps_frames;
    if (t - a.fps_t0 > 0.5) {
        a.frame.fps = static_cast<float>(a.fps_frames / (t - a.fps_t0));
        a.fps_frames = 0;
        a.fps_t0 = t;
    }

    a.rt->BeginDraw();
    D2D1_SIZE_F size = a.rt->GetSize();
    {
        Painter p(a.d2d, a.rt, a.fonts);
        draw_frame(p, size.width, size.height, a.frame);
    }
    if (a.rt->EndDraw() == D2DERR_RECREATE_TARGET) {
        a.rt->Release();
        a.rt = nullptr;
    }

    if (a.next_snapshot < a.opt.snapshot_at.size() && t - a.started >= a.opt.snapshot_at[a.next_snapshot]) {
        save_png(a, snapshot_name(a));
        ++a.snapshot_counter;
        ++a.next_snapshot;
        if (a.next_snapshot == a.opt.snapshot_at.size() && a.opt.exit_after) PostMessage(a.hwnd, WM_CLOSE, 0, 0);
    }
}

LRESULT CALLBACK wnd_proc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
    App* a = g_app;
    switch (msg) {
        case WM_SIZE:
            if (a && a->rt) a->rt->Resize(D2D1::SizeU(LOWORD(lp), HIWORD(lp)));
            return 0;
        case WM_DPICHANGED: {
            if (a) {
                a->dpi = static_cast<float>(HIWORD(wp));
                if (a->rt) a->rt->SetDpi(a->dpi, a->dpi);
            }
            const RECT* r = reinterpret_cast<const RECT*>(lp);
            SetWindowPos(h, nullptr, r->left, r->top, r->right - r->left, r->bottom - r->top, SWP_NOZORDER | SWP_NOACTIVATE);
            return 0;
        }
        case WM_KEYDOWN:
            if (!a) break;
            if (wp == VK_SPACE) a->paused = !a->paused;
            else if (wp == VK_UP) a->shared.nudge = 1;
            else if (wp == VK_DOWN) a->shared.nudge = -1;
            else if (wp == 'R') a->shared.reset = true;
            else if (wp == VK_F12) {
                save_png(*a, snapshot_name(*a));
                ++a->snapshot_counter;
            } else if (wp == VK_ESCAPE) PostMessage(h, WM_CLOSE, 0, 0);
            return 0;
        case WM_ERASEBKGND:
            return 1;
        case WM_DESTROY:
            PostQuitMessage(0);
            return 0;
    }
    return DefWindowProcW(h, msg, wp, lp);
}

}  // namespace

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE, PWSTR, int show) {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);

    App app;
    g_app = &app;
    app.opt = parse_options();
    app.shared.ring.resize(static_cast<size_t>((app.opt.span + 4.0) * 110));  // ~100 hops per second

    D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED, &app.d2d);
    DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED, __uuidof(IDWriteFactory), reinterpret_cast<IUnknown**>(&app.dw));
    CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&app.wic));
    if (!app.d2d || !app.dw || !app.wic) {
        MessageBoxW(nullptr, L"Direct2D, DirectWrite or WIC is not available.", L"music_viewer", MB_ICONERROR);
        return 1;
    }
    create_fonts(app);

    app.source = app.opt.file.empty() ? make_loopback_source() : make_file_source(app.opt.file, app.opt.start);
    std::string err;
    if (!app.source->start(err)) {
        MessageBoxW(nullptr, widen("Cannot start audio source: " + err).c_str(), L"music_viewer", MB_ICONERROR);
        return 1;
    }
    g_model_path = app.opt.model;
    g_structure_path = app.opt.structure;
    g_beat_model_path = app.opt.beat_model;
    app.analysis = std::thread(analysis_main, app.source.get(), &app.shared, &app.running);

    WNDCLASSEXW wc = {sizeof wc};
    wc.style = CS_HREDRAW | CS_VREDRAW;
    wc.lpfnWndProc = wnd_proc;
    wc.hInstance = inst;
    wc.hCursor = LoadCursor(nullptr, IDC_ARROW);
    wc.lpszClassName = L"LEDJacketMusicViewer";
    RegisterClassExW(&wc);

    UINT sys_dpi = GetDpiForSystem();
    RECT r = {0, 0, MulDiv(app.opt.width, sys_dpi, 96), MulDiv(app.opt.height, sys_dpi, 96)};
    AdjustWindowRectExForDpi(&r, WS_OVERLAPPEDWINDOW, FALSE, 0, sys_dpi);
    app.hwnd = CreateWindowExW(0, wc.lpszClassName, L"LEDJacket music viewer", WS_OVERLAPPEDWINDOW, CW_USEDEFAULT,
                               CW_USEDEFAULT, r.right - r.left, r.bottom - r.top, nullptr, nullptr, inst, nullptr);
    app.dpi = static_cast<float>(GetDpiForWindow(app.hwnd));
    ShowWindow(app.hwnd, show);

    app.started = app.fps_t0 = seconds_now();
    MSG msg = {};
    while (msg.message != WM_QUIT) {
        if (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
            continue;
        }
        render(app);  // EndDraw waits for vsync
    }

    app.running = false;
    app.analysis.join();
    app.source->stop();
    if (app.rt) app.rt->Release();
    app.fonts.tiny->Release();
    app.fonts.label->Release();
    app.fonts.medium->Release();
    app.fonts.big->Release();
    app.wic->Release();
    app.dw->Release();
    app.d2d->Release();
    CoUninitialize();
    return 0;
}
