#!/bin/bash
# Rebuild music_offline, rerun it over a set and print the score table.
set -e
cd "$(dirname "$0")/../.."
cmake --build build/native --config Release --target music_offline 2>&1 | grep -E "error|warning C" || true
PY=${LJ_PY:-C:/Users/Anhad/Documents-Unsynced/LEDJacket_music_data/venv/Scripts/python.exe}
cd music_analyzer/eval
$PY eval.py run ${1:-mshoxxdb}
$PY eval.py score ${1:-mshoxxdb} $2
