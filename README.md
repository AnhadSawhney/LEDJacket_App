# LEDJacketApp

Software for the LED Jacket project: the Android app that drives the jacket, and the music analyzer it uses.

Clone with `git clone --recurse-submodules`, or run `git submodule update --init` in an existing clone.

| Folder | What it is |
| :--- | :--- |
| `android/` | The Android Studio project (open this folder in Android Studio). `android/app/` is the 2022 app, kept as reference until the new app replaces it. `android/map_tools/` holds its LED map generator. |
| `music_analyzer/` | Submodule: [MusicAnalyzer](https://github.com/AnhadSawhney/MusicAnalyzer), the real-time music analysis engine with its models, training code, review tool and Windows viewer. |
| `docs/` | Design documents for the whole system. |

## Building the native parts (Windows)

```
cmake -S . -B build/native -G "Visual Studio 17 2022" -A x64
cmake --build build/native --config Release
build\native\music_analyzer\viewer\Release\music_viewer.exe
```

To change the analyzer, commit and push inside `music_analyzer/` first, then commit the new submodule version here.
