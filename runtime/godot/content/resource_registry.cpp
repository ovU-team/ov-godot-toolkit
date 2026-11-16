#include "resource_registry.hpp"

#include <godot_cpp/classes/engine.hpp>
#include <godot_cpp/classes/file_access.hpp>
#include <godot_cpp/classes/hashing_context.hpp>
#include <godot_cpp/classes/thread.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/variant.hpp>

#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace godot {
namespace {
constexpr char REGISTRY_SCHEMA[] = "ov.resource-uid-registry/v1";

struct UIDMapping {
    int64_t id;
    String text;
    String path;
};

Dictionary result(bool ok, const String &error, int64_t count = 0) {
    Dictionary value;
    value["ok"] = ok;
    value["error"] = error;
    value["count"] = count;
    return value;
}

bool canonical_res_path(const String &path) {
    if (!path.begins_with("res://") || path.length() <= 6 || path.contains("\\") || path.ends_with("/")) return false;
    const PackedStringArray segments = path.substr(6).split("/", true);
    if (segments.is_empty()) return false;
    for (int64_t i = 0; i < segments.size(); ++i) {
        if (segments[i].is_empty() || segments[i] == "." || segments[i] == "..") return false;
    }
    return path.simplify_path() == path;
}

/** True when `path` is in the mounted resource namespace: the file itself, or, for an imported source the package
 * ships without (the engine loads such a source through its `.import` remap), its `.import` sidecar. O(1) lookups. */
bool mounted(const String &path) {
    return FileAccess::file_exists(path) || FileAccess::file_exists(path + String(".import"));
}

bool lowercase_sha256(const String &value) {
    if (value.length() != 64 || value.to_lower() != value) return false;
    for (int64_t i = 0; i < value.length(); ++i) {
        const char32_t ch = value.unicode_at(i);
        if (!((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f'))) return false;
    }
    return true;
}

String sha256(const PackedByteArray &bytes) {
    Ref<HashingContext> context;
    context.instantiate();
    if (context->start(HashingContext::HASH_SHA256) != OK || context->update(bytes) != OK) return String();
    return context->finish().hex_encode();
}

bool has_exact_keys(const Dictionary &value, const char *first, const char *second = nullptr) {
    const int64_t expected = second ? 2 : 1;
    if (value.size() != expected || !value.has(first)) return false;
    return !second || value.has(second);
}

} // namespace

void OVResourceUIDRegistry::_bind_methods() {
    ClassDB::bind_static_method("OVResourceUIDRegistry",
            D_METHOD("validate_and_register", "registry", "allowed_paths"),
            &OVResourceUIDRegistry::validate_and_register);
}

Dictionary OVResourceUIDRegistry::validate_and_register(const Dictionary &registry,
                                                        const PackedStringArray &allowed_paths) {
    if (!Thread::is_main_thread()) return result(false, "registry_thread_invalid");
    if (registry.size() != 5 || registry.get("schema", Variant()) != String(REGISTRY_SCHEMA)) {
        return result(false, "registry_schema_invalid");
    }

    const Variant world_value = registry.get("world_id", Variant());
    if (world_value.get_type() != Variant::STRING || String(world_value).is_empty() ||
            String(world_value).contains("/") || String(world_value).contains("\\")) {
        return result(false, "registry_world_invalid");
    }
    const Variant paths_value = registry.get("entry_paths", Variant());
    const Variant products_value = registry.get("products", Variant());
    const Variant uids_value = registry.get("uids", Variant());
    if (paths_value.get_type() != Variant::ARRAY || products_value.get_type() != Variant::ARRAY ||
            uids_value.get_type() != Variant::ARRAY) {
        return result(false, "registry_schema_invalid");
    }

    const Array entry_paths = paths_value;
    const Array products = products_value;
    const Array uids = uids_value;
    if (entry_paths.size() != allowed_paths.size()) return result(false, "registry_closure_mismatch");

    std::unordered_set<std::string> allowed;
    String prior_path;
    for (int64_t i = 0; i < entry_paths.size(); ++i) {
        const Variant raw_path = entry_paths[i];
        if (raw_path.get_type() != Variant::STRING) return result(false, "registry_path_invalid");
        const String path = raw_path;
        if (!canonical_res_path(path) || (i > 0 && !(prior_path < path)) || allowed_paths[i] != path) {
            return result(false, "registry_closure_mismatch");
        }
        if (!mounted(path)) return result(false, "registry_path_missing");
        allowed.insert(path.utf8().get_data());
        prior_path = path;
    }

    String prior_product;
    for (int64_t i = 0; i < products.size(); ++i) {
        const Variant raw_product = products[i];
        if (raw_product.get_type() != Variant::DICTIONARY) return result(false, "registry_product_invalid");
        const Dictionary product = raw_product;
        if (!has_exact_keys(product, "path", "sha256") ||
                product.get("path", Variant()).get_type() != Variant::STRING ||
                product.get("sha256", Variant()).get_type() != Variant::STRING) {
            return result(false, "registry_product_invalid");
        }
        const String path = product["path"];
        const String digest = product["sha256"];
        if (!canonical_res_path(path) || !lowercase_sha256(digest) ||
                (i > 0 && !(prior_product < path)) || !allowed.contains(path.utf8().get_data())) {
            return result(false, "registry_product_invalid");
        }
        if (!FileAccess::file_exists(path)) return result(false, "registry_product_missing");
        const PackedByteArray product_bytes = FileAccess::get_file_as_bytes(path);
        if (product_bytes.is_empty() || sha256(product_bytes) != digest) return result(false, "registry_product_hash_mismatch");
        prior_product = path;
    }

    Engine *engine = Engine::get_singleton();
    Object *uid_api = engine ? engine->get_singleton("ResourceUID") : nullptr;
    if (!uid_api) return result(false, "registry_uid_api_unavailable");

    std::vector<UIDMapping> mappings;
    mappings.reserve(static_cast<size_t>(uids.size()));
    std::unordered_map<int64_t, std::string> seen_ids;
    std::unordered_set<std::string> seen_text;
    String prior_uid;
    for (int64_t i = 0; i < uids.size(); ++i) {
        const Variant raw_mapping = uids[i];
        if (raw_mapping.get_type() != Variant::DICTIONARY) return result(false, "registry_uid_invalid");
        const Dictionary mapping = raw_mapping;
        if (!has_exact_keys(mapping, "uid", "path") ||
                mapping.get("uid", Variant()).get_type() != Variant::STRING ||
                mapping.get("path", Variant()).get_type() != Variant::STRING) {
            return result(false, "registry_uid_invalid");
        }
        const String uid_text = mapping["uid"];
        const String path = mapping["path"];
        if (!uid_text.begins_with("uid://") || uid_text.length() <= 6 ||
                !canonical_res_path(path) || (i > 0 && !(prior_uid < uid_text)) ||
                !allowed.contains(path.utf8().get_data())) {
            return result(false, "registry_uid_invalid");
        }
        const Variant raw_id = uid_api->call("text_to_id", uid_text);
        if (raw_id.get_type() != Variant::INT) return result(false, "registry_uid_invalid");
        const int64_t id = raw_id;
        if (id < 0 || String(uid_api->call("id_to_text", id)) != uid_text) {
            return result(false, "registry_uid_invalid");
        }
        if (!seen_text.insert(uid_text.utf8().get_data()).second || !seen_ids.emplace(id, path.utf8().get_data()).second) {
            return result(false, "registry_uid_duplicate");
        }
        if (!mounted(path)) return result(false, "registry_uid_target_missing");
        if (bool(uid_api->call("has_id", id))) {
            const Variant registered_path = uid_api->call("get_id_path", id);
            if (registered_path.get_type() != Variant::STRING || String(registered_path) != path) {
                return result(false, "registry_uid_conflict");
            }
        }
        mappings.push_back({id, uid_text, path});
        prior_uid = uid_text;
    }

    std::vector<int64_t> newly_added;
    newly_added.reserve(mappings.size());
    for (const UIDMapping &mapping : mappings) {
        if (bool(uid_api->call("has_id", mapping.id))) continue;
        // Include this ID in rollback before mutating the global UID table.
        newly_added.push_back(mapping.id);
        uid_api->call("add_id", mapping.id, mapping.path);
        const Variant registered_path = uid_api->call("get_id_path", mapping.id);
        if (!bool(uid_api->call("has_id", mapping.id)) || registered_path.get_type() != Variant::STRING ||
                String(registered_path) != mapping.path) {
            for (auto it = newly_added.rbegin(); it != newly_added.rend(); ++it) uid_api->call("remove_id", *it);
            return result(false, "registry_uid_registration_failed");
        }
    }
    return result(true, "", static_cast<int64_t>(mappings.size()));
}

} // namespace godot
