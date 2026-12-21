# Music analysis core (`lj_music`)

Portable C++20 library that turns audio into a `MusicState` snapshot every ~10 ms.
It implements the baseline layers of [docs/04_music_analysis.md](../../docs/04_music_analysis.md).
No platform headers, no third-party dependencies, so the same sources build for
Android (NDK) and Windows.

## What it produces today

| Group | Fields | Method |
| :--- | :--- | :--- |
| Levels | RMS, peak, momentary loudness (LUFS), stereo width | BS.1770 K-weighting, 400 ms window; mid/side energy |
| Spectrum | 64-bin log display spectrum, 7 bands (sub .. air), centroid, rolloff, flatness | 2048-point FFT |
| Onsets | full band, kick (40-140 Hz), snare (1.2-5 kHz), hat (7-16 kHz) | SuperFlux-style log spectral flux + adaptive median threshold |
| Rhythm | BPM, beat phase, bar phase, beat/bar counters, downbeat, predicted next beat, confidences | Onset autocorrelation with harmonic scoring and tempo prior; comb-filter phase measurement driving a phase-locked loop; downbeat slot voting (kick + harmonic change) |
| Harmony | 12-bin chroma, key and mode | 4096-point FFT, Krumhansl-Kessler profiles |
| Structure (experimental) | energy, tension, release (drop), novelty, and the individual tension cues | Hand-tuned rules from docs/04 L4 |

Everything marked 0..1 is normalised against the song's own recent history (running
percentiles), so it does not depend on playback volume.

Not yet: stems (ML), melody/pitch, section labels, phrase alignment beyond "a drop starts
a phrase", drum-pattern prediction, record/replay.

## Use

```cpp
lj::music::Analyzer analyzer({.sample_rate = 48000});
analyzer.process(interleaved, frames, channels, [](const lj::music::MusicState& s) {
    if (s.beat_fired) { /* ... */ }
});
```

## Build and test (Windows)

```powershell
cmake -S . -B build/native -G "Visual Studio 17 2022" -A x64
cmake --build build/native --config Release
build\native\tools\music_offline\Release\music_offline.exe --selftest
build\native\tools\music_offline\Release\music_offline.exe song.wav --csv out.csv --beats beats.txt
build\native\windows_host\music_viewer\Release\music_viewer.exe            # live: whatever the PC is playing
build\native\windows_host\music_viewer\Release\music_viewer.exe --file song.wav --start 60
```

Viewer keys: F12 saves a PNG, Space pauses, Up/Down doubles or halves the tempo, R resets.
