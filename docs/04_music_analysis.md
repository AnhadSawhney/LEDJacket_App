# 4. Music Analysis

Goal: turn an audio stream into a description of the music that follows what a human listener perceives, slightly ahead of time, so visuals can trace the song instead of just twitching to loudness.

Anhad has said the music input "will be more elaborate than a simple Fourier transform. More on that later." This document is a proposal to react to, not a settled design.

## 4.1 Output contract: `MusicState`

Everything downstream reads one structure, published every analysis hop (about 10 ms) and versioned.

| Group | Contents |
| :--- | :--- |
| Clock | Audio time of this snapshot, input source, signal present or silent |
| Spectrum | Multi-resolution spectrum of the mix, log-band energies, loudness, spectral centroid, flatness, stereo width |
| Rhythm | Tempo, beat phase, bar phase, phrase phase, time signature guess, confidence for each, swing amount |
| Drums | Kick, snare and hi-hat onsets with strength; running counters; per-bar pattern estimate |
| Stems | Level and onset envelope for drums, bass, vocals, other; per-stem band spectrum; flag saying which tier produced them |
| Pitch and harmony | Lead melody pitch and confidence, bass pitch, chroma, key and mode, chord guess |
| Structure | Section label and age, energy, tension, release impulse, novelty |
| Prediction | Beat grid for the next few seconds, predicted drum hits, probability of a section change at the next phrase boundaries, estimated time to drop |
| Events | A time-stamped queue: beat, downbeat, phrase start, kick, snare, section change, drop, silence start and end. Each has a confidence and is either *observed* or *predicted* |

Design rules:

- **Every value has a time.** Slow models report late; their results are inserted at the audio time they describe. Consumers ask "what was, or will be, true at time t".
- **Every value has a confidence**, and degrades gracefully. No beat lock means phase still advances at the last tempo with confidence falling to 0.
- **Everything is normalised** per song by adaptive statistics (running percentiles), so 0 to 1 means "low to high for this music".
- **Recordable.** The stream of `MusicState` snapshots can be written to a file with the audio and replayed.

## 4.2 Layers of analysis

```
 audio ─► L0 capture ─► L1 DSP features ─► L2 rhythm ─► L4 structure, tension ─► L5 prediction ─► MusicState
                             │                 ▲               ▲
                             └──► L3 stems, drums, pitch ──────┘
```

Each layer has a cheap baseline that always runs and optional heavier models that add quality when the device can afford them. The system must be useful with only the baselines.

### L0 Capture

| Source | Android | Windows |
| :--- | :--- | :--- |
| Loopback | AudioPlaybackCapture through a MediaProjection session. Needs the user's consent each session and a foreground service. Only captures apps that allow it | WASAPI loopback of the output device. Captures everything |
| Microphone | AudioRecord, unprocessed source if available | WASAPI capture |
| File or in-app player | Decoded directly | Decoded directly |

Details:
- Capture at the device rate (48 kHz stereo), keep a stereo ring buffer of the last several seconds, and resample to the lower rates individual models want.
- Android limitation to plan around: a player app can opt out of being captured. Whether the specific music apps Anhad uses allow capture has to be tested on the phone. Microphone is the fallback. **Open.**
- Microphone mode adds an input conditioning step: automatic gain, a noise floor estimate, and a high-pass to remove handling rumble.

### L1 DSP features (always on, CPU, a few percent of one core)

| Feature | Method | Used for |
| :--- | :--- | :--- |
| Multi-resolution spectrum | Short FFT for time precision in the highs, long FFT for frequency precision in the lows | Everything |
| Log-band and mel energies | Filterbanks | Shader spectrum textures, model inputs |
| Loudness | Short-term, perceptually weighted | Energy, silence detection |
| Onset strength per band | Spectral flux with adaptive threshold | Fast transient impulses, beat tracker input |
| Harmonic / percussive split | Median filtering of the spectrogram | Cheap two-way "stem" fallback |
| Chroma | Constant-Q style pitch-class energy | Key, chords, harmonic tension |
| Spectral shape | Centroid, rolloff, flatness | Brightness, riser detection |
| Stereo features | Mid/side energy ratio | Width |

This layer alone already beats a plain FFT visualiser, and it is the latency floor for transients (one short hop).

### L2 Rhythm

Needs: tempo, beat times, downbeats (bar position), and a phrase counter.

| Component | Baseline | Better |
| :--- | :--- | :--- |
| Beat and downbeat tracking | Onset-strength autocorrelation plus a phase-locked loop that tracks tempo and phase | A causal neural beat and downbeat tracker. The current best published online model is "Beat This! Live" (2026): a causal transformer whose training labels are shifted so it predicts beats slightly early, reporting clearly better downbeat accuracy than earlier online trackers and running at about 5 % of real time on one desktop core. The authors say it is not yet packaged as a real-time implementation. Earlier options: BeatNet+, BEAST |
| Beat grid smoothing | The phase-locked loop always runs on top of whichever detector is used. It turns jittery detections into a smooth, extrapolatable phase and holds through breakdowns where the drums drop out | |
| Bar position | Downbeat output of the tracker, otherwise the strongest 4-beat grouping of kick and harmonic change | |
| Phrase position | Count bars in groups of 4, 8, 16; align group boundaries to detected section changes and large energy changes | |
| Half/double tempo guard | Constrain tempo to a plausible range, prefer continuity, allow the user to tap or nudge x2 and /2 from the dashboard | |

The phase-locked beat grid is the single most valuable output. Most "tight" visuals only need `mu_beat`, `mu_bar` and `mu_phrase`.

### L3 What is playing: stems, drums, pitch

Anhad wants the song broken into stems with machine learning. The realistic picture as of late 2026:

| Approach | Quality | Cost | Fit |
| :--- | :--- | :--- | :--- |
| Offline separation models (the Demucs family, RoFormer variants) run on a sliding window | Best. A 2026 study streaming these unchanged lost under 0.5 dB at about 93 ms latency | Very high. The same study measured only just faster than real time on a high-end desktop GPU | Laptop only, or pre-analysis of known tracks |
| Purpose-built low-latency models (HS-TasNet at about 23 ms latency; RT-STT, a lightweight quantised design aimed at real-time use) | Lower, but good enough for envelopes | Designed for real time; phone feasibility unproven | Candidate for the phone's optional tier |
| Task-specific small models: drum transcription (kick, snare, hat), vocal activity, bass and melody pitch trackers | Do not give stem audio, but give most of what visuals need | Low | **Baseline on the phone** |
| DSP only: harmonic/percussive split plus band energies | Rough | Negligible | Always-on fallback |

Key observation: the visuals need **what each stem is doing** (envelope, onsets, pitch, spectrum shape), not clean stem audio. That is a much easier target than separation for listening, and it tolerates a smaller, coarser, lower-sample-rate model.

Proposed tiers:

| Tier | Runs | Provides |
| :--- | :--- | :--- |
| 0 | Always | Harmonic/percussive split, band energies mapped to pseudo-stems |
| 1 | Always on phone and laptop | Drum hit detection, vocal activity, bass pitch, lead melody pitch, chroma-based key and chords |
| 2 | Phone when thermals allow, laptop always | A low-latency four-stem separation model; stem envelopes, onsets and spectra computed from its output |
| 3 | Known tracks only | Offline-quality separation computed ahead of time and cached |

`MusicState` has the same stem fields whichever tier filled them.

Melody: a pitch tracker on the vocals and "other" stems when tier 2 is available, otherwise a predominant-melody estimator on the mix. Output is pitch, confidence, and note onset events, with pitch also folded to a 12-step colour wheel input for shaders.

### L4 Structure, energy, tension and release

**Sections.** A novelty curve over a few seconds of features (spectrum, chroma, rhythm pattern) finds boundaries; boundaries are snapped to phrase starts; a small classifier labels the section using energy, drum presence, bass presence and vocal presence: intro, verse, build, drop, breakdown, outro. Dance music follows this template closely; other genres will mostly produce verse-like and chorus-like labels, which is fine.

**Energy.** Slow loudness combined with onset density and bass weight, normalised over the song so far.

**Tension.** A weighted blend of cues that listeners read as "something is coming", each normalised 0 to 1:

| Cue | Signal |
| :--- | :--- |
| Rising pitch or noise sweep | Spectral centroid and rolloff climbing steadily over several beats |
| Accelerating percussion | Snare or clap interval halving (4ths to 8ths to 16ths to a roll) |
| Bass removed | Bass stem level dropping while highs remain |
| Filter opening | Spectral bandwidth widening over bars |
| Harmonic tension | Dissonance from chroma, dominant or suspended harmony, distance from the tonic |
| Crescendo | Loudness slope positive over bars |
| Rhythmic density | Onset rate rising |
| Thinning before impact | A sudden gap or silence in the last beat before a phrase boundary |
| Vocal intensity | Vocal level and pitch height |

Tension integrates while cues persist and leaks away when they stop.

**Release.** Fires when high tension is followed, at a phrase boundary, by a jump in bass and drum energy (the drop), or by harmonic resolution. Its size is the tension that was accumulated. This gives the "most intense visuals at the most intense parts" metric: `intensity = energy` most of the time, with `release` adding the impact and `tension` controlling how tightly wound the visuals look beforehand.

The weights start hand-tuned on a set of reference tracks and can later be fitted to hand-labelled examples. The dashboard shows every cue individually so tuning is visual.

### L5 Prediction: the next few seconds

| What | How | Horizon |
| :--- | :--- | :--- |
| Beat and bar grid | Extrapolate the phase-locked loop | Several seconds, very reliable once locked |
| Drum pattern | Music repeats: keep a per-bar histogram of where kicks, snares and hats fell over the last few bars, predict the same positions in the next bar, weighted by how consistent the pattern has been | 1 to 2 bars |
| Section changes | Almost always on phrase boundaries: publish a probability for each upcoming boundary, raised by tension and by the phrase count since the last change | Up to 16 bars |
| The drop | When tension is high and building, the drop is predicted at the next phrase boundary that the build length makes plausible. Publish `mu_drop_eta` with a confidence | 1 to 8 bars |
| Envelope shapes | Repeat-and-blend of the previous bar's stem envelopes | 1 bar |
| Everything, exactly | Known track with cached analysis (4.3) | Whole song |

Predictions are published as events flagged *predicted*, and later either confirmed or retracted. Visuals that commit to a prediction (a wipe timed to land on the drop) should be designed to resolve gracefully if it does not happen: the autopilot treats a missed drop as an extension of the build.

`mu_novelty` is the prediction error: how different the observed bar was from the predicted one. It is a useful signal in its own right, because surprise is what a listener notices.

## 4.3 Known tracks: real lookahead

Live analysis can only extrapolate. For music the app has seen before, it can do better:

1. **In-app playback of local files.** The app analyses the whole file ahead of time with offline-quality models (full stem separation, non-causal beat tracking, full structure). During playback the engine reads the cached analysis with true lookahead.
2. **Recognition.** A compact audio fingerprint of the live input (loopback or microphone) is matched against a local database of previously analysed tracks. On a match, the engine locks to the cached analysis and tracks position and tempo offset. If the lock is lost (a DJ mixes out), it falls back to live analysis.
3. **Learning as it goes.** Analysis computed live can be cached under the fingerprint, so the second time a song is heard the jacket already knows where the drop is.

This is optional and comes after the live path works, but the `MusicState` contract is designed for it from the start: consumers cannot tell whether a prediction came from extrapolation or from a cache, except through its confidence.

## 4.4 Running models on the phone

- **Budget first.** The phone must run for hours in a pocket inside a warm jacket. The analysis thread reads the platform thermal status and steps tiers down before the system throttles everything.
- **One model format.** ONNX files, quantised where possible, run through the best available backend (NPU, GPU, CPU). Each model is benchmarked on first launch and the tier plan is chosen from the measurements.
- **Streaming models keep state.** Causal models are called one hop at a time with their state carried over, not re-run on sliding windows.
- **Lower rates where it does not matter.** Stem envelopes do not need 44.1 kHz audio; structure models can run every half second.
- **Licences.** Published research models carry mixed licences and some weights are non-commercial. Check each before bundling. **Open.**

## 4.5 Dashboard and debugging hooks

Every intermediate signal is available to the dashboard: spectrum, per-stem meters, beat and bar clock, tempo, key, melody trace, each tension cue, the tension and energy curves with the predicted future shaded, the event timeline with predicted and confirmed markers. The same view works on a recorded session, which is how the analysis gets tuned.

## 4.6 Evaluation

- A reference playlist with hand-marked beats, downbeats, sections and drops across the genres Anhad actually listens to.
- Automatic scores per build: beat accuracy, downbeat accuracy, drop prediction lead time and hit rate, false drops per hour.
- A "blind" check that matters most: watch the jacket preview with the sound off and judge whether the music's structure is readable.

## References

- Beat This! Live (online beat and downbeat tracking by predicting the future), 2026: https://arxiv.org/abs/2611.34277
- BEAST, streaming transformer beat tracking: https://arxiv.org/abs/2312.17156
- BeatNet: https://arxiv.org/abs/2108.03576
- HS-TasNet, real-time low-latency source separation: https://arxiv.org/abs/2402.17701
- RT-STT, towards practical real-time low-latency separation: https://arxiv.org/abs/2511.13146
- Adapting offline separation models to streaming, 2026: https://arxiv.org/abs/2609.35397
- Android playback capture rules: https://developer.android.com/media/platform/av-capture
