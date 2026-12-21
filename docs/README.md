# LEDJacket App: Software Architecture Plan

Status: **draft for Anhad's review, December 2026.** Planning only. No code has been written against this plan.

These documents plan the software that sits between music and the jacket's USB port: a visualization engine that runs natively on Android and Windows, a music analysis stack that drives it, the packing of display data for the FPGA, and the phone app around it.

## Reading order

| # | Document | What it covers |
| :-: | :--- | :--- |
| 1 | [System architecture](01_system_architecture.md) | The whole pipeline, what is shared between phone and laptop, technology choices, threads, clocks and latency |
| 2 | [Visualization engine](02_visualization_engine.md) | Layers, compositing, canvas space vs LED space, video mapping, pixel-exact animations, the power-aware output stage |
| 3 | [Music shader format](03_music_shader_format.md) | The shader file format and the music inputs every shader can bind to |
| 4 | [Music analysis](04_music_analysis.md) | From raw audio to beats, stems, melody, structure, tension and release, and prediction |
| 5 | [Autopilot](05_autopilot.md) | The "Resolume on autopilot" director that picks and modulates content |
| 6 | [Jacket configuration file](06_jacket_config.md) | The file a scan produces: where each node is physically and electrically |
| 7 | [USB link and packing](07_usb_link_and_packing.md) | Byte order on the wire to the FPGA, control and telemetry messages |
| 8 | [Connection lifecycle and telemetry](08_connection_and_telemetry.md) | What happens on plug-in, steady-state monitoring, faults |
| 9 | [App UI](09_app_ui.md) | The three pages, the library, Android services and permissions |
| 10 | [Roadmap, risks and open questions](10_roadmap_and_risks.md) | Build order, early experiments, and what I need Anhad to decide |

## The plan in one page

```mermaid
flowchart LR
    subgraph IN [Audio in]
        LB[Loopback capture]
        MIC[Microphone]
        FILE[File / in-app player]
    end
    subgraph CORE [Shared core: runs on Android and Windows]
        MA[Music analysis<br/>beats, stems, melody,<br/>structure, tension, prediction]
        AP[Autopilot director]
        VE[Visualization engine<br/>GPU compositor]
        PK[Packer and link protocol]
    end
    subgraph SHELL [Platform shell]
        UI[Android app: 3 pages<br/>Windows: dev harness]
        USB[USB transport]
    end
    LB --> MA
    MIC --> MA
    FILE --> MA
    MA -- MusicState --> AP
    MA -- MusicState --> VE
    AP -- layer stack + modulation --> VE
    VE -- LED colour buffer --> PK
    PK --> USB
    USB --> FPGA[Central controller<br/>FT2232H to ECP5]
    FPGA -- telemetry --> USB
    USB --> UI
    VE -- previews --> UI
    UI -- user choices --> AP
```

The key ideas:

1. **One shared native core, thin platform shells.** The engine, music analysis, autopilot, packer and link protocol are one native library. Android wraps it in a Kotlin app. Windows wraps it in a small desktop harness. Nothing is emulated.
2. **Two rendering spaces.** Video and ordinary shaders render to a small 16:9 *canvas* that is projected onto the jacket through a per-LED UV table. Pixel-exact animations render directly in *LED space*, where one texel is one LED. Both are composited on the GPU.
3. **The jacket is tiny in pixels and starved for power.** About 112,000 LEDs is less than a 480 x 270 image, so GPU load is small. But one node at full white draws the whole 2 A of its port fuse. The engine therefore models current per chain and for the whole jacket and shapes brightness itself, with the FPGA and MCU limits as the safety net.
4. **Music is described once, as a `MusicState`.** Analysis produces one versioned structure (beat phase, stems, melody, tension, predicted events). Shaders, the autopilot and the dashboard all read the same structure. It can be recorded and replayed, which makes the engine testable on a laptop with no jacket and no live audio.
5. **Shader format: ISF plus a reserved set of music input names.** ISF is an existing open format with audio inputs and a big shader library. Jacket-aware shaders declare extra inputs with reserved `mu_` names that the engine fills in automatically.
6. **Everything is timed against one clock and rendered slightly into the future.** Beat-locked visuals are scheduled for the moment the LEDs will actually latch, using the predicted beat grid, so pipeline latency does not show on anything periodic.
7. **The wire order is data, not code.** The phone gathers bytes through a lookup table built from the jacket configuration and a node model generated from the KiCad board. The FPGA only has to route bytes.

## Ground rules used while writing this

- Hardware facts come from the KiCad schematics and the parent repo README. The firmware repo's protocol documents are agent-written drafts from November 2026 and disagree with the current hardware in places (70 chains vs 80 FPGA ports, the controller MCU, the buck). Where this plan builds on them it says so, and it lists the mismatches in [document 7](07_usb_link_and_packing.md).
- Anything marked **Open** is a decision for Anhad or a fact I could not verify. They are collected in [document 10](10_roadmap_and_risks.md).
- The 2022 code in `android/app/` is left alone. It already contains the seed of this design (MediaCodec to an OpenGL surface, then a `map.bmp` lookup that reorders pixels for the LEDs), and is worth keeping as reference until the new app replaces it.
