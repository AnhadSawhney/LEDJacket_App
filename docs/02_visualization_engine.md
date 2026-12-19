# 2. Visualization Engine

The engine turns a scene description (which clips, shaders and effects are active, and how they are modulated) plus the current `MusicState` into one colour per LED, at a fixed frame rate, on the GPU.

## 2.1 Sizing: what "fast" means here

| Quantity | Value |
| :--- | :--- |
| LEDs at full build | about 112,200 (850 nodes x 132) |
| Equivalent image | less than 480 x 270 |
| Useful canvas resolution | 640 x 360 is already more than twice the LED count |
| Output frame rate ceiling | Set by the longest chain on RS-485, not by the GPU. About 58 frames per second at 3 bytes per LED on a 13-node chain at 3 Mbit/s |

A phone GPU can fill a 640 x 360 target hundreds of times per frame. So GPU acceleration is not about raw pixel throughput. It buys three things:

1. **Headroom for stacking.** Many layers, multi-pass shaders, feedback effects and blurs, all inside a few milliseconds.
2. **Low, steady latency.** A frame that always takes 3 ms can be scheduled precisely against the beat.
3. **Low power and heat on the phone**, which leaves the thermal budget for the machine-learning models. Those are the expensive part of this system.

Design consequence: keep every intermediate small, do nothing at source-video resolution, and never let a frame wait on the CPU.

## 2.2 Two spaces

```
   CANVAS SPACE (16:9, e.g. 640x360, linear float)          LED SPACE (one texel = one LED)

   base video / shader  ─┐
   overlay video         ├─► canvas compositor ─► PROJECTION ─┐
   canvas effects       ─┘      (blend, key)      (per-LED UV) │
                                                               ├─► LED compositor ─► OUTPUT STAGE ─► read back
   pixel-exact animations (LED-space shaders, baked sequences) ┘     (blend, LED       (brightness, power,
   LED-space effects                                                  effects)          gamma, quantise)
```

### Canvas space
A small 16:9 floating-point render target. Video clips and ordinary shaders (anything written for a rectangular screen) live here. This is where "Resolume but simpler" compositing happens.

### LED space
A render target in which each texel is exactly one physical LED. A set of read-only **attribute textures** of the same size, built from the jacket configuration, tell a shader everything about the LED it is shading:

| Attribute | Meaning |
| :--- | :--- |
| `pos_mm` | Position on the flattened garment pattern, in millimetres |
| `view_xy` | Position in the front/back preview layout |
| `uv[n]` | Canvas coordinates for each projection preset |
| `body_xyz`, `normal` | Approximate position on a body model (optional, later) |
| `panel` | Front left, front right, back, left sleeve, right sleeve, and so on |
| `cell` | Triangle cell coordinates on the panel's triangular lattice, and whether the triangle points up or down |
| `tri_local` | Row and column inside the 66-LED triangle, and barycentric coordinates |
| `node`, `chain`, `slot` | Electrical identity |
| `footprint` | Size of the area this LED represents on the canvas, for filtering |
| `valid` | 0 for unused texels and LEDs masked as dead |

The LED-space texture is laid out so that it is easy to author for and cheap to pack: one row per triangle (66 texels used), rows grouped by node, nodes grouped by chain. At full build that is roughly a 66 x 1700 region, stored in a texture of about 128 x 2048 or tiled into 512 x 512. The exact layout is an internal detail hidden behind the attribute textures.

### Projection
The step that moves canvas content into LED space: for every LED, sample the canvas at that LED's `uv`.

- **Filtering.** LED pitch is coarse compared with canvas pixels, so a single-point sample aliases badly (thin lines flicker as the video moves). The projection samples a mip level chosen from `footprint`, which approximates averaging the canvas over the area each LED covers.
- **Projection presets** are different UV tables for the same jacket, selectable per layer group:

| Preset | Idea |
| :--- | :--- |
| Front and back mirrored | The 16:9 frame fills the front; the back shows the same frame mirrored, sleeves continue the edges |
| Wraparound | The frame wraps once around the torso |
| Back billboard | Full frame on the back, a cropped or ambient version on the front |
| Per-panel | Each panel gets the full frame (good for abstract loops) |
| Body projection (later) | A virtual projector in front of a 3D body model, so content looks undistorted from the audience |

UV tables are generated from LED pattern positions by small projection functions, and cached. A preset is data, so adding one does not touch engine code.

## 2.3 Layer model

A deliberately small subset of Resolume:

| Layer kind | Space | Count | Notes |
| :--- | :--- | :--- | :--- |
| **Base** | Canvas or LED | Exactly one active | Opaque. A video loop, a generative shader, or a pixel-exact animation. Changing it is a cut or a crossfade |
| **Overlay** | Canvas or LED | Zero to a few, stacked in order | Transparent or keyed video, or a shader that outputs alpha. Each has a blend mode and opacity |
| **Effect** | Canvas or LED | Zero to a few, in order | Takes the composite so far as input: colourise, feedback trails, kaleidoscope, strobe, pixelate-to-triangle, edge glow |
| **Master** | LED | Always present | Brightness, power limiting, colour calibration, gamma, quantisation |

Blend modes: normal (alpha), add, screen, multiply, lighten. Additive blending matters more than usual here because dark backgrounds are cheap in power (see 2.7).

Every layer has **parameters** (opacity, speed, colour, effect amounts, plus whatever the shader declares). Every parameter can be driven by a **modulator**: a mapping from a `MusicState` signal through a curve to the parameter range. The autopilot sets and changes modulators; the user can override them.

The scene description handed to the render thread each frame is a plain immutable snapshot: the ordered layer list, each layer's source, parameter values and modulators, and any transition in progress.

### Order of evaluation

1. Render the canvas group: base (if canvas), overlays and canvas effects, bottom to top.
2. Project the canvas result into LED space.
3. Continue in LED space: base (if LED-space), LED-space overlays and effects.
4. Master stage.

This is a fixed two-group pipeline rather than a free-form node graph. It covers the stated needs, and the common case of a pixel-exact overlay on top of mapped video.

## 2.4 Content types

| Type | File | Runs in | Music input |
| :--- | :--- | :--- | :--- |
| Opaque video loop | Transcoded video + sidecar | Canvas | Optional: playback can be beat-synced |
| Transparent or keyable video | Transcoded video (alpha as a second plane, or a key colour) + sidecar | Canvas | Optional |
| Generator shader | ISF fragment shader | Canvas or LED | Usually |
| Effect shader | ISF shader with an image input | Canvas or LED | Optional |
| Pixel-exact shader | ISF shader marked as LED-space, uses LED attributes | LED | Usually |
| Baked pixel-exact animation | A frame sequence stored directly in LED order | LED | Optional: frame index driven by beat |
| Still image or sprite sheet | PNG + sidecar | Canvas or LED (triangle sprites) | Optional |

Every item has a small **sidecar metadata file** ([document 9](09_app_ui.md) gives the fields): role, space, blend defaults, tags for the autopilot, measured brightness statistics, loop length in beats.

### Video clips: transcode at import

Source clips arrive as arbitrary 16:9 video. Playing them as-is would waste decode effort on resolution the jacket cannot show, and long-GOP files cannot be scrubbed, reversed or restarted instantly.

At import (on the phone in the background, or with the desktop tool) each clip is converted to an engine format:

| Property | Choice | Reason |
| :--- | :--- | :--- |
| Resolution | 640 x 360 (configurable) | Above the LED count, cheap to decode several at once |
| Codec | H.264 with a keyframe on every frame or a very short GOP | Hardware decoders everywhere; instant seek, reverse, speed change, beat-synced retrigger |
| Alpha | Stored as a second plane in the same frame (colour above, matte below) | Alpha-capable codecs are not reliably hardware-decoded on Android |
| Keyed clips | Left as-is, with key colour and tolerance in the sidecar | Luma key and chroma key are shader effects |
| Extras produced | Thumbnail, duration, average and peak brightness over time, dominant colours, detected loop length | Feeds the library UI, the autopilot, and the power model |

On Android the decoder writes straight into an OpenGL external texture (the 2022 app already does this). On Windows, at 640 x 360 a frame is about 350 kB of YUV, so a plain CPU upload is negligible and a zero-copy path is an optional later optimisation.

A GPU-compressed-frame format in the style of HAP (frames stored as compressed textures and uploaded directly) is the obvious later upgrade if many simultaneous clips are wanted. It is not needed for one base plus a few overlays.

### Playback transport per clip

- Free-running at native speed, or
- **Beat-synced**: the clip is declared to be N beats long; its position is `fract(beat / N)`, so it loops exactly with the music and speeds up or slows down with the tempo, or
- **Scrubbed** by any modulator (for example, position follows the energy envelope), or
- **Retriggered** on an event (restart on every downbeat or every kick).

## 2.5 Pixel-exact animations

"Pixel-exact" means the author addresses real LEDs, triangles and nodes, with no resampling.

Addressing available to LED-space content:

| Level | Address | Typical use |
| :--- | :--- | :--- |
| LED in triangle | row 0 to 10, column 0 to row | Glyphs and icons drawn on the 66-LED triangle, edges, corners, concentric triangles |
| Triangle on panel | lattice cell (i, j, up or down) and its neighbours | Cellular automata, flood fills, triangle-by-triangle wipes, sparkle per triangle |
| Node | node index (two triangles) | Per-node colour blocks |
| Chain and slot | chain index, position along the chain | Chases along the physical wiring, diagnostics |
| Garment | millimetres on the pattern, panel id | Exact geometric shapes that ignore the 16:9 canvas |

Authoring routes:

1. **LED-space shaders.** The normal route. An ISF shader that reads the attribute textures. One file works on any jacket configuration.
2. **Triangle sprites.** A sprite sheet of 66-LED triangle images (stored as small 11 x 11 bitmaps with the unused half ignored). A shader places sprites on chosen cells. Good for text, numbers and symbols.
3. **Baked sequences.** Frames stored directly in LED order for one specific jacket configuration, produced by an external tool. Fastest to play, but tied to that configuration. The file records the configuration hash it was baked for.

The lattice is regular within a panel but not across panels (seams, sleeves), and there are gaps between boards for the fabric to flex. Neighbour relations therefore come from the configuration file's explicit cell list, not from assuming one continuous grid.

## 2.6 The shader host

- Loads ISF files ([document 3](03_music_shader_format.md)), parses the JSON header, generates the uniform declarations, and compiles for the platform's GPU backend.
- Supports ISF multi-pass rendering and persistent buffers, which is what feedback and trail effects are built from.
- Binds standard ISF inputs (time, render size, images, audio textures) and the reserved music inputs.
- Compiles in the background. A shader that fails to compile is flagged in the library with its error message and is never selected by the autopilot.
- Hot reload on the Windows harness: saving the file recompiles it. That is the shader development loop.
- Each shader is benchmarked once at import (milliseconds per frame on this device) so the autopilot can respect a frame-time budget.

## 2.7 The output stage and the power problem

The output stage converts the floating-point LED-space composite into the bytes that go on the wire. In order:

1. Master brightness (user).
2. **Power shaping** (below).
3. Colour calibration: per-channel white balance, optional per-node trim from the configuration.
4. User gamma, then encoding to the fixed transfer curve the node firmware expects.
5. Temporal or ordered dither to hide 8-bit steps at low brightness (the nodes add their own high-rate dithering, so this stage only needs to produce good 8-bit values).
6. Quantise to the wire pixel format.

### Why power shaping belongs in the engine

The numbers, from the LED datasheet and the schematics:

| Limit | Value | Equivalent average drive |
| :--- | :--- | :--- |
| One LED at full white | 15 mA | |
| One node at full white | 1.98 A | |
| One port fuse | 2 A | **One** node at full white. A 13-node chain may average about 7.8 % of full white |
| Buck output | 60 A | About 3.6 % of full white across 112,200 LEDs |
| Direct 5 V, 800 W supply | 160 A | About 9.5 % |

(These ignore the LEDs' idle current, which makes things tighter. **Open:** measure it.)

So the jacket can never show a bright full-frame image. It shows bright accents on a mostly dark field. If the engine ignores this and the FPGA simply scales the whole frame down, a bright video turns into a dim grey wash and the punchy moments lose their punch. The engine can do far better because it can choose *how* to fit the budget:

- **Estimate** current per chain and for the whole jacket every frame, from the composite, using a per-LED current model (GPU reduction: sum colour per chain row, then total).
- **Budgets** come from the link at connect time and from live telemetry: per-port limit, total limit from the negotiated supply, and thermal derating.
- **Shape** in this order of preference: tone-map highlights (keep peaks, compress mid-tones), raise the black point threshold so dim background drops to true black, reduce saturation of large white areas, and only then scale the affected chains, and last of all the whole frame.
- **Smooth over time.** PTC fuses and supply limits respond to averages over tens of milliseconds to seconds, so a strobe frame may exceed the average budget briefly. The limiter works on a short moving average with a hard instantaneous ceiling.
- **Report** per-node estimated power to the settings page thermal view, and the total next to the measured current so the model can be calibrated against reality.

The FPGA's automatic brightness limit and the MCU's over-current clamp stay as the hard protection. The engine's goal is that they never have to act.

Content is also tagged at import with its average and peak brightness, so the autopilot can prefer power-friendly clips and knows the cost of each choice in advance.

## 2.8 Read back and hand-off

- The LED-space result is copied to CPU memory through an asynchronous GPU read back. At most about 0.5 MB per frame. This costs one frame of latency at worst and never stalls the GPU.
- The packer ([document 7](07_usb_link_and_packing.md)) gathers from that buffer into wire order through a precomputed table. About 340,000 table lookups per frame, well under a millisecond on one core.
- The same LED buffer feeds the jacket preview viewport, so the preview always shows exactly what was sent, including power shaping.

## 2.9 Viewports drawn by the engine

| Viewport | Drawn as |
| :--- | :--- |
| Jacket preview, front and back | One small disc per LED at its `view_xy`, coloured from the LED buffer, with a soft glow |
| Thermal and power view | Same geometry, one flat colour per node: temperature sets lightness, estimated power sets colour saturation and hue |
| Chain and wiring view | Same geometry, coloured by chain, with slot numbers. Used by scan and diagnostics |
| Music dashboard widgets | Spectrum, stem meters, beat and bar clock, tension curve with the predicted future shaded ([document 9](09_app_ui.md)) |
| Canvas monitor | The 16:9 canvas before projection, for debugging mapping |

## 2.10 Testing without hardware

- **Virtual jacket.** The link's simulator transport unpacks frames exactly as the FPGA would and feeds a second preview. If packed output and direct preview ever differ, the packer or the configuration is wrong.
- **Recorded music.** A recorded `MusicState` stream plus its audio drives the engine deterministically on the laptop. Any visual bug can be replayed frame for frame.
- **Golden frames.** A fixed scene, fixed `MusicState` and fixed configuration must produce the same LED buffer on Windows and Android within rounding.
