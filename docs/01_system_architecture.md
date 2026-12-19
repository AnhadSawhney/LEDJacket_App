# 1. System Architecture

## 1.1 What the software has to do

| Requirement (from Anhad) | Where it lands |
| :--- | :--- |
| Music in by loopback, microphone, or nothing (idle animations) | Audio capture, per platform, feeding the shared music analysis |
| Visualization engine runs on the Android phone and natively on a Windows laptop | Shared native core, no Android emulation |
| Mapped video (16:9 loop projected on the jacket) and pixel-exact animations | Canvas space and LED space in the engine |
| As fast as possible, GPU accelerated | GPU compositor, low-resolution intermediates, fixed frame pacing |
| Pack display data in the order the FPGA wants | Packer, driven by the jacket configuration |
| Jacket configuration from a scan step | Configuration file format and loader |
| Initialise on connect without a rescan, then stream and poll telemetry | Link state machine |
| Three swipeable pages: library, dashboard, settings and debug | Android shell |
| Understand the music like a listener: stems, BPM, melody, tension and release, a few seconds of anticipation | Music analysis and prediction |
| Resolume-like layers on full autopilot | Autopilot director |

## 1.2 The hardware this talks to

Taken from the parent repo README, the port pin map and the schematics.

| Fact | Value | Consequence for the app |
| :--- | :--- | :--- |
| Node | TriangleNode v2: 132 addressable RGB LEDs (two 66-LED triangles on a flex hinge), 8 LED strings, PY32F003, RS-485 | 396 bytes per node at 3 bytes per LED |
| LED | TZ-H1010, 5 mA constant current per colour | 15 mA per LED at white, 1.98 A per node at full white |
| FPGA display ports | 80 (`A1-A24`, `B1-B28`, `C1-C28`), one FPGA data line each, one shared receive line, receive enables through shift registers, a global driver enable | Up to 80 chains transmit in parallel. Only one node can reply at a time |
| Auxiliary bus | `X1-X5`, one shared RS-485 bus on the STM32 | Not part of the video path. Reserved for IMUs later |
| Per-port protection | 2 A PTC fuse | Average chain current has to stay under about 2 A |
| LED supply | 5 V at 60 A from the buck, or direct 5 V for 800 W class supplies | Whole-jacket average is a few percent of full white |
| Video link | FT2232H high-speed USB on its own USB-C data port, 8-bit synchronous FIFO into the ECP5 | The phone is the USB host. Bulk transfers. Practical ceiling about 30 to 40 MB/s |
| Power port | Separate USB-C PD port. Its USB 2.0 full-speed pair goes to the STM32G474 | The phone normally only sees the FT2232H. Supervisor data has to come through the FPGA |
| Current sense | One sensor on the LED rail | Global current is measured. Per-node current is not, so it must be modelled |
| Planned scale | About 70 chains populated, up to about 850 nodes and 112,200 LEDs | 337 kB per RGB888 frame, 20 MB/s at 60 frames per second |

## 1.3 Component map

```
+----------------------------------------------------------------------------------+
|                               PLATFORM SHELL                                     |
|  Android: Kotlin + Compose UI, foreground service, AudioRecord / playback        |
|           capture, MediaCodec, USB host                                          |
|  Windows: small native harness, WASAPI loopback, Media Foundation or FFmpeg,     |
|           WinUSB / libusb                                                        |
+-----------------^------------------------^----------------------^----------------+
                  | audio frames           | decoded video frames | USB bytes
                  | (push)                 | (pull)               | (push/pull)
+-----------------v------------------------v----------------------v----------------+
|                           SHARED NATIVE CORE ("jacket core")                     |
|                                                                                  |
|  audio_in --> [ Music analysis ] --MusicState--> [ Autopilot ]                   |
|                       |                               |                          |
|                       |                         scene description                |
|                       v                               v                          |
|               [ Visualization engine: clip decode, canvas compositor,            |
|                 projection, LED-space compositor, output stage ]                 |
|                       |                               |                          |
|                 LED colour buffer              preview textures                  |
|                       v                                                          |
|               [ Packer ] --> [ Link protocol + state machine ] <--> transport    |
|                                        |                                         |
|                                  telemetry store                                 |
+----------------------------------------------------------------------------------+
```

### What is shared and what is not

| Piece | Shared core | Android shell | Windows shell |
| :--- | :---: | :---: | :---: |
| Music analysis, MusicState, prediction | yes | | |
| Visualization engine, shaders, compositing | yes | | |
| Autopilot | yes | | |
| Jacket configuration loader, packer, link protocol, telemetry store | yes | | |
| Viewport rendering (jacket preview, thermal view, music graphs) | yes, drawn by the engine into a surface the shell provides | hosts the surface | hosts the surface |
| Audio capture | interface only | AudioRecord, AudioPlaybackCapture | WASAPI |
| Video decode | interface only | MediaCodec | Media Foundation or FFmpeg |
| USB transport | interface only | Android USB host API | WinUSB or libusb |
| ML runtime acceleration | common model files | NNAPI / vendor NPU / GPU delegate | DirectML / CUDA / CPU |
| Library browser, settings screens, navigation | | yes | minimal debug panels |

Anhad's requirement is that only the visualization engine must run on a computer. The plan puts the packer and link protocol in the shared core as well, because they are pure logic with no platform dependence, and having them on Windows gives a laptop bring-up tool for the FPGA and a software jacket simulator for tests at no extra design cost. The Windows USB transport itself is optional work that can wait.

Drawing the viewports inside the engine (rather than in Android UI code) means the laptop shows exactly what the phone shows, and the dashboards do not have to be written twice.

## 1.4 Technology choices

### Core language and GPU API

Two workable options. Both run natively on Android and Windows.

| | Option A: Rust + wgpu (not chosen) | Option B: C++ + OpenGL ES 3.1 (ANGLE on Windows) (**chosen**) |
| :--- | :--- | :--- |
| GPU backend | Vulkan on Android, Direct3D 12 or Vulkan on Windows | GLES on Android, GLES translated to Direct3D 11 on Windows |
| Shader ecosystem (ISF, Shadertoy are GLSL ES) | Needs a translation step: rewrite the ISF GLSL to modern GLSL, compile to SPIR-V with glslang, hand to wgpu | Runs almost as written |
| Android video into a texture | No ready-made zero-copy path. Use a CPU copy of small frames (acceptable at 640 x 360), or write interop later | Well trodden: MediaCodec to SurfaceTexture to external texture. The 2022 app already does this |
| Longevity | Vulkan and D3D12 are where the platforms are going | GLES is frozen but will be supported for many years |
| Safety and build | Memory safe, one build system for both targets, strict compiler helps when agents write most of the code | Mature, but manual memory management and CMake plus Gradle plumbing |
| ML and DSP libraries | Good bindings exist for ONNX Runtime; DSP crates are adequate | Everything has a C or C++ API |

**Decided (Anhad, 2026-12-19): Option B, C++ with OpenGL ES 3.1.** Reasons: Anhad reads C++ and not Rust, and the OpenGL ES path is the proven one. ISF and Shadertoy shaders run almost as written, and Android video goes straight from MediaCodec into a texture. On Windows the same OpenGL ES code runs through ANGLE, which translates it to Direct3D 11.

What this choice asks for in return:
- Threading discipline has to come from the design, not the compiler: the queue and snapshot rules in 1.5 are mandatory, and the core is built and tested with thread and address sanitizers on Windows.
- One build system for the core (CMake), driven by Gradle on Android and directly on Windows.
- All OpenGL calls stay on the render thread. Other threads hand it data, never GL objects.

Ruled out:
- A game engine (Unity, Godot, Bevy as a framework): too much runtime for a headless compositor with custom audio and USB output.
- A web stack (WebGPU in a WebView or Electron): loopback audio, USB bulk throughput and background execution are all harder there.
- Kotlin Multiplatform for the engine: fine for UI, wrong tool for DSP and GPU work.

### Other choices

| Area | Choice | Why |
| :--- | :--- | :--- |
| Android UI | Kotlin, Jetpack Compose, a horizontal pager with a bottom navigation bar | Standard, matches the three-page layout |
| Windows harness | A single window using Dear ImGui | Just enough to pick clips, see viewports, tune parameters |
| Core build | C++20, CMake, a small set of vendored libraries (ANGLE on Windows, a JSON parser, an FFT library, ONNX Runtime) | One language Anhad can read |
| ML inference | ONNX model files, ONNX Runtime with the best execution provider available per device; LiteRT as the alternative if NPU support is better on the chosen phone | One model format for phone and laptop |
| Shader format | ISF 2.0 plus reserved music inputs | See [document 3](03_music_shader_format.md) |
| Video clips | Transcoded at import to a small, decoder-friendly format | See [document 2](02_visualization_engine.md) |
| Configuration and metadata | JSON with a schema version; large tables as binary sidecars | Human-readable, diffable |

## 1.5 Threads and data flow

| Thread | Rate | Job | Talks to others through |
| :--- | :--- | :--- | :--- |
| Audio callback | Every 5 to 10 ms | Copy captured samples into a ring buffer with a timestamp. Nothing else | Lock-free ring buffer |
| Analysis | Every hop (about 10 ms) | DSP features, beat tracker, light models, tension, prediction. Publishes MusicState | Latest-value buffer (writer never blocks) |
| Heavy inference | As fast as the device allows | Stem separation and other large models. Results are stamped with the audio time they describe | Timestamped queue merged by the analysis thread |
| Director | About 10 to 30 Hz and on events | Autopilot decisions | Scene description snapshot |
| Decode | Per clip, ahead of need | Keep a few frames ready for each active clip | Small frame queues |
| Render | Output frame rate (target 60 Hz) | Composite, project, output stage, read back | Frame hand-off to link |
| Link write | One write per frame | Pack and send. Highest priority after audio | Bounded queue of at most one pending frame (newest wins) |
| Link read | Continuous | Parse telemetry into the telemetry store | Latest-value store |
| UI | Display rate | Draw pages, send user commands | Command queue into the core |

Rules that keep this predictable:
- The audio callback and the link writer never wait on a lock held by anything slower.
- Every piece of music information carries the audio timestamp it refers to. Late results from slow models are merged at the right point in history, not treated as "now".
- If rendering falls behind, frames are dropped, never queued. A late frame on the jacket is worse than a skipped one.

## 1.6 One clock, and rendering into the future

All timing is expressed on the **audio clock**: sample count of the capture stream converted to seconds. Wall-clock and GPU time are mapped onto it.

The path from sound to light has delay:

| Stage | Typical delay |
| :--- | :--- |
| Capture buffering | 5 to 20 ms |
| Analysis hop and model latency | 10 to 30 ms |
| Render and read back | 8 to 17 ms |
| Pack and USB | 1 to 4 ms |
| FPGA buffering before it starts transmitting | 2 to 5 ms |
| RS-485 frame transmission, then all nodes latch together | up to 17 ms at RGB888 on a 13-node chain |
| **Total** | **roughly 45 to 90 ms** |

Two mechanisms deal with this:

1. **Predictive rendering.** The render thread does not draw "now". It draws for `t_display = now + measured pipeline delay`. Anything tied to the beat grid (beat phase, bar phase, predicted kicks) is evaluated at `t_display`, so periodic content lands on the beat. The link reports how long frames really take to reach the LEDs (frame sequence echo in telemetry), so the delay is measured rather than assumed.
2. **Short paths for transients.** Unpredictable events (a one-off hit, a vocal entry) cannot be anticipated, so their raw latency is kept as small as possible: onset features take the fast DSP path, not the slow model path.

When the microphone is the source in a venue, sound takes about 3 ms per metre to arrive from the speakers, which is slack in our favour. When the phone is the player, there is none, which is why predictive rendering is the default design and not an optimisation.

## 1.7 Operating modes

| Mode | Audio | What the engine does |
| :--- | :--- | :--- |
| Music, loopback | Audio other apps are playing on the phone, or the Windows output mix | Full analysis |
| Music, microphone | Ambient sound | Full analysis with noise-robust settings; stems tier may be reduced |
| Music, known track | In-app player or a recognised track with cached analysis | Offline-quality analysis and true lookahead ([document 4](04_music_analysis.md)) |
| Idle | Silence detected or no input chosen | Autopilot runs the idle playlist on an internal tempo |
| Manual | Any | User picks layers; autopilot only modulates, or is off |
| Service | None | Test patterns, scan and commissioning, node locate |

## 1.8 Proposed repository layout

The existing 2022 Android project stays where it is until the new app replaces it. New work goes beside it:

```
LEDJacket_App/
├── app/                 2022 app (reference, untouched)
├── docs/                these documents
├── core/                shared native core
│   ├── music/           analysis, MusicState, prediction
│   ├── engine/          compositor, shader host, projection, output stage, viewports
│   ├── director/        autopilot
│   ├── jacket/          configuration loader, node models, packer
│   ├── link/            protocol, state machine, telemetry store, simulator
│   └── ffi/             the one C-compatible API the shells call
├── android/             Kotlin app: UI, services, capture, decode, USB transport
├── desktop/             Windows harness
├── content/             starter shaders, test clips, example jacket configurations
└── tools/               clip importer, MusicState recorder and replayer, benchmarks
```
