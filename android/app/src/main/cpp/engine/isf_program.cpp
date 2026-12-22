#include "isf_program.h"

#include <android/log.h>
#include <nlohmann/json.hpp>

#include <algorithm>
#include <sstream>

using json = nlohmann::json;

namespace lj::engine {

namespace {

constexpr const char* kTag = "IsfProgram";

const char* kDefaultVertShader = R"(#version 300 es
layout(location = 0) in vec2 aPos;
layout(location = 1) in vec2 aUv;
out vec2 isf_FragNormCoord;
out vec2 vv_FragNormCoord;
void main() {
    isf_FragNormCoord = aUv;
    vv_FragNormCoord = aUv;
    gl_Position = vec4(aPos, 0.0, 1.0);
}
)";

GLuint compile_shader(GLenum type, const std::string& src, std::string& err) {
    GLuint sh = glCreateShader(type);
    const char* cstr = src.c_str();
    glShaderSource(sh, 1, &cstr, nullptr);
    glCompileShader(sh);
    GLint ok = 0;
    glGetShaderiv(sh, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        GLint len = 0;
        glGetShaderiv(sh, GL_INFO_LOG_LENGTH, &len);
        std::string log(std::max(len, 1), '\0');
        glGetShaderInfoLog(sh, len, nullptr, log.data());
        glDeleteShader(sh);
        err = log;
        return 0;
    }
    return sh;
}

float music_scalar_value(const std::string& name, const lj::music::MusicState* m) {
    if (!m) return 0.0f;
    if (name == "mu_time") return static_cast<float>(m->time);
    if (name == "mu_bpm") return m->bpm;
    if (name == "mu_beat_phase") return m->beat_phase;
    if (name == "mu_beat") return static_cast<float>(m->beat_count) + m->beat_phase;
    if (name == "mu_bar_phase") return m->bar_phase;
    if (name == "mu_bar") return static_cast<float>(m->bar_count) + m->bar_phase;
    if (name == "mu_phrase") return m->phrase_phase;
    if (name == "mu_beat_conf") return m->beat_confidence;
    if (name == "mu_loudness") return m->loudness_norm;
    if (name == "mu_energy") return m->energy;
    if (name == "mu_tension") return m->tension;
    if (name == "mu_release") return m->release;
    if (name == "mu_drop_eta") return m->anticipation.active ? m->drop_eta() : m->neural.time_to_drop;
    if (name == "mu_drop_beats") return m->beats_left(m->anticipation.beats_to_drop);
    if (name == "mu_release_beats") return m->beats_left(m->anticipation.beats_to_release);
    if (name == "mu_rise") return m->anticipation.tension;
    if (name == "mu_section") return static_cast<float>(m->neural.section);
    if (name == "mu_novelty") return m->novelty;
    if (name == "mu_brightness") return m->brightness;
    if (name == "mu_width") return m->stereo_width;
    if (name == "mu_kick") return m->kick.envelope;
    if (name == "mu_snare") return m->snare.envelope;
    if (name == "mu_hat") return m->hat.envelope;
    if (name == "mu_kick_count") return static_cast<float>(m->kick.count);
    if (name == "mu_snare_count") return static_cast<float>(m->snare.count);
    if (name == "mu_hat_count") return static_cast<float>(m->hat.count);
    if (name == "mu_drums" || name == "mu_drums_level") {
        return m->neural.active ? m->neural.stem_level[0] : m->onset.envelope;
    }
    if (name == "mu_bass" || name == "mu_bass_level") {
        return m->neural.active ? m->neural.stem_level[1] : m->band[lj::music::kBass];
    }
    if (name == "mu_vocals" || name == "mu_vocals_level") {
        return m->neural.active ? m->neural.stem_level[2] : m->band[lj::music::kMid];
    }
    if (name == "mu_other" || name == "mu_other_level") {
        return m->neural.active ? m->neural.stem_level[3] : m->energy;
    }
    if (name == "mu_key") return m->key_root >= 0 ? static_cast<float>(m->key_root) : 0.0f;
    if (name == "mu_mode") return m->key_minor ? 1.0f : 0.0f;
    if (name == "mu_hype") return m->neural.hype;
    return 0.0f;
}

bool starts_with(const std::string& s, const char* prefix) {
    return s.rfind(prefix, 0) == 0;
}

}  // namespace

IsfProgram::~IsfProgram() {
    release_gl();
}

void IsfProgram::release_gl() {
    if (program_ != 0) {
        glDeleteProgram(program_);
        program_ = 0;
    }
    for (auto& t : targets_) {
        if (t.tex[0]) glDeleteTextures(2, t.tex);
        if (t.fbo[0]) glDeleteFramebuffers(2, t.fbo);
        t.tex[0] = t.tex[1] = 0;
        t.fbo[0] = t.fbo[1] = 0;
    }
    targets_.clear();
    valid_ = false;
}

bool IsfProgram::compile(const std::string& id, const std::string& source, GLuint quad_vao, std::string& error) {
    release_gl();
    id_ = id;
    quad_vao_ = quad_vao;
    inputs_.clear();
    passes_.clear();
    description_.clear();
    has_input_image_ = false;
    error_.clear();

    // Extract optional ISF /*{ ... }*/ JSON header
    std::string header_json;
    std::string body = source;
    const size_t start = source.find("/*{");
    if (start != std::string::npos) {
        const size_t end = source.find("}*/", start);
        if (end != std::string::npos) {
            header_json = source.substr(start + 2, end - start - 1);
            body = source.substr(end + 3);
        }
    }

    if (!header_json.empty()) {
        auto parsed = json::parse(header_json, nullptr, false);
        if (parsed.is_discarded()) {
            error_ = "Invalid ISF JSON header";
            error = error_;
            return false;
        }
        description_ = parsed.value("DESCRIPTION", "");

        if (parsed.contains("INPUTS") && parsed["INPUTS"].is_array()) {
            for (const auto& j : parsed["INPUTS"]) {
                if (!j.contains("NAME") || !j.contains("TYPE")) continue;
                IsfInput inp;
                inp.name = j["NAME"].get<std::string>();
                inp.label = j.value("LABEL", inp.name);
                inp.is_music_uniform = starts_with(inp.name, "mu_");
                inp.is_input_image = (inp.name == "inputImage");
                std::string type_s = j["TYPE"].get<std::string>();

                if (type_s == "float") {
                    inp.type = IsfInputType::Float;
                    inp.min_val = j.value("MIN", 0.0f);
                    inp.max_val = j.value("MAX", 1.0f);
                    inp.default_float = j.value("DEFAULT", 0.5f);
                } else if (type_s == "bool") {
                    inp.type = IsfInputType::Bool;
                    if (j.contains("DEFAULT")) {
                        if (j["DEFAULT"].is_boolean()) inp.default_bool = j["DEFAULT"].get<bool>();
                        else if (j["DEFAULT"].is_number()) inp.default_bool = j["DEFAULT"].get<double>() != 0.0;
                    }
                } else if (type_s == "long") {
                    inp.type = IsfInputType::Long;
                    inp.default_long = j.value("DEFAULT", 0);
                    if (j.contains("LABELS") && j["LABELS"].is_array()) {
                        for (const auto& l : j["LABELS"]) inp.labels.push_back(l.get<std::string>());
                    }
                    if (j.contains("VALUES") && j["VALUES"].is_array()) {
                        for (const auto& v : j["VALUES"]) inp.values.push_back(v.get<int>());
                    }
                } else if (type_s == "color") {
                    inp.type = IsfInputType::Color;
                    if (j.contains("DEFAULT") && j["DEFAULT"].is_array() && j["DEFAULT"].size() >= 3) {
                        inp.default_color[0] = j["DEFAULT"][0].get<float>();
                        inp.default_color[1] = j["DEFAULT"][1].get<float>();
                        inp.default_color[2] = j["DEFAULT"][2].get<float>();
                        inp.default_color[3] = j["DEFAULT"].size() >= 4 ? j["DEFAULT"][3].get<float>() : 1.0f;
                    }
                } else if (type_s == "point2D") {
                    inp.type = IsfInputType::Point2D;
                    if (j.contains("DEFAULT") && j["DEFAULT"].is_array() && j["DEFAULT"].size() >= 2) {
                        inp.default_point[0] = j["DEFAULT"][0].get<float>();
                        inp.default_point[1] = j["DEFAULT"][1].get<float>();
                    }
                } else if (type_s == "event") {
                    inp.type = IsfInputType::Event;
                } else if (type_s == "image") {
                    inp.type = IsfInputType::Image;
                    if (inp.is_input_image) has_input_image_ = true;
                } else if (type_s == "audio") {
                    inp.type = IsfInputType::Audio;
                } else if (type_s == "audioFFT") {
                    inp.type = IsfInputType::AudioFFT;
                } else {
                    continue;
                }
                inputs_.push_back(inp);
            }
        }

        if (parsed.contains("PASSES") && parsed["PASSES"].is_array()) {
            for (const auto& p : parsed["PASSES"]) {
                IsfPassDef pd;
                pd.target = p.value("TARGET", "");
                pd.persistent = p.value("PERSISTENT", false);
                passes_.push_back(pd);
                if (!pd.target.empty()) {
                    PersistentTarget pt;
                    pt.name = pd.target;
                    pt.persistent = pd.persistent;
                    targets_.push_back(pt);
                }
            }
        }
    }

    if (passes_.empty()) {
        passes_.push_back(IsfPassDef{});
    }

    // Build fragment shader and compile/link
    std::string frag_src = build_fragment_source(body);
    std::string vs_err, fs_err;
    GLuint vs = compile_shader(GL_VERTEX_SHADER, kDefaultVertShader, vs_err);
    if (!vs) {
        error_ = "VS error: " + vs_err;
        error = error_;
        return false;
    }
    GLuint fs = compile_shader(GL_FRAGMENT_SHADER, frag_src, fs_err);
    if (!fs) {
        glDeleteShader(vs);
        error_ = "FS error: " + fs_err;
        error = error_;
        __android_log_print(ANDROID_LOG_ERROR, kTag, "ISF [%s] compile error: %s", id.c_str(), fs_err.c_str());
        return false;
    }

    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glLinkProgram(prog);
    glDeleteShader(vs);
    glDeleteShader(fs);

    GLint linked = 0;
    glGetProgramiv(prog, GL_LINK_STATUS, &linked);
    if (!linked) {
        GLint len = 0;
        glGetProgramiv(prog, GL_INFO_LOG_LENGTH, &len);
        std::string log(std::max(len, 1), '\0');
        glGetProgramInfoLog(prog, len, nullptr, log.data());
        glDeleteProgram(prog);
        error_ = "Link error: " + log;
        error = error_;
        __android_log_print(ANDROID_LOG_ERROR, kTag, "ISF [%s] link error: %s", id.c_str(), log.c_str());
        return false;
    }

    program_ = prog;
    valid_ = true;

    // Export schema JSON for Kotlin dynamic UI controls
    json schema;
    schema["ok"] = true;
    schema["id"] = id_;
    schema["description"] = description_;
    schema["hasInputImage"] = has_input_image_;
    schema["passes"] = passes_.size();
    json params_j = json::array();
    for (const auto& inp : inputs_) {
        if (inp.is_music_uniform || inp.is_input_image) continue;
        if (inp.type == IsfInputType::Image || inp.type == IsfInputType::Audio ||
            inp.type == IsfInputType::AudioFFT || inp.type == IsfInputType::Event) {
            continue;
        }
        json p;
        p["name"] = inp.name;
        p["label"] = inp.label;
        switch (inp.type) {
            case IsfInputType::Float:
                p["type"] = "float";
                p["min"] = inp.min_val;
                p["max"] = inp.max_val;
                p["default"] = inp.default_float;
                break;
            case IsfInputType::Bool:
                p["type"] = "bool";
                p["default"] = inp.default_bool;
                break;
            case IsfInputType::Long:
                p["type"] = "long";
                p["default"] = inp.default_long;
                p["labels"] = inp.labels;
                p["values"] = inp.values;
                break;
            case IsfInputType::Color:
                p["type"] = "color";
                p["default"] = inp.default_color;
                break;
            case IsfInputType::Point2D:
                p["type"] = "point2D";
                p["default"] = inp.default_point;
                break;
            default:
                break;
        }
        params_j.push_back(p);
    }
    schema["params"] = params_j;
    schema_json_ = schema.dump();

    __android_log_print(ANDROID_LOG_INFO, kTag, "Compiled ISF [%s]: %zu inputs, %zu passes, hasInputImage=%d",
                        id_.c_str(), inputs_.size(), passes_.size(), has_input_image_ ? 1 : 0);
    return true;
}

std::string IsfProgram::build_fragment_source(const std::string& body) const {
    std::ostringstream ss;
    ss << "#version 300 es\n";
    ss << "precision highp float;\n";
    ss << "in vec2 isf_FragNormCoord;\n";
    ss << "in vec2 vv_FragNormCoord;\n";
    ss << "out vec4 _lj_fragColor;\n";
    ss << "#define gl_FragColor _lj_fragColor\n";
    ss << "#define texture2D texture\n";
    ss << "#define texture2DRect texture\n";
    ss << "#define IMG_NORM_PIXEL(img, coord) texture(img, coord)\n";
    ss << "#define IMG_PIXEL(img, coord) texture(img, (coord) / max(vec2(textureSize(img, 0)), vec2(1.0)))\n";
    ss << "#define IMG_THIS_PIXEL(img) texture(img, isf_FragNormCoord)\n";
    ss << "#define IMG_SIZE(img) vec2(textureSize(img, 0))\n";
    ss << "uniform float TIME;\n";
    ss << "uniform float TIMEDELTA;\n";
    ss << "uniform vec2 RENDERSIZE;\n";
    ss << "uniform int PASSINDEX;\n";
    ss << "uniform int FRAMEINDEX;\n";

    // User, music, and texture inputs
    for (const auto& inp : inputs_) {
        switch (inp.type) {
            case IsfInputType::Float:
            case IsfInputType::Event:
                ss << "uniform float " << inp.name << ";\n";
                break;
            case IsfInputType::Bool:
                ss << "uniform bool " << inp.name << ";\n";
                break;
            case IsfInputType::Long:
                ss << "uniform int " << inp.name << ";\n";
                break;
            case IsfInputType::Color:
                ss << "uniform vec4 " << inp.name << ";\n";
                break;
            case IsfInputType::Point2D:
                ss << "uniform vec2 " << inp.name << ";\n";
                break;
            case IsfInputType::Image:
            case IsfInputType::Audio:
            case IsfInputType::AudioFFT:
                ss << "uniform sampler2D " << inp.name << ";\n";
                break;
        }
    }

    // Persistent / intermediate pass targets
    for (const auto& t : targets_) {
        ss << "uniform sampler2D " << t.name << ";\n";
    }

    ss << "\n" << body << "\n";
    return ss.str();
}

void IsfProgram::ensure_target_size(PersistentTarget& t, int w, int h) {
    if (t.w == w && t.h == h && t.tex[0] != 0) return;
    if (t.tex[0]) glDeleteTextures(2, t.tex);
    if (t.fbo[0]) glDeleteFramebuffers(2, t.fbo);
    glGenTextures(2, t.tex);
    glGenFramebuffers(2, t.fbo);
    for (int i = 0; i < 2; ++i) {
        glBindTexture(GL_TEXTURE_2D, t.tex[i]);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        glBindFramebuffer(GL_FRAMEBUFFER, t.fbo[i]);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, t.tex[i], 0);
        glClearColor(0.0f, 0.0f, 0.0f, 0.0f);
        glClear(GL_COLOR_BUFFER_BIT);
    }
    t.w = w;
    t.h = h;
    t.read_idx = 0;
}

void IsfProgram::bind_common_uniforms(const RenderContextParams& params, int pass_index, int& tex_unit) {
    auto loc = [&](const char* n) { return glGetUniformLocation(program_, n); };

    glUniform1f(loc("TIME"), static_cast<float>(params.time_sec));
    glUniform1f(loc("TIMEDELTA"), params.time_delta);
    glUniform2f(loc("RENDERSIZE"), static_cast<float>(params.width), static_cast<float>(params.height));
    glUniform1i(loc("PASSINDEX"), pass_index);
    glUniform1i(loc("FRAMEINDEX"), params.frame_index);

    for (const auto& inp : inputs_) {
        GLint ul = glGetUniformLocation(program_, inp.name.c_str());
        if (ul < 0) continue;

        if (inp.is_music_uniform) {
            float mv = music_scalar_value(inp.name, params.music);
            if (inp.type == IsfInputType::Long) glUniform1i(ul, static_cast<int>(mv));
            else if (inp.type == IsfInputType::Bool) glUniform1i(ul, mv > 0.5f ? 1 : 0);
            else glUniform1f(ul, mv);
            continue;
        }

        switch (inp.type) {
            case IsfInputType::Float: {
                float v = inp.default_float;
                if (params.float_overrides) {
                    auto it = params.float_overrides->find(inp.name);
                    if (it != params.float_overrides->end()) v = it->second;
                }
                glUniform1f(ul, v);
                break;
            }
            case IsfInputType::Bool: {
                bool v = inp.default_bool;
                if (params.float_overrides) {
                    auto it = params.float_overrides->find(inp.name);
                    if (it != params.float_overrides->end()) v = it->second > 0.5f;
                }
                glUniform1i(ul, v ? 1 : 0);
                break;
            }
            case IsfInputType::Long: {
                int v = inp.default_long;
                if (params.float_overrides) {
                    auto it = params.float_overrides->find(inp.name);
                    if (it != params.float_overrides->end()) v = static_cast<int>(it->second);
                }
                glUniform1i(ul, v);
                break;
            }
            case IsfInputType::Color: {
                std::array<float, 4> c = inp.default_color;
                if (params.color_overrides) {
                    auto it = params.color_overrides->find(inp.name);
                    if (it != params.color_overrides->end()) c = it->second;
                }
                glUniform4f(ul, c[0], c[1], c[2], c[3]);
                break;
            }
            case IsfInputType::Point2D: {
                glUniform2f(ul, inp.default_point[0], inp.default_point[1]);
                break;
            }
            case IsfInputType::Event: {
                glUniform1f(ul, 0.0f);
                break;
            }
            case IsfInputType::Image: {
                GLuint tx = inp.is_input_image ? params.input_image_tex : 0;
                glActiveTexture(GL_TEXTURE0 + tex_unit);
                glBindTexture(GL_TEXTURE_2D, tx);
                glUniform1i(ul, tex_unit++);
                break;
            }
            case IsfInputType::AudioFFT: {
                glActiveTexture(GL_TEXTURE0 + tex_unit);
                glBindTexture(GL_TEXTURE_2D, params.audio_fft_tex);
                glUniform1i(ul, tex_unit++);
                break;
            }
            case IsfInputType::Audio: {
                glActiveTexture(GL_TEXTURE0 + tex_unit);
                glBindTexture(GL_TEXTURE_2D, params.audio_wave_tex);
                glUniform1i(ul, tex_unit++);
                break;
            }
        }
    }

    // Bind persistent/pass target READ textures
    for (const auto& t : targets_) {
        GLint ul = glGetUniformLocation(program_, t.name.c_str());
        if (ul < 0) continue;
        glActiveTexture(GL_TEXTURE0 + tex_unit);
        glBindTexture(GL_TEXTURE_2D, t.tex[t.read_idx]);
        glUniform1i(ul, tex_unit++);
    }
}

void IsfProgram::render(GLuint target_fbo, const RenderContextParams& params) {
    if (!valid_ || program_ == 0) return;

    for (auto& t : targets_) {
        ensure_target_size(t, params.width, params.height);
    }

    glUseProgram(program_);
    glBindVertexArray(quad_vao_);
    glViewport(0, 0, params.width, params.height);
    glDisable(GL_BLEND);

    for (size_t pi = 0; pi < passes_.size(); ++pi) {
        const auto& pass = passes_[pi];
        PersistentTarget* dst_target = nullptr;
        if (!pass.target.empty()) {
            for (auto& t : targets_) {
                if (t.name == pass.target) {
                    dst_target = &t;
                    break;
                }
            }
        }

        if (dst_target) {
            const int write_idx = 1 - dst_target->read_idx;
            glBindFramebuffer(GL_FRAMEBUFFER, dst_target->fbo[write_idx]);
        } else {
            glBindFramebuffer(GL_FRAMEBUFFER, target_fbo);
        }

        int tex_unit = 0;
        bind_common_uniforms(params, static_cast<int>(pi), tex_unit);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);

        if (dst_target) {
            dst_target->read_idx = 1 - dst_target->read_idx;
        }
    }

    glBindVertexArray(0);
}

}  // namespace lj::engine
