#!/bin/bash
# Score engine variants on a set: sweep.sh <set> "<tag>:<music_offline args>" ...
cd "$(dirname "$0")"
PY=${LJ_PY:-C:/Users/Anhad/Documents-Unsynced/LEDJacket_music_data/venv/Scripts/python.exe}
set_=$1; shift
for v in "$@"; do
  tag=${v%%:*}; args=${v#*:}
  LJ_TAG=$tag LJ_ENGINE_ARGS="$args" $PY eval.py run $set_ >/dev/null 2>&1
  echo "== $tag ($args)"
  LJ_TAG=$tag $PY eval.py score $set_ 2>/dev/null | grep -v "^ALL" | tail -n +2
done
