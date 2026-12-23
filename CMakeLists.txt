# Native build for the LEDJacket shared core and its desktop tools.
# The Android app in android/ is built by Gradle and is not part of this build.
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

if(NOT EXISTS ${CMAKE_CURRENT_SOURCE_DIR}/music_analyzer/CMakeLists.txt)
  message(FATAL_ERROR "music_analyzer is empty. Run: git submodule update --init")
endif()
add_subdirectory(music_analyzer)
