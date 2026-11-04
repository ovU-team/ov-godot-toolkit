#include "world_delivery_runtime.hpp"
#include "resource_registry.hpp"

#include <godot_cpp/classes/dir_access.hpp>
#include <godot_cpp/classes/file_access.hpp>
#include <godot_cpp/classes/hashing_context.hpp>
#include <godot_cpp/classes/json.hpp>
#include <godot_cpp/classes/project_settings.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/packed_string_array.hpp>
#include <godot_cpp/variant/variant.hpp>

namespace godot {

namespace {

Dictionary error_result(const String &error) {
    Dictionary result;
    result["ok"] = false;
    result["error"] = error;
    return result;
}

Dictionary success_result() {
    Dictionary result;
    result["ok"] = true;
    result["error"] = "";
    return result;
}

} // namespace

void OVWorldDeliveryRuntime::_bind_methods() {
    ClassDB::bind_static_method("OVWorldDeliveryRuntime", D_METHOD("file_matches", "path", "package"), &OVWorldDeliveryRuntime::file_matches);
    ClassDB::bind_static_method("OVWorldDeliveryRuntime", D_METHOD("verify_package_paths", "packages", "paths"), &OVWorldDeliveryRuntime::verify_package_paths);
    ClassDB::bind_static_method("OVWorldDeliveryRuntime", D_METHOD("remove_partial", "path"), &OVWorldDeliveryRuntime::remove_partial);
    ClassDB::bind_static_method("OVWorldDeliveryRuntime", D_METHOD("sha256_bytes", "bytes"), &OVWorldDeliveryRuntime::sha256_bytes);
    ClassDB::bind_static_method("OVWorldDeliveryRuntime", D_METHOD("validate_uid_registry_bytes", "registry_bytes", "expected_sha256", "registry_path", "canonical_world"), &OVWorldDeliveryRuntime::validate_uid_registry_bytes);
}

bool OVWorldDeliveryRuntime::file_matches(const String &path, const Dictionary &package) {
    if (!FileAccess::file_exists(path)) {
        return false;
    }
    Ref<FileAccess> file = FileAccess::open(path, FileAccess::READ);
    if (file.is_null()) {
        return false;
    }
    const Variant bytes_val = package.get("bytes", -1);
    const int64_t expected_bytes = (bytes_val.get_type() == Variant::INT || bytes_val.get_type() == Variant::FLOAT) ? int64_t(bytes_val) : -1;
    const bool matches = (expected_bytes >= 0) && (file->get_length() == uint64_t(expected_bytes));
    file->close();
    return matches && (FileAccess::get_sha256(path) == String(package.get("sha256", "")).to_lower());
}

bool OVWorldDeliveryRuntime::verify_package_paths(const Array &packages, const Array &paths) {
    if (paths.size() != packages.size()) {
        return false;
    }
    for (int64_t i = 0; i < paths.size(); ++i) {
        const Variant pkg_var = packages[i];
        const Variant path_var = paths[i];
        if (pkg_var.get_type() != Variant::DICTIONARY || path_var.get_type() != Variant::STRING) {
            return false;
        }
        if (!file_matches(String(path_var), Dictionary(pkg_var))) {
            return false;
        }
    }
    return true;
}

void OVWorldDeliveryRuntime::remove_partial(const String &path) {
    if (FileAccess::file_exists(path)) {
        ProjectSettings *settings = ProjectSettings::get_singleton();
        const String global_path = settings != nullptr ? settings->globalize_path(path) : path;
        DirAccess::remove_absolute(global_path);
    }
}

String OVWorldDeliveryRuntime::sha256_bytes(const PackedByteArray &bytes) {
    Ref<HashingContext> context;
    context.instantiate();
    if (context.is_null()) {
        return "";
    }
    if (context->start(HashingContext::HASH_SHA256) != OK || (!bytes.is_empty() && context->update(bytes) != OK)) {
        return "";
    }
    return context->finish().hex_encode();
}

Dictionary OVWorldDeliveryRuntime::validate_uid_registry_bytes(
    const PackedByteArray &registry_bytes,
    const String &expected_sha256,
    const String &registry_path,
    const String &canonical_world) {

    if (sha256_bytes(registry_bytes) != expected_sha256) {
        return error_result("registry bytes do not match the catalog SHA-256");
    }

    Ref<JSON> parser;
    parser.instantiate();
    if (parser.is_null() || parser->parse(registry_bytes.get_string_from_utf8()) != OK) {
        return error_result("registry JSON shape is invalid");
    }

    const Variant parsed = parser->get_data();
    if (parsed.get_type() != Variant::DICTIONARY) {
        return error_result("registry JSON shape is invalid");
    }

    const Dictionary registry = parsed;
    if (registry.size() != 5) {
        return error_result("registry JSON shape is invalid");
    }

    if (String(registry.get("schema", "")) != "ov.resource-uid-registry/v1" ||
        String(registry.get("world_id", "")) != canonical_world ||
        registry.get("entry_paths", Variant()).get_type() != Variant::ARRAY ||
        registry.get("products", Variant()).get_type() != Variant::ARRAY ||
        registry.get("uids", Variant()).get_type() != Variant::ARRAY) {
        return error_result("registry schema or world identity is invalid");
    }

    PackedStringArray allowed_paths;
    const Array raw_paths = registry.get("entry_paths", Variant());
    for (int64_t i = 0; i < raw_paths.size(); ++i) {
        const Variant entry_path = raw_paths[i];
        if (entry_path.get_type() != Variant::STRING) {
            return error_result("registry entry path list is invalid");
        }
        allowed_paths.append(String(entry_path));
    }

    if (!allowed_paths.has(registry_path)) {
        return error_result("registry closure omits its pinned registry file");
    }

    const Dictionary validation = OVResourceUIDRegistry::validate_and_register(registry, allowed_paths);
    if (!bool(validation.get("ok", false))) {
        const String error_code = String(validation.get("error", "native validator returned an invalid response"));
        return error_result("native registry validation rejected the package (" + error_code + ")");
    }

    return success_result();
}

} // namespace godot
