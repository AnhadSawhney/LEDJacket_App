# Native build for the LEDJacket shared core and its desktop tools.
# The 2022 Android app in app/ is built by Gradle and is not part of this build.
cmake_minimum_required(VERSION 3.20)
project(LEDJacketNative LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if(MSVC)
  add_compile_options(/W4 /permissive- /utf-8)
  add_compile_definitions(_CRT_SECURE_NO_WARNINGS NOMINMAX)
else()
  add_compile_options(-Wall -Wextra)
endif()

add_subdirectory(core/music)
add_subdirectory(tools/music_offline)
if(WIN32)
  add_subdirectory(desktop/music_viewer)
endif()
