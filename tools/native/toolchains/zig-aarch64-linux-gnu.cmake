# Cross-compile the toolkit for Linux arm64 (glibc 2.34) with Zig on any host.
# Usage: cmake -DCMAKE_TOOLCHAIN_FILE=tools/native/toolchains/zig-aarch64-linux-gnu.cmake ...
# Needs `zig` on PATH. Zig bundles libc++ and links it statically, so the target
# host needs only glibc >= 2.34 and libm.
set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR aarch64)
set(_ov_tc "${CMAKE_CURRENT_LIST_DIR}")
set(CMAKE_C_COMPILER "${_ov_tc}/zig-aarch64-linux-gnu-cc")
set(CMAKE_CXX_COMPILER "${_ov_tc}/zig-aarch64-linux-gnu-c++")
set(CMAKE_AR "${_ov_tc}/zig-ar")
set(CMAKE_RANLIB "${_ov_tc}/zig-ranlib")
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
# Export only the GDExtension entry point; libc++ and godot-cpp symbols stay private.
# Quoted so a checkout path with spaces survives.
set(CMAKE_SHARED_LINKER_FLAGS_INIT "\"-Wl,--version-script=${_ov_tc}/ov_toolkit.version\"")
