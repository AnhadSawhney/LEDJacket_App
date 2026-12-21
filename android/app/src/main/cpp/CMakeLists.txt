cmake_minimum_required(VERSION 3.22.1)
project(ledjacket_music_jni LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# 1. Read-only reference to the shared music analysis engine maintained separately.
add_subdirectory(
    ${CMAKE_CURRENT_SOURCE_DIR}/../../../../../music_analyzer/engine
    ${CMAKE_CURRENT_BINARY_DIR}/lj_music
)
target_compile_options(lj_music PRIVATE -O2)

# 2. Vendored google/snappy (1.2.1) configured cleanly without mutating global flags.
set(SNAPPY_SRC ${CMAKE_CURRENT_SOURCE_DIR}/third_party/snappy)
set(SNAPPY_GEN ${CMAKE_CURRENT_BINARY_DIR}/snappy_gen)
file(MAKE_DIRECTORY ${SNAPPY_GEN})

set(PROJECT_VERSION_MAJOR 1)
set(PROJECT_VERSION_MINOR 2)
set(PROJECT_VERSION_PATCH 1)
set(HAVE_SYS_UIO_H_01 1)
set(HAVE_ATTRIBUTE_ALWAYS_INLINE 1)
set(HAVE_BUILTIN_CTZ 1)
set(HAVE_BUILTIN_EXPECT 1)
set(HAVE_BUILTIN_PREFETCH 1)
set(HAVE_FUNC_MMAP 1)
set(HAVE_FUNC_SYSCONF 1)
set(HAVE_LIBLZO2 0)
set(HAVE_LIBZ 0)
set(HAVE_LIBLZ4 0)
set(HAVE_SYS_MMAN_H 1)
set(HAVE_SYS_RESOURCE_H 1)
set(HAVE_SYS_TIME_H 1)
set(HAVE_SYS_UIO_H 1)
set(HAVE_UNISTD_H 1)
set(HAVE_WINDOWS_H 0)
set(SNAPPY_HAVE_SSSE3 0)
set(SNAPPY_HAVE_X86_CRC32 0)
set(SNAPPY_HAVE_BMI2 0)
set(SNAPPY_HAVE_NEON 0)
set(SNAPPY_HAVE_NEON_CRC32 0)
set(SNAPPY_IS_BIG_ENDIAN 0)

configure_file(${SNAPPY_SRC}/cmake/config.h.in ${SNAPPY_GEN}/config.h)
configure_file(${SNAPPY_SRC}/snappy-stubs-public.h.in ${SNAPPY_GEN}/snappy-stubs-public.h)

add_library(snappy_static STATIC
    ${SNAPPY_SRC}/snappy.cc
    ${SNAPPY_SRC}/snappy-c.cc
    ${SNAPPY_SRC}/snappy-sinksource.cc
    ${SNAPPY_SRC}/snappy-stubs-internal.cc
)
target_include_directories(snappy_static PUBLIC ${SNAPPY_SRC} ${SNAPPY_GEN})
target_compile_definitions(snappy_static PRIVATE HAVE_CONFIG_H)
target_compile_options(snappy_static PRIVATE -O2 -fno-exceptions -fno-rtti)

# 3. Vendored Vidvox/hap (BSD-2-Clause) C frame decoder.
add_library(hap_static STATIC
    third_party/hap/hap.c
)
target_include_directories(hap_static PUBLIC third_party/hap)
target_link_libraries(hap_static PUBLIC snappy_static)
target_compile_options(hap_static PRIVATE -O2)

# 4. Shared native library: lj_music JNI + GLES3 VJ Compositor + HAP + ISF 2.0.
add_library(ledjacket_music_jni SHARED
    music_jni.cpp
    engine_jni.cpp
    engine/mov_hap_player.cpp
    engine/isf_program.cpp
    engine/compositor.cpp
)
target_include_directories(ledjacket_music_jni PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}
    ${CMAKE_CURRENT_SOURCE_DIR}/third_party
    ${CMAKE_CURRENT_SOURCE_DIR}/third_party/bcdec
)
target_compile_options(ledjacket_music_jni PRIVATE -O2 -Wall -Wextra)
target_link_libraries(ledjacket_music_jni PRIVATE lj_music hap_static GLESv3 EGL android log)
