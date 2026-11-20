#pragma once

#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/variant.hpp>

#ifndef OV_RUNTIME_VERSION
#error "OV_RUNTIME_VERSION must be the toolkit VERSION; CMakeLists.txt defines it for ov_toolkit"
#endif

namespace godot {
namespace OVClientIdentity {

/**
 * The highest world content format this runtime loads. It matches `FORMAT_VERSION` in
 * converters/packages/release_metadata.py; raise both together when a package or record changes meaning.
 * An instance refuses a world whose release record names a format above this one.
 */
constexpr int64_t WORLD_FORMAT_VERSION = 1;

/** Semantic version of this runtime (the toolkit VERSION it was built from). */
inline String runtime_version() { return String(OV_RUNTIME_VERSION); }

/**
 * Adds the identity fields every join and travel carries to `body`: `format_version` and `runtime_version` always,
 * `client_version` when the product has set one. A client that never sets it sends none, and an instance that
 * requires one tells that client to update.
 */
inline void add_to(Dictionary &body, const String &client_version) {
    if (!client_version.is_empty()) body[String("client_version")] = client_version;
    body[String("format_version")] = WORLD_FORMAT_VERSION;
    body[String("runtime_version")] = runtime_version();
}

} // namespace OVClientIdentity
} // namespace godot
