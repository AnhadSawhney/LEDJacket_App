# Music analysis library. Portable C++20: no platform headers, so the same sources
# build for Android (NDK) and Windows.
add_library(lj_music STATIC
  src/analyzer.cpp
  src/bar_tracker.cpp
  src/beat_agents.cpp
  src/grid_lock.cpp
  src/beat_tracker.cpp
  src/fft.cpp
  src/music_net.cpp
  src/slow_net.cpp
  src/tension.cpp
  src/wav_reader.cpp
)
target_include_directories(lj_music PUBLIC include PRIVATE src)
