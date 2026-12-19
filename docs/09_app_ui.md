# 9. App UI

The Android app is a thin shell around the shared core: three pages, swipeable left and right, with navigation buttons at the bottom.

```
┌──────────────────────────────────────────────┐
│  status strip: link • supply • fps • source  │
├──────────────────────────────────────────────┤
│                                              │
│               current page                   │
│        (swipe left / right to change)        │
│                                              │
├──────────────────────────────────────────────┤
│    Library      │   Dashboard   │  Settings  │
└──────────────────────────────────────────────┘
```

A one-line status strip stays visible on every page: link state, supply and measured power, frame rate, audio source and whether a beat is locked. Tapping it jumps to the relevant part of the settings page.

Viewport gestures (pinch, pan) must not fight the page swipe. Viewports capture horizontal drags only after a pinch has started or when zoomed in; otherwise a horizontal swipe changes page.

## 9.1 Page 1: Library

"Resolume, but much simpler." A browser of content and a small live stack.

### Layout

| Area | Content |
| :--- | :--- |
| Top: now playing stack | The active base, overlays and effects as a row of small live thumbnails. Tap one to adjust opacity, blend and parameters; long-press to remove; a pin icon shows layers the autopilot will not touch |
| Autopilot control | Level selector: off, modulate, shuffle, full ([document 5](05_autopilot.md)) |
| Sections (tabs or collapsible groups) | **Base**, **Overlays**, **Effects**, **Music shaders**, **Pixel-exact** |
| Grid | Thumbnails per section. Animated preview on long-press |

### Behaviour per section

| Section | Tap | Rule |
| :--- | :--- | :--- |
| Base | Becomes the base at the next bar (or immediately with a double tap) | Exactly one active. Selecting another replaces it with a cut or crossfade |
| Overlays | Toggles on the stack | Several allowed, stacked in the order chosen. Drag in the now-playing row to reorder |
| Effects | Toggles on the stack | Several allowed, applied in order |
| Music shaders | Added as base or overlay depending on the item's role | Marked with an icon. Greyed with a hint when no audio source is active |
| Pixel-exact | Added as base or overlay | Marked with the jacket configuration it needs, if baked |

- **Shuffle** per section: a toggle on each section header puts that section into the autopilot's pool. Individual items can be excluded with a long-press menu, or starred to be favoured.
- **Badges** on thumbnails: music-reactive, has alpha, power cost (low, medium, high from measured brightness), too slow for this device, failed to compile.
- **Folders.** Sections are folders on storage. Sub-folders appear as groups. Content is added by copying files into the library folder or through an import button; import runs the transcoder in the background and the item appears when ready.

### Item metadata (sidecar file next to each item)

| Field | Purpose |
| :--- | :--- |
| `role` | base, overlay, effect |
| `space` | canvas or LED |
| `blend`, `opacity` | Defaults when added |
| `key` | None, alpha plane, luma key or chroma key with colour and tolerance |
| `beats` | Loop length in beats for beat-synced playback, if known |
| `tags` | Energy range, mood, colour family, motion speed |
| `reacts_to` | Which music signals it uses (read from the shader header for shaders) |
| `defaults` | Default parameter values and default modulations |
| `stats` | Computed at import: duration, average and peak brightness, dominant colours, frame-time cost |
| `requires_config` | Configuration hash, for baked pixel-exact content |

The user never has to write these by hand. Import fills in what it can measure, and a long-press "edit" sheet covers the rest.

## 9.2 Page 2: Dashboard

### Top half: how the engine hears the music

Widgets, drawn by the core so the Windows harness shows the same ones:

| Widget | Shows |
| :--- | :--- |
| Beat clock | Beat and bar phase as a rotating marker, tempo, confidence. Tap to tap-tempo, buttons for half and double |
| Spectrum | Log-frequency spectrum of the mix, with stem colours overlaid when stems are available |
| Stem meters | Drums, bass, vocals, other: level and onset flashes. Kick, snare, hat lights |
| Melody and key | Scrolling pitch trace, detected key |
| Timeline | The last several seconds and the next few: energy and tension curves, section labels, event markers. The predicted part is shaded, and predicted events are hollow until confirmed |
| Autopilot line | The latest decision in words, and what is scheduled next |
| Source selector | Loopback, microphone, file, idle. Input level meter |

The widget area scrolls if it does not fit. The first three are the default visible set.

### Bottom half: the jacket

A 2D viewport showing front and back side by side, each LED drawn at its real position with the colour actually being sent (after power shaping).

- Pinch to zoom, double-tap to reset.
- Toggle between "as sent" and "before power shaping" to see what the limiter is doing.
- Toggle to show the 16:9 canvas with the projection outline over it.
- Works with no jacket connected, from the stored configuration.

## 9.3 Page 3: Settings and Debug

### Top: jacket health viewport

Same front and back geometry. Each node is one flat colour encoding two values at once:

- **Temperature sets lightness** (cool is dark, hot is light).
- **Power draw sets colour** (low is grey, high is strongly coloured).

A two-dimensional legend sits beside it. Reading a two-axis colour map takes practice, so a switch offers single-variable views (temperature only, power only, voltage, sample age, communication errors, chain colouring). Tapping a node opens a card: id, port and slot, temperature and voltage with a short history, estimated power, firmware revision, a "locate" button, and an "ask now" button.

Nodes that are missing or have stale data are hatched.

### Middle: system graphs

| Graph | Source |
| :--- | :--- |
| LED current over time, with the supply limit as a line and the engine's estimate overlaid | Controller current sensor |
| Supply: source type, negotiated voltage and power, rail voltage | Supervisor, through the link |
| Controller temperature, hardware brightness scale | Controller |
| Link: frame rate, measured latency, USB throughput, underruns, dropped frames, checksum errors | Link counters |
| Phone: battery, thermal state, analysis tier in use, frame time | Platform and engine |

### Bottom: settings

| Group | Settings |
| :--- | :--- |
| Output | Master brightness, global gamma, white balance, power budget override (within the supply limit), frame rate and pixel format (auto or fixed) |
| Mapping | Default projection preset, canvas resolution, mirror or flip |
| Audio | Source, microphone gain mode, latency offset trim |
| Analysis | Tier limits (allow stems on battery, and so on), genre profile, known-track cache on or off |
| Autopilot | Rule set, cut frequency, intensity |
| Jacket | Active configuration, configuration history and rollback, **rescan** (the only place a rescan starts), accept replaced node, export and import |
| Service | Test patterns, node test mode, locate, session log export |
| About | App, core, gateware and node firmware versions, protocol version, configuration hash |

## 9.4 Android platform design

| Need | Mechanism | Notes |
| :--- | :--- | :--- |
| Keep running with the screen off and the phone in a pocket | A foreground service owns the core, the audio capture and the USB link. The activity is only a view onto it | Persistent notification with brightness, pause and blackout actions |
| Loopback audio | MediaProjection consent, then playback capture | Consent is asked each session. The projection can be revoked by the system at any time; fall back to microphone when that happens. Players can opt out of capture, so test with the actual music apps |
| Microphone | Record-audio permission | |
| USB | USB host API with a device filter for the controller, so plugging in offers to open the app and permission is remembered | |
| Engine surface | The core renders viewports into surfaces provided by the UI | When the UI is not visible, viewports are not rendered at all; only the LED output path runs |
| Heat and battery | Thermal status and battery callbacks feed the core's tier manager | |
| Storage | Library in a user-visible folder so clips can be copied over from a computer; configurations and caches in app storage | |
| Lock-screen and quick controls | Notification actions and a quick-settings tile for blackout | A blackout that is always one tap away matters for a wearable |

Battery optimisation exemptions and the exact foreground service types need checking against the Android version on Anhad's phone. **Open: which phone.**

## 9.5 Windows harness

One window: the jacket preview, the canvas monitor, the music widgets, a file list for the library, parameter sliders for the selected layer, and the autopilot log. Audio from system loopback or a file. Shader hot reload. Record and replay of `MusicState`. Optional USB output through the same link code. No attempt to mirror the phone's page layout.

## 9.6 First-run flow

1. Pick or import a jacket configuration (or use a built-in demo configuration).
2. Grant microphone and, if wanted, playback capture.
3. Import starter content (bundled shaders and a few loops).
4. Plug in the jacket: the app verifies, then starts on the idle playlist.
