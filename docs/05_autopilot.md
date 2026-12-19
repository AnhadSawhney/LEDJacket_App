# 5. Autopilot

The autopilot is the part that makes this "Resolume with full autopilot". It reads `MusicState` and writes the scene description: which base, overlays and effects are active, how their parameters are modulated, and when to cut.

It is a rule-based director with tunable taste, not a machine-learning model. That keeps it predictable, debuggable, and overridable from the UI.

## 5.1 Inputs and outputs

| In | Out |
| :--- | :--- |
| `MusicState`, including predictions | Scene description for the engine |
| The library with each item's metadata | Pre-roll requests to the decoder (get the next clip ready before the cut) |
| User state: shuffle pools, pinned layers, autopilot level, brightness | A human-readable log of decisions ("cut on phrase start, energy 0.8, picked clip X") shown on the dashboard |
| Power and frame-time budgets from the engine | |

## 5.2 Levels

| Level | Behaviour |
| :--- | :--- |
| Off | The user picks everything. No modulation except what a shader does internally |
| Modulate | The user picks layers. The autopilot drives parameters from the music |
| Shuffle | The autopilot also swaps content, but only from the pools the user enabled on the library page |
| Full | The autopilot chooses from the whole library |

A layer the user picks by hand is **pinned** until they release it. The autopilot works around pinned layers.

## 5.3 What it decides, and when

Decisions are aligned to musical time. Nothing changes at an arbitrary moment.

| Decision | Happens at | Driven by |
| :--- | :--- | :--- |
| Change base layer | Section change, or every N phrases if the section is long | Section label, energy, time since last change |
| Add or remove an overlay | Phrase or bar boundaries | Energy steps, stem entries (vocals arrive, hats arrive) |
| Add or remove an effect | Bar boundaries, and continuously in builds | Tension |
| Retarget modulation | Phrase boundaries | Which stems are prominent |
| One-shot accents (flash, wipe, blackout) | On events | Drop, strong downbeat, silence |
| Palette change | Section change | Key and mode, section label |

### Section behaviours

| Section | Look |
| :--- | :--- |
| Intro, breakdown | Sparse, slow, low brightness. One base, at most one overlay. Motion follows melody and pads |
| Verse | Moderate. Base plus rhythm-driven overlay |
| Build | Same content held, effects wind up with `mu_tension`: speed, feedback, strobe rate, shrinking or converging geometry. Brightness is held back to save headroom |
| Last bar before a predicted drop | Strip layers away. Optional blackout on the final beat |
| Drop | Cut to a high-energy base on the downbeat, release accent, full allowed brightness, kick-driven motion |
| Outro | Fade layers out one per phrase |
| Silence | After a few seconds, cross-fade to the idle playlist on an internal slow tempo |

### Anticipation

- When `mu_drop_eta` is valid, the autopilot schedules the drop look now: it picks the next base, asks the decoder to pre-roll it, and times a pre-drop transition to end exactly at the predicted time.
- If the drop does not arrive (prediction retracted), the build look simply continues and the scheduled cut is cancelled. No visual should look broken by a wrong prediction.
- Pattern predictions drive motion that needs to start early to land on time (a ring that reaches the edge on the kick).

## 5.4 Choosing content

Each library item carries tags (hand-set or computed at import): role, energy range, mood, colour family, motion speed, which music signals it responds to, average and peak brightness, frame-time cost.

Selection is a scored draw:

1. Filter to items that fit the role, the user's enabled pools, the frame-time budget and the power budget.
2. Score by match to current energy, section and palette, and by how well the item's reactive inputs match what is prominent in the music (a kick-driven shader when the kick is prominent).
3. Penalise anything shown recently.
4. Draw at random from the top few, so the same song does not always look the same.

## 5.5 Modulation

A modulator maps one `MusicState` signal to one layer parameter through a curve with attack and release smoothing.

- Items can ship default modulations in their metadata.
- The autopilot has a table of sensible pairings (kick to scale or flash, hats to fine detail, bass level to low-frequency motion, vocal level to an overlay's opacity, melody pitch to hue, tension to speed and feedback).
- Beat-synced clip transport ([document 2](02_visualization_engine.md)) is just another modulation: clip position driven by `mu_beat`.

## 5.6 Idle mode

With no music: a calm playlist of low-power loops and generative shaders, running on an internal tempo so beat-synced content still moves, cross-fading every so often. Brightness defaults lower. Music detection brings the full pipeline back within a bar.

## 5.7 Configuration

All of the above (section behaviours, pairing table, timings, scoring weights) lives in an editable rules file with a schema, not in code. Different rule sets ("subtle", "festival") can be shipped and switched from settings.
