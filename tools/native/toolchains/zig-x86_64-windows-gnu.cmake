# Cross-compile the toolkit for Windows x86_64 (MinGW ABI) with Zig on any host.
# Usage: cmake -DCMAKE_TOOLCHAIN_FILE=tools/native/toolchains/zig-x86_64-windows-gnu.cmake ...
# Needs `zig` on PATH. godot-cpp links the C++ runtime statically on Windows and
# Zig bundles libc++, so the DLL imports only Windows system DLLs. godot-cpp's
# GDE_EXPORT marks only the entry point dllexport, so no .def file is needed.
set(CMAKE_SYSTEM_NAME Windows)
set(CMAKE_SYSTEM_PROCESSOR x86_64)
set(_ov_tc "${CMAKE_CURRENT_LIST_DIR}")
set(CMAKE_C_COMPILER "${_ov_tc}/zig-x86_64-windows-gnu-cc")
set(CMAKE_CXX_COMPILER "${_ov_tc}/zig-x86_64-windows-gnu-c++")
set(CMAKE_AR "${_ov_tc}/zig-ar")
set(CMAKE_RANLIB "${_ov_tc}/zig-ranlib")
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
