# 3. Music Shader Format

Anhad asked to "come up with or find a standard music-input shader format". The recommendation is to **adopt ISF and add a reserved vocabulary of music inputs on top of it**, rather than invent a new format.

## 3.1 Candidates

| Format | What it is | Music input | Verdict |
| :--- | :--- | :--- | :--- |
| **ISF** (Interactive Shader Format, from VIDVOX) | A GLSL fragment shader with a JSON header that declares inputs, passes and persistent buffers | Built-in `audio` (waveform) and `audioFFT` (spectrum) input types, delivered as textures | **Adopt.** Open spec, large free library, used by VJ tools, self-describing parameters |
| Shadertoy | Bare GLSL with fixed uniform names | One 512 x 2 texture: spectrum row and waveform row | Import by converting to ISF. Huge library, but no parameter declarations |
| MilkDrop / projectM presets | Preset language with per-frame and per-pixel equations | Bass, mid, treble and waveform | Possible later as its own layer type by embedding projectM. Big library of music-reactive presets, but a different rendering model |
| Custom format | Our own header and conventions | Anything | No library, no tools, no reason |

ISF's own audio inputs stop at waveform and FFT. The analysis in [document 4](04_music_analysis.md) produces much more, so the format needs a way to expose it. That is the extension below.

## 3.2 The jacket music profile

A shader stays a completely valid ISF file. It asks for music information by declaring ordinary ISF inputs **whose names start with `mu_`**. The engine recognises the name and feeds the input from `MusicState` instead of showing a slider.

Why this shape:

- Any ISF host can still load the shader. In another tool the `mu_` inputs just appear as manual sliders, which is handy for authoring in an existing ISF editor.
- Any existing ISF shader runs on the jacket unchanged, using the standard `audio` and `audioFFT` inputs.
- No new syntax. The header is still plain ISF JSON.
- Shaders only pay for what they declare. The engine knows from the header which analysis outputs are in use, and can skip expensive ones nobody is listening to.

### Scalar inputs (ISF type `float` unless noted)

Timing:

| Name | Meaning |
| :--- | :--- |
| `mu_time` | Audio clock in seconds, at the predicted display time |
| `mu_bpm` | Current tempo |
| `mu_beat` | Beat counter. Integer part counts beats, fractional part is the phase within the beat |
| `mu_bar` | Bar counter, same convention. Fraction 0 is the downbeat |
| `mu_phrase` | Phrase counter (4, 8 or 16 bars as detected), same convention |
| `mu_beat_conf` | 0 to 1 confidence in the beat grid. Shaders should fade beat-locked motion when this is low |

Energy and structure:

| Name | Meaning |
| :--- | :--- |
| `mu_loudness` | Fast perceptual loudness, 0 to 1 |
| `mu_energy` | Slow energy over a few seconds, 0 to 1 |
| `mu_tension` | Tension metric, 0 to 1 (rises through a build) |
| `mu_release` | Impulse that jumps to 1 at a drop or resolution and decays |
| `mu_drop_eta` | Seconds until the predicted drop, or a negative number when none is predicted |
| `mu_drop_beats` | Beats until the predicted drop (tension model), or a negative number when none is in sight |
| `mu_release_beats` | Beats until the next section change of any kind, or a negative number when none is in sight |
| `mu_rise` | 0 to 1, rises as the predicted drop gets closer. Steps once per beat; for a smooth ramp use `mu_drop_beats` |
| `mu_section` (`long`) | Section label: intro, verse, build, drop, breakdown, outro, unknown |
| `mu_section_age` | Seconds since the current section started |
| `mu_novelty` | How surprising the last moment was compared with the prediction |

Stems (available for `drums`, `bass`, `vocals`, `other`):

| Name | Meaning |
| :--- | :--- |
| `mu_<stem>_level` | Envelope of that stem, 0 to 1 |
| `mu_<stem>_onset` | Impulse on each onset in that stem, decaying |

Drum hits:

| Name | Meaning |
| :--- | :--- |
| `mu_kick`, `mu_snare`, `mu_hat` | Impulse per hit, decaying |
| `mu_kick_count`, `mu_snare_count`, `mu_hat_count` | Running counts. Hash these for a different random result on every hit |
| `mu_kick_next` | Seconds until the next predicted kick |

Pitch and harmony:

| Name | Meaning |
| :--- | :--- |
| `mu_melody_pitch` | Lead melody pitch as a fractional MIDI note, 0 when none |
| `mu_melody_conf` | Confidence, 0 to 1 |
| `mu_bass_pitch` | Bass note, same convention |
| `mu_key` (`long`), `mu_mode` (`long`) | Detected key (0 to 11) and major or minor |
| `mu_brightness` | Spectral centroid mapped to 0 to 1 |
| `mu_width` | Stereo width, 0 to 1 |

### Texture inputs (ISF type `image`, or `audioFFT` / `audio`)

| Name | Layout |
| :--- | :--- |
| Any `audioFFT` input | Standard ISF: spectrum of the full mix. Columns are frequency bins |
| Any `audio` input | Standard ISF: waveform of the full mix |
| `mu_spectrum` | Rows: mix, drums, bass, vocals, other. Columns: log-spaced frequency bands |
| `mu_chroma` | 12 columns, one per pitch class |
| `mu_history` | Scrolling record of the main scalar signals. Rows are signals in a fixed documented order, columns are time. The right-hand part of the texture holds the **predicted future** for signals that have a prediction. A `mu_history_now` float gives the column of the present moment |

`mu_history` is what makes trails, scrolling spectrogram-style visuals, and anticipatory effects simple to write: a shader can look a second ahead at the predicted kick row and start a wipe that arrives on time.

### Jacket inputs for pixel-exact shaders

Shaders that run in LED space get the LED attribute textures from [document 2](02_visualization_engine.md) through reserved names with the prefix `jk_` (`jk_pos_mm`, `jk_cell`, `jk_tri_local`, `jk_panel`, `jk_chain_slot`, and so on), plus helper functions supplied by the host (neighbour lookup on the triangle lattice, distance in millimetres, triangle-local barycentrics). A shader declares that it is LED-space in its sidecar metadata, not in the ISF header, so the header stays standard.

## 3.3 Example header

```json
/*{
  "ISFVSN": "2",
  "DESCRIPTION": "Rings that fire on each kick and tighten as tension rises",
  "CATEGORIES": ["generator", "jacket"],
  "INPUTS": [
    { "NAME": "mu_beat",       "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1000000.0 },
    { "NAME": "mu_kick",       "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_kick_count", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1000000.0 },
    { "NAME": "mu_tension",    "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_spectrum",   "TYPE": "image" },
    { "NAME": "ringColor",     "TYPE": "color", "DEFAULT": [1.0, 0.3, 0.1, 1.0] }
  ]
}*/
```

`ringColor` is an ordinary parameter: it shows up in the app as a control and as a modulation target for the autopilot.

## 3.4 Rules for the vocabulary

- **Versioned.** The list of `mu_` names and the row order of `mu_history` and `mu_spectrum` are a published table with a version number. Names are only ever added.
- **Always defined.** If a signal is unavailable (stems disabled on a hot phone, no beat lock yet), the input still has a sensible value: levels fall back to band energies, confidences go to 0. A shader never has to branch on "is this feature present".
- **Normalised.** Everything that is a level is 0 to 1 after adaptive normalisation in the analysis, so shaders do not need per-song gain controls.
- **Evaluated at display time.** Phases and predicted quantities are computed for the moment the frame will be seen, as described in [document 1](01_system_architecture.md).
- **Impulses are frame-rate independent.** An impulse such as `mu_kick` is defined as a decaying envelope with a fixed time constant, not a single-frame flag, so a shader cannot miss a hit. The matching counter changes exactly once per hit.

## 3.5 Importing other formats

- **Shadertoy:** a converter wraps `mainImage` in ISF boilerplate and maps the Shadertoy uniforms (`iTime`, `iResolution`, `iChannel0` as audio) to ISF inputs. Multi-buffer Shadertoys map to ISF passes. Not everything converts automatically; failures are reported at import.
- **Plain ISF from the public library:** works as-is.
- **projectM presets:** out of scope for the first version. Noted as a possible extra layer type.

## 3.6 Things to verify early

- How many shaders from the public ISF library compile through the chosen GPU path without edits (this is one of the first experiments in [document 10](10_roadmap_and_risks.md)).
- Licences of any shader collections bundled with the app. ISF library shaders and Shadertoy shaders carry their own licences per file.

## References

- ISF specification and JSON reference: https://docs.isf.video/ref_json and https://github.com/mrRay/ISF_Spec
- ISF audio visualiser chapter: https://docs.isf.video/primer_chapter_8
