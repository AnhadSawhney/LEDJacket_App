#pragma once

#include <GLES3/gl3.h>
#include <array>
#include <map>
#include <string>
#include <vector>

#include "ledjacket/music/music_state.h"

namespace lj::engine {

enum class IsfInputType {
    Float,
    Bool,
    Long,
    Color,
    Point2D,
    Event,
    Image,
    Audio,
    AudioFFT,
};

struct IsfInput {
    std::string name;
    std::string label;
    IsfInputType type = IsfInputType::Float;
    float min_val = 0.0f;
    float max_val = 1.0f;
    float default_float = 0.0f;
    bool default_bool = false;
    int default_long = 0;
    std::array<float, 4> default_color{1.0f, 1.0f, 1.0f, 1.0f};
    std::array<float, 2> default_point{0.5f, 0.5f};
    std::vector<std::string> labels;
    std::vector<int> values;
    bool is_music_uniform = false;  // reserved mu_* input
    bool is_input_image = false;    // "inputImage"
};

struct IsfPassDef {
    std::string target;
    bool persistent = false;
};

struct RenderContextParams {
    double time_sec = 0.0;
    float time_delta = 0.016f;
    int width = 848;
    int height = 480;
    int frame_index = 0;
    GLuint input_image_tex = 0;
    GLuint audio_fft_tex = 0;
    GLuint audio_wave_tex = 0;
    const lj::music::MusicState* music = nullptr;
    const std::map<std::string, float>* float_overrides = nullptr;
    const std::map<std::string, std::array<float, 4>>* color_overrides = nullptr;
};

/**
 * Compiles and executes standard ISF 2.0 (.fs) shaders on OpenGL ES 3.0,
 * supporting custom user parameters, reserved mu_* music inputs, audioFFT,
 * multi-pass rendering, and double-buffered persistent feedback targets.
 */
class IsfProgram {
public:
    IsfProgram() = default;
    ~IsfProgram();

    IsfProgram(const IsfProgram&) = delete;
    IsfProgram& operator=(const IsfProgram&) = delete;

    bool compile(const std::string& id, const std::string& source, GLuint quad_vao, std::string& error);
    void release_gl();

    /** Renders all passes; final pass renders into `target_fbo` (size width x height). */
    void render(GLuint target_fbo, const RenderContextParams& params);

    bool is_valid() const { return valid_; }
    bool has_input_image() const { return has_input_image_; }
    const std::string& id() const { return id_; }
    const std::string& description() const { return description_; }
    const std::string& error() const { return error_; }
    const std::string& schema_json() const { return schema_json_; }
    const std::vector<IsfInput>& inputs() const { return inputs_; }

private:
    struct PersistentTarget {
        std::string name;
        bool persistent = false;
        int w = 0;
        int h = 0;
        GLuint tex[2]{0, 0};
        GLuint fbo[2]{0, 0};
        int read_idx = 0;
    };

    void ensure_target_size(PersistentTarget& t, int w, int h);
    void bind_common_uniforms(const RenderContextParams& params, int pass_index, int& tex_unit);
    std::string build_fragment_source(const std::string& body) const;

    bool valid_ = false;
    bool has_input_image_ = false;
    std::string id_;
    std::string description_;
    std::string error_;
    std::string schema_json_;

    std::vector<IsfInput> inputs_;
    std::vector<IsfPassDef> passes_;
    std::vector<PersistentTarget> targets_;
    GLuint program_ = 0;
    GLuint quad_vao_ = 0;
};

}  // namespace lj::engine
