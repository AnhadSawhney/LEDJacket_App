#pragma once

#include <EGL/egl.h>
#include <GLES3/gl3.h>
#include <android/native_window.h>

#include <array>
#include <atomic>
#include <condition_variable>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "isf_program.h"
#include "ledjacket/music/music_state.h"
#include "mov_hap_player.h"

namespace lj::engine {

enum class LayerKind { Clip, Isf };

struct LayerState {
    std::string id;
    LayerKind kind = LayerKind::Clip;
    float opacity = 1.0f;
    float speed = 1.0f;
    int blend_mode = 0;  // 0=Normal,1=Add,2=Screen,3=Multiply,4=Lighten,5=Darken,6=Overlay,7=Difference
    int key_mode = 0;    // 0=None,1=Luma,2=Chroma
    float key_threshold = 0.15f;
    float key_softness = 0.15f;
    bool key_invert = false;
    std::array<float, 3> key_color{0.0f, 1.0f, 0.0f};
    std::map<std::string, float> float_params;
    std::map<std::string, std::array<float, 4>> color_params;
};

struct SceneState {
    LayerState base;
    bool has_base = false;
    std::vector<LayerState> overlays;
    std::vector<LayerState> effects;
    float brightness = 1.0f;
    float gamma = 2.2f;
    bool blackout = false;
    int test_pattern = 0;
    bool autopilot_modulate = false;
};

using MusicStateReaderFn = bool (*)(void* user_data, lj::music::MusicState& out);

/**
 * Dedicated EGL 1.4 / OpenGL ES 3.0 16:9 (848x480) VJ compositor.
 * Runs all GL calls strictly on its own render thread.
 */
class Compositor {
public:
    static constexpr int kCanvasWidth = 848;
    static constexpr int kCanvasHeight = 480;

    Compositor();
    ~Compositor();

    Compositor(const Compositor&) = delete;
    Compositor& operator=(const Compositor&) = delete;

    void set_music_reader(MusicStateReaderFn fn, void* user_data);
    void set_window(ANativeWindow* window);  // takes ownership of ref passed in
    void set_scene_json(const std::string& scene_json);

    /** Registers a HAP .mov clip on the render thread and waits for its metadata JSON. */
    std::string register_clip(const std::string& id, const std::string& path);

    /** Compiles an ISF 2.0 .fs shader on the render thread and waits for its schema JSON. */
    std::string register_isf(const std::string& id, const std::string& source);

    void get_stats(float out[4]) const;  // [fps, frame_time_ms, s3tc_supported, active_layers]

private:
    enum class CmdType { RegisterClip, RegisterIsf };
    struct PendingCmd {
        CmdType type;
        std::string id;
        std::string data;
        std::mutex m;
        std::condition_variable cv;
        bool done = false;
        std::string result;
    };

    void thread_main();
    bool init_egl();
    void destroy_egl();
    bool create_window_surface(ANativeWindow* win);
    void destroy_window_surface();
    void init_gl_resources();
    void release_gl_resources();
    void process_commands();
    void update_audio_textures(const lj::music::MusicState& music);
    void render_frame(double dt_sec);
    void render_layer_source(const LayerState& layer, GLuint dst_fbo, double time_sec,
                             float dt_sec, const lj::music::MusicState& music,
                             GLuint input_image_tex, GLuint& out_tex, bool& flip_y);

    std::atomic<bool> stop_{false};
    std::thread thread_;

    std::mutex cmd_mutex_;
    std::condition_variable cv_;
    std::vector<std::shared_ptr<PendingCmd>> cmds_;

    std::mutex window_mutex_;
    ANativeWindow* pending_window_ = nullptr;
    bool window_dirty_ = false;
    ANativeWindow* active_window_ = nullptr;

    std::mutex scene_mutex_;
    SceneState scene_;

    std::atomic<MusicStateReaderFn> music_fn_{nullptr};
    std::atomic<void*> music_user_{nullptr};

    // Stats
    std::atomic<float> stat_fps_{0.0f};
    std::atomic<float> stat_frame_ms_{0.0f};
    std::atomic<int> stat_s3tc_{0};
    std::atomic<int> stat_layers_{0};

    // EGL / GL (render thread only)
    EGLDisplay display_ = EGL_NO_DISPLAY;
    EGLConfig config_ = nullptr;
    EGLContext context_ = EGL_NO_CONTEXT;
    EGLSurface surface_ = EGL_NO_SURFACE;
    int surface_w_ = 0;
    int surface_h_ = 0;
    bool supports_s3tc_ = false;

    GLuint quad_vao_ = 0;
    GLuint quad_vbo_ = 0;
    GLuint blend_prog_ = 0;
    GLuint output_prog_ = 0;
    GLuint mix_prog_ = 0;

    GLuint canvas_fbo_[2]{0, 0};
    GLuint canvas_tex_[2]{0, 0};
    GLuint layer_fbo_ = 0;
    GLuint layer_tex_ = 0;
    GLuint audio_fft_tex_ = 0;
    GLuint audio_wave_tex_ = 0;

    std::map<std::string, std::unique_ptr<MovHapPlayer>> clips_;
    std::map<std::string, std::unique_ptr<IsfProgram>> shaders_;
    std::map<std::string, double> layer_times_;
    int frame_index_ = 0;
    double elapsed_sec_ = 0.0;
};

}  // namespace lj::engine
