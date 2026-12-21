# Windows dev harness: captures the computer's audio output with WASAPI loopback (or
# streams a WAV file) and draws the analyzer's MusicState as meters and scrolling graphs.
add_executable(music_viewer WIN32 main.cpp audio_sources.cpp)
target_link_libraries(music_viewer PRIVATE lj_music d2d1 dwrite windowscodecs ole32 avrt)
