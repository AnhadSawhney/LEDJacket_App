#include "compositor.h"

#include <android/log.h>
#include <nlohmann/json.hpp>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstring>

using json = nlohmann::json;

namespace lj::engine {

namespace {

constexpr const char* kTag = "LJCompositor";

const char* kQuadVert = R"(#version 300 es
layout(location = 0) in vec2 aPos;
layout(location = 1) in vec2 aUv;
out vec2 vUv;
void main() {
    vUv = aUv;
    gl_Position = vec4(aPos, 0.0, 1.0);
}
)";

// Blend + Luma/Chroma keying shader (8 blend modes)
const char* kBlendFrag = R"(#version 300 es
precision highp float;
in vec2 vUv;
out vec4 fragColor;

uniform sampler2D uBase;
uniform sampler2D uOverlay;
uniform float uOpacity;
uniform int uBlendMode;
uniform int uKeyMode;
uniform float uKeyThreshold;
uniform float uKeySoftness;
uniform int uKeyInvert;
uniform vec3 uKeyColor;
uniform int uFlipOverlayY;

vec3 blendOp(vec3 b, vec3 o, int mode) {
    if (mode == 1) return clamp(b + o, 0.0, 1.0);                               // Add
    if (mode == 2) return 1.0 - (1.0 - b) * (1.0 - o);                          // Screen
    if (mode == 3) return b * o;                                                // Multiply
    if (mode == 4) return max(b, o);                                            // Lighten
    if (mode == 5) return min(b, o);                                            // Darken
    if (mode == 6) {                                                            // Overlay
        return mix(2.0 * b * o, 1.0 - 2.0 * (1.0 - b) * (1.0 - o), step(0.5, b));
    }
    if (mode == 7) return abs(b - o);                                           // Difference
    return o;                                                                   // Normal
}

void main() {
    vec4 base = texture(uBase, vUv);
    vec2 ovUv = uFlipOverlayY != 0 ? vec2(vUv.x, 1.0 - vUv.y) : vUv;
    vec4 ov = texture(uOverlay, ovUv);

    float keyAlpha = ov.a;
    vec3 ovRgb = ov.rgb;

    if (uKeyMode == 1) {
        // Luma Key
        float lum = dot(ovRgb, vec3(0.2126, 0.7152, 0.0722));
        float soft = max(uKeySoftness, 0.005);
        float k = smoothstep(uKeyThreshold - soft, uKeyThreshold + soft, lum);
        if (uKeyInvert != 0) k = 1.0 - k;
        keyAlpha *= k;
    } else if (uKeyMode == 2) {
        // Chroma Key with mild spill suppression
        float dist = length(ovRgb - uKeyColor);
        float soft = max(uKeySoftness, 0.005);
        float k = smoothstep(uKeyThreshold - soft, uKeyThreshold + soft, dist);
        if (uKeyInvert != 0) k = 1.0 - k;
        keyAlpha *= k;
        float spill = 1.0 - smoothstep(uKeyThreshold, uKeyThreshold + soft * 2.5, dist);
        float lum = dot(ovRgb, vec3(0.299, 0.587, 0.114));
        ovRgb = mix(ovRgb, vec3(lum), spill * 0.55);
    }

    float a = clamp(keyAlpha * uOpacity, 0.0, 1.0);
    vec3 blended = blendOp(base.rgb, ovRgb, uBlendMode);
    fragColor = vec4(mix(base.rgb, blended, a), 1.0);
}
)";

// Wet/Dry mix shader for effects
const char* kMixFrag = R"(#version 300 es
precision highp float;
in vec2 vUv;
out vec4 fragColor;
uniform sampler2D uDry;
uniform sampler2D uWet;
uniform float uAmount;
void main() {
    vec4 d = texture(uDry, vUv);
    vec4 w = texture(uWet, vUv);
    fragColor = vec4(mix(d.rgb, w.rgb, clamp(uAmount, 0.0, 1.0)), 1.0);
}
)";

// Final output blit with brightness, gamma, blackout, and test patterns
const char* kOutputFrag = R"(#version 300 es
precision highp float;
in vec2 vUv;
out vec4 fragColor;
uniform sampler2D uTex;
uniform float uBrightness;
uniform float uGamma;
uniform int uBlackout;
uniform int uTestPattern;
uniform vec2 uViewport;
uniform vec2 uCanvasSize;

void main() {
    // Aspect-preserving 16:9 letterbox/pillarbox
    float vpAspect = uViewport.x / max(uViewport.y, 1.0);
    float cAspect = uCanvasSize.x / max(uCanvasSize.y, 1.0);
    vec2 uv = vUv;
    if (vpAspect > cAspect) {
        float scale = cAspect / vpAspect;
        uv.x = (uv.x - 0.5) / scale + 0.5;
    } else {
        float scale = vpAspect / cAspect;
        uv.y = (uv.y - 0.5) / scale + 0.5;
    }
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) {
        fragColor = vec4(0.02, 0.03, 0.045, 1.0);
        return;
    }
    if (uBlackout != 0) {
        fragColor = vec4(0.01, 0.012, 0.018, 1.0);
        return;
    }
    vec3 col;
    if (uTestPattern == 1) col = vec3(1.0, 0.08, 0.15);
    else if (uTestPattern == 2) col = vec3(0.05, 0.95, 0.42);
    else if (uTestPattern == 3) col = vec3(0.12, 0.48, 1.0);
    else if (uTestPattern == 4) col = vec3(uv.x);
    else if (uTestPattern == 5) {
        float band = floor(uv.x * 7.0);
        if (band < 1.0) col = vec3(0.95, 0.95, 0.95);
        else if (band < 2.0) col = vec3(0.95, 0.95, 0.08);
        else if (band < 3.0) col = vec3(0.08, 0.95, 0.95);
        else if (band < 4.0) col = vec3(0.08, 0.95, 0.12);
        else if (band < 5.0) col = vec3(0.95, 0.08, 0.95);
        else if (band < 6.0) col = vec3(0.95, 0.08, 0.12);
        else col = vec3(0.12, 0.18, 0.95);
    } else {
        col = texture(uTex, uv).rgb;
    }

    col = clamp(col * uBrightness, 0.0, 1.0);
    float g = clamp(uGamma / 2.2, 0.65, 1.45);
    col = pow(col, vec3(g));
    fragColor = vec4(col, 1.0);
}
)";

GLuint build_program(const char* vs_src, const char* fs_src) {
    auto compile = [](GLenum t, const char* s) -> GLuint {
        GLuint sh = glCreateShader(t);
        glShaderSource(sh, 1, &s, nullptr);
        glCompileShader(sh);
        GLint ok = 0;
        glGetShaderiv(sh, GL_COMPILE_STATUS, &ok);
        if (!ok) {
            char buf[512];
            glGetShaderInfoLog(sh, sizeof(buf), nullptr, buf);
            __android_log_print(ANDROID_LOG_ERROR, kTag, "Shader compile error: %s", buf);
            glDeleteShader(sh);
            return 0;
        }
        return sh;
    };
    GLuint vs = compile(GL_VERTEX_SHADER, vs_src);
    GLuint fs = compile(GL_FRAGMENT_SHADER, fs_src);
    if (!vs || !fs) {
        if (vs) glDeleteShader(vs);
        if (fs) glDeleteShader(fs);
        return 0;
    }
    GLuint p = glCreateProgram();
    glAttachShader(p, vs);
    glAttachShader(p, fs);
    glLinkProgram(p);
    glDeleteShader(vs);
    glDeleteShader(fs);
    GLint ok = 0;
    glGetProgramiv(p, GL_LINK_STATUS, &ok);
    if (!ok) {
        glDeleteProgram(p);
        return 0;
    }
    return p;
}

LayerState parse_layer(const json& j) {
    LayerState ls;
    ls.id = j.value("id", "");
    ls.kind = (j.value("kind", "clip") == "isf") ? LayerKind::Isf : LayerKind::Clip;
    ls.opacity = j.value("opacity", 1.0f);
    ls.speed = j.value("speed", 1.0f);
    ls.blend_mode = j.value("blendMode", 0);
    ls.key_mode = j.value("keyMode", 0);
    ls.key_threshold = j.value("keyThreshold", 0.15f);
    ls.key_softness = j.value("keySoftness", 0.15f);
    ls.key_invert = j.value("keyInvert", false);
    if (j.contains("keyColor") && j["keyColor"].is_array() && j["keyColor"].size() >= 3) {
        ls.key_color = {j["keyColor"][0].get<float>(), j["keyColor"][1].get<float>(), j["keyColor"][2].get<float>()};
    }
    if (j.contains("params") && j["params"].is_object()) {
        for (auto& [k, v] : j["params"].items()) {
            if (v.is_number()) ls.float_params[k] = v.get<float>();
            else if (v.is_boolean()) ls.float_params[k] = v.get<bool>() ? 1.0f : 0.0f;
        }
    }
    if (j.contains("colors") && j["colors"].is_object()) {
        for (auto& [k, v] : j["colors"].items()) {
            if (v.is_array() && v.size() >= 3) {
                ls.color_params[k] = {
                    v[0].get<float>(),
                    v[1].get<float>(),
                    v[2].get<float>(),
                    v.size() >= 4 ? v[3].get<float>() : 1.0f,
                };
            }
        }
    }
    return ls;
}

}  // namespace

Compositor::Compositor() {
    thread_ = std::thread(&Compositor::thread_main, this);
}

Compositor::~Compositor() {
    stop_.store(true);
    cv_.notify_all();
    if (thread_.joinable()) thread_.join();
    if (pending_window_) {
        ANativeWindow_release(pending_window_);
        pending_window_ = nullptr;
    }
}

void Compositor::set_music_reader(MusicStateReaderFn fn, void* user_data) {
    music_user_.store(user_data);
    music_fn_.store(fn);
}

void Compositor::set_window(ANativeWindow* window) {
    std::lock_guard<std::mutex> lock(window_mutex_);
    if (pending_window_) ANativeWindow_release(pending_window_);
    pending_window_ = window;
    window_dirty_ = true;
    cv_.notify_all();
}

void Compositor::set_scene_json(const std::string& scene_json) {
    auto j = json::parse(scene_json, nullptr, false);
    if (j.is_discarded()) return;
    SceneState ns;
    ns.brightness = j.value("brightness", 1.0f);
    ns.gamma = j.value("gamma", 2.2f);
    ns.blackout = j.value("blackout", false);
    ns.test_pattern = j.value("testPattern", 0);
    ns.autopilot_modulate = j.value("autopilotModulate", false);
    if (j.contains("base") && j["base"].is_object()) {
        ns.base = parse_layer(j["base"]);
        ns.has_base = !ns.base.id.empty();
    }
    if (j.contains("overlays") && j["overlays"].is_array()) {
        for (const auto& ov : j["overlays"]) {
            LayerState ls = parse_layer(ov);
            if (!ls.id.empty()) ns.overlays.push_back(std::move(ls));
        }
    }
    if (j.contains("effects") && j["effects"].is_array()) {
        for (const auto& fx : j["effects"]) {
            LayerState ls = parse_layer(fx);
            if (!ls.id.empty()) ns.effects.push_back(std::move(ls));
        }
    }
    {
        std::lock_guard<std::mutex> lock(scene_mutex_);
        scene_ = std::move(ns);
    }
    cv_.notify_all();
}

std::string Compositor::register_clip(const std::string& id, const std::string& path) {
    auto cmd = std::make_shared<PendingCmd>();
    cmd->type = CmdType::RegisterClip;
    cmd->id = id;
    cmd->data = path;
    {
        std::lock_guard<std::mutex> lock(cmd_mutex_);
        cmds_.push_back(cmd);
    }
    cv_.notify_all();
    std::unique_lock<std::mutex> ul(cmd->m);
    cmd->cv.wait(ul, [&] { return cmd->done || stop_.load(); });
    return cmd->result;
}

std::string Compositor::register_isf(const std::string& id, const std::string& source) {
    auto cmd = std::make_shared<PendingCmd>();
    cmd->type = CmdType::RegisterIsf;
    cmd->id = id;
    cmd->data = source;
    {
        std::lock_guard<std::mutex> lock(cmd_mutex_);
        cmds_.push_back(cmd);
    }
    cv_.notify_all();
    std::unique_lock<std::mutex> ul(cmd->m);
    cmd->cv.wait(ul, [&] { return cmd->done || stop_.load(); });
    return cmd->result;
}

void Compositor::get_stats(float out[4]) const {
    out[0] = stat_fps_.load();
    out[1] = stat_frame_ms_.load();
    out[2] = static_cast<float>(stat_s3tc_.load());
    out[3] = static_cast<float>(stat_layers_.load());
}

bool Compositor::init_egl() {
    display_ = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    if (display_ == EGL_NO_DISPLAY) return false;
    EGLint maj = 0, min = 0;
    if (!eglInitialize(display_, &maj, &min)) return false;

    const EGLint attribs[] = {
        EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT,
        EGL_SURFACE_TYPE, EGL_WINDOW_BIT | EGL_PBUFFER_BIT,
        EGL_RED_SIZE, 8,
        EGL_GREEN_SIZE, 8,
        EGL_BLUE_SIZE, 8,
        EGL_ALPHA_SIZE, 8,
        EGL_NONE,
    };
    EGLint num_cfg = 0;
    if (!eglChooseConfig(display_, attribs, &config_, 1, &num_cfg) || num_cfg < 1) {
        return false;
    }

    const EGLint ctx_attribs[] = {EGL_CONTEXT_CLIENT_VERSION, 3, EGL_NONE};
    context_ = eglCreateContext(display_, config_, EGL_NO_CONTEXT, ctx_attribs);
    if (context_ == EGL_NO_CONTEXT) return false;

    // Tiny 1x1 pbuffer so we can compile shaders/load clips even before a window attaches
    const EGLint pb_attribs[] = {EGL_WIDTH, 1, EGL_HEIGHT, 1, EGL_NONE};
    surface_ = eglCreatePbufferSurface(display_, config_, pb_attribs);
    if (!eglMakeCurrent(display_, surface_, surface_, context_)) return false;

    const char* exts = reinterpret_cast<const char*>(glGetString(GL_EXTENSIONS));
    supports_s3tc_ = exts && (strstr(exts, "GL_EXT_texture_compression_s3tc") != nullptr ||
                              strstr(exts, "GL_EXT_texture_compression_dxt1") != nullptr);
    stat_s3tc_.store(supports_s3tc_ ? 1 : 0);

    __android_log_print(ANDROID_LOG_INFO, kTag, "EGL %d.%d GLES3 initialized (S3TC=%d, renderer=%s)",
                        maj, min, supports_s3tc_ ? 1 : 0,
                        reinterpret_cast<const char*>(glGetString(GL_RENDERER)));
    init_gl_resources();
    return true;
}

void Compositor::destroy_egl() {
    release_gl_resources();
    if (display_ != EGL_NO_DISPLAY) {
        eglMakeCurrent(display_, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        if (surface_ != EGL_NO_SURFACE) eglDestroySurface(display_, surface_);
        if (context_ != EGL_NO_CONTEXT) eglDestroyContext(display_, context_);
        eglTerminate(display_);
    }
    surface_ = EGL_NO_SURFACE;
    context_ = EGL_NO_CONTEXT;
    display_ = EGL_NO_DISPLAY;
    if (active_window_) {
        ANativeWindow_release(active_window_);
        active_window_ = nullptr;
    }
}

bool Compositor::create_window_surface(ANativeWindow* win) {
    destroy_window_surface();
    active_window_ = win;
    if (!win) {
        const EGLint pb_attribs[] = {EGL_WIDTH, 1, EGL_HEIGHT, 1, EGL_NONE};
        surface_ = eglCreatePbufferSurface(display_, config_, pb_attribs);
        eglMakeCurrent(display_, surface_, surface_, context_);
        surface_w_ = 0;
        surface_h_ = 0;
        return false;
    }
    EGLint format = 0;
    eglGetConfigAttrib(display_, config_, EGL_NATIVE_VISUAL_ID, &format);
    ANativeWindow_setBuffersGeometry(win, 0, 0, format);
    surface_ = eglCreateWindowSurface(display_, config_, win, nullptr);
    if (surface_ == EGL_NO_SURFACE) {
        __android_log_print(ANDROID_LOG_ERROR, kTag, "eglCreateWindowSurface failed: 0x%x", eglGetError());
        ANativeWindow_release(win);
        active_window_ = nullptr;
        return false;
    }
    eglMakeCurrent(display_, surface_, surface_, context_);
    eglSwapInterval(display_, 1);
    eglQuerySurface(display_, surface_, EGL_WIDTH, &surface_w_);
    eglQuerySurface(display_, surface_, EGL_HEIGHT, &surface_h_);
    __android_log_print(ANDROID_LOG_INFO, kTag, "Attached window surface %dx%d", surface_w_, surface_h_);
    return true;
}

void Compositor::destroy_window_surface() {
    if (display_ != EGL_NO_DISPLAY && surface_ != EGL_NO_SURFACE) {
        eglMakeCurrent(display_, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        eglDestroySurface(display_, surface_);
        surface_ = EGL_NO_SURFACE;
    }
    if (active_window_) {
        ANativeWindow_release(active_window_);
        active_window_ = nullptr;
    }
    surface_w_ = surface_h_ = 0;
}

void Compositor::init_gl_resources() {
    const float quad[] = {
        -1.f, -1.f, 0.f, 0.f,
         1.f, -1.f, 1.f, 0.f,
        -1.f,  1.f, 0.f, 1.f,
         1.f,  1.f, 1.f, 1.f,
    };
    glGenVertexArrays(1, &quad_vao_);
    glGenBuffers(1, &quad_vbo_);
    glBindVertexArray(quad_vao_);
    glBindBuffer(GL_ARRAY_BUFFER, quad_vbo_);
    glBufferData(GL_ARRAY_BUFFER, sizeof(quad), quad, GL_STATIC_DRAW);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 4 * sizeof(float), (void*)0);
    glEnableVertexAttribArray(1);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 4 * sizeof(float), (void*)(2 * sizeof(float)));
    glBindVertexArray(0);

    blend_prog_ = build_program(kQuadVert, kBlendFrag);
    mix_prog_ = build_program(kQuadVert, kMixFrag);
    output_prog_ = build_program(kQuadVert, kOutputFrag);

    auto make_fbo = [](GLuint& fbo, GLuint& tex) {
        glGenTextures(1, &tex);
        glBindTexture(GL_TEXTURE_2D, tex);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, kCanvasWidth, kCanvasHeight, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        glGenFramebuffers(1, &fbo);
        glBindFramebuffer(GL_FRAMEBUFFER, fbo);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
    };
    make_fbo(canvas_fbo_[0], canvas_tex_[0]);
    make_fbo(canvas_fbo_[1], canvas_tex_[1]);
    make_fbo(layer_fbo_, layer_tex_);

    auto make_audio_tex = [](GLuint& tex) {
        glGenTextures(1, &tex);
        glBindTexture(GL_TEXTURE_2D, tex);
        uint8_t zero[64 * 4]{};
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, 64, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, zero);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    };
    make_audio_tex(audio_fft_tex_);
    make_audio_tex(audio_wave_tex_);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
}

void Compositor::release_gl_resources() {
    for (auto& [_, clip] : clips_) clip->release_gl();
    clips_.clear();
    for (auto& [_, sh] : shaders_) sh->release_gl();
    shaders_.clear();
    if (quad_vao_) glDeleteVertexArrays(1, &quad_vao_);
    if (quad_vbo_) glDeleteBuffers(1, &quad_vbo_);
    if (blend_prog_) glDeleteProgram(blend_prog_);
    if (mix_prog_) glDeleteProgram(mix_prog_);
    if (output_prog_) glDeleteProgram(output_prog_);
    if (canvas_fbo_[0]) glDeleteFramebuffers(2, canvas_fbo_);
    if (canvas_tex_[0]) glDeleteTextures(2, canvas_tex_);
    if (layer_fbo_) glDeleteFramebuffers(1, &layer_fbo_);
    if (layer_tex_) glDeleteTextures(1, &layer_tex_);
    if (audio_fft_tex_) glDeleteTextures(1, &audio_fft_tex_);
    if (audio_wave_tex_) glDeleteTextures(1, &audio_wave_tex_);
    quad_vao_ = quad_vbo_ = blend_prog_ = mix_prog_ = output_prog_ = 0;
    canvas_fbo_[0] = canvas_fbo_[1] = canvas_tex_[0] = canvas_tex_[1] = 0;
    layer_fbo_ = layer_tex_ = audio_fft_tex_ = audio_wave_tex_ = 0;
}

void Compositor::process_commands() {
    std::vector<std::shared_ptr<PendingCmd>> batch;
    {
        std::lock_guard<std::mutex> lock(cmd_mutex_);
        batch.swap(cmds_);
    }
    for (auto& cmd : batch) {
        if (cmd->type == CmdType::RegisterClip) {
            auto player = std::make_unique<MovHapPlayer>();
            ClipInfo info = player->open(cmd->data);
            json r;
            r["ok"] = info.valid;
            r["id"] = cmd->id;
            if (info.valid) {
                r["width"] = info.width;
                r["height"] = info.height;
                r["fps"] = info.fps;
                r["frames"] = info.frame_count;
                r["format"] = info.fourcc;
                clips_[cmd->id] = std::move(player);
            } else {
                r["error"] = info.error;
            }
            cmd->result = r.dump();
        } else if (cmd->type == CmdType::RegisterIsf) {
            auto prog = std::make_unique<IsfProgram>();
            std::string err;
            if (prog->compile(cmd->id, cmd->data, quad_vao_, err)) {
                cmd->result = prog->schema_json();
                shaders_[cmd->id] = std::move(prog);
            } else {
                json r;
                r["ok"] = false;
                r["id"] = cmd->id;
                r["error"] = err;
                cmd->result = r.dump();
            }
        }
        {
            std::lock_guard<std::mutex> lock(cmd->m);
            cmd->done = true;
        }
        cmd->cv.notify_all();
    }
}

void Compositor::update_audio_textures(const lj::music::MusicState& music) {
    uint8_t fft_rgba[64 * 4];
    for (int i = 0; i < 64; ++i) {
        uint8_t v = static_cast<uint8_t>(std::clamp(music.spectrum[i], 0.0f, 1.0f) * 255.0f);
        fft_rgba[i * 4 + 0] = v;
        fft_rgba[i * 4 + 1] = v;
        fft_rgba[i * 4 + 2] = v;
        fft_rgba[i * 4 + 3] = 255;
    }
    glBindTexture(GL_TEXTURE_2D, audio_fft_tex_);
    glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, 64, 1, GL_RGBA, GL_UNSIGNED_BYTE, fft_rgba);

    uint8_t wave_rgba[64 * 4];
    for (int i = 0; i < 64; ++i) {
        float s = 0.5f + 0.5f * std::sin(float(elapsed_sec_ * 8.0 + i * 0.45)) * music.rms * 4.0f;
        uint8_t v = static_cast<uint8_t>(std::clamp(s, 0.0f, 1.0f) * 255.0f);
        wave_rgba[i * 4 + 0] = v;
        wave_rgba[i * 4 + 1] = v;
        wave_rgba[i * 4 + 2] = v;
        wave_rgba[i * 4 + 3] = 255;
    }
    glBindTexture(GL_TEXTURE_2D, audio_wave_tex_);
    glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, 64, 1, GL_RGBA, GL_UNSIGNED_BYTE, wave_rgba);
}

void Compositor::render_layer_source(
    const LayerState& layer,
    GLuint dst_fbo,
    double time_sec,
    float dt_sec,
    const lj::music::MusicState& music,
    GLuint input_image_tex,
    GLuint& out_tex,
    bool& flip_y) {
    out_tex = 0;
    flip_y = false;
    if (layer.kind == LayerKind::Clip) {
        auto it = clips_.find(layer.id);
        if (it != clips_.end() && it->second->is_open()) {
            out_tex = it->second->get_texture_for_time(time_sec, supports_s3tc_);
            flip_y = true;  // QuickTime .mov rows are top-to-bottom
        }
    } else {
        auto it = shaders_.find(layer.id);
        if (it != shaders_.end() && it->second->is_valid()) {
            RenderContextParams rp;
            rp.time_sec = time_sec;
            rp.time_delta = dt_sec;
            rp.width = kCanvasWidth;
            rp.height = kCanvasHeight;
            rp.frame_index = frame_index_;
            rp.input_image_tex = input_image_tex;
            rp.audio_fft_tex = audio_fft_tex_;
            rp.audio_wave_tex = audio_wave_tex_;
            rp.music = &music;
            rp.float_overrides = &layer.float_params;
            rp.color_overrides = &layer.color_params;
            it->second->render(dst_fbo, rp);
            out_tex = (dst_fbo == layer_fbo_) ? layer_tex_ : canvas_tex_[0];
            flip_y = false;
        }
    }
}

void Compositor::render_frame(double dt_sec) {
    const auto t0 = std::chrono::steady_clock::now();
    elapsed_sec_ += dt_sec;
    frame_index_++;

    SceneState sc;
    {
        std::lock_guard<std::mutex> lock(scene_mutex_);
        sc = scene_;
    }

    lj::music::MusicState music{};
    if (auto fn = music_fn_.load()) {
        fn(music_user_.load(), music);
    }
    update_audio_textures(music);

    int cur = 0;
    // Clear canvas[0]
    glBindFramebuffer(GL_FRAMEBUFFER, canvas_fbo_[0]);
    glViewport(0, 0, kCanvasWidth, kCanvasHeight);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);

    // 1. Base layer
    if (sc.has_base) {
        double& lt = layer_times_[sc.base.id];
        lt += dt_sec * sc.base.speed;
        GLuint src_tex = 0;
        bool flip_y = false;
        if (sc.base.kind == LayerKind::Clip) {
            render_layer_source(sc.base, layer_fbo_, lt, static_cast<float>(dt_sec), music, 0, src_tex, flip_y);
            if (src_tex) {
                glBindFramebuffer(GL_FRAMEBUFFER, canvas_fbo_[0]);
                glViewport(0, 0, kCanvasWidth, kCanvasHeight);
                glUseProgram(blend_prog_);
                glBindVertexArray(quad_vao_);
                glActiveTexture(GL_TEXTURE0);
                glBindTexture(GL_TEXTURE_2D, canvas_tex_[0]);
                glUniform1i(glGetUniformLocation(blend_prog_, "uBase"), 0);
                glActiveTexture(GL_TEXTURE1);
                glBindTexture(GL_TEXTURE_2D, src_tex);
                glUniform1i(glGetUniformLocation(blend_prog_, "uOverlay"), 1);
                glUniform1f(glGetUniformLocation(blend_prog_, "uOpacity"), sc.base.opacity);
                glUniform1i(glGetUniformLocation(blend_prog_, "uBlendMode"), 0);
                glUniform1i(glGetUniformLocation(blend_prog_, "uKeyMode"), 0);
                glUniform1i(glGetUniformLocation(blend_prog_, "uFlipOverlayY"), flip_y ? 1 : 0);
                glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
            }
        } else {
            render_layer_source(sc.base, canvas_fbo_[0], lt, static_cast<float>(dt_sec), music, 0, src_tex, flip_y);
        }
    }

    // 2. Overlay layers (with blend modes & Luma/Chroma keying)
    for (const auto& ov : sc.overlays) {
        double& lt = layer_times_[ov.id];
        lt += dt_sec * ov.speed;
        GLuint ov_tex = 0;
        bool flip_y = false;
        render_layer_source(ov, layer_fbo_, lt, static_cast<float>(dt_sec), music, 0, ov_tex, flip_y);
        if (!ov_tex) continue;

        float mod_opacity = ov.opacity;
        if (sc.autopilot_modulate) {
            mod_opacity = std::clamp(mod_opacity * (0.65f + 0.55f * music.energy + 0.25f * music.kick.envelope), 0.0f, 1.0f);
        }

        const int dst = 1 - cur;
        glBindFramebuffer(GL_FRAMEBUFFER, canvas_fbo_[dst]);
        glViewport(0, 0, kCanvasWidth, kCanvasHeight);
        glUseProgram(blend_prog_);
        glBindVertexArray(quad_vao_);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, canvas_tex_[cur]);
        glUniform1i(glGetUniformLocation(blend_prog_, "uBase"), 0);
        glActiveTexture(GL_TEXTURE1);
        glBindTexture(GL_TEXTURE_2D, ov_tex);
        glUniform1i(glGetUniformLocation(blend_prog_, "uOverlay"), 1);
        glUniform1f(glGetUniformLocation(blend_prog_, "uOpacity"), mod_opacity);
        glUniform1i(glGetUniformLocation(blend_prog_, "uBlendMode"), ov.blend_mode);
        glUniform1i(glGetUniformLocation(blend_prog_, "uKeyMode"), ov.key_mode);
        glUniform1f(glGetUniformLocation(blend_prog_, "uKeyThreshold"), ov.key_threshold);
        glUniform1f(glGetUniformLocation(blend_prog_, "uKeySoftness"), ov.key_softness);
        glUniform1i(glGetUniformLocation(blend_prog_, "uKeyInvert"), ov.key_invert ? 1 : 0);
        glUniform3f(glGetUniformLocation(blend_prog_, "uKeyColor"), ov.key_color[0], ov.key_color[1], ov.key_color[2]);
        glUniform1i(glGetUniformLocation(blend_prog_, "uFlipOverlayY"), flip_y ? 1 : 0);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        cur = dst;
    }

    // 3. Video Effects (ISF filters with wet/dry opacity mix)
    for (const auto& fx : sc.effects) {
        double& lt = layer_times_[fx.id];
        lt += dt_sec * fx.speed;
        auto it = shaders_.find(fx.id);
        if (it == shaders_.end() || !it->second->is_valid()) continue;

        RenderContextParams rp;
        rp.time_sec = lt;
        rp.time_delta = static_cast<float>(dt_sec);
        rp.width = kCanvasWidth;
        rp.height = kCanvasHeight;
        rp.frame_index = frame_index_;
        rp.input_image_tex = canvas_tex_[cur];
        rp.audio_fft_tex = audio_fft_tex_;
        rp.audio_wave_tex = audio_wave_tex_;
        rp.music = &music;
        rp.float_overrides = &fx.float_params;
        rp.color_overrides = &fx.color_params;
        it->second->render(layer_fbo_, rp);

        const int dst = 1 - cur;
        glBindFramebuffer(GL_FRAMEBUFFER, canvas_fbo_[dst]);
        glViewport(0, 0, kCanvasWidth, kCanvasHeight);
        glUseProgram(mix_prog_);
        glBindVertexArray(quad_vao_);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, canvas_tex_[cur]);
        glUniform1i(glGetUniformLocation(mix_prog_, "uDry"), 0);
        glActiveTexture(GL_TEXTURE1);
        glBindTexture(GL_TEXTURE_2D, layer_tex_);
        glUniform1i(glGetUniformLocation(mix_prog_, "uWet"), 1);
        glUniform1f(glGetUniformLocation(mix_prog_, "uAmount"), fx.opacity);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        cur = dst;
    }

    // 4. Blit to window surface
    eglQuerySurface(display_, surface_, EGL_WIDTH, &surface_w_);
    eglQuerySurface(display_, surface_, EGL_HEIGHT, &surface_h_);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    glViewport(0, 0, std::max(surface_w_, 1), std::max(surface_h_, 1));
    glUseProgram(output_prog_);
    glBindVertexArray(quad_vao_);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, canvas_tex_[cur]);
    glUniform1i(glGetUniformLocation(output_prog_, "uTex"), 0);
    glUniform1f(glGetUniformLocation(output_prog_, "uBrightness"), sc.brightness);
    glUniform1f(glGetUniformLocation(output_prog_, "uGamma"), sc.gamma);
    glUniform1i(glGetUniformLocation(output_prog_, "uBlackout"), sc.blackout ? 1 : 0);
    glUniform1i(glGetUniformLocation(output_prog_, "uTestPattern"), sc.test_pattern);
    glUniform2f(glGetUniformLocation(output_prog_, "uViewport"), static_cast<float>(surface_w_), static_cast<float>(surface_h_));
    glUniform2f(glGetUniformLocation(output_prog_, "uCanvasSize"), static_cast<float>(kCanvasWidth), static_cast<float>(kCanvasHeight));
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glBindVertexArray(0);

    eglSwapBuffers(display_, surface_);

    const auto t1 = std::chrono::steady_clock::now();
    const float ms = std::chrono::duration<float, std::milli>(t1 - t0).count();
    stat_frame_ms_.store(ms);
    stat_layers_.store((sc.has_base ? 1 : 0) + static_cast<int>(sc.overlays.size() + sc.effects.size()));
}

void Compositor::thread_main() {
    if (!init_egl()) {
        __android_log_print(ANDROID_LOG_ERROR, kTag, "Failed to initialize EGL/GLES3");
        return;
    }

    auto last_t = std::chrono::steady_clock::now();
    auto fps_window = last_t;
    int fps_count = 0;

    while (!stop_.load()) {
        process_commands();

        ANativeWindow* new_win = nullptr;
        bool swap_win = false;
        {
            std::lock_guard<std::mutex> lock(window_mutex_);
            if (window_dirty_) {
                new_win = pending_window_;
                pending_window_ = nullptr;
                window_dirty_ = false;
                swap_win = true;
            }
        }
        if (swap_win) {
            create_window_surface(new_win);
            last_t = std::chrono::steady_clock::now();
        }

        if (!active_window_) {
            std::unique_lock<std::mutex> ul(cmd_mutex_);
            cv_.wait_for(ul, std::chrono::milliseconds(50), [&] {
                return stop_.load() || !cmds_.empty() || window_dirty_;
            });
            continue;
        }

        auto now = std::chrono::steady_clock::now();
        double dt = std::chrono::duration<double>(now - last_t).count();
        last_t = now;
        dt = std::clamp(dt, 0.001, 0.1);

        render_frame(dt);

        fps_count++;
        double fps_dt = std::chrono::duration<double>(now - fps_window).count();
        if (fps_dt >= 0.5) {
            stat_fps_.store(static_cast<float>(fps_count / fps_dt));
            fps_count = 0;
            fps_window = now;
        }

        // Gentle cap at ~30 fps on software/emulator or keep responsive on device
        const auto spent = std::chrono::steady_clock::now() - now;
        const auto target = std::chrono::milliseconds(33);
        if (spent < target) {
            std::this_thread::sleep_for(target - spent);
        }
    }

    destroy_egl();
}

}  // namespace lj::engine
