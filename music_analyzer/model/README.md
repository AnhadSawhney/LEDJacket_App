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

Data lives outside the repo, on the external drive in `E:\LEDJacket_music` (override with `LJ_DATA`).
Attach the drive first. The folders below are in `songs`, `training` and `work` there; `../lj_data.py` knows the layout.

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

## Tension and release (when will the next drop come)

A second, small net that takes one step per beat and counts down to the next drop and the next
section change, up to 128 beats ahead. Its output is `MusicState::anticipation`; shaders get
`mu_drop_beats`, `mu_release_beats` and `mu_rise`.

1. `tension_data.py`: targets per beat from every labelled source (its docstring lists them).
2. `tension_pseudo.py train|label`: a look-ahead teacher, never shipped, that marks drops in the library.
3. `tension_engine_data.py`: the same songs again on the realtime engine's own beats.
4. `tension_train.py --epochs 90 --hidden 192 --skip ec_ --data tension_data,tension_data_eng --out <dir>`
5. `export_tension.py <dir>/best.pt tension.ljslow`, then `check_tension.py` (C++ against PyTorch).
6. `tension_eval.py <dir>` scores the net; `../eval/tension_engine.py tension.ljslow test` runs the
   real engine on Anhad's held-out drops. Use the second one to choose a model.

Results on those 47 held-out drops, real engine. "Before" = the count is exactly right on the beat
before the drop, which is what timed visuals need. One song is 2 points, so small gaps mean nothing.

| Model | Exact beat | Before | 4 bars ahead | |
| :--- | :--- | :--- | :--- | :--- |
| v2 | 62 % | 60 % | 34 % | first version |
| **v6b** | **83 %** | **64 %** | **60 %** | hidden 192; in the phone app |
| v8 | 75 % | 66 % | 57 % | plus 296 EDM-CUE songs |
| v9 | 75 % | 57 % | 43 % | run-ups stretched or cut (`--stretch 0.5`) |
| v10 | 83 % | 66 % | 57 % | all songs on engine beats |

Weak spot: hard techno (`hardtechno_check.py`, 68 drops named by one DJ, test only). 16 beats
before a drop, v6b expects it too soon 54 % of the time, against 2 % on Anhad's songs.
