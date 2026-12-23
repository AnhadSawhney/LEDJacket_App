# LEDJacketApp

Software for the LED Jacket project: the Android app that drives the jacket, the music
analysis engine it uses, and the Windows tools for developing that engine.

| Folder | What it is |
| :--- | :--- |
| `android/` | The Android Studio project (open this folder in Android Studio). `android/app/` is the 2022 app, kept as reference until the new app replaces it. `android/map_tools/` holds its LED map generator. |
| `music_analyzer/engine/` | The real-time music analysis engine: portable C++20, no dependencies, one `MusicState` every 10 ms. Built as the `lj_music` library for both Android and desktop. |
| `music_analyzer/model/` | Python training pipeline for the engine's learned models (dataset builders, trainers, export to the engine's `.ljnet` format). |
| `music_analyzer/eval/` | Scoring of the engine against ground truth. |
| `music_analyzer/offline/` | `music_offline`, a command-line runner that feeds a WAV file through the engine and writes its outputs as CSV. |
| `windows_host/music_viewer/` | Windows app that captures whatever the PC is playing (WASAPI loopback) and shows the engine's outputs live. |
| `docs/` | Design documents for the whole system. |

## Building the native parts (Windows)

```
cmake -S . -B build/native -G "Visual Studio 17 2022" -A x64
cmake --build build/native --config Release
build\native\windows_host\music_viewer\Release\music_viewer.exe
```

Training data is not in this repository. It lives on the external drive, in
`E:\LEDJacket_music` (`$LJ_DATA` overrides it). Attach the drive first: the scripts stop and ask for it if it is missing.
