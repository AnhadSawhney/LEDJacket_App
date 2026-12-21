# LJ music net: the learned half of the music engine

A small causal network that runs inside `lj::music::Analyzer` next to the DSP, one step
every 10 ms, with no lookahead. It is trained offline from labels made by large models
and from human ground truth, then exported to a `.ljnet` file that the C++ core runs
without any ML runtime (`music_analyzer/engine/src/music_net.cpp`).

## What it predicts (model.py `HEADS`)

| Head | Meaning | Labels come from |
|---|---|---|
| kick, snare, hat | drum hit this hop | ADTOF drum transcription on the Demucs drum stem; real drum stems for mshoxxDB |
| beat, downbeat | beat / bar start this hop | Beat This, refitted to a constant 140/150/174 grid; MIDI for mshoxxDB |
| stem_now (4) | drums, bass, vocals, other level vs the mix | Demucs htdemucs stems; real stems for mshoxxDB |
| future (15) | drums, bass and mix level 0.5, 1, 2, 4, 8 s ahead | same stems, shifted (anticipation) |
| bass_pc, lead_pc | bass note and lead note pitch class | Basic Pitch on the stems; MIDI for mshoxxDB |
| section (6) | silence / intro / build / drop / break / outro | `sections.py` from stem levels, bar grid and All-In-One boundaries |
| drop, time_to_drop | drop starts now; seconds until the next drop | same |
| hype | listener excitement | density of SoundCloud timed comments (reaction delay removed) |
| key (24) | song key | madmom key CNN |

Architecture: causal Conv1d(64→96, k5) → causal Conv1d(96→96, k3, d2) → GRU(128) →
Linear. About 156k parameters, about 0.3 MFLOP per hop.

In the engine (AnalyzerConfig): drum channels come from the model (`neural_drums`), the
beat grid from a causal bar-pointer HMM over the model's beat/downbeat probabilities
(`neural_beats`, `bar_tracker.cpp`), and the song key from the key head (`neural_key`).
Each can be switched off; without a model the DSP path runs alone.

## Pipeline

Data lives outside the repo, in `LEDJacket_music_data` next to the `LEDJacket` folder
(override with `LJ_MUSIC_DATA`).

1. `library/`: audio of the liked tracks + timed comments (`scripts/download_library.py` in the data folder).
2. `teacher/<id>/`: offline teacher labels (`scripts/teacher/run_teacher.sh` in the data folder).
3. `python import_mshoxxdb.py`: mshoxxDB multitracks (real stems + MIDI) as `teacher_gt/`.
4. `python build_dataset.py --watch`: features and targets per track into `model_data/*.npz`.
5. `python train.py --epochs 25 --steps 200 --out <dir>`: holds out 10 % of library
   tracks and a third of mshoxxDB (by hash of the id).
6. `python export.py <dir>/best.pt music.ljnet`: also writes a check file; the C++ output
   was verified to match PyTorch within 1e-4.
7. Engine scoring: `music_analyzer/eval/sweep.sh <set> "tag:--model music.ljnet"`; sets
   `mshoxxdb-test`, `library-val`, `yadati` (expert drop labels), `giantsteps-*`.

`features.py` must stay in step with `music_net.cpp` (mel filterbank, log, gain
normalisation). `validate_sections.py` / `tune_sections.py` check the section labeller
against listeners' "drop" comments.

Put `music.ljnet` next to `music_viewer.exe` (or pass `--model`) and the viewer shows a
Model lane: stem levels, hype, "drop coming" and the section band.
