# 10. Roadmap, Risks and Open Questions

## 10.1 Decisions needed from Anhad

| # | Decision | Recommendation | Affects |
| :-: | :--- | :--- | :--- |
| D1 | Core language and GPU API | **Decided 2026-12-19: C++ + OpenGL ES 3.1, ANGLE on Windows** | Everything in `core/` |
| D2 | Shader format | ISF plus reserved `mu_` music inputs | Content, shader host |
| D3 | Packing order on USB | Ragged byte interleave across chains, pixel bytes only, FPGA adds chain headers | Gateware and packer |
| D4 | Should the laptop be able to drive the jacket, or only preview? | Put packer and protocol in the shared core now; write the Windows USB transport when it is first useful for bring-up | Scope |
| D5 | What happens to the 2022 app code | Leave in place as reference until the new app runs, then move it aside | Repository |
| D6 | First pixel format | RGB888 only at first | Link, node firmware |
| D7 | The music analysis direction | This plan's tiers are a starting proposal; Anhad said more detail is coming | Document 4 |

## 10.2 Facts I could not establish

| # | Question | Why it matters |
| :-: | :--- | :--- |
| Q1 | Which Android phone (chipset, Android version)? | Chooses the ML acceleration path and sets the performance budget |
| Q2 | Do the music apps Anhad uses allow playback capture? | Decides whether loopback is the main input on the phone or microphone is |
| Q3 | Is there memory on the FPGA module the gateware intends to use for whole-frame buffering? | Sets how sensitive the link is to USB jitter |
| Q4 | Does supervisor data (power, current, temperature) reach the phone through the FPGA link? | Otherwise the app needs a second path |
| Q5 | Is the phone meant to charge while connected? | The data port does not supply power. The original brief wanted low-power charging |
| Q6 | LED idle current, and real current at full scale | The power model and how bright the jacket can run |
| Q7 | Transfer curve and bit depth the node firmware expects on the wire | Output stage encoding |
| Q8 | Final node byte order and whether nodes report model and firmware revision | Node model file, verify step |
| Q9 | How many chains and nodes the first jacket will really have, and the longest chain | Frame rate ceiling and bandwidth |
| Q10 | Triangle lattice pitch and panel shapes | Layout section of the configuration |
| Q11 | Licences of candidate models and shader collections | What can be bundled |

## 10.3 Early experiments

Short, throwaway experiments that remove the biggest unknowns before any architecture is built. Each has a pass mark.

| # | Experiment | Pass mark | If it fails |
| :-: | :--- | :--- | :--- |
| E1 | Run 50 shaders from the public ISF library and 20 from Shadertoy on the phone (OpenGL ES) and on Windows (ANGLE) | 90 % compile and look the same on both without hand edits | Catalogue what fails and add rewrites to the shader host |
| E2 | Decode three 640 x 360 clips at once on the phone and composite them at 60 frames per second | Under 4 ms of frame time, no dropped frames over 10 minutes | Add a zero-copy decode path, or the compressed-texture clip format |
| E3 | Android bulk writes to an FT2232H in synchronous FIFO mode into a trivial FPGA sink that counts bytes and gaps | 25 MB/s sustained, longest stall under 4 ms | Native transfer code; then RGB565; then lower frame rate |
| E4 | Run a causal beat and downbeat tracker on the phone for an hour | Under 15 % of one core, no thermal throttling, downbeats mostly right on the reference playlist | Fall back to the DSP tracker with the phase-locked loop |
| E5 | Run a low-latency stem model on the phone | Faster than real time with headroom, sustainable for an hour | Stems tier becomes laptop and known-track only; phone uses tier 1 |
| E6 | Playback capture from the actual music apps | Audio arrives | Microphone becomes the primary phone input |
| E7 | Power sanity check on one real chain: full-chain patterns at increasing brightness against measured current and fuse behaviour | Model within 10 % of measurement | Fix the current model before building the limiter |

E3 and E7 need hardware. The rest can start immediately.

## 10.4 Build order

Each milestone ends with something that can be watched.

| # | Milestone | Contents | Visible result |
| :-: | :--- | :--- | :--- |
| M0 | Experiments | E1 to E6 | Q2 settled, shader compatibility known |
| M1 | Engine skeleton on Windows | Core project, canvas compositor, ISF host, one video layer, synthetic jacket configuration, projection, LED space, jacket preview viewport | A video loop and a shader mapped onto a virtual jacket on the laptop |
| M2 | Music basics | Capture on Windows, L1 features, beat tracking with the phase-locked loop, `MusicState`, `mu_` bindings, record and replay, dashboard widgets | Shaders locked to the beat of whatever the laptop is playing |
| M3 | Android shell | The three pages, foreground service, capture, decode, engine surfaces | The same thing running on the phone |
| M4 | Link | Configuration loader, node model generator, packer, protocol, simulator transport; then real USB when gateware exists | Packed frames round-trip through the simulator; first light on real nodes |
| M5 | Output stage | Power model and shaping, calibration, gamma, telemetry store, thermal view | A bright clip that stays inside the current budget and still looks good |
| M6 | Autopilot v1 | Library metadata, import pipeline, section behaviours, modulation, shuffle | Hands-off playback that follows song structure |
| M7 | Deeper music | Drum and pitch models, tension and release, prediction, optional stems tier | Builds and drops that land |
| M8 | Pixel-exact content and tools | LED-space shaders, triangle sprites, baked sequences, scan integration | Triangle-native animations |
| M9 | Known tracks | Offline analysis cache, fingerprint lock | True lookahead on familiar songs |

M1 to M3 need no hardware at all. M4's simulator half does not either, and it produces the reference model the gateware can be tested against.

## 10.5 Risks

| Risk | Likelihood | Impact | Mitigation |
| :--- | :---: | :---: | :--- |
| Real-time stems are too heavy for the phone | High | Medium | Stems are a tier, not a dependency. Tier 1 models give most of the value |
| Power limits make most ordinary video look dim | High | High | Power shaping in the engine, content tagging, autopilot preference for dark-field content, per-chain budgets. Check with E7 early |
| Android USB throughput or jitter is not enough for 58 frames per second at full build | Medium | High | E3 first; native transfers; RGB565; whole-frame buffering in the FPGA |
| Playback capture blocked by the music apps in use | Medium | Medium | Microphone path is first-class; in-app player for local files |
| Shaders behave differently between phone GPU drivers and ANGLE | Low | Medium | E1; golden-frame comparison between the two platforms |
| Phone overheats in a pocket inside the jacket | Medium | High | Tier manager driven by thermal status; small render targets; no work for invisible viewports |
| Beat tracking fails on some genres | Medium | Medium | Confidence-aware shaders, tap-tempo and half/double controls, phase-locked loop holds through gaps |
| Wrong predictions look like glitches | Medium | Medium | Every anticipatory look is designed to resolve if the event does not arrive |
| Protocol drift between app, gateware and node firmware | Medium | High | Versions exchanged at hello, topology epoch, the simulator as the shared reference, one protocol document |
| The firmware drafts are treated as decided | Medium | Medium | Document 7 lists every place this plan differs from them |
| Scope | High | High | The build order gives a useful system at M3 and at every step after |

## 10.6 Out of scope for now

- IMU boards and motion-reactive visuals (the hardware is stalled until the first jacket works). The link and `MusicState`-style contract leave room for a `MotionState` later.
- Wireless input from a stage laptop.
- A desktop content editor. The Windows harness is a development tool.
- iOS.
- Designing the scan procedure in detail.
